"""技能按钮读取：出牌阶段武将主动技按钮显示在手牌上方一条（y≈600–668）。

返回 [{"skill": "裸衣", "center": [258, 638], "bbox": [x,y,w,h],
       "source": "SKILL_BUTTON_OCR", "confidence": float}]

只认“画面里真实出现的技能名”，不做推断；读到什么就是什么。
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

import json
from pathlib import Path

import numpy as np

from sgs_core.vision.local_ocr import recognize_regions

BAND_RECT = (0, 596, 431, 672)
MIN_SCORE = 0.55
_CATALOG_CACHE = None


def _catalog_names() -> set[str]:
    global _CATALOG_CACHE
    if _CATALOG_CACHE is not None:
        return _CATALOG_CACHE
    names = set()
    path = PROJECT_ROOT / '文档资料' / '技能清单.json'
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            rows = data if isinstance(data, list) else data.get('skills') or data.get('rows') or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name = row.get('name') or row.get('zh_name') or row.get('skill_name')
                if name and isinstance(name, str) and 1 <= len(name) <= 6:
                    names.add(name)
        except (OSError, json.JSONDecodeError):
            names = set()
    _CATALOG_CACHE = names
    return names


def _words(row):
    for line in row.get('lines') or []:
        for word in line.get('words') or []:
            text = str(word.get('text') or '').strip()
            if text:
                yield {'text': text, 'x': float(word.get('x') or 0),
                       'y': float(word.get('y') or 0),
                       'width': float(word.get('width') or 0),
                       'height': float(word.get('height') or 0)}


def read_skill_buttons(image, known_skills=()) -> list[dict]:
    """OCR 手上方技能条；匹配已知技能名或技能清单里的名字。"""
    if image is None or getattr(image, 'shape', (0,))[0] == 0:
        return []
    known = {str(name) for name in (known_skills or ()) if name}
    catalog = _catalog_names()
    height, width = image.shape[:2]
    x1, y1, x2, y2 = BAND_RECT
    rect = [max(0, x1), max(0, y1), min(width, x2), min(height, y2)]
    if rect[2] - rect[0] < 10 or rect[3] - rect[1] < 10:
        return []
    try:
        rows = recognize_regions(image, {'skill_bar': {'rect': rect, 'white_text': True}})
    except Exception:  # OCR 失败不影响识别主流程
        return []
    row = rows.get('skill_bar') or {}
    words = list(_words(row))
    if not words:
        return []
    buttons = []
    used = set()
    for index, word in enumerate(words):
        text = word['text']
        if len(text) < 1 or len(text) > 6:
            continue
        # 相邻字合并成技能名（OCR 常把两字技能拆成两个字框）
        candidates = [(text, [word])]
        merged = text
        group = [word]
        for nxt in words[index + 1:index + 3]:
            if nxt['x'] < word['x']:
                continue
            if abs(nxt['y'] - word['y']) > 22:
                continue
            if nxt['x'] - (group[-1]['x'] + group[-1]['width']) > 10:
                break
            merged += nxt['text']
            group.append(nxt)
            candidates.append((merged, list(group)))
        for name, group in candidates:
            if name in used:
                continue
            hit = name in known or name in catalog
            if not hit:
                continue
            xs = [g['x'] for g in group]
            ys = [g['y'] for g in group]
            x2_ = max(g['x'] + g['width'] for g in group)
            y2_ = max(g['y'] + g['height'] for g in group)
            button = {
                'skill': name,
                'center': [int(round((min(xs) + x2_) / 2)),
                           int(round((min(ys) + y2_) / 2))],
                'bbox': [int(round(min(xs))), int(round(min(ys))),
                         int(round(x2_ - min(xs))), int(round(y2_ - min(ys)))],
                'source': 'SKILL_BUTTON_OCR',
                'confidence': round(min(1.0, len(group) / max(1, len(name)) * 0.9 + 0.1), 3),
            }
            used.update(g['text'] for g in group)
            buttons.append(button)
            break
    return buttons
