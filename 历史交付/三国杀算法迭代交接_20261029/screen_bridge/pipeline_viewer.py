"""Build a standalone read-only viewer from persisted structured journal records."""
from collections import deque
import json
from pathlib import Path


def write_session_view(session, *, max_records=500):
    if type(max_records) is not int or max_records < 1:
        raise ValueError("invalid viewer record limit")
    root = Path(session).resolve(strict=True)
    rows, count = deque(maxlen=max_records), 0
    with (root / "records.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("journal record must be an object")
                rows.append(row)
                count += 1
    summary_path = root / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    payload = json.dumps({"total": count, "records": list(rows),
                          "provenance": summary.get("input_provenance")}, ensure_ascii=False)
    # Prevent user-visible source text from terminating the inert JSON script.
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = Path(__file__).with_name("pipeline_web").joinpath("index.html").read_text(encoding="utf-8")
    target = root / "view.html"
    with target.open("x", encoding="utf-8") as stream:
        stream.write(template.replace("__RECORD_PAYLOAD__", payload))
    return target
