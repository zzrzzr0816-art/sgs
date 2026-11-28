"""W18 决策日志：可 JSON 序列化、可回放、默认不记录任何隐藏手牌。

每条记录包含规范第十六部分要求的字段：

- `decisionId` / `algorithmVersion` / `configHash` / `ruleVersion`
- `observationHash` / `randomSeed` / `beliefVersion`
- `candidateActions` / `actionValues` / `selectedAction`
- `searchIterations` / `searchDepth` / `elapsedMs`
- `fallbackUsed` / `fallbackReason`

另有资源边际（关键牌估值）、技能依赖（技能分支损失）与
`search.diagnostics.cutOff`（搜索是否超时），用于 W11/W17 的排查。

禁止记录当前玩家不可见的真实暗牌：记录只允许来自 Observation 与
规则引擎给出的合法动作；隐藏牌在语义里以 `hidden:<player>:<index>` 表示。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..core.version import git_commit, policy_fingerprint, version_record

TRACE_SCHEMA = 'sgs-v2-trace/1.1'


def _trace_id(version: dict, seed: int | None) -> str:
    payload = json.dumps({'version': version, 'seed': seed}, sort_keys=True,
                         ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]


class DecisionTrace:
    def __init__(self, config: dict, seed: int | None = None):
        self.version = version_record(config)
        self.seed = seed
        # 提交号在 traceId 计算之后加入：它只用于诊断，不参与信息集键或
        # 回放标识的稳定性计算。
        self.version['gitCommit'] = git_commit()
        self.version['policyFingerprint'] = policy_fingerprint()
        self.traceId = _trace_id({key: value for key, value in self.version.items()
                                  if key not in ('gitCommit',
                                                 'policyFingerprint')}, seed)
        self.records: list[dict] = []

    def next_decision_id(self) -> str:
        return f'{self.traceId}:{len(self.records):06d}'

    def append(self, record: dict) -> dict:
        record = dict(record)
        record['index'] = len(self.records)
        record.setdefault('decisionId', self.next_decision_id())
        self.records.append(record)
        return record

    def to_dict(self) -> dict:
        return {
            'schemaVersion': TRACE_SCHEMA,
            'perspective': 'POLICY_INPUT',
            'traceId': self.traceId,
            'seed': self.seed,
            'version': dict(self.version),
            'records': self.records,
        }

    def write_json(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                        encoding='utf-8')
        return path

    def summary(self) -> dict:
        fallbacks = [record for record in self.records if record.get('fallbackUsed')]
        cut_off = [record for record in self.records
                   if ((record.get('search') or {}).get('diagnostics') or {})
                   .get('cutOff')]
        return {
            'records': len(self.records),
            'sources': sorted({record.get('source') for record in self.records}),
            'selectedActionIds': [record.get('selectedActionId')
                                  for record in self.records],
            'fallbackCount': len(fallbacks),
            'fallbackReasons': sorted({record.get('fallbackReason')
                                       for record in fallbacks
                                       if record.get('fallbackReason')}),
            'cutOffCount': len(cut_off),
            'searchIterations': sum(int(record.get('searchIterations') or 0)
                                    for record in self.records),
            'maxSearchDepth': max([int(record.get('searchDepth') or 0)
                                   for record in self.records] or [0]),
        }
