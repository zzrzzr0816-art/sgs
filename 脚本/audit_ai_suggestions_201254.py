import json, collections
from pathlib import Path
from datetime import datetime, timezone

SESSION = Path(r"D:\sgs\对局记录\实机识屏_20261128_201254")
OUT = Path(r"D:\sgs\输出报告\审查_201254_重放")
rows = [json.loads(l) for l in (OUT/"AI建议.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
print("AI建议条数:", len(rows))
print("kind:", dict(collections.Counter(r.get("kind") for r in rows)))
print("cards_verified=true:", sum(1 for r in rows if r.get("cards_verified")),
      "| hand_in_sync=true:", sum(1 for r in rows if r.get("hand_in_sync")))

frames = {}
with (SESSION/"observations.jsonl").open(encoding="utf-8") as f:
    for line in f:
        if not line.strip(): continue
        try: o=json.loads(line)
        except Exception: continue
        frames[o.get("number")] = o
print("frames:", len(frames))

def parse_dt(v):
    if not v: return None
    t=str(v)
    if t.endswith("Z"): t=t[:-1]+"+00:00"
    try: return datetime.fromisoformat(t)
    except ValueError: return None

def faces(hand):
    return {(c.get("name"), str(c.get("suit")), c.get("rank")) for c in (hand or []) if isinstance(c, dict)}

fresh=stage_ok=card_ok=adoptable=0
examples=[]
for r in rows:
    w = parse_dt(r.get("written_at"))
    frame = frames.get(r.get("hand_frame"))
    if w is None or frame is None: continue
    ft = parse_dt(frame.get("observed_at"))
    if ft is None: continue
    age = (ft - w).total_seconds()
    is_fresh = abs(age) <= 1.5
    s = r.get("stage")
    sg = s is None or frame.get("stage") == s
    card = r.get("card")
    in_hand = True
    if card:
        want = (card.get("name"), str(card.get("suit")), card.get("number"))
        in_hand = want in faces(frame.get("hand"))
    fresh += is_fresh; stage_ok += sg; card_ok += in_hand
    if is_fresh and sg and in_hand and r.get("kind") != "cancel":
        adoptable += 1
        if len(examples) < 3:
            examples.append({"frame": r.get("hand_frame"), "stage": r.get("stage"),
                             "kind": r.get("kind"), "card": card, "targets": r.get("targets"),
                             "age_s": round(age,2), "in_hand": in_hand})
print(f"时间新鲜(≤1.5s): {fresh}", "stage一致:", stage_ok, "牌在识别手牌:", card_ok,
      "可采纳(非cancel):", adoptable)
for e in examples: print(json.dumps(e, ensure_ascii=False))
