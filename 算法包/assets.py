# -*- coding: utf-8 -*-
"""规则资产只读索引：武将中文名 → 技能中文名（用于敌方触发风险）。

数据来自 规则资产/generals.json + skills.json（FreeKill 提取的规则事实）。
读不到时返回空集，不影响决策。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERALS = ROOT / '规则资产' / 'generals.json'
SKILLS = ROOT / '规则资产' / 'skills.json'

_PREFIXES = ('极', '界', '神', 'SP', '星', '谋', '志', '限定', '国战', 'OL', '新', '旧')


def _norm(name: str) -> str:
    text = str(name or '').strip()
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


@lru_cache(maxsize=1)
def _index():
    if not GENERALS.exists() or not SKILLS.exists():
        return {}, {}
    generals = json.loads(GENERALS.read_text(encoding='utf-8')).get('items') or {}
    skills = json.loads(SKILLS.read_text(encoding='utf-8')).get('items') or {}
    by_name = {}
    for item in generals.values():
        name = item.get('name_zh')
        if not name:
            continue
        ids = item.get('skills') or ()
        names = {skills.get(sid, {}).get('name_zh') for sid in ids}
        names = {n for n in names if n}
        by_name.setdefault(name, set()).update(names)
        by_name.setdefault(_norm(name), set()).update(names)
    return by_name, skills


def skills_of(general_name: str) -> set[str]:
    by_name, _ = _index()
    if not by_name:
        return set()
    return set(by_name.get(general_name) or by_name.get(_norm(general_name)) or ())
