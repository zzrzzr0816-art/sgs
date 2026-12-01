"""生成 规则资产/武将card_needs.json（Runtime Compiler 输出，决策辅助数据）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
ASSETS = ROOT / '规则资产'


def main() -> int:
    from sgs_rules.card_needs import build_all
    generals = json.loads((ASSETS / 'generals.json').read_text(encoding='utf-8'))['items']
    ir_payload = json.loads((ASSETS / '技能IR.json').read_text(encoding='utf-8'))
    payload = build_all(generals, ir_payload)
    (ASSETS / '武将card_needs.json').write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'card_needs: {len(payload["generals"])} 个武将 -> 规则资产/武将card_needs.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
