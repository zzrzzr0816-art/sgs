"""「是否发动【X】」放行判定与规划复用的单测（纯逻辑，不开窗口）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.app.worker import ScreenWorker, skill_window_gate  # noqa: E402


def frame(**changes):
    data = {
        'skill_prompt': {'name': '反馈'},
        'skill_evidence': {'matched': [{'skill': '反馈', 'timing_event': 'AFTER_DAMAGE',
                                        'player': 'P2', 'source': 'EVENT',
                                        'activation_type': 'TRIGGERED_OPTIONAL',
                                        'feasible': True}],
                           'absent': [], 'unexpected': []},
        'controls': [{'label_zh': '确定', 'center': [154, 522]},
                     {'label_zh': '取消', 'center': [274, 522]}],
    }
    data.update(changes)
    return data


def test_gate_opens_for_matched_evidence_and_button():
    gate = skill_window_gate(frame())
    assert gate == {'skill': '反馈', 'timing_event': 'AFTER_DAMAGE',
                    'player': 'P2', 'source': 'EVENT'}


def test_gate_closed_without_prompt():
    assert skill_window_gate(frame(skill_prompt={})) is None


def test_gate_closed_when_skill_is_not_in_expected_set():
    blocked = frame()
    blocked['skill_evidence'] = {'matched': [], 'absent': [], 'unexpected': ['反馈']}
    assert skill_window_gate(blocked) is None


def test_gate_closed_for_passive_or_locked_skill():
    passive = frame()
    passive['skill_evidence']['matched'][0]['activation_type'] = 'PASSIVE_MODIFIER'
    assert skill_window_gate(passive) is None
    locked = frame()
    locked['skill_evidence']['matched'][0]['activation_type'] = 'LOCKED'
    assert skill_window_gate(locked) is None


def test_gate_closed_when_timing_is_impossible():
    impossible = frame()
    impossible['skill_evidence']['matched'][0]['feasible'] = False
    assert skill_window_gate(impossible) is None


def test_gate_closed_without_enabled_button():
    assert skill_window_gate(frame(controls=[])) is None
    assert skill_window_gate(frame(controls=[
        {'label_zh': '确定', 'enabled': False}])) is None


class _Pilot:
    def __init__(self, plan):
        self._plan = plan
        self.calls = 0

    def plan(self, frame):
        self.calls += 1
        return self._plan


def _worker(plan):
    worker = object.__new__(ScreenWorker)
    worker.pilot = _Pilot(plan)
    worker.last_candidates = []
    return worker


def test_plan_reuses_ui_confirmation_only_when_it_targets_the_same_skill():
    click = {'kind': 'CLICK', 'step': 'CONFIRM', 'point': [154, 522],
             'structured_action': {'kind': 'PROMPT_RESPONSE', 'skill': '反馈',
                                   'decision': 'CONFIRM'}}
    plan = _worker(click)._skill_window_plan(frame())
    assert plan is not None
    assert plan['source'] == 'SKILL_TIMING_UI'
    assert plan['skill_timing']['skill'] == '反馈'


def test_plan_is_rejected_when_ui_returns_another_skill():
    other = {'kind': 'CLICK', 'step': 'CONFIRM',
             'structured_action': {'kind': 'PROMPT_RESPONSE', 'skill': '奸雄'}}
    assert _worker(other)._skill_window_plan(frame()) is None


def test_plan_is_rejected_when_ui_returns_wait():
    assert _worker({'kind': 'WAIT', 'reason_zh': 'x'})._skill_window_plan(frame()) is None


def test_plan_is_rejected_when_gate_is_closed():
    assert _worker({'kind': 'CLICK', 'structured_action': {'skill': '反馈'}})._skill_window_plan(
        frame(skill_prompt={})) is None
