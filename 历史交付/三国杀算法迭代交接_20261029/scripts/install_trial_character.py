"""Compile/install only the reviewed V01 self character; preserve other runtimes."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from world_model.runtime_compiler import compile_character, digest


def install(root=ROOT / '模型'):
    root = Path(root)
    tid = '限定/谋/谋周瑜'
    source_path = tid + '.source.json'
    runtime_path = tid + '.json'
    source = json.loads((root / source_path).read_text(encoding='utf-8'))
    raw = (ROOT / source['source']['path']).read_bytes()
    if hashlib.sha256(raw).hexdigest() != source['source']['sha256']:
        raise ValueError('Original source provenance changed')
    if any(s['source_text'] not in raw.decode('utf-8') for s in source['skills']):
        raise ValueError('Skill source is not in the original supplied text')
    runtime = compile_character(source, review=True)
    if runtime['execution_status'] != 'EXECUTABLE' or any(s['status'] != 'EXECUTABLE' for s in runtime['skills']):
        raise ValueError('Full character is not executable')
    author = json.loads((root / '角色索引.json').read_text(encoding='utf-8'))
    row = next(r for r in author['characters'] if r['template_id'] == tid)
    row.update(path=source_path, execution_status='EXECUTABLE')
    author['stats']['executable_characters'] = sum(r['execution_status'] == 'EXECUTABLE' for r in author['characters'])
    index = json.loads((root / '运行角色索引.json').read_text(encoding='utf-8'))
    index['characters'] = [r for r in index['characters'] if r['template_id'] != tid]
    index['characters'].append(dict(template_id=tid, path=runtime_path, sha256=digest(runtime)))
    audit = json.loads((root / '世界/角色编译记录.json').read_text(encoding='utf-8'))
    audit['characters'] = [r for r in audit['characters'] if r['template_id'] != tid]
    audit['characters'].append(dict(template_id=tid, source_path=source_path,
        authoring_sha256=digest(source), original_sha256=source['source']['sha256'],
        runtime_path=runtime_path, runtime_sha256=digest(runtime), skill_count=len(runtime['skills'])))
    audit.update(compiled_characters=len(audit['characters']), compiled_skills=sum(r['skill_count'] for r in audit['characters']))
    for path, value in ((runtime_path, runtime), ('角色索引.json', author),
                        ('运行角色索引.json', index), ('世界/角色编译记录.json', audit)):
        if path == runtime_path:
            head = {k: v for k, v in runtime.items() if k != 'skills'}
            lines = json.dumps(head, ensure_ascii=False, indent=2).splitlines()[:-1]
            lines[-1] += ','
            lines.append('  "skills": [')
            lines.extend('    ' + json.dumps(s, ensure_ascii=False, separators=(',', ':')) +
                         (',' if i < len(runtime['skills']) - 1 else '') for i, s in enumerate(runtime['skills']))
            lines.extend(['  ]', '}'])
            text = '\n'.join(lines) + '\n'
        else:
            text = json.dumps(value, ensure_ascii=False, indent=2) + '\n'
        (root / path).write_text(text, encoding='utf-8')
    return runtime


if __name__ == '__main__':
    print('INSTALLED', install()['template_id'])
