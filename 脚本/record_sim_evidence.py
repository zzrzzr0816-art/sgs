"""Record which installed skills actually appear in a simulator replay.

Evidence is extracted from the replay's action records, not from the character
model that every frame embeds. A skill only counts as simulator-verified when
its id appears in at least one action record of a finished match.

Usage:
    python 脚本/record_sim_evidence.py 对局记录/神话批1_整局.json --seed 17
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / '武将建模'
OUT = MODELS / '世界/武将模拟验证.json'


def installed_skills():
    index = json.loads((MODELS / '运行角色索引.json').read_text(encoding='utf8'))
    table = {}
    for row in index['characters']:
        model = json.loads((MODELS / row['path']).read_text(encoding='utf8'))
        table[row['template_id']] = [s['skill_id'] for s in model['skills']]
    return table


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('replays', nargs='+')
    parser.add_argument('--seed', type=int, default=None)
    args = parser.parse_args(argv)
    table = installed_skills()
    data = json.loads(OUT.read_text(encoding='utf8')) if OUT.exists() else {
        'schema_version': 'general-sim-evidence/1.0',
        'note': '仅记录已完成整局的动作记录中出现的技能ID；被动距离/查询类技能不产生记录，'
                '不得据此声称已模拟验证。',
        'matches': [], 'characters': []}
    for replay in args.replays:
        path = ROOT / replay
        payload = json.loads(path.read_text(encoding='utf8'))
        records = json.dumps(payload['records'], ensure_ascii=False)
        seen = {}
        for tid, skills in table.items():
            hits = {sid: records.count(sid) for sid in skills if sid in records}
            if hits:
                seen[tid] = hits
        match = {'replay': path.relative_to(ROOT).as_posix(), 'seed': args.seed,
                 'records': len(payload['records']), 'characters': sorted(seen)}
        data['matches'] = [m for m in data['matches'] if m['replay'] != match['replay']] + [match]
        merged = {row['template_id']: row for row in data['characters']}
        for tid, hits in seen.items():
            row = merged.setdefault(tid, {'template_id': tid, 'skills_seen': [], 'hits': {},
                                          'replays': []})
            row['skills_seen'] = sorted(set(row['skills_seen']) | set(hits))
            for sid, count in hits.items():
                row['hits'][sid] = row['hits'].get(sid, 0) + count
            if match['replay'] not in row['replays']:
                row['replays'].append(match['replay'])
        data['characters'] = [merged[tid] for tid in sorted(merged)]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps({row['template_id']: row['skills_seen'] for row in data['characters']},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
