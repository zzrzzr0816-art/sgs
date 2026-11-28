import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from 屏幕桥接.action_plan import ActionPlan, ActionPlanError, norm_card, parse_time


def test_use_card_plan_roundtrip():
    plan = ActionPlan.from_mapping(
        {'kind': 'USE_CARD', 'card': {'name': '杀', 'suit': 'spade', 'rank': 9},
         'targets': [3]},
        source='AI_SUGGESTION', evidence_time='2026-11-28T20:19:10+08:00',
        evidence_frame=2445)
    action = plan.to_click_action()
    assert action == {'kind': 'USE_CARD',
                      'card': {'name': '杀', 'suit': 'spade', 'rank': 9},
                      'targets': [3]}
    data = plan.to_dict()
    assert data['schema'] == 'sgs-action-plan/1.0'
    assert data['source'] == 'AI_SUGGESTION'
    assert data['evidence_frame'] == 2445
    assert data['evidence_time'].startswith('2026-11-28T20:19:10')


def test_respond_with_conversion_fields():
    plan = ActionPlan.from_mapping(
        {'kind': 'RESPOND', 'card': {'name': '杀', 'suit': 'club', 'rank': 9},
         'as_card': '闪', 'skill': '龙胆'}, source='MANUAL')
    action = plan.to_click_action()
    assert action['as_card'] == '闪' and action['skill'] == '龙胆'


def test_prompt_response_decisions():
    confirm = ActionPlan.from_mapping(
        {'kind': 'PROMPT_RESPONSE', 'skill': '裸衣', 'decision': 'confirm'},
        source='GREEDY_UI')
    assert confirm.to_click_action()['decision'] == 'CONFIRM'
    cancel = ActionPlan.from_mapping(
        {'kind': 'PROMPT_RESPONSE', 'decision': 'CANCEL'}, source='GREEDY_UI')
    assert cancel.to_click_action()['decision'] == 'CANCEL'


def test_passive_and_discard_plans():
    passive = ActionPlan.from_mapping({'kind': 'PASSIVE', 'skill': '甚贤'},
                                      source='AI_SUGGESTION')
    assert passive.to_click_action() == {'kind': 'PASSIVE', 'skill': '甚贤'}
    discard = ActionPlan.from_mapping(
        {'kind': 'DISCARD', 'cards_needed': 2,
         'cost_cards': [{'name': '杀', 'suit': 'club', 'rank': 5}]},
        source='AI_SUGGESTION')
    action = discard.to_click_action()
    assert action['cards_needed'] == 2
    assert action['cost_cards'][0]['name'] == '杀'


def test_invalid_kind_is_refused():
    with pytest.raises(ActionPlanError) as info:
        ActionPlan.from_mapping({'kind': 'TELEPORT'}, source='MANUAL')
    assert info.value.code == 'INVALID_KIND'


def test_invalid_source_is_refused():
    with pytest.raises(ActionPlanError) as info:
        ActionPlan.from_mapping({'kind': 'PASSIVE'}, source='RANDOM_GUESS')
    assert info.value.code == 'INVALID_SOURCE'


def test_use_card_requires_card():
    with pytest.raises(ActionPlanError) as info:
        ActionPlan.from_mapping({'kind': 'USE_CARD', 'targets': [1]}, source='MANUAL')
    assert info.value.code == 'CARD_REQUIRED'


def test_skill_requires_skill_name():
    with pytest.raises(ActionPlanError) as info:
        ActionPlan.from_mapping({'kind': 'USE_SKILL'}, source='MANUAL')
    assert info.value.code == 'SKILL_REQUIRED'


def test_prompt_response_requires_decision():
    with pytest.raises(ActionPlanError) as info:
        ActionPlan.from_mapping({'kind': 'PROMPT_RESPONSE'}, source='MANUAL')
    assert info.value.code == 'DECISION_REQUIRED'


def test_invalid_targets_are_refused():
    with pytest.raises(ActionPlanError) as info:
        ActionPlan.from_mapping({'kind': 'USE_CARD',
                                 'card': {'name': '杀'}, 'targets': ['x']},
                                source='MANUAL')
    assert info.value.code == 'INVALID_TARGETS'


def test_norm_card_and_time_helpers():
    assert norm_card({'name': '闪', 'suit': 'heart', 'number': 8}) == {
        'name': '闪', 'suit': 'heart', 'rank': 8}
    assert norm_card({'suit': 'spade'}) is None
    assert parse_time('2026-11-28T20:19:10Z').tzinfo is not None
    assert parse_time('not-a-time') is None
