"""Read-only access helpers for the win-rate experiment.

Nothing here mutates world_model/ or decision_engine/; the modules are only
imported. All experiment state lives under this directory.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DATA.mkdir(exist_ok=True)

CHARACTER_INDEX = ROOT / "模型" / "角色索引.json"


@lru_cache(maxsize=1)
def _index():
    return json.loads(CHARACTER_INDEX.read_text(encoding="utf8"))


@lru_cache(maxsize=1)
def executable_templates() -> tuple[str, ...]:
    return tuple(row["template_id"] for row in _index()["characters"]
                 if row["execution_status"] == "EXECUTABLE")


def template_id(name: str) -> str:
    """Resolve a bare character name to a standard-package template id."""
    if "/" in name:
        return name
    for row in _index()["characters"]:
        if row["name"] == name and row["template_id"].startswith("标/"):
            return row["template_id"]
    raise KeyError(name)


def new_world(templates, seed=17):
    from world_model import GameWorld
    return GameWorld(list(templates), seed=seed)


def json_dump(path, payload):
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")


def csv_write(path, rows, fieldnames=None):
    import csv
    rows = list(rows)
    if not rows:
        Path(path).write_text("", encoding="utf8")
        return
    fieldnames = fieldnames or list(rows[0].keys())
    with Path(path).open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                             for k, v in row.items()})
