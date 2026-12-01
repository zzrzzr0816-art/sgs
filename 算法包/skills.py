# -*- coding: utf-8 -*-
"""本局四将技能表：按场上 template_id 懒加载，只读，不改变规则。

用途：
    - 决策记录里标出本局有哪些技能、时机与材料需求；
    - 后续版本把技能分支接进评分（本版只做表与日志）。

失败策略：单个武将读不到或 IR 缺失时标 BLOCKED_SKILL_IR，
不影响基础决策，也不假装它没有技能。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / '武将建模' / '运行角色索引.json'
_CACHE: dict[str, dict] = {}


def _index():
    data = json.loads(INDEX.read_text(encoding='utf-8'))
    return {row['template_id']: row['path'] for row in data['characters']}


def _load_character(template_id: str) -> dict:
    if template_id in _CACHE:
        return _CACHE[template_id]
    mapping = _index()
    rel = mapping.get(template_id)
    if not rel:
        result = {'template_id': template_id, 'status': 'NOT_IN_INDEX', 'skills': []}
        _CACHE[template_id] = result
        return result
    path = ROOT / '武将建模' / rel
    if not path.exists():
        result = {'template_id': template_id, 'status': 'FILE_MISSING', 'skills': []}
        _CACHE[template_id] = result
        return result
    obj = json.loads(path.read_text(encoding='utf-8'))
    skills = []
    for skill in obj.get('skills') or ():
        ir = skill.get('executable_ir')
        needs = skill.get('card_needs') or {}
        requirements = needs.get('requirements') if isinstance(needs, dict) else None
        skills.append({
            'skill_id': skill.get('skill_id'),
            'name': skill.get('name'),
            'status': skill.get('status'),
            'class': skill.get('skill_class'),
            'activation': skill.get('activation_type'),
            'timing': (skill.get('timing') or {}).get('event') if isinstance(skill.get('timing'), dict) else None,
            'optional': skill.get('optional'),
            'has_ir': bool(ir),
            'branches': len(skill.get('event_branches') or ()),
            'material_roles': sorted({
                r.get('role') for r in (requirements or ()) if isinstance(r, dict) and r.get('role')
            }),
        })
    blocked = [s['skill_id'] for s in skills if not s['has_ir'] or s['status'] not in (None, 'EXECUTABLE')]
    result = {
        'template_id': template_id,
        'status': 'EXECUTABLE' if not blocked else 'BLOCKED_SKILL_IR',
        'blocked': blocked,
        'skills': skills,
    }
    _CACHE[template_id] = result
    return result


class MatchSkillTable:
    def __init__(self, rows, status='OK', error=None):
        self.rows = rows
        self.status = status
        self.error = error

    @classmethod
    def error(cls, message):
        return cls([], status='TABLE_ERROR', error=message)

    def brief(self):
        return {
            'status': self.status,
            'error': self.error,
            'characters': [
                {
                    'template_id': row['template_id'],
                    'status': row.get('status'),
                    'skills': [
                        {k: s.get(k) for k in ('skill_id', 'name', 'timing', 'optional', 'has_ir', 'branches', 'material_roles')}
                        for s in row.get('skills') or ()
                    ],
                }
                for row in self.rows
            ],
        }


def load_match_skill_table(template_ids) -> MatchSkillTable:
    rows = [_load_character(tid) for tid in template_ids]
    return MatchSkillTable(rows)
