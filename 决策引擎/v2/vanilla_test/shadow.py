"""C1/C5 Shadow Mode：只生成与记录分支，不参与动作选择。

安全边界：
- 输入只用公开信息 + `sample_belief` 的粒子（不读真实敌方手牌）；
- 不调用 `world.step`、不写任何局面字段；
- 采样使用 `sample_belief` 内部的独立 RNG，不消耗 `world.rng`。
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from time import perf_counter

from 决策引擎.v2.belief.particle_sampler import sample_belief

from .tactics import c1_response, c5_aoe
from .tactics.belief import BeliefState

SLASHES = frozenset({'杀', '火杀', '雷杀'})
AOE = frozenset({'万箭齐发', '南蛮入侵'})
TEAM_BY_SEAT = {'P1': 0, 'P2': 1, 'P3': 1, 'P4': 0}


def _names(world, action: dict) -> list[str]:
    params = action.get('parameters') or {}
    raw = [uid for uid in (params.get('cards') or [])
           if isinstance(uid, str)]
    uid = params.get('uid')
    if isinstance(uid, str):
        raw.append(uid)
    return [world.cards[uid].printed_name for uid in raw
            if uid in world.cards]


class ShadowTactics:
    """一次对局的 Shadow 观察器；每个实例只服务一局。"""

    def __init__(self, seed: int, config: dict, particle_count: int = 8,
                 trace_path: Path | None = None, game_id: str = '',
                 damage_model: str = 'base-1'):
        self.seed = int(seed)
        self.config = config
        self.particle_count = particle_count
        self.trace_path = Path(trace_path) if trace_path else None
        self.game_id = game_id
        self.damage_model = damage_model
        self.records: list[dict] = []
        self.pending: list[dict] = []
        self.world = None
        self.stats = {
            'c1Opportunities': 0, 'c1Generated': 0,
            'c5Opportunities': 0, 'c5Generated': 0,
            'branchCounts': [], 'weightSums': [], 'particleCounts': [],
            'timingsMs': [], 'c1Predictions': 0, 'c1Matches': 0,
            'c5Predictions': 0, 'c5Matches': 0, 'rngViolations': 0,
            'c1Mass': [],
        }

    # ---- 观察 -----------------------------------------------------------
    def observe(self, world, actor: str, legal: list[dict],
                chosen: dict) -> dict | None:
        self.world = world
        attacks = [item for item in legal
                   if item.get('type') == 'USE_CARD'
                   and set(_names(world, item)) & SLASHES
                   and (item.get('parameters') or {}).get('targets')]
        aoe = [item for item in legal
               if item.get('type') == 'USE_CARD'
               and set(_names(world, item)) & AOE]
        if not attacks and not aoe:
            return None
        started = perf_counter()
        rng_before = world.rng.getstate()
        belief = self._belief(world, actor)
        if world.rng.getstate() != rng_before:
            self.stats['rngViolations'] += 1
        team = TEAM_BY_SEAT.get(actor, 0)
        record = {'game': self.game_id, 'actor': actor,
                  'step': len(self.records), 'believed': True,
                  'branches': [], 'particles': len(belief.particles)}
        if attacks:
            self.stats['c1Opportunities'] += 1
            action = attacks[0]
            target = (action.get('parameters') or {}).get('targets')[0]
            branches = c1_response.branches(
                actor, target, '闪', 1,
                world.players[target].hp, len(world.cards_in(target, '手牌')),
                'enemy' if TEAM_BY_SEAT.get(target) != team else 'ally',
                belief, remaining_damage_options=[1])
            record['branches'].extend(
                {'target': target, **item.to_dict(), 'kind': 'c1'}
                for item in branches)
            if branches:
                self.stats['c1Generated'] += 1
                self._collect(belief, branches)
        if aoe:
            self.stats['c5Opportunities'] += 1
            action = aoe[0]
            card = _names(world, action)[0]
            targets = (action.get('parameters') or {}).get('targets') or [
                seat for seat in world.players if seat != actor]
            targets = [seat for seat in targets if seat in world.players]
            hp = {seat: world.players[seat].hp for seat in targets}
            hand = {seat: len(world.cards_in(seat, '手牌')) for seat in targets}
            side = {seat: ('enemy' if TEAM_BY_SEAT.get(seat) != team
                           else 'ally') for seat in targets}
            branches = c5_aoe.branches(actor, card, targets, 1, hp, hand, side,
                                       belief,
                                       remaining_damage_options={
                                           seat: [1] for seat in targets})
            record['branches'].extend(
                {'card': card, **item.to_dict(), 'kind': 'c5'}
                for item in branches)
            if branches:
                self.stats['c5Generated'] += 1
                self._collect(belief, branches)
        record['elapsedMs'] = round((perf_counter() - started) * 1000, 3)
        record['eventOffset'] = len(world.events)
        self.stats['timingsMs'].append(record['elapsedMs'])
        self.records.append(record)
        self.pending.append(record)
        if self.trace_path is not None:
            self._write(record)
        return record

    def _belief(self, world, actor: str) -> BeliefState:
        seed = (self.seed * 1000003 + len(world.events) * 37
                + int(actor[1:]) * 7) & 0x7FFFFFFF
        sampled = sample_belief(world, actor, self.config, seed=seed,
                                count=self.particle_count)
        particles = []
        for item in sampled.particles:
            hands: dict[str, dict[str, int]] = {}
            for key, uids in (item.get('hiddenZones') or {}).items():
                if key[0] != 'HAND' or key[1] is None:
                    continue
                hands[key[1]] = dict(Counter(
                    world.cards[uid].printed_name for uid in uids
                    if uid in world.cards))
            particles.append({'id': item['particleId'],
                              'weight': item.get('weight', 1.0),
                              'hands': hands})
        return BeliefState.from_spec(particles, {
            seat: len(world.cards_in(seat, '手牌')) for seat in world.players})

    def _collect(self, belief: BeliefState, branches) -> None:
        self.stats['branchCounts'].append(len(branches))
        self.stats['weightSums'].append(round(
            sum(item.weight for item in branches), 6))
        self.stats['particleCounts'].append(len(belief.particles))

    # ---- 事后对照 --------------------------------------------------------
    def resolve(self, world, record: dict) -> None:
        self.world = world
        self._settle(world.events)

    def _settle(self, events) -> None:
        """结算可判定的预测；攻击的响应窗口可能滞后多个事件，未判定则留待下次。"""
        remaining = []
        for record in self.pending:
            unfinished = False
            for branch in record['branches']:
                if 'actual' in branch:
                    continue
                offset = record['eventOffset']
                if branch['kind'] == 'c1':
                    verdict = self._settle_c1(branch, events[offset:])
                else:
                    verdict = self._settle_c5(branch, events[offset:])
                if verdict is None:
                    unfinished = True
                else:
                    branch['actual'] = verdict
            if unfinished:
                remaining.append(record)
                continue
            c1 = [item for item in record['branches'] if item['kind'] == 'c1']
            if c1 and all('actual' in item for item in c1) \
                    and 'mass' not in record:
                actual = c1[0]['actual']['responded']
                record['mass'] = sum(
                    item['weight'] for item in c1
                    if bool(item['options'][0]['will_respond']) == actual)
                self.stats['c1Mass'].append(round(record['mass'], 4))
        self.pending = remaining

    def _settle_c1(self, branch: dict, events) -> dict | None:
        target = branch['target']
        use_id = next((event.event_id for event in events
                       if event.event_type == 'CARD_USE'
                       and (event.payload or {}).get('card_view', {}).get(
                           'name') in SLASHES), None)
        if use_id is None:
            return None
        for event in events:
            payload = event.payload or {}
            if event.event_type == 'CARD_RESPONSE' and payload.get(
                    'responds_to') == use_id and event.source == target \
                    and payload.get('name') == '闪':
                self.stats['c1Predictions'] += 1
                self.stats['c1Matches'] += int(
                    bool(branch['options'][0]['will_respond']))
                return {'responded': True, 'window': use_id}
            if event.event_type == 'DAMAGE' and payload.get(
                    'card_use') == use_id and (
                    getattr(event, 'target', None) == target
                    or payload.get('target') == target):
                self.stats['c1Predictions'] += 1
                self.stats['c1Matches'] += int(
                    not branch['options'][0]['will_respond'])
                return {'responded': False, 'window': use_id}
        return None

    def _settle_c5(self, branch: dict, events) -> dict | None:
        use_id = next((event.event_id for event in events
                       if event.event_type == 'CARD_USE'
                       and (event.payload or {}).get('card_view', {}).get(
                           'name') == branch.get('card')), None)
        if use_id is None:
            return None
        actual = {}
        for option in branch['options']:
            seat = option['seat']
            damaged = any(
                event.event_type == 'DAMAGE'
                and (event.payload or {}).get('card_use') == use_id
                and (getattr(event, 'target', None) == seat
                     or (event.payload or {}).get('target') == seat)
                for event in events)
            responded = any(
                event.event_type == 'CARD_RESPONSE' and event.source == seat
                and (event.payload or {}).get('responds_to') == use_id
                and (event.payload or {}).get('name') == option['required']
                for event in events)
            if not damaged and not responded:
                return None
            actual[seat] = {'damaged': damaged, 'responded': responded}
        self.stats['c5Predictions'] += 1
        self.stats['c5Matches'] += int(all(
            (item['damage'] > 0) == actual[item['seat']]['damaged']
            for item in branch['options']))
        return actual

    def _write(self, record: dict) -> None:
        if not self.trace_path:
            return
        with self.trace_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')

    def summary(self) -> dict:
        if self.world is not None and self.pending:
            self._settle(self.world.events)
        timings = sorted(self.stats['timingsMs'])
        def pick(q):
            return round(timings[min(len(timings) - 1, int(q * len(timings)))], 3) \
                if timings else None
        return {
            'c1Opportunities': self.stats['c1Opportunities'],
            'c1Generated': self.stats['c1Generated'],
            'c5Opportunities': self.stats['c5Opportunities'],
            'c5Generated': self.stats['c5Generated'],
            'branchCounts': self.stats['branchCounts'],
            'weightSums': self.stats['weightSums'],
            'particleCounts': self.stats['particleCounts'],
            'c1Predictions': self.stats['c1Predictions'],
            'c1Matches': self.stats['c1Matches'],
            'c5Predictions': self.stats['c5Predictions'],
            'c5Matches': self.stats['c5Matches'],
            'unresolved': len(self.pending),
            'c1Calibration': round(
                sum(self.stats['c1Mass']) / len(self.stats['c1Mass']), 4)
            if self.stats['c1Mass'] else None,
            'rngViolations': self.stats['rngViolations'],
            'p50Ms': pick(0.5), 'p95Ms': pick(0.95), 'p99Ms': pick(0.99),
            'totalMs': round(sum(timings), 3),
        }
