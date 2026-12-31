# -*- coding: utf-8 -*-
"""检查技能 IR 的覆盖率和空效果。"""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.技能IR import load_ir  # noqa: E402


def main():
    rows = load_ir()
    effects = Counter()
    triggers = Counter()
    empty = []
    total = 0
    for gid, row in rows.items():
        for skill in row.get('skills') or []:
            total += 1
            if not skill.get('effects'):
                empty.append((row.get('name'), skill.get('name')))
            for effect in skill.get('effects') or []:
                effects[effect.get('type')] += 1
            for trigger in skill.get('trigger') or []:
                triggers[trigger] += 1
    print('generals', len(rows), 'skills', total, 'empty_effects', len(empty))
    print('effects', effects.most_common())
    print('triggers', triggers.most_common())
    print('empty sample', empty[:30])


if __name__ == '__main__':
    main()
