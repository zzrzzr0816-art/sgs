"""决策层转化规则改为资产（Skill IR）驱动后的测试。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sgs_core.decision.conversions import (  # noqa: E402
    ir_conversion_rules, rule_candidates)


def _hand(*suits_names):
    return [{'status': 'RECOGNIZED', 'center': [i, i],
             'suit': suit, 'name': name}
            for i, (suit, name) in enumerate(suits_names)]


def test_ir_rules_loaded_from_assets():
    rules = ir_conversion_rules()
    assert '武圣' in rules
    assert {'from': '红色牌', 'to': '杀', 'materials': 1} in rules['武圣']
    assert any(row['to'] == '闪' for row in rules['倾国'])
    assert any(row['to'] == '乐不思蜀' for row in rules['国色'])
    assert any(row['to'] == '过河拆桥' for row in rules['奇袭'])
    longdan_targets = {row['to'] for row in rules['龙胆']}
    assert longdan_targets == {'杀', '闪'}


def test_rule_candidates_use_assets():
    frame = {'known_skill_names': ['武圣']}
    found = rule_candidates(frame, _hand(('heart', '杀')), '杀')
    assert any(item['skill'] == '武圣' for item in found)
    # 全黑手牌不能发动武圣
    found_black = rule_candidates(frame, _hand(('spade', '杀')), '杀')
    assert not found_black
    qingguo = rule_candidates({'known_skill_names': ['倾国']},
                              _hand(('club', '桃')), '闪')
    assert any(item['skill'] == '倾国' for item in qingguo)


def test_hardcoded_fallback_still_works():
    # 丈八蛇矛是武器技，不在技能 IR 里，回退硬编码规则
    frame = {'known_skill_names': ['丈八蛇矛']}
    found = rule_candidates(frame, _hand(('heart', '杀'), ('club', '闪')), '杀')
    assert any(item['skill'] == '丈八蛇矛' and len(item['cards']) == 2
               for item in found)


def test_decision_skill_types_from_ir():
    from sgs_core.decision.skills import ir_skill_types, skill_catalog
    types = ir_skill_types()
    assert types.get('武圣') == 'CONVERT'
    assert types.get('苦肉') == 'ACTIVE_PLAY'
    assert types.get('咆哮') == 'LOCKED'
    catalog = {row['name']: row['type']
               for row in skill_catalog({'skill_banner': {
                   'skills': [{'name': '武圣'}, {'name': '苦肉'}, {'name': '咆哮'}]}})}
    assert catalog == {'武圣': 'CONVERT', '苦肉': 'ACTIVE_PLAY', '咆哮': 'LOCKED'}
