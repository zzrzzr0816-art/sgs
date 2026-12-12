"""Seat-foot labels (``N号位 距离:N``) and the SELF display name with variant prefix.

The in-match 2v2 board prints one footer line under every seat card::

    TOP   三号位 距离:2
    LEFT  四号位 距离:1
    RIGHT 二号位 距离:1
    SELF  一号位

The seat digit is rendered with a pixel-stable font, so it is read with the
profile templates (``seat_label_<n>.png``) instead of OCR; OCR is only a
fallback for the (optional) distance number.  Every read carries its reason, so
"not visible" (raised card / fade / popup) is never turned into a guessed seat.

``SELF`` is the authoritative source for ``own_seat``: the footer says
``一号位``, no drafting/inference is needed.  The SELF name strip may carry a
variant prefix painted in another colour (``界魏延``): the base name comes from
the existing name-strip templates, the prefix is classified by the colour of the
glyph directly above the base name, and the result is returned as
``display_name / general_name / variant_prefix`` so existing consumers that key
on the base name keep working.
"""
from __future__ import annotations
from sgs_core.paths import PROFILE_DIR, PROJECT_ROOT  # noqa: E402

import json
import re
import copy
import hashlib
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from sgs_core.common.trial_roster import source_rows

ROOT = PROJECT_ROOT
PROFILE_DIR = PROFILE_DIR
CONFIG_PATH = PROFILE_DIR / 'seat_labels.json'
ROLES = ('TOP', 'LEFT', 'RIGHT', 'SELF')
REASONS = ('SEAT_LABEL', 'SEAT_LABEL_CACHED', 'LABEL_NOT_VISIBLE',
           'NO_SEAT_EVIDENCE')
DEFAULT_SEAT_THRESHOLD = 0.60
DEFAULT_SEAT_MARGIN = 0.10


def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _config():
    return load_config()


@lru_cache(maxsize=1)
def _seat_templates():
    config = _config()
    bank = {}
    for digit, name in (config.get('seat_templates') or {}).items():
        path = PROFILE_DIR / name
        try:
            image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8),
                                 cv2.IMREAD_GRAYSCALE)
        except OSError:
            continue
        if image is not None:
            bank[str(digit)] = image
    return bank


def _threshold():
    return float((_config().get('thresholds') or {}).get(
        'seat_template', DEFAULT_SEAT_THRESHOLD))


def _margin():
    return float((_config().get('thresholds') or {}).get(
        'seat_margin', DEFAULT_SEAT_MARGIN))


def _region(role):
    return tuple((_config().get('seat_regions') or {}).get(role) or (0, 0, 0, 0))


def _clip_region(image, rect, pad=0):
    height, width = image.shape[:2]
    x1, y1, x2, y2 = (int(value) for value in rect)
    return (max(0, x1 - pad), max(0, y1 - pad),
            min(width, x2 + pad), min(height, y2 + pad))


def _match_seat(gray, role):
    """Return ``(digit, score, margin, reason)`` for one seat footer line."""
    x1, y1, x2, y2 = _region(role)
    if x2 - x1 < 20 or y2 - y1 < 8 or y2 > gray.shape[0] or x2 > gray.shape[1]:
        return None, 0.0, 0.0, 'NO_SEAT_REGION'
    roi = gray[y1:y2, x1:x2]
    scores = {}
    for digit, template in _seat_templates().items():
        if template.shape[0] > roi.shape[0] or template.shape[1] > roi.shape[1]:
            continue
        scores[digit] = float(cv2.matchTemplate(
            roi, template, cv2.TM_CCOEFF_NORMED).max())
    if not scores:
        return None, 0.0, 0.0, 'NO_SEAT_TEMPLATE'
    ranked = sorted(scores.items(), key=lambda row: row[1], reverse=True)
    digit, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if score >= _threshold() and score - second >= _margin():
        return digit, score, score - second, 'SEAT_LABEL'
    return None, score, score - second, 'LABEL_NOT_VISIBLE'


def _read_distance(image, role):
    """Optional OCR of ``距离:N``; ``None`` when the line is unreadable."""
    rect = (_config().get('distance_ocr_regions') or {}).get(role)
    if not rect:
        return None
    x1, y1, x2, y2 = _clip_region(image, rect)
    if x2 - x1 < 10 or y2 - y1 < 8:
        return None
    crop = image[y1:y2, x1:x2]
    if crop.ndim == 3:
        low = crop.min(axis=2)
        high = crop.max(axis=2)
        mask = ((low > 140) & ((high - low) < 80)).astype(np.uint8)
        if int(mask.sum()) < 20:
            return None
        gray = np.where(mask > 0, 0, 255).astype(np.uint8)
        gray = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    else:
        gray = crop
    scale = 8
    canvas = cv2.resize(gray, None, fx=scale, fy=scale,
                        interpolation=cv2.INTER_CUBIC)
    canvas = cv2.copyMakeBorder(canvas, 24, 24, 24, 24, cv2.BORDER_CONSTANT,
                                value=255)
    try:
        from sgs_core.vision.local_ocr import _winsdk_regions
        text = _winsdk_regions({'label': canvas})['label'].get('text', '')
    except Exception:
        return None
    compact = ''.join(str(text).split())
    pattern = _config().get('distance_regex') or '距离[:：·．]?(\\d{1,2})'
    match = re.search(pattern, compact)
    if match:
        return int(match.group(1))
    # 读不到“距离:N”就返回 None：不能拿画面里唯一一个数字当距离（那是猜）。
    return None


def _reference_shape():
    size = _config().get('reference_size') or [431, 788]
    return (int(size[1]), int(size[0]))


def read_seat_labels(image):
    """Per-frame seat-label observation, one entry per seat role.

    Seat ``None`` means the footer line was not readable this frame; the reason
    says why, so callers can fall back to a session-stable seat map (the seat
    number cannot change inside one match) instead of guessing.
    """
    if image is None or image.shape[:2] != _reference_shape():
        return {}
    key = _labels_key(image)
    if key is not None:
        cached = _LABEL_CACHE.get(key)
        if cached is not None:
            return copy.deepcopy(cached)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    result = {}
    for role in ROLES:
        digit, score, margin, reason = _match_seat_cached(gray, role)
        row = {'seat': int(digit) if digit else None,
               'distance': None,
               'source': 'SEAT_LABEL' if digit else 'NONE',
               'confidence': round(score, 3),
               'margin': round(margin, 3),
               'reason': reason}
        if not digit:
            row['reason'] = REASONS[2] if reason == 'LABEL_NOT_VISIBLE' else reason
        elif role != 'SELF':
            row['distance'] = _read_distance_cached(image, role)
        result[role] = row
    _remember(_LABEL_CACHE, key, result, _LABEL_CACHE_MAX)
    return result


_LABEL_CACHE = {}
_LABEL_CACHE_MAX = 32
_DISTANCE_CACHE = {}
_DISTANCE_CACHE_MAX = 64
_GENERAL_CACHE = {}
_GENERAL_CACHE_MAX = 16


def _digest(crop):
    if crop is None or getattr(crop, 'size', 0) == 0:
        return None
    return hashlib.sha256(np.ascontiguousarray(crop).tobytes()).digest()


def _remember(cache, key, value, limit):
    if key is None:
        return
    if len(cache) >= limit:
        cache.pop(next(iter(cache)))
    cache[key] = copy.deepcopy(value)


def _labels_key(image):
    """座位号/距离 只与这些固定小区域的像素有关：同像素可直接复用结果。

    key 里带“座位号模板数量”：模板库热更新（换标定/补模板）后不会继续复用旧结果。
    """
    parts = [len(_seat_templates())]
    for role in ROLES:
        x1, y1, x2, y2 = _region(role)
        if x2 - x1 < 20 or y2 - y1 < 8:
            return None
        parts.append(_digest(image[y1:y2, x1:x2]))
        rect = (_config().get('distance_ocr_regions') or {}).get(role)
        if role != 'SELF' and rect:
            a, b, c, d = _clip_region(image, rect)
            parts.append(_digest(image[b:d, a:c]))
    if any(part is None for part in parts):
        return None
    return tuple(parts)


def _read_distance_cached(image, role):
    rect = (_config().get('distance_ocr_regions') or {}).get(role)
    if not rect:
        return None
    x1, y1, x2, y2 = _clip_region(image, rect)
    key = (role, _digest(image[y1:y2, x1:x2]))
    if key[1] is not None:
        cached = _DISTANCE_CACHE.get(key)
        if cached is not None:
            return cached
    value = _read_distance(image, role)
    if key[1] is not None:
        if len(_DISTANCE_CACHE) >= _DISTANCE_CACHE_MAX:
            _DISTANCE_CACHE.pop(next(iter(_DISTANCE_CACHE)))
        _DISTANCE_CACHE[key] = value
    return value


def _match_seat_cached(gray, role):
    x1, y1, x2, y2 = _region(role)
    if x2 - x1 < 20 or y2 - y1 < 8:
        return _match_seat(gray, role)
    crop = gray[y1:y2, x1:x2]
    digest = _digest(crop)
    if digest is not None:
        cached = _match_seat_cache.get((role, digest))
        if cached is not None:
            return cached
    value = _match_seat(gray, role)
    if digest is not None:
        if len(_match_seat_cache) >= 64:
            _match_seat_cache.pop(next(iter(_match_seat_cache)))
        _match_seat_cache[(role, digest)] = value
    return value


_match_seat_cache = {}


def read_own_seat(image):
    """The SELF footer seat number (1..4), or ``None`` when not visible."""
    row = (read_seat_labels(image) or {}).get('SELF') or {}
    return row.get('seat')


def split_display_name(text):
    """Split a prefixed display name: ``界魏延`` -> base ``魏延`` + prefix ``界``."""
    value = (text or '').strip()
    config = _config()
    prefixes = config.get('prefix_prefixes') or ['界', 'SP', '神', '谋', '极', '志',
                                                 '标界', '界限']
    for prefix in sorted(prefixes, key=len, reverse=True):
        if prefix and value.startswith(prefix) and len(value) > len(prefix):
            return {'display_name': value,
                    'general_name': value[len(prefix):],
                    'variant_prefix': prefix}
    return {'display_name': value, 'general_name': value,
            'variant_prefix': None}


@lru_cache(maxsize=1)
def _name_strips():
    from .portrait_names import _strips
    return _strips()


@lru_cache(maxsize=1)
def _names_to_templates():
    index = {}
    for template, row in source_rows().items():
        index.setdefault(row['name'], []).append(template)
    return index


def _self_name_roi(image):
    rect = _clip_region(image, _config().get('self_name_roi') or (300, 595, 352, 700))
    return rect


def _match_base_name(image):
    """Match the SELF vertical name strip against the existing name templates."""
    from .portrait_names import _ink
    x1, y1, x2, y2 = _self_name_roi(image)
    if x2 - x1 < 12 or y2 - y1 < 24:
        return None, 0.0, 0.0, None, (x1, y1, x2, y2)
    crop = image[y1:y2, x1:x2]
    ink = _ink(crop)
    candidates = {}
    for variant, template in _name_strips().items():
        name = variant.split('|', 1)[0]
        if template.shape[0] > ink.shape[0] or template.shape[1] > ink.shape[1]:
            continue
        scores = cv2.matchTemplate(ink, template, cv2.TM_CCOEFF_NORMED)
        _, best, _, location = cv2.minMaxLoc(scores)
        if best > candidates.get(name, (0.0, None))[0]:
            candidates[name] = (float(best), location)
    if not candidates:
        return None, 0.0, 0.0, None, (x1, y1, x2, y2)
    ranked = sorted(((score, name, location)
                     for name, (score, location) in candidates.items()),
                    reverse=True)
    best_score, best_name, location = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    config = _config().get('thresholds') or {}
    name_threshold = float(config.get('name_template', 0.66))
    name_margin = float(config.get('name_margin', 0.12))
    if best_score >= name_threshold and best_score - second >= name_margin:
        return best_name, best_score, best_score - second, location, (x1, y1, x2, y2)
    return None, best_score, best_score - second, location, (x1, y1, x2, y2)


def _prefix_for_band(image, roi, location, template_shape):
    """Classify the coloured variant glyph painted directly above the base name."""
    config = _config()
    x1, y1, _, _ = roi
    band_height = int((config.get('self_name_scan') or {}).get('prefix_band_height', 18))
    if location is None:
        return None
    mx, my = int(location[0]), int(location[1])
    width = int(template_shape[1])
    top = max(y1, y1 + my - band_height)
    bottom = max(top + 1, y1 + my - 1)
    left = max(x1, x1 + mx - 2)
    right = min(x1 + 200, x1 + mx + width + 2)
    band = image[top:bottom, left:right]
    if band.size == 0:
        return None
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(int)
    sat = hsv[:, :, 1].astype(int)
    val = hsv[:, :, 2].astype(int)
    for prefix, ranges in (config.get('variant_prefix_colors') or {}).items():
        for low, high in ranges:
            hits = int((((hue >= low) & (hue <= high)) & (sat > 70) & (val > 110)).sum())
            if hits >= 8:
                return prefix
    return None


def _match_self_name_texts(texts):
    """在 OCR 文本里找唯一武将显示名；多字优先，允许“基础名”但要求整词。"""
    import re
    names = _names_to_templates()
    compact = [re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]', '', str(text))
               for text in texts]
    compact = [text for text in compact if len(text) >= 2]
    for text in sorted(compact, key=len, reverse=True):
        matches = [name for name in names if name and name in text]
        if not matches:
            matches = [name for name in names
                       if text in name and len(text) >= 2]
        if not matches:
            continue
        best = max(matches, key=len)
        templates = names.get(best) or ()
        general_id = templates[0] if len(templates) == 1 else None
        return {'display_name': best, 'general_name': best,
                'variant_prefix': None, 'general_id': general_id,
                'general_candidates': list(templates),
                'source': 'SELF_NAME_OCR', 'confidence': 0.6,
                'reason': 'OCR_NAME_MATCH', 'ocr_text': text}
    return None


def read_self_general_ocr(image, prefer='local'):
    """OCR 兜底读取 SELF 竖排名牌（模板匹配失败时用）。

    自己的名牌是竖排小字，部分皮肤/武将模板匹配不到；这里对名牌区域做
    “原图 + 旋转 90°”多方向 OCR，再按“显示名（含神/界/谋/极/SP/志前缀）”
    匹配到武将模板。只返回唯一匹配，避免猜错身份。

    优先使用 Windows 本机 OCR（单次 10-30ms，不拖慢帧循环）；RapidOCR
    仅在显式设置 SGS_OCR_RAPID=1 时作为调试兜底（引擎加载较慢）。
    """
    if image is None or getattr(image, 'shape', None) is None:
        return None
    try:
        import cv2
        if image.shape[:2] != (788, 431):
            return None
        from .local_ocr import recognize_regions
    except Exception:
        return None
    import os
    regions = ((295, 585, 365, 720), (285, 570, 380, 740), (300, 590, 352, 705))
    texts = []
    use_rapid = prefer == 'rapid' or os.environ.get('SGS_OCR_RAPID', '0') != '0'
    rapid = None
    if use_rapid:
        try:
            from .rapid_text import read_texts as rapid
        except Exception:
            rapid = None
    for x1, y1, x2, y2 in regions:
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            continue
        for rotation in (None, cv2.ROTATE_90_CLOCKWISE,
                         cv2.ROTATE_90_COUNTERCLOCKWISE):
            sample = crop if rotation is None else cv2.rotate(crop, rotation)
            sample = cv2.resize(sample, None, fx=2.4, fy=2.4,
                                interpolation=cv2.INTER_CUBIC)
            if rapid is not None:
                try:
                    texts.extend(str(row.get('text') or '')
                                 for row in rapid(sample))
                except Exception:
                    pass
                continue
            try:
                height, width = sample.shape[:2]
                rows = recognize_regions(sample, {'self_name': {
                    'rect': [0, 0, width, height]}})
            except Exception:
                continue
            row = rows.get('self_name') or {}
            compact = str(row.get('compact_text') or '')
            if compact:
                texts.append(compact)
            for line in row.get('lines') or ():
                text = ''.join(str(word.get('text') or '')
                               for word in line.get('words') or ())
                if text:
                    texts.append(text)
    return _match_self_name_texts(texts)


def read_self_general(image):
    """Read the SELF name strip: display name, base name, variant prefix, id.

    名称条模板匹配要遍历整套名牌条（实机 100ms+），但同一局的 SELF 名字不会变：
    按名称条区域像素摘要缓存，像素没变就直接复用。
    """
    if image is None or (image.ndim == 3 and image.shape[:2] != (788, 431)) or \
            (image.ndim == 2 and image.shape[:2] != (788, 431)):
        return None
    roi = _self_name_roi(image)
    # 名牌条会在运行中“采集入库”（append_template 会清 _strips 缓存），
    # 所以把当前条数也放进 key：新增模板后不会继续复用旧的“未识别”结果。
    key = (_digest(image[roi[1]:roi[3], roi[0]:roi[2]]), len(_name_strips()))
    if key[0] is not None:
        cached = _GENERAL_CACHE.get(key)
        if cached is not None:
            return copy.deepcopy(cached)
    value = _read_self_general(image)
    if key is not None:
        if len(_GENERAL_CACHE) >= _GENERAL_CACHE_MAX:
            _GENERAL_CACHE.pop(next(iter(_GENERAL_CACHE)))
        _GENERAL_CACHE[key] = copy.deepcopy(value)
    return value


def _read_self_general(image):
    name, score, margin, location, roi = _match_base_name(image)
    x1, y1, _, _ = roi
    if not name:
        return {'display_name': None, 'general_name': None, 'variant_prefix': None,
                'general_id': None, 'source': 'SELF_NAME_STRIP',
                'reason': 'NAME_NOT_VISIBLE', 'confidence': round(score, 3)}
    prefix = _prefix_for_band(image, roi, location, _name_strips().get(name).shape
                              if name in _name_strips() else (20, 10))
    display = f'{prefix}{name}' if prefix else name
    templates = _names_to_templates().get(display) or ()
    general_id = None
    if len(templates) == 1:
        general_id = templates[0]
    elif templates:
        exact = [template for template in templates
                 if template.replace('\\', '/').split('/')[-1] == display]
        general_id = exact[0] if len(exact) == 1 else None
    return {'display_name': display, 'general_name': name,
            'variant_prefix': prefix, 'general_id': general_id,
            'general_candidates': list(templates),
            'source': 'SELF_NAME_STRIP', 'confidence': round(score, 3),
            'reason': 'NAME_TEMPLATE_MATCH'}


class SeatLabelReader:
    """Session reader: per-frame footers + session-stable seat numbers.

    Seat numbers cannot change inside one match, so a footer hidden by a raised
    card/fade reuses the last confirmed number (``SEAT_LABEL_CACHED``) instead
    of guessing; ``own_seat`` therefore stays correct from the first readable
    frame on.
    """

    CACHE_LIMIT = 96

    def __init__(self):
        self._label_cache = {}
        self._seat_fix = {}
        self._self_name = None
        self._name_fix = False

    def reset(self):
        self._label_cache.clear()
        self._seat_fix.clear()
        self._self_name = None
        self._name_fix = False

    def _signature(self, image, role):
        x1, y1, x2, y2 = _region(role)
        if x2 - x1 < 8 or y2 - y1 < 4:
            return None
        crop = image[y1:y2, x1:x2]
        return (role, crop.shape, (crop // 16).tobytes())

    def read(self, image):
        if image is None or image.shape[:2] != _reference_shape():
            return {}
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        result = {}
        for role in ROLES:
            key = self._signature(gray, role)
            row = self._label_cache.get(key) if key else None
            if row is None:
                digit, score, margin, reason = _match_seat(gray, role)
                row = {'seat': int(digit) if digit else None,
                       'distance': None, 'source': 'SEAT_LABEL' if digit else 'NONE',
                       'confidence': round(score, 3), 'margin': round(margin, 3),
                       'reason': reason}
                if digit:
                    row['distance'] = (_read_distance(image, role)
                                       if role != 'SELF' else None)
                    self._seat_fix[role] = int(digit)
                else:
                    row['reason'] = ('LABEL_NOT_VISIBLE' if reason == 'LABEL_NOT_VISIBLE'
                                     else reason)
                if key:
                    if len(self._label_cache) >= self.CACHE_LIMIT:
                        self._label_cache.pop(next(iter(self._label_cache)))
                    self._label_cache[key] = row
            if row['seat'] is not None:
                self._seat_fix.setdefault(role, row['seat'])
            elif role in self._seat_fix:
                row = {**row, 'seat': self._seat_fix[role],
                       'source': 'SEAT_LABEL_CACHED', 'reason': 'LABEL_NOT_VISIBLE',
                       'confidence': row.get('confidence', 0.0)}
            result[role] = row
        return result

    def own_seat(self, image):
        labels = self.read(image)
        return (labels.get('SELF') or {}).get('seat')

    def self_general(self, image):
        if self._self_name is None:
            name = read_self_general(image)
            if name and name.get('display_name'):
                self._self_name = name
                if name.get('general_id'):
                    self._name_fix = True
            return name
        if self._name_fix:
            return self._self_name
        name = read_self_general(image)
        if name and name.get('general_id'):
            self._self_name = name
            self._name_fix = True
            return name
        return self._self_name

    def read_view(self, image):
        labels = self.read(image)
        return {'seats': labels, 'own_seat': (labels.get('SELF') or {}).get('seat'),
                'self': self.self_general(image)}
