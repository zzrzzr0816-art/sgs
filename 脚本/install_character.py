"""Install reviewed characters into the executable runtime index.

The compiler already knows how to validate a source archive; this script only
attaches an already reviewed program body to the exact skill that its source
text describes, then lets the existing Runtime Compiler produce the runtime
file and ``card_needs``. Nothing here invents rule content: the program must
exist in the reviewed program library and the source text must still match the
archived 武将原始信息 bytes.

Usage:
    python 脚本/install_character.py --tid 神话/风/魏延 --keys myth.weiyan.kuanggu
    python 脚本/install_character.py --batch batches/myth_wind.json
"""
import argparse
import copy
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODELS = ROOT / '武将建模'

_LOCK_PATH = Path(tempfile.gettempdir()) / 'sgs_install_character.lock'


class _InstallLock:
    """Serialize shared-index writes across parallel modeling sessions."""

    def __enter__(self):
        self._handle = open(_LOCK_PATH, 'a+b')
        while True:
            try:
                import msvcrt
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_LOCK, 1)
                return self
            except OSError:
                time.sleep(0.2)

    def __exit__(self, *exc):
        try:
            import msvcrt
            self._handle.seek(0)
            msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self._handle.close()
        return False


def _write_json(path, value, indent=2):
    """Atomic replace so concurrent readers never see a half-written index."""
    text = json.dumps(value, ensure_ascii=False, indent=indent) + '\n'
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(text, encoding='utf8')
    os.replace(temp, path)


def _digest(value):
    from 世界模型.runtime_compiler import digest
    return digest(value)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def load_source(tid):
    for suffix in ('.source.json', '.json'):
        path = MODELS / (tid + suffix)
        if path.exists():
            return json.loads(path.read_text(encoding='utf8')), path
    raise SystemExit('No archived character: ' + tid)


def install(tid, program_keys, notes=None, dry_run=False, granted_only=()):
    from 世界模型.runtime_compiler import compile_character
    from 世界模型.standard_runtime import PROGRAMS
    from 世界模型.skill_branches import branches_for, resolution_links
    from 世界模型.timing import contract_for

    source, source_path = load_source(tid)
    raw = (ROOT / source['source']['path']).read_bytes()
    if _sha(raw) != source['source']['sha256']:
        raise SystemExit('Archived source text hash changed for ' + tid)
    raw_text = raw.decode('utf-8-sig')
    if len(source['skills']) != len(program_keys):
        raise SystemExit('Program count does not match skill count for ' + tid)
    if notes is not None and len(notes) != len(source['skills']):
        raise SystemExit('Note count does not match skill count for ' + tid)
    known = {skill['skill_id'] for skill in source['skills']}
    if any(sid not in known for sid in granted_only):
        raise SystemExit('Unknown granted-only skill for ' + tid)

    registry_path = ROOT / '世界模型/program_bindings.json'
    registry = json.loads(registry_path.read_text(encoding='utf8'))
    for index, (skill, key) in enumerate(zip(source['skills'], program_keys)):
        if key not in PROGRAMS:
            raise SystemExit('Unknown reviewed program: ' + key)
        if skill['source_text'] not in raw_text:
            raise SystemExit('Skill text is not present in the archived source: ' + skill['skill_id'])
        program = copy.deepcopy(PROGRAMS[key])
        skill.update(status='EXECUTABLE', executable_ir=program,
                     event_branches=branches_for(program), resolution_links=resolution_links(program),
                     **contract_for(program))
        if skill['skill_id'] in granted_only:
            # Inert until an awakening or transfer installs it for the owner.
            skill['granted_only'] = True
        else:
            skill.pop('granted_only', None)
        skill.pop('candidate_note', None)
        skill.pop('mechanism_candidates', None)
        skill.pop('required_ir_fields', None)
        skill.pop('open_questions', None)
        if notes is not None:
            skill['rule_notes'] = list(notes[index])
            skill['rule_notes_binding'] = {'program_sha256': _digest(program),
                                           'notes_sha256': _digest(notes[index])}
        binding = dict(skill_id=skill['skill_id'], name=skill['name'], template_id=tid,
                       general_id=source['general_id'],
                       source_text_sha256=_sha(skill['source_text'].encode('utf8')),
                       program_key=key, program_sha256=_digest(program),
                       template_execution_status_at_review='EXECUTABLE')
        registry['bindings'] = [b for b in registry['bindings'] if b['skill_id'] != skill['skill_id']]
        registry['bindings'].append(binding)
    source['execution_status'] = 'EXECUTABLE'

    # The compiler verifies the reviewed binding, so the registry must already
    # describe this exact skill. Any later failure restores the old registry.
    original_registry = registry_path.read_text(encoding='utf8')
    _write_json(registry_path, registry)
    try:
        runtime = compile_character(source)
    except Exception:
        registry_path.write_text(original_registry, encoding='utf8')
        raise
    if any(s['status'] != 'EXECUTABLE' for s in runtime['skills']):
        registry_path.write_text(original_registry, encoding='utf8')
        raise SystemExit('Executable character contains an uncompiled skill: ' + tid)
    if dry_run:
        registry_path.write_text(original_registry, encoding='utf8')
        return runtime

    archive_path = MODELS / (tid + '.source.json')
    runtime_path = MODELS / (tid + '.json')
    _write_json(archive_path, source)
    lines = ['{', '  "schema_version": "runtime-character/1.0",']
    for field in ('template_id', 'general_id', 'execution_status', 'base_state'):
        lines.append('  ' + json.dumps(field) + ': ' + json.dumps(runtime[field], ensure_ascii=False,
                                                                 separators=(',', ':')) + ',')
    if 'phase_profile' in runtime:
        lines.append('  "phase_profile": ' + json.dumps(runtime['phase_profile'], ensure_ascii=False,
                                                        separators=(',', ':')) + ',')
    lines.append('  "skills": [')
    lines.extend('    ' + json.dumps(s, ensure_ascii=False, separators=(',', ':'))
                 + (',' if i < len(runtime['skills']) - 1 else '')
                 for i, s in enumerate(runtime['skills']))
    lines.extend(['  ]', '}'])
    temp_runtime = runtime_path.with_name(runtime_path.name + '.tmp')
    temp_runtime.write_text('\n'.join(lines) + '\n', encoding='utf8')
    os.replace(temp_runtime, runtime_path)

    index_path = MODELS / '角色索引.json'
    index = json.loads(index_path.read_text(encoding='utf8'))
    row = next((r for r in index['characters'] if r['template_id'] == tid), None)
    if row is None:
        raise SystemExit('Character is not in the source index: ' + tid)
    row.update(path=tid + '.source.json', skill_count=len(runtime['skills']), execution_status='EXECUTABLE')
    index['stats']['executable_characters'] = sum(
        1 for r in index['characters'] if r['execution_status'] == 'EXECUTABLE')
    _write_json(index_path, index)

    runtime_index_path = MODELS / '运行角色索引.json'
    runtime_index = json.loads(runtime_index_path.read_text(encoding='utf8'))
    runtime_index['characters'] = [r for r in runtime_index['characters'] if r['template_id'] != tid]
    runtime_index['characters'].append(dict(template_id=tid, path=tid + '.json',
                                            sha256=_digest(runtime)))
    runtime_index['characters'].sort(key=lambda r: r['template_id'])
    _write_json(runtime_index_path, runtime_index)
    return runtime


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--tid')
    parser.add_argument('--keys', nargs='+')
    parser.add_argument('--notes', help='JSON list of note lists, one per skill')
    parser.add_argument('--batch', help='JSON file with {"characters":[{"tid":..,"keys":[..],"notes":[[..]]}]}')
    parser.add_argument('--granted', nargs='*', default=[],
                        help='Skill IDs present in the template but only gained through play')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)
    jobs = []
    if args.batch:
        payload = json.loads(Path(args.batch).read_text(encoding='utf8'))
        jobs = [(row['tid'], row['keys'], row.get('notes'), row.get('granted_only', []))
                for row in payload['characters']]
    elif args.tid:
        jobs = [(args.tid, args.keys, json.loads(args.notes) if args.notes else None, args.granted)]
    else:
        parser.error('Provide --tid/--keys or --batch')
    for tid, keys, notes, granted in jobs:
        with _InstallLock():
            runtime = install(tid, keys, notes, args.dry_run, granted)
        print('OK' if not args.dry_run else 'DRY', tid,
              '|', ','.join(s['name'] for s in runtime['skills']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
