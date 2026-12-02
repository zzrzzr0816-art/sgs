"""顶部信息条识别：牌堆余量（第 N 轮 | 倒计时 | 牌堆数）。

2v2 顶部从左到右是「第N轮 · mm:ss · 牌堆剩余数」。牌堆数用于和引擎
DRAW_PILE 数量对账（数量是公开信息，牌序未知不猜）。

只用本机离线 OCR；按 1.0s 缓存，避免每帧 OCR 拖慢帧循环。
"""
from __future__ import annotations

import time

import cv2

DECK_REGION = (86, 44, 216, 92)
_CACHE = {'at': 0.0, 'value': None}


def _parse_deck_tokens(words, width=None):
    """从 OCR 词（含 bbox）里挑最右侧的 0~400 整数作为牌堆数。

    区域左侧是「第N轮 / mm:ss」，因此只在区域右半部分（x/width>=0.45）
    找纯数字词，避免把轮次数字 8 当成牌堆数。
    """
    best = None
    for word in words or ():
        text = str(word.get('text') or '').strip()
        # 只接受“纯数字”词：第4轮/00:06 这类混排词不能当牌堆数。
        if not text.isdigit() or len(text) > 3:
            continue
        try:
            value = int(text)
        except ValueError:
            continue
        if not 0 <= value <= 400:
            continue
        x = float(word.get('x') or 0.0)
        if width and width > 0 and x / float(width) < 0.45:
            continue
        if best is None or x > best[0]:
            best = (x, value)
    return best[1] if best else None


def read_deck_count(image, *, cache_seconds: float = 1.0):
    """返回屏幕牌堆剩余数；读不到返回 None（不猜）。"""
    if image is None or getattr(image, 'shape', None) is None:
        return None
    now = time.monotonic()
    if now - _CACHE['at'] < cache_seconds:
        return _CACHE['value']
    _CACHE['at'] = now
    value = None
    try:
        from .local_ocr import recognize_regions
        x1, y1, x2, y2 = DECK_REGION
        crop = image[y1:y2, x1:x2]
        if crop.size:
            sample = cv2.resize(crop, None, fx=3.0, fy=3.0,
                                interpolation=cv2.INTER_CUBIC)
            height, width = sample.shape[:2]
            rows = recognize_regions(sample, {'deck': {
                'rect': [0, 0, width, height]}})
            row = rows.get('deck') or {}
            words = []
            for line in row.get('lines') or ():
                words.extend(line.get('words') or ())
            value = _parse_deck_tokens(words, width)
    except Exception:
        value = None
    _CACHE['value'] = value
    return value
