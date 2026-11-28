from __future__ import annotations
import re

# Exact patterns are intentionally conservative; unrecognized text remains unknown.
CARD_PATTERN = r"火杀|雷杀|杀|闪|桃|酒|无懈可击|南蛮入侵|万箭齐发|决斗"
PATTERNS = [
    ("use_card", re.compile(rf"^(P[1-4])(?:对(P[1-4]))?使用(?:了)?[【]?({CARD_PATTERN})[】]?[。]?$")),
    ("play_card", re.compile(rf"^(P[1-4])打出(?:了)?[【]?({CARD_PATTERN})[】]?[。]?$")),
]

def parse_records(records):
    events, unresolved, seen = [], [], {}
    for row in sorted(records, key=lambda r: r.get("line_index", 0)):
        rid = row.get("record_id")
        if not rid or not isinstance(row.get("raw_text"), str):
            raise ValueError("记录需要record_id和raw_text")
        if rid in seen:
            if seen[rid] != row["raw_text"]:
                raise ValueError("相同record_id存在冲突原文")
            continue
        seen[rid] = row["raw_text"]
        event = None
        if row.get("ocr_confidence", 0) >= .9:
            for operation, pattern in PATTERNS:
                match = pattern.fullmatch(row["raw_text"].strip())
                if match:
                    parts = match.groups()
                    event = {"record_id": rid, "operation": operation, "actor": parts[0],
                             "target": parts[1] if operation == "use_card" else None,
                             "card_name": parts[-1], "source": "native_log", "raw_text": row["raw_text"]}
                    break
        if event:
            events.append(event)
        else:
            unresolved.append(rid)
    return events, unresolved
