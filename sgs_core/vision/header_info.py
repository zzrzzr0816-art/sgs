"""顶部信息条：牌堆余量识别（RapidOCR 读金色数字）。

顶部布局：第N轮 · mm:ss · 牌堆剩余数。牌堆数字是金色小字，Windows 自带
OCR 读不稳；RapidOCR 在 3x 放大后能稳定读出（例如 96/114/142）。

只接受“纯数字、1~3 位、0~400”的词，并取位置最靠下（第二行）的候选，
避开顶部跑马灯数字和计时器；读不到返回 None，不猜。
"""
from __future__ import annotations

import time

import cv2

DECK_REGION = (40, 40, 240, 112)
SCALE = 3.0
_CACHE = {'at': 0.0, 'value': None}


def _parse_deck_tokens(rows):
    """rows: [{'text','center'}]（center 为大图坐标）→ 牌堆数或 None。"""
    best = None
    for row in rows or ():
        text = str(row.get('text') or '').strip()
        if not text.isdigit() or len(text) > 3:
            continue
        value = int(text)
        if not 0 <= value <= 400:
            continue
        center = row.get('center') or (0, 0)
        try:
            y = float(center[1])
            x = float(center[0])
        except (TypeError, ValueError, IndexError):
            continue
        # 取最靠下的一行（牌堆数在计时器下方）
        score = y
        if best is None or score > best[0]:
            best = (score, value, x, y)
    return best[1] if best else None


def read_deck_count(image, *, cache_seconds: float = 1.5):
    """返回屏幕牌堆剩余数；读不到返回 None（不猜）。"""
    if image is None or getattr(image, 'shape', None) is None:
        return None
    now = time.monotonic()
    if now - _CACHE['at'] < cache_seconds:
        return _CACHE['value']
    _CACHE['at'] = now
    value = None
    try:
        from .rapid_text import read_texts
        x1, y1, x2, y2 = DECK_REGION
        crop = image[y1:y2, x1:x2]
        if crop.size:
            sample = cv2.resize(crop, None, fx=SCALE, fy=SCALE,
                                interpolation=cv2.INTER_CUBIC)
            rows = read_texts(sample)
            value = _parse_deck_tokens([
                {'text': row.get('text'), 'center': row.get('center')}
                for row in rows])
    except Exception:
        value = None
    _CACHE['value'] = value
    return value
