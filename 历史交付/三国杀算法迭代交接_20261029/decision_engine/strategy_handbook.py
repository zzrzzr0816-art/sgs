"""Optional strategic hints, bound to exact general version and skill source."""
from functools import lru_cache
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
@lru_cache(maxsize=1)
def load_handbook():
    path=ROOT/'docs/strategy-handbook.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'entries':{}}
def strategy_hints(entry):
    hint=load_handbook()['entries'].get(entry['general_id'])
    if not hint or hint['source_sha256']!=entry['source']['sha256']:return None
    return {k:hint[k] for k in ('evidence_status','tags','role_notes','synergy_notes','risk_notes','decision_notes')}
