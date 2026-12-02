"""通用武将安装器：按官方原文生成/更新模板，并把已审核程序绑定为可执行模型。

用法:
    python 脚本/install_general.py --tid 一将/将2/公孙瓒 --keys annual.gongsunzan.yicong annual.gongsunzan.qiaomeng

做法（与既有 install_* 流程一致）：
1. 若缺 .source.json，则从 武将原始信息 原文 + 体力数据 生成模板（技能 UNCOMPILED）；
2. 按 keys 把 世界模型 已审核程序绑定到对应技能，写入 program_bindings 注册表；
3. compile_character 生成 runtime 模型，更新 运行角色索引/角色索引/编译记录。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODELS = ROOT / '武将建模'
REGISTRY = ROOT / '世界模型' / 'program_bindings.json'
SRC = ROOT / '武将原始信息'

PACKAGE_PREFIX = {
    '一将': 'annual', '万象': 'myriad', '极': 'ji', '标': 'standard',
    '界限': 'boundary', '神话': 'myth', '限定': 'limited',
}


def _hp_record(series: str, sub: str, name: str) -> dict | None:
    for path in sorted((ROOT / '体力数据').glob('*.json')):
        for row in json.loads(path.read_text(encoding='utf-8')):
            if (row.get('series'), row.get('sub')) != (series, sub):
                continue
            if row.get('name') in (name, series + name):
                return row
    return None


def _parse_skills(text: str) -> dict:
    import re
    lines = [line.strip() for line in text.replace('\r', '').split('\n')]
    name = next((line for line in lines if line), '')
    skills = []
    for match in re.finditer(r'【([^】]+)】\s*(.+?)(?=\n【|\Z)', text, re.S):
        description = re.sub(r'（机制[:：].*?）', '', match.group(2), flags=re.S).strip()
        skills.append({'display_name': match.group(1).strip(),
                       'rule_text': description})
    return {'name': name, 'skills': skills}


def build_template(tid: str) -> dict:
    parts = tid.split('/')
    series, sub = parts[0], parts[1]
    name = parts[-1]
    path = SRC / (tid + '.txt')
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig', errors='ignore').replace('\r\n', '\n')
    hp = _hp_record(series, sub, name)
    if hp is None:
        raise SystemExit(f'缺少体力数据: {tid}')
    entry = _parse_skills(text)
    prefix = PACKAGE_PREFIX.get(series, 'annual')
    general_id = f'{prefix}.{name}'
    skills = []
    for index, skill in enumerate(entry['skills'], start=1):
        skills.append({
            'skill_id': f'{general_id}.skill_{index}',
            'name': skill['display_name'],
            'source_text': skill['rule_text'],
            'evidence': [{
                'source_type': 'user_supplied_text',
                'source_ref': str(path.relative_to(ROOT)).replace('\\', '/'),
                'source_sha256': hashlib.sha256(raw).hexdigest(),
                'line_start': 3,
            }],
            'status': 'UNCOMPILED',
            'executable_ir': None,
        })
    return {
        'schema_version': 'character-template/1.0',
        'template_id': tid,
        'general_id': general_id,
        'display_name': name,
        'package': series,
        'category': sub,
        'rules_profile': 'wechat_miniprogram.2v2.user_confirmed_20261005',
        'revision': 'user_text_20261005',
        'execution_status': 'UNCOMPILED',
        'base_state': {
            'initial_hp': hp['hp'], 'max_hp': hp['max'],
            'initial_armor': hp['armor'] if isinstance(hp['armor'], int) else 0,
            'armor_rule_note': hp['armor'], 'marks_source': hp['marks'],
            'gender': None, 'gender_evidence': None, 'faction': None,
        },
        'hp_source': {'path': '体力数据', 'record': hp, 'evidence': 'user_supplied'},
        'source': {
            'path': str(path.relative_to(ROOT)).replace('\\', '/'),
            'sha256': hashlib.sha256(raw).hexdigest(),
            'raw_text': text,
            'evidence_status': 'user_supplied',
        },
        'skills': skills,
        'plugin_contract': 'Only event primitives and scoped modifiers; no policy scores or direct result mutation.',
        'strategy_reference': {'path': '三国杀351武将_2v2配合与AI决策手册.md',
                               'use': 'reference_only_not_rule'},
    }


def install(tid: str, keys: list[str]) -> dict:
    from 世界模型.runtime_compiler import compile_character, digest
    from 世界模型.standard_runtime import PROGRAMS
    from 世界模型.skill_branches import branches_for, resolution_links
    from 世界模型.timing import contract_for

    source_path = MODELS / (tid + '.source.json')
    source = (json.loads(source_path.read_text(encoding='utf-8'))
              if source_path.exists() else build_template(tid))
    raw = (ROOT / source['source']['path']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == source['source']['sha256'], tid
    if len(source['skills']) != len(keys):
        raise SystemExit(f'{tid}: 技能数 {len(source["skills"])} 与程序数 {len(keys)} 不一致')
    registry = json.loads(REGISTRY.read_text(encoding='utf-8'))
    for skill, key in zip(source['skills'], keys):
        if key not in PROGRAMS:
            raise SystemExit(f'未找到已审核程序: {key}')
        program = copy.deepcopy(PROGRAMS[key])
        skill.pop('rebuild_required', None)
        skill.update(status='EXECUTABLE', executable_ir=program,
                     event_branches=branches_for(program),
                     resolution_links=resolution_links(program),
                     **contract_for(program))
        binding = dict(
            skill_id=skill['skill_id'], name=skill['name'], template_id=tid,
            general_id=source['general_id'],
            source_text_sha256=hashlib.sha256(
                skill['source_text'].encode('utf8')).hexdigest(),
            program_key=key, program_sha256=digest(program),
            template_execution_status_at_review='EXECUTABLE')
        registry['bindings'] = [b for b in registry['bindings']
                                if b['skill_id'] != skill['skill_id']]
        registry['bindings'].append(binding)
    source.pop('rebuild_required', None)
    source['execution_status'] = 'EXECUTABLE'
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + '\n',
                        encoding='utf-8')
    runtime = compile_character(source)
    assert runtime['execution_status'] == 'EXECUTABLE', (tid, runtime['execution_status'])
    source_path.write_text(json.dumps(source, ensure_ascii=False, indent=2) + '\n',
                           encoding='utf-8')
    head = {k: v for k, v in runtime.items() if k != 'skills'}
    lines = json.dumps(head, ensure_ascii=False, indent=2).splitlines()[:-1]
    lines[-1] += ','
    lines.append('  "skills": [')
    lines.extend('    ' + json.dumps(s, ensure_ascii=False, separators=(',', ':'))
                 + (',' if i < len(runtime['skills']) - 1 else '')
                 for i, s in enumerate(runtime['skills']))
    lines.extend(['  ]', '}'])
    (MODELS / (tid + '.json')).write_text('\n'.join(lines) + '\n', encoding='utf-8')

    index_path = MODELS / '运行角色索引.json'
    index = json.loads(index_path.read_text(encoding='utf-8'))
    index['characters'] = [r for r in index['characters']
                           if r['template_id'] != tid]
    index['characters'].append(dict(template_id=tid, path=tid + '.json',
                                    sha256=digest(runtime)))
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n',
                          encoding='utf-8')
    author_path = MODELS / '角色索引.json'
    author = json.loads(author_path.read_text(encoding='utf-8'))
    row = next((r for r in author['characters'] if r['template_id'] == tid), None)
    if row is None:
        author['characters'].append({'template_id': tid, 'name': source['display_name'],
                                     'path': tid + '.source.json',
                                     'skill_count': len(source['skills']),
                                     'execution_status': 'EXECUTABLE'})
    else:
        row.update(path=tid + '.source.json', execution_status='EXECUTABLE')
    author['stats']['executable_characters'] = sum(
        r['execution_status'] == 'EXECUTABLE' for r in author['characters'])
    author_path.write_text(json.dumps(author, ensure_ascii=False, indent=2) + '\n',
                           encoding='utf-8')
    audit_path = MODELS / '世界' / '角色编译记录.json'
    audit = json.loads(audit_path.read_text(encoding='utf-8'))
    audit['characters'] = [r for r in audit['characters'] if r['template_id'] != tid]
    audit['characters'].append(dict(
        template_id=tid, source_path=tid + '.source.json',
        authoring_sha256=digest(source),
        original_sha256=source['source']['sha256'],
        runtime_path=tid + '.json', runtime_sha256=digest(runtime),
        skill_count=len(runtime['skills'])))
    audit.update(compiled_characters=len(audit['characters']),
                 compiled_skills=sum(r['skill_count'] for r in audit['characters']))
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + '\n',
                          encoding='utf-8')
    return runtime


def acceptance(tid: str, matches: int = 4) -> int:
    """接入验收闸门：随机对局矩阵，返回退出码（0=通过）。"""
    import subprocess
    cmd = [sys.executable, '-X', 'utf8', str(ROOT / '脚本' / '引擎集成验收.py'),
           '--generals', tid, '--matches', str(matches), '--workers', '2',
           '--seed0', '900']
    print('验收：', ' '.join(cmd))
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--tid', required=True)
    parser.add_argument('--keys', nargs='+', required=True)
    parser.add_argument('--no-accept', action='store_true',
                        help='跳过随机对局接入验收（仅限测试/临时排查）')
    parser.add_argument('--accept-matches', type=int, default=4)
    args = parser.parse_args()
    runtime = install(args.tid, args.keys)
    print('installed:', args.tid, '->',
          [(s['name'], s['status']) for s in runtime['skills']])
    if args.no_accept:
        print('WARN: 已跳过接入验收（--no-accept）')
        return 0
    code = acceptance(args.tid, args.accept_matches)
    if code != 0:
        print('FAIL: 接入验收未通过，该武将不能进入可玩池；请修复后重跑。')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
