# -*- coding: utf-8 -*-
"""决策记录：逐条 JSONL，便于实机对局后复盘与统计。"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / '对局记录' / '算法包决策'


class DecisionRecord:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory else DEFAULT_DIR
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / f'decisions-{datetime.now():%Y%m%d}.jsonl'
        self._lock = threading.Lock()

    def write(self, payload: dict):
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        with self._lock:
            with self.path.open('a', encoding='utf-8') as handle:
                handle.write(line + '\n')
