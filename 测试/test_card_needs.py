"""武将 card_needs（Runtime Compiler 输出）测试。

验证：只从技能 IR 推导；材料/响应/判定正确；装备联动一律条件性（required=False），
不得把装备联动标记为必备（AGENTS.md 要求）。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / '规则资产'


def _load():
    return json.loads((ASSETS / '武将card_needs.json').read_text(encoding='utf-8'))


def test_schema_and_breadth():
    data = _load()
    assert data.get('schema') == 'card-needs/1'
    assert 'derived' in (data.get('source') or '')
    assert len(data.get('generals') or {}) >= 300


def test_view_as_materials_derived():
    data = _load()['generals']
    guanyu = data['guanyu']
    assert any(m.get('as_card') == 'slash' and m.get('suit') == 'red'
               for m in guanyu['card_materials'])
    ganning = data['ganning']
    assert any(m.get('as_card') == 'dismantlement' and m.get('suit') == 'black'
               for m in ganning['card_materials'])


def test_response_and_judge_needs():
    data = _load()['generals']
    lvbu = data['lvbu']
    assert any(r.get('kind') == 'require_extra_response'
               for r in lvbu['response_needs'])
    machao = data['machao']
    assert any(j.get('skill') == 'tieqi' for j in machao['judge_support'])


def test_equipment_synergy_is_conditional_not_required():
    data = _load()
    text = json.dumps(data, ensure_ascii=False)
    assert '"required": true' not in text
    for general in data['generals'].values():
        for item in general.get('conditional_equipment') or []:
            assert item.get('required') is False
        for material in general.get('card_materials') or []:
            assert 'equipment' not in material


def test_playable_pool_has_card_needs():
    data = _load()['generals']
    pool = json.loads((ASSETS / '可玩武将池.json').read_text(encoding='utf-8'))
    generals = json.loads((ASSETS / 'generals.json').read_text(encoding='utf-8'))['items']
    missing = [gid for gid in pool.get('generals') or []
               if gid in generals and gid not in data]
    assert not missing, f'可玩武将缺少 card_needs: {missing[:10]}'
