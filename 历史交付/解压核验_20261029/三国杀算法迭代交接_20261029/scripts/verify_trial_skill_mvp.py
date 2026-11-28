"""Independent compiler gate for the V01 character; no provider or video upload."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(required, full_roster=False):
    from world_model.runtime_compiler import compile_character
    from world_model.card_needs import compile_needs
    source_path = ROOT/'模型/限定/谋/谋周瑜.source.json'
    source = json.loads(source_path.read_text(encoding='utf-8'))
    if source.get('template_id') != '限定/谋/谋周瑜' or source.get('general_id') != 'limited.谋周瑜':
        raise ValueError('Real V01 identity must not be replaced with ordinary Zhou Yu')
    raw = (ROOT/'武将文本/限定/谋/谋周瑜.txt').read_text(encoding='utf-8')
    for skill in source['skills']:
        if skill['name'] in required:
            if skill.get('status') != 'EXECUTABLE' or skill['source_text'] not in raw:
                raise ValueError('Uncompiled or unbound required skill: ' + skill['name'])
    compiled = compile_character(source, review=True)
    found = {s['name']: s for s in compiled['skills']}
    needs = compile_needs(compiled['skills'])
    for name in required:
        skill = found[name]
        if skill.get('status') != 'EXECUTABLE' or not skill.get('executable_ir') or not skill.get('timing'):
            raise ValueError('Required skill did not compile with executable timing: ' + name)
        if skill.get('card_needs') != needs.get(skill['skill_id']):
            raise ValueError('card_needs must be generated from IR: ' + name)
    if len(required) == 2:
        if compiled.get('execution_status') != 'EXECUTABLE':
            raise ValueError('Both required skills must form an executable character')
        index = json.loads((ROOT/'模型/运行角色索引.json').read_text(encoding='utf-8'))
        row = next(r for r in index['characters'] if r['template_id'] == source['template_id'])
        installed = json.loads((ROOT/'模型'/row['path']).read_text(encoding='utf-8'))
        from world_model.runtime_compiler import digest
        if installed != compiled or digest(installed) != row['sha256']:
            raise ValueError('Installed runtime or its index differs from actual compiler output')
        if full_roster:
            sources = json.loads((ROOT/'模型/角色索引.json').read_text(encoding='utf-8'))
            for tid in ('标/虎/关羽', '标/主/孙权', '标/虎/张飞'):
                author_row = next(r for r in sources['characters'] if r['template_id'] == tid)
                author = json.loads((ROOT/'模型'/author_row['path']).read_text(encoding='utf-8'))
                expected = compile_character(author, review=True)
                runtime_row = next(r for r in index['characters'] if r['template_id'] == tid)
                actual = json.loads((ROOT/'模型'/runtime_row['path']).read_text(encoding='utf-8'))
                if (expected.get('execution_status') != 'EXECUTABLE' or actual != expected
                        or digest(actual) != runtime_row['sha256']):
                    raise ValueError('Real-roster runtime is missing or changed: ' + tid)
    print('SOURCE_BOUND_RUNTIME_GATE_PASS', ','.join(required))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--skill', choices=['yingzi', 'both', 'roster'], required=True)
    args = parser.parse_args()
    try:
        verify(['英姿'] if args.skill == 'yingzi' else ['英姿', '反间'], args.skill == 'roster')
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        print('RUNTIME_GATE_NOT_MET:', str(exc))
        sys.exit(1)
