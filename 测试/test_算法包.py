# -*- coding: utf-8 -*-
"""算法包契约测试：导入即可驱动、动作必合法、失败可回退、记录可落盘。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from 算法包 import NAME, build                      # noqa: E402
from 算法包.contract import fallback_action, pick_legal  # noqa: E402

LINEUP = ['标/虎/张飞', '标/主/孙权', '标/虎/赵云', '标/主/刘备']


def _world():
    from 世界模型 import GameWorld
    return GameWorld(LINEUP, seed=13)


def _first_actions(world):
    for seat in world.seat_order:
        actions = world.legal_actions(seat)
        if actions:
            return seat, actions
    return None, []


def test_build_exposes_plugin_protocol():
    agent = build(record=False)
    assert agent.name == NAME
    assert callable(agent.choose)
    assert callable(agent.decide)


def test_choose_returns_member_of_legal_actions():
    world = _world()
    seat, actions = _first_actions(world)
    assert seat is not None, 'world produced no legal action'
    agent = build(record=False)
    action, report = agent.choose(world, seat, actions)
    assert any(action is candidate for candidate in actions)
    assert report['source'] in {'base', 'fallback', 'unique'}
    assert report['candidate_count'] == len(actions)
    assert report['elapsed_ms'] >= 0


def test_decide_accepts_observation_only():
    world = _world()
    seat, actions = _first_actions(world)
    observation = world.observe(seat)
    agent = build(record=False)
    action, report = agent.decide(observation, actions)
    assert any(action is candidate for candidate in actions)
    assert report['actor'] == seat


def test_empty_actions_rejected():
    agent = build(record=False)
    with pytest.raises(ValueError):
        agent.decide({'viewer': 'P1', 'players': {}}, [])


def test_fallback_prefers_response_window():
    actions = [
        {'action_id': 'a1', 'type': 'PASS'},
        {'action_id': 'a2', 'type': 'RESPOND'},
    ]
    assert fallback_action({}, actions)['action_id'] == 'a2'
    assert pick_legal({'action_id': 'a9', 'type': 'RESPOND'}, actions) is None
    assert pick_legal({'action_id': 'a2', 'type': 'RESPOND'}, actions)['action_id'] == 'a2'


def test_record_writes_jsonl(tmp_path):
    world = _world()
    seat, actions = _first_actions(world)
    agent = build(record=True, record_dir=str(tmp_path))
    agent.choose(world, seat, actions)
    files = list(tmp_path.glob('decisions-*.jsonl'))
    assert len(files) == 1
    line = files[0].read_text(encoding='utf-8').strip()
    assert '"policy"' in line and '"chosen_action_id"' in line
