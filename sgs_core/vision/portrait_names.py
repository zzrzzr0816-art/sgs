from sgs_core.paths import PROFILE_DIR  # noqa: E402
"""Read the visible 2v2 portrait name strips against the local character index."""
from functools import lru_cache
from pathlib import Path
import re
import time

import cv2
import numpy as np

from sgs_core.vision.local_ocr import recognize_regions
from sgs_core.common.trial_roster import source_rows


STRIP_ORIGINS = {'TOP':(164,115),'LEFT':(17,314),'RIGHT':(313,313),'SELF':(316,619)}


@lru_cache(maxsize=1)
def _roster():
    index = {}
    for template, row in source_rows().items():
        index.setdefault(row['name'], []).append(template)
    return {name: matches[0] for name,matches in index.items() if len(matches)==1}


@lru_cache(maxsize=1)
def _strips():
    path = PROFILE_DIR / 'portrait_name_strips.npz'
    with np.load(path,allow_pickle=False) as bank:
        return {name: bank[name] for name in bank.files}


def _value(crop):
    blue,green,red=cv2.split(crop)
    value=np.minimum(blue,green)
    gold=(red.astype(np.int16)>green.astype(np.int16)+10)&(
        green.astype(np.int16)>blue.astype(np.int16)+19)
    value[gold]=green[gold]
    return value,gold


def _ink(crop):
    value,_=_value(crop)
    return np.clip((value.astype(np.float32)-cv2.GaussianBlur(value,(9,9),0))*2,
                   0,255).astype(np.uint8)


# 名牌搜索窗：固定原点只当“搜索中心”。微信小游戏里名牌会随布局/缩放整体平移，
# 只按固定裁剪点去读会在整局里一直读不到（181739/181045 的 P2/P4 即如此）。
# 单位：以 STRIP_ORIGINS 为基准的 (左, 右, 上, 下) 像素余量。
ROI_MARGIN = {'TOP': (26, 36, 30, 112), 'LEFT': (26, 34, 30, 112),
              'RIGHT': (26, 34, 30, 112), 'SELF': (26, 34, 34, 112)}
# 名牌字色：普通武将为白字，少数（如神吕布）为金字。
# tight：正常亮度；relaxed：整屏被压暗（大遮挡/濒死红屏）时仍能看到字。
# 红/绿边框、血点、装备/技能文字都不在“高亮 + 白/金”这一族里。
GOLD_HUE = (12, 48)
BAR_GAP = 8          # 同一竖排名牌里相邻字的最大垂直间隙
BAR_WIDTH = 24       # 滑窗宽度：比单个字宽，足够覆盖整列姓名


def _roi_box(role, shape):
    x, y = STRIP_ORIGINS[role]
    left, right, up, down = ROI_MARGIN[role]
    return (max(0, x - left), max(0, y - up),
            min(shape[1], x + right), min(shape[0], y + down))


def _ink_mask(image, relaxed=False):
    """名牌字掩膜：白字或金字（两种亮度档）。"""
    if image.ndim != 3:
        return image > (145 if relaxed else 175)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(int)
    sat = hsv[:, :, 1].astype(int)
    val = hsv[:, :, 2].astype(int)
    if relaxed:
        white = (sat < 115) & (val > 145)
        gold = (val > 150) & (sat > 70) & (sat < 205) & (hue >= 8) & (hue <= 50)
    else:
        white = (sat < 78) & (val > 190)
        gold = (val > 190) & (sat > 85) & (sat < 195) & (hue >= 12) & (hue <= 45)
    return white | gold


def _mask_variants(image):
    yield _ink_mask(image)
    yield _ink_mask(image, relaxed=True)


def _bar_candidates_for_mask(mask):
    """滑窗找“竖排 2~6 个字”的窄列；返回 ``[(bar, glyph_spans)]``。"""
    height, width = mask.shape
    if int(mask.sum()) < 40 or width < BAR_WIDTH:
        return []
    found = {}
    for left in range(0, width - BAR_WIDTH + 1, 2):
        sub = mask[:, left:left + BAR_WIDTH]
        rows = sub.sum(axis=1)
        if int(rows.sum()) < 40:
            continue
        spans = []
        start = None
        for index, count in enumerate(rows):
            if count >= 2:
                if start is None:
                    start = index
            elif start is not None:
                spans.append((start, index))
                start = None
        if start is not None:
            spans.append((start, len(rows)))
        merged = []
        for top, bottom in spans:
            if merged and top - merged[-1][1] < 2:
                merged[-1] = (merged[-1][0], bottom)
            else:
                merged.append((top, bottom))
        glyphs = []
        for top, bottom in merged:
            if not 9 <= bottom - top <= 28:
                continue
            inside = np.nonzero(sub[top:bottom].any(axis=0))[0]
            if inside.size == 0:
                continue
            x0 = left + int(inside.min())
            x1 = left + int(inside.max()) + 1
            if not 5 <= x1 - x0 <= 36:
                continue
            glyphs.append((x0, top, x1, bottom))
        runs = []
        current = []
        for top, bottom in [(glyph[1], glyph[3]) for glyph in glyphs]:
            if current and top - current[-1][1] <= BAR_GAP:
                current.append((top, bottom))
            else:
                if current:
                    runs.append(current)
                current = [(top, bottom)]
        if current:
            runs.append(current)
        for run in runs:
            if not 2 <= len(run) <= 6:
                continue
            extent = run[-1][1] - run[0][0]
            if not 16 <= extent <= 130:
                continue
            # 字模横向范围可能被滑窗裁掉一部分：在整行范围里补回同一列的字宽。
            # 只按“这一列在整段名字高度里都有墨”扩展，避免把旁边稀疏的美术像素并进来。
            top, bottom = run[0][0], run[-1][1]
            column_ink = mask[top:bottom].sum(axis=0)
            minimum = max(2, int(0.12 * max(1, bottom - top)))
            x0 = min(glyph[0] for glyph in glyphs)
            x1 = max(glyph[2] for glyph in glyphs)
            while x0 > 0 and column_ink[x0 - 1] >= minimum and x0 > x1 - 40:
                x0 -= 1
            while x1 < width and column_ink[x1] >= minimum and x1 < x0 + 40:
                x1 += 1
            bar = (max(0, x0 - 3), min(width, x1 + 3),
                   max(0, top - 2), min(height, bottom + 2))
            # 同一列会被多个滑窗重复命中：同一列只留“字最多、纵向最长”的那条，
            # 否则被裁掉一个字的短候选会挤掉完整名字。
            key = round(bar[0] / 4)
            previous = found.get(key)
            if previous is None or len(run) > len(previous[1]):
                found[key] = (bar, list(run))
    return list(found.values())


def _name_bar_candidates(image):
    """自适应枚举名牌条候选：正常亮度与压暗档都枚举，调用方按位置挑选。"""
    candidates = []
    seen = set()
    for mask in _mask_variants(image):
        for bar, spans in _bar_candidates_for_mask(mask):
            key = (round(bar[0] / 4), round(bar[2] / 4))
            if key in seen:
                continue
            seen.add(key)
            candidates.append((bar, spans))
    return candidates


def _find_name_bar(image):
    """兼容旧调用：返回最佳（第一个）候选。"""
    candidates = _name_bar_candidates(image)
    return candidates[0] if candidates else (None, None)


def _template_match_roi(ink, origin_x, roi_x0):
    """在自适应 ROI 的整幅 ink 上滑动名牌模板；位置不再固定。

    返回 ``(name, score, match)``；match 为 ``(x, y, w, h)``，供调用方做
    “这一列字模是不是正好等于整个名字”的核对。只有“最佳名字”同时满足
    绝对阈值和与第二名名字的差距才采信，避免界X / X 这类只差一个前缀的
    字模互相冒充。
    """
    candidates = {}
    for variant, template in _strips().items():
        name = variant.split('|', 1)[0]
        if template.shape[0] > ink.shape[0] or template.shape[1] > ink.shape[1]:
            continue
        scores = cv2.matchTemplate(ink, template, cv2.TM_CCOEFF_NORMED)
        _, best, _, location = cv2.minMaxLoc(scores)
        if best > candidates.get(name, (0.0, None))[0]:
            candidates[name] = (float(best),
                                (location[0], location[1],
                                 template.shape[1], template.shape[0]))
    if len(candidates) < 2:
        return None, 0.0, None
    ranked = sorted(candidates.items(), key=lambda row: row[1][0], reverse=True)
    best_name, (best_score, match) = ranked[0]
    if best_score >= .71 and best_score - ranked[1][1][0] >= .13:
        return best_name, best_score, match
    return None, best_score, None


def _template_is_whole_name(image, match):
    """模板匹配到的这一列字模，是否正好是名字的全部（而不是更长名字的后半段）。"""
    if match is None:
        return False
    x, y, width, height = match
    mask = _ink_mask(image)
    band = mask[:, max(0, x - 1):min(mask.shape[1], x + width + 1)]
    if band.size == 0:
        return False
    rows = band.sum(axis=1)
    active = rows >= 1
    top = y
    while top > 0 and active[top - 1]:
        top -= 1
    bottom = y + height
    while bottom < len(active) - 1 and active[bottom]:
        bottom += 1
    return (bottom - top) <= height + 12


def _glyph_row_canvas(gray, boxes, *, threshold, pad, gap, height):
    """把竖排的字逐个裁紧、二值化成“白底黑字”后横排，再交给 OCR。

    名牌是彩色底上的白/金字；直接把灰度块贴到白底会变成反白文字，本地
    OCR 读不出来（这就是旧实现 OCR 分支一直返回空的原因）。
    """
    tiles = []
    for x0, y0, x1, y1 in boxes:
        tile = gray[y0:y1, x0:x1]
        if tile.size == 0:
            return None
        tile_height, tile_width = tile.shape
        width = max(6, int(round(tile_width * height / tile_height)))
        tiles.append(cv2.resize(tile, (width, height),
                                interpolation=cv2.INTER_LINEAR))
    if not tiles:
        return None
    total = sum(tile.shape[1] for tile in tiles) + gap * (len(tiles) - 1)
    canvas = np.full((height + 2 * pad, total + 2 * pad), 255, np.uint8)
    cursor = pad
    for tile in tiles:
        glyph = (tile > threshold).astype(np.uint8) * 255
        canvas[pad:pad + height, cursor:cursor + tile.shape[1]] = 255 - glyph
        cursor += tile.shape[1] + gap
    return canvas


def _template_match(crop):
    ink=_ink(crop)
    candidates={}
    for variant,template in _strips().items():
        name=variant.split("|",1)[0]
        scores=cv2.matchTemplate(ink,template,cv2.TM_CCOEFF_NORMED)
        score=float(scores[:15].max())
        candidates[name]=max(score,candidates.get(name,0))
    ranked=sorted(((score,name) for name,score in candidates.items()),reverse=True)
    if ranked[0][0]>=.71 and ranked[0][0]-ranked[1][0]>=.13:
        return ranked[0][1]
    return None


def _ocr_strip(crop):
    """读取固定裁剪里的竖排名牌：先找白色字行，再逐个字重排后 OCR。

    四家头像左侧都是竖排白字，位置会随界面轻微移动，所以不按固定行偏移，
    而是从画面里找出字所在的行和列。
    """
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    saturation = hsv[:, :, 1].astype(int)
    value = hsv[:, :, 2].astype(int)
    white = (saturation < 95) & (value > 150)
    rows = white.sum(axis=1)
    spans = []
    start = None
    for index, count in enumerate(rows):
        if count >= 3:
            if start is None:
                start = index
        elif start is not None:
            spans.append((start, index))
            start = None
    if start is not None:
        spans.append((start, len(rows)))
    merged = []
    for top, bottom in spans:
        if merged and top - merged[-1][1] < 2:
            merged[-1] = (merged[-1][0], bottom)
        else:
            merged.append((top, bottom))
    glyphs = [(top, bottom) for top, bottom in merged if 8 <= bottom - top <= 26]
    if not 2 <= len(glyphs) <= 5:
        return None
    columns = np.nonzero(white[glyphs[0][0]:glyphs[-1][1]].any(axis=0))[0]
    if columns.size == 0 or columns[-1] - columns[0] < 8:
        return None
    bar = (int(columns[0]), int(columns[-1]) + 1, 0, crop.shape[0])
    return _read_vertical_name(crop, bar, glyphs)


class PortraitReader:
    """按画面读取座位武将名；只返回已确认（模板强匹配 / OCR 多票 + 名册命中）。

    位置自适应：固定原点只作为搜索中心，名牌条本身由 ``_find_name_bar``
    在 ROI 内定位；读到的名字按“名牌条像素签名”缓存，同一块画面不重复 OCR。
    """

    CACHE_LIMIT = 192
    OCR_INTERVAL = 0.15
    OCR_RETRY = 1.0      # 同一块画面 OCR 失败后，隔 1 秒再试，避免逐帧空跑

    def __init__(self):
        self.cache = {}
        self.last_ocr = {}
        self.failed = {}

    def _signature(self, role, roi, bar):
        crop = roi[bar[2]:bar[3], bar[0]:bar[1]] if bar is not None else roi
        if crop.size == 0:
            crop = roi
        return (role, crop.shape, (crop // 16).tobytes())

    def _recognize(self, roi, bar, spans, now, role, key):
        ink = _ink(roi)
        template_name, template_score, match = _template_match_roi(
            ink, STRIP_ORIGINS[role][0], 0)
        if template_name is not None:
            if bar is not None and spans and len(template_name) != len(spans):
                # 牌条上字模数量必须与模板名字数一致：否则“吕布”会匹配到
                # “神吕布/界吕布”的后两个字（SELF 曾据此报成吕布）。
                # 名字正下方可能还挂着血点数字（同一列、间隙很小），只统计
                # 与模板纵向重叠的字模，避免把数字当成名字里的字。
                if match is not None:
                    top = match[1] - 4
                    bottom = match[1] + match[3] + 4
                    inside = [span for span in spans
                              if span[0] >= top and span[1] <= bottom]
                    above = [span for span in spans
                             if span[1] <= match[1] + 2
                             and match[1] - span[1] <= BAR_GAP + 2]
                    if above or len(inside) != len(template_name):
                        # 匹配到的只是“后半段”（上方还有同一列的字）→ 不采信
                        template_name = None
                else:
                    template_name = None
            if template_name is not None and not _template_is_whole_name(roi, match):
                # 未定位牌条时，要求匹配到的字模列正好就是整条名字；
                # 不能拿更长名字的后缀（神吕布 → 吕布）当结果。
                template_name = None
        if template_name is not None:
            return template_name, 'NAME_TEMPLATE_SLIDING', template_score
        retry_at = self.failed.get(key, 0.0)
        if (bar is not None and spans and now - retry_at >= self.OCR_RETRY
                and now - self.last_ocr.get(role, -1e6) >= self.OCR_INTERVAL):
            self.last_ocr[role] = now
            ocr_name = _read_vertical_name(roi, bar, spans)
            if ocr_name is not None:
                self.failed.pop(key, None)
                return ocr_name, 'NAME_OCR_VOTED', 0.0
            self.failed[key] = now
            if len(self.failed) > self.CACHE_LIMIT:
                self.failed.pop(next(iter(self.failed)))
        return None, '', 0.0

    def _pick_bar(self, role, roi, roi_origin):
        """在候选文字列里挑最可能是名牌条的一条：离固定原点最近。"""
        origin_x = STRIP_ORIGINS[role][0] - roi_origin[0]
        origin_y = STRIP_ORIGINS[role][1] - roi_origin[1]
        best, best_cost = (None, None), None
        for bar, spans in _name_bar_candidates(roi):
            x_gap = abs(bar[0] - origin_x)
            if x_gap > 20:
                continue
            cost = x_gap + 0.5 * abs(bar[2] - origin_y)
            if best_cost is None or cost < best_cost:
                best, best_cost = (bar, spans), cost
        return best

    def read(self, image, roles):
        observations = {}
        now = time.monotonic()
        for role in roles:
            if role not in STRIP_ORIGINS:
                continue
            x0, y0, x1, y1 = _roi_box(role, image.shape)
            if x1 - x0 < 20 or y1 - y0 < 20:
                continue
            roi = image[y0:y1, x0:x1]
            bar, spans = self._pick_bar(role, roi, (x0, y0))
            key = self._signature(role, roi, bar)
            hit = self.cache.get(key)
            if hit is None:
                name, source, score = self._recognize(roi, bar, spans, now, role, key)
                if not name:
                    continue
                # 只缓存读到的名字：遮挡/开局动画导致的失败不能钉死在缓存里。
                if len(self.cache) >= self.CACHE_LIMIT:
                    self.cache.pop(next(iter(self.cache)))
                hit = (name, source, score)
                self.cache[key] = hit
            name, source, score = hit
            if name in _roster():
                identity = {'general_name': name, 'general_id': _roster()[name],
                            'general_source': source}
                if source == 'NAME_TEMPLATE_SLIDING':
                    identity['general_confidence'] = round(float(score), 3)
                observations[role] = identity
        return observations


def match_portrait_texts(texts):
    """把 OCR 文本匹配到唯一武将显示名（供竖排名牌 OCR 兜底）。

    只接受与某个显示名完全一致、或包含该显示名且无歧义的文本；多候选时
    选最长名字。返回 (name, confidence) 或 (None, 0.0)。score>=0.4 才采信。
    """
    names = _roster()
    candidates = {}
    for text, score in texts:
        compact = ''.join(str(text or '').split())
        compact = re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]', '', compact)
        if len(compact) < 2 or float(score or 0) < 0.4:
            continue
        matches = [name for name in names if name and name in compact]
        if not matches:
            continue
        best = max(matches, key=len)
        if len(best) < 2:
            continue
        weight = float(score) + 0.01 * len(best)
        if weight > candidates.get(best, (0.0, 0.0))[0]:
            candidates[best] = (weight, float(score))
    if not candidates:
        return None, 0.0
    ranked = sorted(candidates.items(), key=lambda row: row[1][0], reverse=True)
    name, (weight, score) = ranked[0]
    if len(ranked) > 1 and weight - ranked[1][1][0] < 0.05:
        # 两个名字分数几乎一样：不猜。
        return None, score
    return name, score


def read_portrait_name_ocr(image, roles):
    """竖排名牌 OCR 兜底：返回 {role: identity}，只给唯一匹配。"""
    if image is None:
        return {}
    try:
        import cv2
        from .rapid_text import read_texts
    except Exception:
        return {}
    identities = {}
    for role in roles or ():
        if role not in STRIP_ORIGINS:
            continue
        try:
            x0, y0, x1, y1 = _roi_box(role, image.shape)
            crop = image[y0:y1, x0:x1]
            if crop.size == 0:
                continue
            sample = cv2.resize(crop, None, fx=3.0, fy=3.0,
                                interpolation=cv2.INTER_CUBIC)
            rows = read_texts(sample)
        except Exception:
            continue
        texts = [(row.get('text'), row.get('score', 0.0)) for row in rows]
        name, score = match_portrait_texts(texts)
        if not name:
            continue
        templates = _names_to_templates().get(name) if False else None
        identities[role] = {
            'general_name': name,
            'general_id': _roster().get(name),
            'general_source': 'PORTRAIT_NAME_OCR',
            'general_confidence': round(float(score), 3)}
    return identities


def extract_self_strip(image):
    """提取 SELF 名牌条（青色竖条）的 ink 图；用于自己武将确认后的自动入库。"""
    if image is None:
        return None
    bar = _self_bar(image)
    if not bar:
        return None
    left, right, top, bottom = bar
    ink = _ink(image)
    x0, x1 = max(0, left - 1), min(ink.shape[1], right + 1)
    y0, y1 = max(0, top - 2), min(ink.shape[0], bottom + 2)
    strip = ink[y0:y1, x0:x1]
    if strip.size == 0 or strip.shape[0] < 16 or strip.shape[1] < 6:
        return None
    return {'strip': strip, 'bar': tuple(bar)}


def remove_template(name, path=None):
    """删除一条模板（自动入库校验失败时回滚用），返回剩余条数。"""
    path = Path(path) if path else PROFILE_DIR / 'portrait_name_strips.npz'
    if not path.exists():
        return 0
    with np.load(path, allow_pickle=False) as data:
        bank = {key: data[key] for key in data.files}
    bank.pop(str(name), None)
    np.savez_compressed(path, **bank)
    _strips.cache_clear()
    return len(bank)


def extract_strip(image, role):
    """从一帧里提取某座位名牌条（竖排文字）的 ink 图，用于扩充模板库。

    只在明确知道该座位武将时调用（例如人工核对截图、或自己武将 OCR 已确认），
    不猜名字；返回 {'strip': uint8, 'bar': (left,top,right,bottom)} 或 None。
    """
    if image is None or role not in STRIP_ORIGINS:
        return None
    x0, y0, x1, y1 = _roi_box(role, image.shape)
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None
    roi = image[y0:y1, x0:x1]
    ink = _ink(roi)
    candidates = _name_bar_candidates(roi)
    best = None
    for bar, spans in candidates:
        count = len(spans or ())
        if not 2 <= count <= 4:
            continue
        left, top, right, bottom = bar
        width = max(0, right - left)
        if width < 8 or bottom - top < 20:
            continue
        score = width * 10 + (bottom - top) - abs(left - (STRIP_ORIGINS[role][0] - x0))
        if best is None or score > best[0]:
            best = (score, bar)
    if best is None:
        return None
    left, top, right, bottom = best[1]
    strip = ink[max(0, top - 2):bottom + 2, max(0, left - 1):right + 1]
    if strip.size == 0:
        return None
    return {'strip': strip, 'bar': tuple(best[1])}


def append_template(name, strip, path=None):
    """把一条名牌模板写入 portrait_name_strips.npz（同名覆盖），返回条数。"""
    if not name or strip is None or getattr(strip, 'size', 0) == 0:
        raise ValueError('empty name/strip')
    path = Path(path) if path else PROFILE_DIR / 'portrait_name_strips.npz'
    bank = {}
    if path.exists():
        with np.load(path, allow_pickle=False) as data:
            bank = {key: data[key] for key in data.files}
    bank[str(name)] = np.ascontiguousarray(strip.astype(np.uint8))
    np.savez_compressed(path, **bank)
    _strips.cache_clear()
    return len(bank)


def _self_bar(image):
    """自己名牌是一条青色竖条（H≈98、高饱和），会随布局上下移动。

    周围背景同色系但饱和度低（约 106），用饱和度把名牌条单独切出来，
    返回 (左, 右, 上, 下)；找不到返回 None。
    """
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(int)
    saturation = hsv[:, :, 1].astype(int)
    value = hsv[:, :, 2].astype(int)
    fill = ((hue >= 90) & (hue <= 108) & (saturation > 130)
            & (value > 50) & (value < 200))
    region = fill[555:790, 290:420]
    if region.size == 0:
        return None
    columns = region.sum(axis=0)
    bands = []
    start = None
    for index, count in enumerate(columns):
        if count >= 15:
            if start is None:
                start = index
        elif start is not None:
            bands.append((start, index))
            start = None
    if start is not None:
        bands.append((start, len(columns)))
    best = None
    for left, right in bands:
        if not 12 <= right - left <= 30:
            continue
        rows = region[:, left:right].sum(axis=1)
        occupied = np.nonzero(rows >= 8)[0]
        if occupied.size < 45:
            continue
        # 名牌条在自己头像的左侧，取最靠左且够高的那条。
        if best is None or left < best[0]:
            best = (left, right, int(occupied[0]), int(occupied[-1]) + 1)
    if best is None:
        return None
    return (290 + best[0], 290 + best[1],
            555 + best[2], 555 + best[3])


def _self_glyphs(image, bar):
    """名牌里的字是白色竖排、约 17 像素行距；按行切成单字。"""
    x1, x2, y1, y2 = bar
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    saturation = hsv[:, :, 1].astype(int)
    value = hsv[:, :, 2].astype(int)
    white = (saturation < 95) & (value > 150)
    rows = white[y1:y2, x1:x2].sum(axis=1)
    spans = []
    start = None
    for index, count in enumerate(rows):
        if count >= 3:
            if start is None:
                start = index
        elif start is not None:
            spans.append((start, index))
            start = None
    if start is not None:
        spans.append((start, len(rows)))
    merged = []
    for top, bottom in spans:
        if merged and top - merged[-1][1] < 2:
            merged[-1] = (merged[-1][0], bottom)
        else:
            merged.append((top, bottom))
    return [(y1 + top, y1 + bottom) for top, bottom in merged
            if 8 <= bottom - top <= 26]


# 竖排字重排成一行后，本地 OCR 对小字号非常敏感；同一批字按多种字号各识别
# 一次再投票，避免单次误识把武将名读错。
_NAME_LAYOUTS = ((44, 4), (48, 2), (48, 6), (52, 2), (52, 6),
                 (56, 12), (64, 8), (80, 2), (80, 6), (92, 2))


def _glyph_tiles(image, bar, glyphs):
    left = max(0, bar[0] - 2)
    right = min(image.shape[1], bar[1] + 2)
    height = image.shape[0]
    tiles = []
    for top, bottom in glyphs:
        crop = image[max(0, top - 2):min(height, bottom + 3), left:right]
        if crop.size == 0:
            return None
        tiles.append(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY))
    return tiles


def _read_vertical_name(image, bar, glyphs):
    """竖排字逐字裁紧 → 白底黑字横排 → 多种字号识别后投票。

    只有“字数与字模数量一致、且结果正好是名册里的武将名”才返回；多数
    票不足 2 票也放弃（宁可未知，不猜名字）。先按正常亮度找字，整屏压暗
    时再用压暗档重试一次。
    """
    if not glyphs or not 2 <= len(glyphs) <= 6:
        return None
    gray = (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            if image.ndim == 3 else image)
    for mask in _mask_variants(image):
        boxes = _glyph_boxes(mask, bar, glyphs)
        if not boxes:
            continue
        votes = {}
        # 只跑少量“已验证有效”的字号/二值组合：多数字模在 2~3 种组合下
        # 会给出同一结果，投票 ≥2 即可，避免逐帧把 OCR 预算耗在一次读名上。
        for threshold in (130, 170):
            for gap in (2, 6):
                canvas = _glyph_row_canvas(gray, boxes, threshold=threshold,
                                           pad=16, gap=gap, height=40)
                if canvas is None:
                    continue
                result = recognize_regions(
                    canvas, {'name': {'rect': [0, 0, canvas.shape[1], canvas.shape[0]]}})
                text = re.sub(r'[^\u3400-\u9fff]', '',
                              result['name']['compact_text'])
                if len(text) != len(boxes) or text not in _roster():
                    continue
                votes[text] = votes.get(text, 0) + 1
        if not votes:
            continue
        name, count = max(votes.items(), key=lambda item: item[1])
        if count >= 2:
            return name
    return None


def _glyph_boxes(mask, bar, glyphs):
    """每个字在掩膜里的紧包围盒；字模不完整时返回 None。

    允许在相邻字的中点以内上下扩张，补回被行阈值截掉的笔画。
    """
    x_start, x_end = max(0, bar[0]), min(mask.shape[1], bar[1])
    if x_end - x_start < 4:
        return None
    boxes = []
    count = len(glyphs)
    for index, (top, bottom) in enumerate(glyphs):
        lower = glyphs[index - 1][1] + 2 if index > 0 else top - 6
        upper = glyphs[index + 1][0] - 2 if index < count - 1 else bottom + 6
        lower = max(0, lower)
        upper = min(mask.shape[0], upper)
        top, bottom = max(0, top), min(mask.shape[0], bottom)
        if bottom - top < 6 or upper - lower < 6:
            return None
        band = mask[lower:upper, x_start:x_end]
        columns = np.nonzero(band.any(axis=0))[0]
        if columns.size == 0:
            return None
        x0 = x_start + int(columns.min())
        x1 = x_start + int(columns.max()) + 1
        rows = np.nonzero(band[:, x0 - x_start:x1 - x_start].any(axis=1))[0]
        if rows.size == 0:
            return None
        y0 = lower + int(rows.min())
        y1 = lower + int(rows.max()) + 1
        if y1 - y0 < 6 or x1 - x0 < 4:
            return None
        boxes.append((x0, y0, x1, y1))
    return boxes if 2 <= len(boxes) <= 6 else None


def read_self_name(image):
    """读取自己头像左侧的竖排名牌，命中名册返回 (武将名, 模板 id)。"""
    bar = _self_bar(image)
    if bar is None:
        return None
    glyphs = _self_glyphs(image, bar)
    if not 2 <= len(glyphs) <= 5:
        return None
    name = _read_vertical_name(image, bar, glyphs)
    if name is None or name not in _roster():
        return None
    return name, _roster()[name]
