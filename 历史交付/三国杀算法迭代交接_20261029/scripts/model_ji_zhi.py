"""Build source-linked Ji/Zhi rule models, respecting the explicit skip list."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.ji_zhi_rule_specs import RULES, SKIPPED
from world_model.runtime_compiler import digest, compile_rule_models
from world_model.structured_ir import SCHEMA, validate_rule_ir
from scripts.archive_series_mechanisms import build as archive_mechanisms


def build(root=ROOT / '模型'):
    root = Path(root)
    records = archive_mechanisms()
    mechanism_records = {r['mechanism_id']: r for r in records}
    (root / '规则IR').mkdir(parents=True, exist_ok=True)
    (root / '规则IR/机制来源.json').write_text(json.dumps(
        {'schema_version': 'mechanism-evidence/1.0', 'mechanisms': records},
        ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    index = json.loads((root / '角色索引.json').read_text(encoding='utf8'))
    rows = [r for r in index['characters'] if r['template_id'].split('/')[0] in ('极', '志')]
    names = {r['name'] for r in rows}
    if set(RULES) | set(SKIPPED) != names or set(RULES) & set(SKIPPED):
        raise ValueError('Rule bank and skip list must partition the supplied character catalog')
    source_outputs = []
    modeled = []
    skipped = []
    for row in rows:
        path = root / row['path']
        source = json.loads(path.read_text(encoding='utf8'))
        if row['name'] in SKIPPED:
            skipped.append({'template_id': row['template_id'], 'name': row['name'],
                'skill_count': len(source['skills']), 'reason_ids': SKIPPED[row['name']],
                'source_path': row['path'], 'source_file_sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
            continue
        bank = RULES[row['name']]
        if set(bank) != {s['name'] for s in source['skills']}:
            raise ValueError('Source skill coverage mismatch: ' + row['name'])
        artifact = {'schema_version': 'structured-character-authoring/1.0',
            'template_id': row['template_id'], 'general_id': source['general_id'],
            'base_state': copy.deepcopy(source['base_state']),
            'source': copy.deepcopy(source['source']), 'skills': [], 'mechanism_contracts': {}}
        for skill in source['skills']:
            ir = copy.deepcopy(bank[skill['name']])
            ir.update(schema_version=SCHEMA, skill_id=skill['skill_id'],
                source_sha256=hashlib.sha256(skill['source_text'].encode('utf8')).hexdigest())
            validate_rule_ir(ir)
            for mechanism in ir.get('mechanisms', []):
                record = mechanism_records[mechanism]
                artifact['mechanism_contracts'][mechanism] = {
                    'evidence_sha256': digest(record), 'contract': copy.deepcopy(record['contract'])}
            artifact['skills'].append({'skill_id': skill['skill_id'], 'name': skill['name'],
                'source_text': skill['source_text'], 'rule_ir': ir, 'rule_ir_sha256': digest(ir)})
        source_path = '规则IR/来源/' + row['template_id'] + '.json'
        runtime_path = '规则IR/编译/' + row['template_id'] + '.json'
        source_outputs.append((root / source_path, artifact))
        dependencies = sorted({d for s in artifact['skills'] for d in s['rule_ir']['rule_dependencies']})
        modeled.append({'template_id': row['template_id'], 'name': row['name'],
            'source_path': source_path, 'original_source_path': row['path'],
            'compiled_path': runtime_path, 'skill_count': len(artifact['skills']),
            'source_sha256': digest(artifact),
            'modeling_status': 'STRUCTURED_WITH_RULE_GAPS' if dependencies else 'STRUCTURED',
            'execution_status': 'NOT_INSTALLED',
            'rule_dependencies': dependencies})
    # Validate every character before replacing any generated model.
    for path, obj in source_outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    rule_index = {'schema_version': 'structured-rule-index/1.0',
        'scope': {'packages': ['极', '志'], 'excluded_mechanisms': sorted({x for v in SKIPPED.values() for x in v}),
                  'basis': 'USER_MECHANISM_SCREENSHOTS_20261009_REMAINING_AMBIGUOUS_SKILLS_SKIPPED'},
        'stats': {'modeled_characters': len(modeled), 'modeled_skills': sum(r['skill_count'] for r in modeled),
                  'skipped_characters': len(skipped), 'skipped_skills': sum(r['skill_count'] for r in skipped),
                  'new_installed_runtime_characters': 0},
        'characters': modeled, 'skipped': skipped}
    index_path = root / '规则IR/索引.json'
    index_path.write_text(json.dumps(rule_index, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    compiled = compile_rule_models(root)
    report = root / '规则IR/验收.md'
    lines = ['# 极、志系列结构化规则建模', '',
        f"范围：{len(modeled)} 名角色、{sum(r['skill_count'] for r in modeled)} 个技能；仍跳过 {len(skipped)} 名、{sum(r['skill_count'] for r in skipped)} 个技能。", '',
        '用户补充的逐鹿、强攻、移志、成器/进学和奋武技截图、逐字转录与结构化通则见机制来源.json。此前因此跳过的14名角色已恢复建模。极司马懿仍缺授予技能的版本文本。', '',
        '本产物是来源绑定的结构化 Skill IR 和编译后的用牌需求。当前 GameWorld 未实现本版 IR 解释器，新增可运行角色为 0。不能将这些产物用于真实对局、策略胜率或训练资格证明。原有运行角色索引与原文模板未修改。', '',
        '每条分支包含标准 Event/Window/Query ID、条件、费用、选择、目标、效果、计次键及持续时间。card_needs 从同一 IR 派生，只作决策辅助。', '',
        '| 角色 | 技能数 | 尚需核验的文本细节 |', '|---|---:|---|']
    for r in modeled:
        lines.append(f"| {r['name']} | {r['skill_count']} | {', '.join(r['rule_dependencies']) or '无单列通则缺口；仍需执行器与结算回归'} |")
    lines.extend(['', '## 按要求跳过', '', '| 角色 | 原因 ID |', '|---|---|'])
    lines.extend(f"| {r['name']} | {', '.join(r['reason_ids'])} |" for r in skipped)
    lines.extend(['', '## 验证边界', '',
        '- 来源哈希、角色/技能覆盖、标准时机、IR 操作词表及编译重复性可由本地验证确认。',
        '- 编译产物不包含原文；AI 可读取 rule_ir 与 card_needs，无需自由文字规则。',
        '- 尚未验证逐项结算、合法动作枚举、选择窗口恢复、模拟对局及目标平台行为。',
        '- 文本细节依赖必须补证后才能升级为可执行规则；NOT_INSTALLED 不等同于 EXECUTABLE。', ''])
    report.write_text('\n'.join(lines), encoding='utf8')
    return rule_index, compiled


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT / '模型')
    args = parser.parse_args()
    index, compiled = build(args.root)
    print(json.dumps(index['stats'], ensure_ascii=True))
