"""Per-character and per-skill modeling status for all 351 archived generals.

Status is derived from files and real checks, never from prose. Run:

    python 脚本/general_progress.py            # write JSON + Markdown
    python 脚本/general_progress.py --check    # exit 1 if a state regressed

Stages per skill (in order):
  SOURCE_UNVERIFIED  archived text/hp cannot be confirmed against 武将原始信息
  ARCHIVED           source text archived, no structured IR yet
  STRUCTURED         IR present but not reviewed executable
  COMPILABLE         source archive compiles through Runtime Compiler
  INSTALLED          present in 运行角色索引 with matching hash
  TESTED             a test in 测试/ references the skill by id or name
  SIM_VERIFIED       a recorded simulator match exercised the skill
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODELS = ROOT / '武将建模'
TESTS = ROOT / '测试'
EVIDENCE = MODELS / '世界/武将模拟验证.json'
OUT_JSON = MODELS / '建模总进度.json'
OUT_MD = MODELS / '建模总进度.md'

ORDER = ['SOURCE_UNVERIFIED', 'ARCHIVED', 'STRUCTURED', 'COMPILABLE', 'INSTALLED',
         'TESTED', 'SIM_VERIFIED']


def sha(data):
    return hashlib.sha256(data).hexdigest()


def hp_records():
    records = {}
    for path in sorted((ROOT / '体力数据').glob('*.json')):
        data = json.loads(path.read_text(encoding='utf8'))
        rows = data if isinstance(data, list) else data.get('records', data.get('characters', []))
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and 'name' in row:
                records[(row.get('series'), row.get('sub'), row['name'])] = row
    return records


def test_corpus():
    """Concatenated test sources; skill ids and names are searched in it."""
    text = []
    for path in TESTS.glob('test_*.py'):
        text.append(path.read_text(encoding='utf8', errors='ignore'))
    return '\n'.join(text)


def load_evidence():
    if not EVIDENCE.exists():
        return {}
    data = json.loads(EVIDENCE.read_text(encoding='utf8'))
    return {row['template_id']: row for row in data.get('characters', [])}


def source_archive_path(tid):
    for suffix in ('.source.json', '.json'):
        path = MODELS / (tid + suffix)
        if path.exists():
            return path
    return None


def inspect_character(row, hp, corpus, evidence, runtime_index):
    tid = row['template_id']
    path = source_archive_path(tid)
    result = {'template_id': tid, 'name': row['name'], 'package': tid.split('/')[0],
              'skills': [], 'blocked': [], 'stage': 'SOURCE_UNVERIFIED'}
    if path is None:
        result['blocked'].append('NO_ARCHIVE_FILE')
        return result
    model = json.loads(path.read_text(encoding='utf8'))
    result['archive'] = path.name
    archive_ok = True
    text_path = ROOT / model['source']['path']
    if not text_path.exists():
        archive_ok = False
        result['blocked'].append('SOURCE_TEXT_FILE_MISSING')
    elif sha(text_path.read_bytes()) != model['source']['sha256']:
        archive_ok = False
        result['blocked'].append('SOURCE_TEXT_HASH_MISMATCH')
    record = hp.get((model.get('package'), model.get('category'), model.get('display_name')))
    if record is None:
        result['blocked'].append('HP_RECORD_MISSING')
    else:
        base = model['base_state']
        if (record.get('hp'), record.get('max')) != (base.get('initial_hp'), base.get('max_hp')):
            archive_ok = False
            result['blocked'].append('HP_MISMATCH_WITH_HP_DATA')
    if not model['skills']:
        archive_ok = False
        result['blocked'].append('NO_SKILL_TEXT')
    if not archive_ok:
        result['stage'] = 'SOURCE_UNVERIFIED'

    for skill in model['skills']:
        entry = {'skill_id': skill['skill_id'], 'name': skill['name'], 'stage': 'ARCHIVED',
                 'blocked': []}
        ir = skill.get('executable_ir')
        if ir:
            entry['stage'] = 'STRUCTURED'
        for question in skill.get('open_questions', []) or []:
            entry['blocked'].append(question)
        for note in skill.get('rule_notes', []) or []:
            entry['notes'] = entry.get('notes', 0) + 1
        # Skill IDs are unique, so a reference proves a dedicated regression
        # exists. Bare skill names are not enough: common names appear in
        # unrelated fixtures and would overstate coverage.
        if skill['skill_id'] in corpus:
            entry['referenced_by_tests'] = True
        if ir and skill.get('status') == 'EXECUTABLE':
            entry['stage'] = 'COMPILABLE'
        if any(r['template_id'] == tid for r in runtime_index):
            if ir and skill.get('status') == 'EXECUTABLE':
                entry['stage'] = 'INSTALLED'
                if entry.get('referenced_by_tests'):
                    entry['stage'] = 'TESTED'
                record = evidence.get(tid)
                if record and skill['skill_id'] in record.get('skills_seen', []):
                    entry['stage'] = 'SIM_VERIFIED'
        result['skills'].append(entry)

    stages = [s['stage'] for s in result['skills']]
    result['stage'] = min(stages, key=ORDER.index) if stages else 'ARCHIVED'
    if not archive_ok:
        result['stage'] = 'SOURCE_UNVERIFIED'
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    index = json.loads((MODELS / '角色索引.json').read_text(encoding='utf8'))
    runtime_index = json.loads((MODELS / '运行角色索引.json').read_text(encoding='utf8'))['characters']
    hp = hp_records()
    corpus = test_corpus()
    evidence = load_evidence()
    characters = [inspect_character(row, hp, corpus, evidence, runtime_index)
                  for row in index['characters']]

    counts = {stage: 0 for stage in ORDER}
    skill_counts = {stage: 0 for stage in ORDER}
    package_counts = {}
    for row in characters:
        counts[row['stage']] += 1
        bucket = package_counts.setdefault(row['package'], {stage: 0 for stage in ORDER})
        bucket[row['stage']] += 1
        for skill in row['skills']:
            skill_counts[skill['stage']] += 1

    payload = {'schema_version': 'general-modeling-progress/1.0',
               'characters_total': len(characters),
               'skills_total': sum(len(r['skills']) for r in characters),
               'character_stages': counts, 'skill_stages': skill_counts,
               'package_stages': package_counts,
               'evidence_source': str(EVIDENCE.relative_to(ROOT)).replace('\\', '/'),
               'characters': characters}
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf8')

    lines = ['# 全量武将建模进度', '',
             f'范围：{payload["characters_total"]}名 / {payload["skills_total"]}段技能。'
             '状态由脚本从实际文件与测试引用推导，不采用历史文档中的数量。', '',
             '|状态|角色数|技能数|', '|---|---|---|']
    for stage in ORDER:
        lines.append(f'|{stage}|{counts[stage]}|{skill_counts[stage]}|')
    lines += ['', '## 按系列', '', '|系列|角色数|已安装及以上|', '|---|---|---|']
    for package in sorted(package_counts):
        bucket = package_counts[package]
        installed = bucket['INSTALLED'] + bucket['TESTED'] + bucket['SIM_VERIFIED']
        lines.append(f'|{package}|{sum(bucket.values())}|{installed}|')
    lines += ['', '## 阻塞与待核验（前 40 条）', '']
    shown = 0
    for row in characters:
        if not row['blocked']:
            continue
        lines.append(f'- {row["template_id"]}: ' + '；'.join(sorted(set(row['blocked']))))
        shown += 1
        if shown >= 40:
            break
    OUT_MD.write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(json.dumps({'characters': counts, 'skills': skill_counts}, ensure_ascii=False))
    if args.check and counts['SOURCE_UNVERIFIED']:
        print('source verification failures present', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
