"""事件流（唯一真相源）：append-only JSONL + seq/ack/checkpoint。

* 识别/人工/回放都可以提交 Event（PROPOSED）；
* 只有 CONFIRMED 事件会进入引擎/决策的核心输入；
* 引擎通过 ack 文件回报“已消费到第几号事件”，runner 可据此做 checkpoint 对齐。
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from .contracts_v2 import Event, WorldState


class EventLog:
    def __init__(self, directory: Path | str):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / '事件流.jsonl'
        self.ack_path = self.dir / '引擎确认.jsonl'
        self.checkpoint_path = self.dir / 'checkpoint.json'
        self._lock = threading.RLock()
        self._seq = self._read_last_seq()

    # ---- 基础读写 ----
    def _read_last_seq(self) -> int:
        last = 0
        try:
            if not self.path.exists():
                return 0
            size = self.path.stat().st_size
            with self.path.open('rb') as f:
                f.seek(max(0, size - 64 * 1024))
                tail = f.read().decode('utf-8', errors='ignore')
            for line in tail.splitlines():
                if not line.strip():
                    continue
                try:
                    last = max(last, int(json.loads(line).get('seq') or 0))
                except (json.JSONDecodeError, TypeError, ValueError):
                    continue
        except OSError:
            pass
        return last

    def _append(self, row: dict):
        with self._lock:
            with self.path.open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')

    def append(self, event: Event) -> int:
        with self._lock:
            self._seq += 1
            event.seq = self._seq
            errors = event.validate()
            if errors:
                raise ValueError('; '.join(errors))
            self._append(event.to_dict())
            return event.seq

    def propose(self, kind: str, **kwargs) -> int:
        return self.append(Event(seq=0, kind=kind,
                                 status=kwargs.pop('status', 'PROPOSED'), **kwargs))

    def confirm(self, seq: int, evidence: dict | None = None) -> bool:
        return self._update(seq, status='CONFIRMED',
                            evidence={**(evidence or {})})

    def amend(self, seq: int, patch: dict, evidence: dict | None = None) -> bool:
        return self._update(seq, status='AMENDED', patch=patch, evidence=evidence)

    def _update(self, seq: int, status: str, patch: dict | None = None,
                evidence: dict | None = None) -> bool:
        # JSONL append-only：更新以新记录表达（最后一条同 seq 生效），便于审计。
        with self._lock:
            row = {'seq': int(seq), 'status': status, 'updated_at': time.time(),
                   'schema': 'sgs-canonical/1'}
            if patch:
                row['patch'] = patch
            if evidence:
                row['evidence'] = evidence
            self._append(row)
            return True

    # ---- 读取/对齐 ----
    def tail(self, limit: int = 200) -> list[dict]:
        rows = []
        try:
            with self.path.open(encoding='utf-8') as f:
                for line in f:
                    if line.strip():
                        try:
                            rows.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
        except OSError:
            return []
        return rows[-limit:]

    def materialized(self) -> dict[int, Event]:
        """按 seq 合并 patch/status，返回最终事件表。"""
        table: dict[int, Event] = {}
        for row in self.tail(limit=10 ** 9):
            seq = row.get('seq')
            if seq is None:
                continue
            seq = int(seq)
            if 'kind' in row and 'status' in row and 'updated_at' not in row:
                try:
                    table[seq] = Event.from_dict(row)
                except TypeError:
                    continue
            elif seq in table:
                if row.get('status'):
                    table[seq].status = row['status']
                if isinstance(row.get('patch'), dict):
                    for key, value in row['patch'].items():
                        setattr(table[seq], key, value)
                if isinstance(row.get('evidence'), dict):
                    table[seq].evidence.update(row['evidence'])
        return table

    def confirmed(self) -> list[Event]:
        return [ev for ev in self.materialized().values() if ev.status == 'CONFIRMED']

    # ---- 引擎 ack / checkpoint ----
    def set_ack(self, seq: int, *, engine: str = 'ltk'):
        row = {'engine': engine, 'ack_seq': int(seq), 'at': time.time()}
        with self._lock:
            with self.ack_path.open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')

    def last_ack(self, engine: str = 'ltk') -> int:
        last = 0
        try:
            for line in self.ack_path.read_text(encoding='utf-8').splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get('engine') == engine:
                    last = max(last, int(row.get('ack_seq') or 0))
        except OSError:
            pass
        return last

    def checkpoint(self, state: WorldState, engine: str = 'ltk'):
        row = {'at': time.time(), 'engine': engine, 'seq': state.seq,
               'state': state.to_dict(), 'digest': state.digest()}
        tmp = self.checkpoint_path.with_suffix('.tmp')
        with self._lock:
            tmp.write_text(json.dumps(row, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, self.checkpoint_path)

    def load_checkpoint(self, engine: str = 'ltk') -> WorldState | None:
        try:
            row = json.loads(self.checkpoint_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return None
        if row.get('engine') != engine:
            return None
        try:
            return WorldState.from_dict(row.get('state') or {})
        except TypeError:
            return None
