"""从会话 observations.jsonl 提取 CONFIRMED 技能事件 → 技能_live.jsonl（用于重放验证）。"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CYCLE = ('SELF', 'RIGHT', 'TOP', 'LEFT')

def main(session):
    d = Path(session)
    obs = d / 'observations.jsonl'
    out = d / '技能_live.jsonl'
    seen = set()
    rows = []
    with obs.open(encoding='utf-8') as f:
        for line in f:
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            evs = o.get('skill_events') or []
            own = o.get('own_seat')
            for ev in evs:
                if (ev.get('status') or '').upper() != 'CONFIRMED':
                    continue
                key = ev.get('sequence')
                if key is None:
                    key = (o.get('number'), ev.get('event'), ev.get('skill'), ev.get('actor'))
                if key in seen:
                    continue
                seen.add(key)
                actor = ev.get('actor')
                seat = None
                if actor in CYCLE and own:
                    seat = (int(own) - 1 + CYCLE.index(actor)) % 4 + 1
                rows.append({'frame': o.get('number'), 'seat': seat, 'event': ev})
    out.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
    from collections import Counter
    print(f"{d.name}: {len(rows)} 条 CONFIRMED 技能事件 -> {out.name}")
    print("事件类型:", dict(Counter(r['event'].get('event') for r in rows)))
    print("技能:", dict(Counter(r['event'].get('skill') for r in rows if r['event'].get('skill'))))

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else r'D:\sgs\临时文件\replay\实机识屏_20261128_164223')
