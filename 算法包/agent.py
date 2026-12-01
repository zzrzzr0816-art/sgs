# -*- coding: utf-8 -*-
"""可替换算法包：只做决策，不改世界。

对外协议（与模拟器 policies 插件一致）：
    NAME
    build(**kwargs) -> Agent
    Agent.name
    Agent.choose(world, player, actions) -> (action, report)

另提供：
    Agent.decide(observation, actions) -> (action, report)
    供只持有 observe() 快照的适配层（实机输入）使用。

边界：
    - 不修改 world，不构造未校验动作；
    - 最终返回值一定来自传入的 actions；
    - 基础评分委托给仓库现有启发式（决策引擎.play_policy），
      本包负责分派、校验、回退、日志与本局四将技能表。
"""
from __future__ import annotations

import time
from typing import Any

from .contract import fallback_action, pick_legal
from .record import DecisionRecord
from .skills import MatchSkillTable, load_match_skill_table

NAME = '算法包 v1（可替换）'


class Agent:
    name = NAME

    def __init__(self, budget_ms: int = 4000, record: bool = True,
                 record_dir: str | None = None, **kwargs: Any):
        self.budget_ms = int(budget_ms)
        self.record = DecisionRecord(record_dir) if record else None
        self._skills: MatchSkillTable | None = None
        self._skill_key: tuple[str, ...] | None = None
        self.decisions = 0
        self.fallbacks = 0

    # ---- 插件协议 -------------------------------------------------
    def choose(self, world, player, actions):
        started = time.perf_counter()
        observation = world.observe(player)
        return self._decide(observation, player, actions, started)

    # ---- 快照协议（实机适配层） -----------------------------------
    def decide(self, observation, actions):
        started = time.perf_counter()
        return self._decide(observation, observation.get('viewer'), actions, started)

    # ---- 内部 -----------------------------------------------------
    def _decide(self, observation, actor, actions, started):
        actions = list(actions or ())
        if not actions:
            raise ValueError('empty_legal_actions')

        # 唯一合法动作：直接执行，仍然记录。
        if len(actions) == 1:
            return self._finish(observation, actor, actions, actions[0], 'unique',
                                started, {'reason': 'ONLY_LEGAL_ACTION'})

        source = 'base'
        packet: dict = {}
        chosen = None
        try:
            from 决策引擎.play_policy import choose_action
            chosen, packet = choose_action(observation, actions)
        except Exception as exc:                      # noqa: BLE001
            source = 'fallback'
            packet = {'fallback_reason': f'{type(exc).__name__}: {exc}'}

        legal = pick_legal(chosen, actions)
        if legal is None:
            if source == 'base':
                packet = dict(packet, base_choice_rejected=_action_id(chosen))
            source = 'fallback'
            legal = fallback_action(observation, actions)

        return self._finish(observation, actor, actions, legal, source, started, packet)

    def _finish(self, observation, actor, actions, action, source, started, packet):
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self.decisions += 1
        if source == 'fallback':
            self.fallbacks += 1
        table = self._skill_table(observation)
        report = {
            'policy': self.name,
            'actor': actor,
            'source': source,
            'elapsed_ms': round(elapsed_ms, 3),
            'budget_ms': self.budget_ms,
            'candidate_count': len(actions),
            'chosen_action_id': _action_id(action),
            'chosen_type': action.get('type'),
            'base': _packet_summary(packet),
            'skills': table,
            'fallback': source == 'fallback',
        }
        if self.record is not None:
            self.record.write(report)
        return action, report

    def _skill_table(self, observation):
        """本局四将技能表：按场上 template_id 懒加载，失败不影响决策。"""
        players = (observation or {}).get('players') or {}
        key = tuple(sorted(
            str(p.get('template_id')) for p in players.values()
            if isinstance(p, dict) and p.get('template_id')
        ))
        if not key:
            return {'status': 'NO_TEMPLATES'}
        if self._skills is not None and key == self._skill_key:
            return self._skills.brief()
        try:
            self._skills = load_match_skill_table(key)
            self._skill_key = key
        except Exception as exc:                      # noqa: BLE001
            self._skills = MatchSkillTable.error(f'{type(exc).__name__}: {exc}')
        return self._skills.brief()


def _action_id(action):
    if isinstance(action, dict):
        return action.get('action_id')
    return getattr(action, 'action_id', None)


def _packet_summary(packet):
    """只保留可复盘的关键字段；完整候选表太大，不入决策日志。"""
    if not isinstance(packet, dict):
        return {'packet_type': type(packet).__name__}
    chosen_id = packet.get('chosen_action_id')
    chosen = None
    for row in packet.get('candidates') or ():
        if isinstance(row, dict) and row.get('action_id') == chosen_id:
            chosen = row
            break
    return {
        'schema_version': packet.get('schema_version'),
        'score_kind': packet.get('score_kind'),
        'complete_comparison': packet.get('complete_comparison'),
        'guaranteed_profit': packet.get('guaranteed_profit'),
        'chosen_score': (chosen or {}).get('score'),
        'chosen_status': (chosen or {}).get('status'),
        'chosen_terms': len((chosen or {}).get('terms') or ()),
        'chosen_unknowns': list((chosen or {}).get('unknowns') or ()),
        'fallback_reason': packet.get('fallback_reason'),
        'base_choice_rejected': packet.get('base_choice_rejected'),
    }


def build(**kwargs):
    return Agent(**kwargs)
