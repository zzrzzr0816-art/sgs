# -*- coding: utf-8 -*-
"""扫描运行时角色 IR，统计触发引擎的解析覆盖率。

输出：
    - 角色/技能/IR 节点数；
    - 可解析的触发（stage + when + effects）；
    - 未知效果/未知条件数量；
    - 装备暴露（target 引用装备区）数量；
    - 无法识别的 stage 与 effect op 清单。
用法：
    python -X utf8 脚本/算法包_IR覆盖率.py [--json 输出路径]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 算法包.triggers import (  # noqa: E402
    TriggerIndex, _listeners, _targets_equipment, norm_stage,
)

INDEX = ROOT / '武将建模' / '运行角色索引.json'

KNOWN_OPS = {
    'DRAW', 'DRAW_TO', 'DAMAGE', 'DISCARD', 'LOSE_CARD', 'DISCARD_CARD',
    'DISCARD_SELECTED', 'RECOVER', 'RECOVER_HP', 'GAIN_CARD', 'GAIN',
    'RESOURCE_ADD', 'IF',
}
KNOWN_STAGES = {
    'AFTER_CARD_MOVE', 'DAMAGED', 'DYING_ENTER', 'AFTER_LOSE_HP', 'TURN_END',
    'TURN_START', 'MATCH_START', 'AFTER_RECOVER', 'TARGET_CONFIRMED',
    'AFTER_BECOME_TARGET', 'CARD_USE_END', 'CARD_USING', 'CARD_USE_CONFIRMED',
    'CARD_USE_DECLARE', 'PHASE_START_PREPARE', 'PHASE_START_FINISH',
    'PHASE_START_PLAY', 'PHASE_START_DRAW', 'PHASE_START_DISCARD',
    'PHASE_END_DISCARD', 'PHASE_END_PLAY', 'PHASE_END_DRAW', 'PHASE_END_FINISH',
    'DRAW_MODIFY', 'JUDGMENT_RESULT', 'JUDGMENT_REPLACE', 'SLASH_DODGED',
    'AFTER_EQUIP', 'AFTER_RESPONSE', 'RESPONSE_WINDOW_OPEN', 'DAMAGE_CAUSING',
    'DAMAGE_RECEIVING', 'BECOME_TARGET_CONFIRMING', 'TARGET_EFFECT_BEGIN',
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=None)
    args = ap.parse_args()

    rows = json.loads(INDEX.read_text(encoding='utf-8')).get('characters') or []
    try:
        from 世界模型.rule_ir_vocabulary import EFFECTS as VOCAB_EFFECTS
    except Exception:
        VOCAB_EFFECTS = set()
    stages = Counter()
    ops = Counter()
    unknown_ops = Counter()
    non_vocabulary_ops = Counter()
    unknown_stages = Counter()
    triggers_total = 0
    unknown_effects = 0
    unknown_conditions = 0
    exposure = 0
    skills_total = 0
    nodes_total = 0
    characters_no_ir = []
    for row in rows:
        path = ROOT / '武将建模' / str(row.get('path') or '')
        if not path.exists():
            characters_no_ir.append(row.get('template_id'))
            continue
        obj = json.loads(path.read_text(encoding='utf-8'))
        skills = obj.get('skills') or []
        if not any(s.get('executable_ir') for s in skills):
            characters_no_ir.append(row.get('template_id'))
        skills_total += len(skills)
        for skill in skills:
            ir = skill.get('executable_ir') or {}
            for node in _listeners(ir):
                nodes_total += 1
                stage = norm_stage(node.get('stage') or '')
                stages[stage] += 1
                if stage not in KNOWN_STAGES:
                    unknown_stages[stage] += 1
                for effect in node.get('effects') or ():
                    if isinstance(effect, dict):
                        op = str(effect.get('op') or '')
                        ops[op] += 1
                        if op not in KNOWN_OPS:
                            unknown_ops[op] += 1
                        if VOCAB_EFFECTS and op not in VOCAB_EFFECTS:
                            non_vocabulary_ops[op] += 1
            index = TriggerIndex.for_skills([skill], seat=1)
            cov = index.coverage()
            triggers_total += cov['triggers']
            unknown_effects += cov['unknown_effect']
            unknown_conditions += cov['unknown_condition']
            exposure += 1 if _targets_equipment(ir) else 0
    report = {
        'characters': len(rows),
        'characters_without_ir': len(characters_no_ir),
        'skills': skills_total,
        'ir_nodes': nodes_total,
        'triggers': triggers_total,
        'unknown_effect_triggers': unknown_effects,
        'unknown_condition_triggers': unknown_conditions,
        'equipment_exposure_skills': exposure,
        'stages': dict(stages.most_common()),
        'unknown_stages': dict(unknown_stages.most_common()),
        'ops': dict(ops.most_common(30)),
        'unknown_ops': dict(unknown_ops.most_common(30)),
        'non_vocabulary_ops': dict(non_vocabulary_ops.most_common(30)),
        'non_vocabulary_total': sum(non_vocabulary_ops.values()),
        'effect_nodes': sum(ops.values()),
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        Path(args.json).write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
