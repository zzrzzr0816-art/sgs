"""导出 ltk 服务当前可玩的武将池（用于覆盖率优先级）。

输出：规则资产/可玩武将池.json
用法: python -X utf8 脚本\\资产\\导出可玩武将池.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
ASSETS = ROOT / '规则资产'
OUT = ASSETS / '可玩武将池.json'


def main() -> int:
    from ltk引擎.client import LtkOracleClient
    with LtkOracleClient() as client:
        result = client.call('list_generals')['result']
    rows = result.get('generals') or result.get('items') or result
    ids = []
    for row in rows if isinstance(rows, list) else list(rows.values()):
        if isinstance(row, dict):
            gid = row.get('id') or row.get('general') or row.get('name')
        else:
            gid = row
        if gid:
            ids.append(str(gid))
    payload = {'schema': 'playable-generals/1',
               'source': 'ltk list_generals（实机对局可用池）',
               'generals': sorted(set(ids))}
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'可玩武将池: {len(payload["generals"])} 个 -> {OUT}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
