from 决策引擎.v3.conditions import Goal
from 决策引擎.v3.goal_candidates import match_goals
from 脚本.benchmark_world_models import base, clear, give
from 世界模型 import GameWorld


def cards(matches, w):
    result = set()
    for match in matches:
        uid = match.action['parameters'].get('uid')
        if isinstance(uid, str) and uid in w.cards:
            result.add(w.cards[uid].printed_name)
    return result


def test_cards_are_selected_by_structured_goals_and_targets():
    w = base()
    for name in ('无中生有', '杀', '过河拆桥', '乐不思蜀', '青龙偃月刀'):
        give(w, name)
    equipment = give(w, '诸葛连弩', 'P2')
    w.command('equip', player='P2', uid=equipment)
    actions = w.legal_actions('P1')
    goals = [Goal('HP', 'P2', 'LE', 3), Goal('HAND_COUNT', 'P1', 'GE', 2),
             Goal('EQUIPMENT_CARD', 'P2', 'EXISTS', False, equipment),
             Goal('PHASE_STATUS', 'P2', 'EQ', 'SKIPPED', 'PLAY'),
             Goal('ATTACK_RANGE', 'P1', 'GE', 3)]
    matches = match_goals(w, 'P1', actions, goals)
    for goal, expected in zip(goals, ('杀', '无中生有', '过河拆桥', '乐不思蜀', '青龙偃月刀')):
        assert expected in cards([m for m in matches if m.goal == goal], w)
    slash_matches = [m for m in matches if m.goal == goals[0] and m.action['parameters'].get('uid')]
    assert all(m.action['parameters'].get('targets') == ['P2'] for m in slash_matches)
    assert all(m.action in actions for m in matches)
    assert all(m.evidence for m in matches)


def test_real_runtime_skill_ir_can_discover_generic_resource_conversion():
    w = GameWorld(['限定/SP/SP貂蝉', '标/主/曹操', '标/主/曹操', '标/主/曹操'], seed=17)
    w.command('start_match')
    w.command('start_turn', player='P1')
    w.command('start_phase', phase='PLAY')
    clear(w)
    give(w, '杀')
    give(w, '闪', 'P2')
    actions = w.legal_actions('P1')
    goal = Goal('HAND_COUNT', 'P1', 'GE', 2)
    matches = match_goals(w, 'P1', actions, [goal])
    skills = [m for m in matches if m.action['type'] == 'ACTIVATE_SKILL' and m.action['parameters'].get('target') == 'P2']
    assert skills
    assert skills[0].evidence[0]['source'] == 'SKILL_IR'
    assert skills[0].evidence[0]['op'] == 'GAIN_ALL_HAND'
    assert skills[0].evidence[0]['skill_id'] == skills[0].action['parameters']['skill']


def test_condition_nodes_are_not_mistaken_for_executed_effects():
    from 决策引擎.v3.goal_candidates import _effect_nodes
    ir = {'op': 'IF', 'condition': {'op': 'DAMAGE'}, 'then': [{'op': 'DRAW'}]}
    assert [node['op'] for node in _effect_nodes(ir)] == ['IF', 'DRAW']
