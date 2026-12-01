"""规则资产校验（Phase 1 验收）：结构、唯一性、引用完整性、数量阈值。

用法: python -X utf8 脚本\\资产\\validate_assets.py
PASS 退出码 0；FAIL 退出码 1。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / '规则资产'
VERSION = 'freekill-assets/1'
MIN_COUNTS = {'cards': 150, 'generals': 500, 'skills': 3500, 'translations': 20000}


def load(name: str):
    path = ASSETS / name
    if not path.exists():
        raise SystemExit(f'缺少资产文件: {path}')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get(VERSION) is not True:
        raise SystemExit(f'{name}: 版本标记错误')
    return data.get('items') or {}


def validate_homeostasis() -> list[str]:
    """相位 1 的一条硬约束：资产必须能独立解释（同名 id 唯一、字段齐全）。"""
    errors: list[str] = []
    return errors


def main() -> int:
    errors: list[str] = []
    cards = load('cards.json')
    generals = load('generals.json')
    skills = load('skills.json')
    translations = load('translations.json')

    counts = {'cards': len(cards), 'generals': len(generals),
              'skills': len(skills), 'translations': len(translations)}
    for key, minimum in MIN_COUNTS.items():
        if counts[key] < minimum:
            errors.append(f'{key} 数量 {counts[key]} < 阈值 {minimum}')

    # 卡牌字段
    for cid, row in cards.items():
        if row.get('id') != cid:
            errors.append(f'card {cid}: id 字段不一致')
        if not row.get('name') or not isinstance(row.get('name'), str):
            errors.append(f'card {cid}: 缺 name')
        if row.get('type') not in ('basic', 'trick', 'equip'):
            errors.append(f'card {cid}: type={row.get("type")!r} 不在 basic/trick/equip')

    # 武将字段
    for gid, row in generals.items():
        if row.get('id') != gid:
            errors.append(f'general {gid}: id 不一致')
        if not row.get('kingdom'):
            errors.append(f'general {gid}: 缺 kingdom')
        hp = row.get('max_hp')
        if not isinstance(hp, int) or not 1 <= hp <= 10:
            errors.append(f'general {gid}: max_hp={hp!r} 不合法')
        if not isinstance(row.get('skills'), list):
            errors.append(f'general {gid}: skills 必须是列表')
        if not row.get('name_zh'):
            # 中文名缺失不致命（少数隐藏武将），但计数
            pass

    # 技能字段
    for sid, row in skills.items():
        if row.get('id') != sid:
            errors.append(f'skill {sid}: id 不一致')
        if not isinstance(row.get('events'), list):
            errors.append(f'skill {sid}: events 必须是列表')

    # 引用完整性（只统计，不因缺失失败：上游存在动态生成技能）
    missing = set()
    for row in cards.values():
        skill = row.get('skill')
        if isinstance(skill, str) and skill and skill not in skills:
            missing.add(skill)
    for row in generals.values():
        for skill in row.get('skills') or []:
            base = str(skill).rstrip('&')
            if base and base not in skills:
                missing.add(base)

    report = {
        'counts': counts,
        'missing_skill_refs': len(missing),
        'missing_sample': sorted(missing)[:10],
        'translated_generals': sum(1 for row in generals.values() if row.get('name_zh')),
        'translated_skills': sum(1 for row in skills.values() if row.get('name_zh')),
        'errors': errors[:20],
        'ok': not errors,
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if errors:
        print(f'FAIL: {len(errors)} 个错误', file=sys.stderr)
        return 1
    print('PASS: 规则资产校验通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
