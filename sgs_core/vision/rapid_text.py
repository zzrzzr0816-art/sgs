"""RapidOCR（onnxruntime，CPU）全窗口文字识别，提供“文字+位置”的通用 UI 元件。

用途：补足本机 Windows OCR 读不到的中文提示/技能名/按钮文字，并给出点击中心点，
让“哪里能点、点了之后窗口里是什么字”有通用来源。
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import cv2
import numpy as np

_ENGINE = None
_ENGINE_FAILED = False
_CACHE = {}


def _engine():
    global _ENGINE, _ENGINE_FAILED
    if _ENGINE is not None or _ENGINE_FAILED:
        return _ENGINE
    try:
        from rapidocr_onnxruntime import RapidOCR
        _ENGINE = RapidOCR()
    except Exception:
        _ENGINE_FAILED = True
        _ENGINE = None
    return _ENGINE


def preload():
    """提前加载 RapidOCR 引擎，避免首帧卡 1~2 秒。"""
    return _engine() is not None


def available() -> bool:
    return _engine() is not None


def read_texts(image, *, max_side=0):
    """返回 [{'text','score','center','bbox'}]；失败返回 []。"""
    engine = _engine()
    if engine is None or image is None:
        return []
    try:
        if image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        key = hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()
        cached = _CACHE.get(key)
        if cached is not None:
            return [dict(row) for row in cached]
        result, _ = engine(image)
        rows = []
        for item in result or ():
            try:
                box, text, score = item[0], str(item[1]), float(item[2])
            except (IndexError, TypeError, ValueError):
                continue
            if not text.strip():
                continue
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
            rows.append({'text': text.strip(), 'score': round(score, 3),
                         'center': [int((min(xs) + max(xs)) / 2),
                                    int((min(ys) + max(ys)) / 2)],
                         'bbox': [int(min(xs)), int(min(ys)),
                                  int(max(xs)), int(max(ys))]})
        if len(_CACHE) > 80:
            _CACHE.clear()
        _CACHE[key] = rows
        return [dict(row) for row in rows]
    except Exception:
        return []
