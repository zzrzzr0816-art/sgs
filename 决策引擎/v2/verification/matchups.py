"""W20：10 组 Matchup 评估。

评估口径（规范第十八部分）：

1. **新旧对照**：同一局里 V2 只控制一方，另一方由旧算法
   `决策引擎.play_policy.choose_action` 控制；两者读取同一个世界。
2. **镜像座次**：每组 Matchup 跑两局，V2 轮流占据 P1/P4（A 队）与
   P2/P3（B 队），阵容、种子完全相同，用来抵消座次优势。
3. **固定随机种子**：对局种子与引擎种子都显式传入；同一输入产生同一局。
4. **胜率区间**：Wilson 区间；配对单元（同阵容同种子的一对镜像局）用
   McNemar 精确检验，并在 10 组之间做 Holm 多重比较控制。
5. **分组胜率**：总胜率、座次、系列组合、对手强度分别统计。
6. **消融实验**：对同一批对局分别关闭搜索迭代、精确战术与风险调整。
7. **P95/P99 延迟**：按 V2 每次决策的实际耗时统计（nearest-rank）。

对局由 `GameWorld` 直接驱动，不做视觉识别；旧算法只拿到
`world.observe(actor)` 与 `world.legal_actions(actor)`，不读取隐藏牌面。
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from 决策引擎.play_policy import choose_action
from 世界模型 import GameWorld

from ..adapter.simulator_adapter import SimulatorAdapter
from ..core.config import apply_overrides, config_hash, default_config
from ..runtime.decision_engine import MinimalDecisionEngine
from ..runtime.execution import execute_concrete
from ..skills.skill_ir_adapter import default_skill_catalog
from .roster import coverage_config
from .behavior import BehaviorCollector

SCHEMA = 'sgs-v2-matchup/1.0'

# 评测回合上限：每名角色各走满 MAX_ROUNDS 个正常回合仍未分出胜负，判平局。
# 牌堆耗尽后弃牌堆无限洗回，救援牌（桃）随之循环，双方在“打掉体力 → 被
# 救回”的循环里可能长期无法减员（实测一局 40 回合：22 次伤害 / 17 次回复）。
# 该上限只由评测驱动设置（`world.max_rounds`），世界规则默认行为不变；
# 平局按规范单列，不计入胜率分母。
MAX_ROUNDS = 10

# 座次分队固定：P1/P4 为 A 队，P2/P3 为 B 队。
TEAM_A_SEATS = ('P1', 'P4')
TEAM_B_SEATS = ('P2', 'P3')


def _matchup(identifier, name, team_a, team_b, series_group, strength_group):
    return {'id': identifier, 'name': name, 'teamA': tuple(team_a),
            'teamB': tuple(team_b), 'seriesGroup': series_group,
            'opponentStrength': strength_group}


MATCHUPS = (
    _matchup('M01', '极-武智 对 标-主虎',
             ('极/武/极关羽', '极/智/极诸葛亮'),
             ('标/主/曹操', '标/虎/张飞'), '极-标', '中'),
    _matchup('M02', '极-武才 对 神话-风林',
             ('极/武/极吕布', '极/才/极貂蝉'),
             ('神话/风/张角', '神话/林/贾诩'), '极-神话', '中'),
    _matchup('M03', '极-权智 对 极-权武',
             ('极/权/极曹操', '极/智/极郭嘉'),
             ('极/权/极袁绍', '极/武/极许褚'), '极-极', '强'),
    _matchup('M04', '极-武 对 限定谋-标谋',
             ('极/武/极孙策', '极/武/极太史慈'),
             ('限定/谋/谋周瑜', '标/谋/周瑜'), '极-限定', '中'),
    _matchup('M05', '标-主虎 对 神话-山火',
             ('标/主/刘备', '标/虎/赵云'),
             ('神话/山/孙策', '神话/火/荀彧'), '标-神话', '中'),
    _matchup('M06', '极才标名 对 神话山林',
             ('极/才/极甄姬', '标/名/华佗'),
             ('神话/山/蔡文姬', '神话/火/庞统'), '混编', '中'),
    _matchup('M07', '标-主权猛 对 标-华谋',
             ('标/主/孙权', '标/猛/甘宁'),
             ('标/华/大乔', '标/谋/司马懿'), '标-标', '弱'),
    _matchup('M08', '神话-火风 对 神话-火林',
             ('神话/火/卧龙诸葛', '神话/风/魏延'),
             ('神话/火/颜良文丑', '神话/林/孟获'), '神话-神话', '中'),
    _matchup('M09', '极-武猛 对 极-智谋',
             ('极/武/极张飞', '极/武/极许褚'),
             ('极/智/极周瑜', '极/智/极鲁肃'), '极-极', '强'),
    _matchup('M10', '极-权武 对 极才神山',
             ('极/权/极曹操', '极/武/极赵云'),
             ('极/才/极大乔', '神话/山/刘禅'), '极-神话', '中'),
)

# 消融：关闭一个组件，其余配置与完整 V2 相同。
ABLATIONS = {
    'NO_SEARCH': {'search': {'iterationLimit': 1}},
    'NO_TACTICAL': {'tactical': {'maxStates': 1, 'maxMs': 1}},
    'NO_RISK': {'risk': {'riskWeight': 0.0}},
}


def _lineup(matchup):
    """A 队坐 P1/P4、B 队坐 P2/P3；座次固定，算法轮换。"""
    team_a, team_b = matchup['teamA'], matchup['teamB']
    return [team_a[0], team_b[0], team_b[1], team_a[1]]


def _safe_action(actions):
    for kind in ('END_PLAY_PHASE', 'PASS'):
        found = next((action for action in actions if action['type'] == kind), None)
        if found:
            return found
    return actions[0]


def baseline_action(world, actor, actions):
    """旧算法的单步决策；返回（动作，是否使用安全兜底）。"""
    try:
        chosen = choose_action(world.observe(actor), actions)
        if isinstance(chosen, tuple):
            chosen = chosen[0]
    except Exception:
        chosen = None
    if chosen is not None and any(action['action_id'] == chosen.get('action_id')
                                  for action in actions):
        return chosen, False
    # 旧算法在其未建模的窗口（技能选择、濒死等）失效时，只能取一个合法动作，
    # 这类兜底单独计数，避免把旧算法的失败算成对手优势。
    return _safe_action(actions), True


def _start_match(adapter, world):
    # 开局动作必须走统一执行语义：部分角色的开局触发会挂起技能选择。
    for pid in list(world.players):
        opening = adapter.raw_actions(world, pid)
        if opening:
            execute_concrete(world, opening[0])
            return


def _damage_by_team(world) -> dict:
    """按队伍累计伤害来源，用于对比新旧算法的输出能力。"""
    totals = {'A': 0, 'B': 0}
    for event in world.events:
        if event.event_type != 'DAMAGE':
            continue
        payload = event.payload or {}
        source = payload.get('source') or event.source
        amount = int(payload.get('final_amount') or 0)
        seat = source if isinstance(source, str) else None
        if seat in TEAM_A_SEATS:
            totals['A'] += amount
        elif seat in TEAM_B_SEATS:
            totals['B'] += amount
    return totals


def _event_digest(world) -> str:
    """用于 Shadow Mode 对照的事件序列指纹（类型 + 来源 + 载荷键值）。"""
    import hashlib

    digest = hashlib.sha256()
    for event in world.events:
        payload = event.payload or {}
        digest.update(event.event_type.encode())
        digest.update(str(event.source).encode())
        digest.update(repr(sorted(payload.items(),
                                  key=lambda item: str(item[0]))).encode())
    return digest.hexdigest()[:16]


def _final_state(world) -> dict:
    return {
        'terminal': bool(world.match_state.get('ended')),
        'winner': world.match_state.get('winner'),
        'hp': {pid: world.players[pid].hp for pid in world.players},
        'hand': {pid: len(world.cards_in(pid, '手牌'))
                 for pid in world.players},
        'alive': {pid: bool(getattr(world.players[pid], 'alive', True))
                  for pid in world.players},
        'events': len(world.events),
    }


def play_evaluation_game(adapter, config, lineup, v2_seats, seed,
                         max_steps=600, collect_behavior=False,
                         model_root=None, skill_catalog=None,
                         both_v2=False, shadow=None,
                         trace_actions=False) -> dict:
    """一方 V2、一方旧算法的单局评估。返回结果行，不保存逐条决策。

    `model_root/skill_catalog` 只用于隔离实验（素将模式）注入独立角色目录与
    空技能目录；默认 `None` 时行为与原先完全一致。
    """
    world = GameWorld(list(lineup), seed=int(seed), model_root=model_root)
    world.max_rounds = MAX_ROUNDS
    _start_match(adapter, world)
    engine = MinimalDecisionEngine(adapter, config, seed=int(seed),
                                   particle_count=2,
                                   skill_catalog=skill_catalog
                                   or default_skill_catalog())
    controlled = set(v2_seats)
    if both_v2:
        controlled = set(world.players)
    collector = None
    if collect_behavior:
        collector = BehaviorCollector(
            world, controlled,
            hand_of=lambda seat: world.cards_in(seat, '手牌'),
            character_of=lambda seat: str(getattr(
                world.players[seat].character, 'template_id', '?')),
            name_of=lambda uid: world.cards[uid].printed_name
            if uid in world.cards else '')
    latencies: list[float] = []
    action_log: list = []
    stats = {'steps': 0, 'illegalActions': 0, 'baselineFallbacks': 0,
             'v2Decisions': 0, 'skillDecisions': 0, 'ruleErrors': 0,
             'errors': []}
    while not adapter.is_terminal(world) and stats['steps'] < max_steps:
        acted = False
        for pid in list(world.players):
            actions = adapter.raw_actions(world, pid)
            if not actions:
                continue
            if collector is not None:
                collector.before_step(world, pid, actions)
            try:
                if len(actions) == 1:
                    action = actions[0]
                elif pid in controlled:
                    started = perf_counter()
                    action, record = engine.decide(world, pid)
                    latencies.append((perf_counter() - started) * 1000.0)
                    stats['v2Decisions'] += 1
                    diagnostics = ((record.get('search') or {})
                                   .get('diagnostics') or {})
                    stats['ruleErrors'] += int(diagnostics.get('ruleErrors') or 0)
                    if (record.get('selectedAction') or {}).get('kind') == 'ACTIVATE_SKILL':
                        stats['skillDecisions'] += 1
                else:
                    action, fell_back = baseline_action(world, pid, actions)
                    stats['baselineFallbacks'] += int(fell_back)
                if not any(item['action_id'] == action.get('action_id')
                           for item in actions):
                    stats['illegalActions'] += 1
                    stats['errors'].append(f'ILLEGAL_ACTION:{pid}')
                    action = _safe_action(actions)
                if trace_actions:
                    params = action.get('parameters') or {}
                    uids = [uid for uid in (params.get('cards') or [])
                            if isinstance(uid, str)]
                    if isinstance(params.get('uid'), str):
                        uids.append(params['uid'])
                    action_log.append([pid, action.get('type'),
                                       [world.cards[uid].printed_name
                                        for uid in uids
                                        if uid in world.cards],
                                       list(params.get('targets') or [])])
                shadow_record = None
                if shadow is not None and pid in controlled:
                    shadow_record = shadow.observe(world, pid, actions, action)
                world.step(action)
                if shadow is not None and shadow_record is not None:
                    shadow.resolve(world, shadow_record)
                if collector is not None:
                    collector.after_step(world, pid)
            except Exception as exc:  # noqa: BLE001 - 记录后终止该局
                stats['errors'].append(f'{type(exc).__name__}:{exc}')
                return {'matchup': None, 'lineup': list(lineup),
                        'v2Seats': list(v2_seats), 'seed': int(seed),
                        'steps': stats['steps'], 'terminal': False,
                        'winnerTeam': None, 'v2Win': None,
                        'damageDealt': {'A': 0, 'B': 0},
                        'illegalActions': stats['illegalActions'],
                        'baselineFallbacks': stats['baselineFallbacks'],
                        'v2Decisions': stats['v2Decisions'],
                        'skillDecisions': stats['skillDecisions'],
                        'ruleErrors': stats['ruleErrors'],
                        'errors': stats['errors'],
                        'latencies': latencies}
            stats['steps'] += 1
            acted = True
            break
        if not acted:
            break
    winner = world.match_state.get('winner')
    behavior = None
    if collector is not None:
        rounds = max((int((event.payload or {}).get('round_number') or 0)
                      for event in world.events
                      if event.event_type == 'TURN_START'), default=0)
        behavior = collector.finish(rounds)
    return {'matchup': None, 'lineup': list(lineup),
            'v2Seats': list(v2_seats), 'seed': int(seed),
            'steps': stats['steps'], 'terminal': adapter.is_terminal(world),
            'winnerTeam': {0: 'A', 1: 'B'}.get(winner),
            'v2Win': (None if winner is None
                      else (winner == 0 if set(v2_seats) == set(TEAM_A_SEATS)
                            else winner == 1)),
            'damageDealt': _damage_by_team(world),
            'illegalActions': stats['illegalActions'],
            'baselineFallbacks': stats['baselineFallbacks'],
            'v2Decisions': stats['v2Decisions'],
            'skillDecisions': stats['skillDecisions'],
            'ruleErrors': stats['ruleErrors'],
            'errors': stats['errors'],
            'actions': action_log if trace_actions else None,
            'eventDigest': _event_digest(world) if trace_actions else None,
            'finalState': _final_state(world) if trace_actions else None,
            'shadow': shadow.summary() if shadow is not None else None,
            'latencies': latencies,
            'behavior': behavior,
            'behaviorV01': world.behavior_summary()
            if collect_behavior else None}


def wilson_interval(successes: int, total: int, z: float = 1.959963984540054) -> dict:
    """Wilson 得分区间；total 为 0 时返回全区间并标记不可用。"""
    if total <= 0:
        return {'low': 0.0, 'high': 1.0, 'center': 0.0, 'available': False}
    phat = successes / total
    denominator = 1.0 + z * z / total
    center = (phat + z * z / (2 * total)) / denominator
    margin = (z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total))
              / denominator)
    return {'low': max(0.0, center - margin), 'high': min(1.0, center + margin),
            'center': center, 'available': True}


def _binomial_two_sided(successes: int, trials: int) -> float:
    if trials <= 0:
        return 1.0
    tail = sum(math.comb(trials, k) for k in range(0, min(successes, trials - successes) + 1))
    return min(1.0, 2.0 * tail / (2 ** trials))


def mcnemar_exact(discordant_b: int, discordant_c: int) -> dict:
    """镜像配对上的 McNemar 精确检验（双侧二项）。"""
    trials = discordant_b + discordant_c
    return {'b': int(discordant_b), 'c': int(discordant_c),
            'discordant': trials, 'pValue': _binomial_two_sided(discordant_b, trials)}


def holm_bonferroni(p_values: list[float]) -> list[float]:
    order = sorted(range(len(p_values)), key=lambda index: p_values[index])
    adjusted = [1.0] * len(p_values)
    running = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, (len(p_values) - rank) * p_values[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted


def percentile(values: list[float], quantile: float) -> float:
    """nearest-rank 分位数：与 W17 的 P99 口径一致。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1,
                       math.ceil(quantile * len(ordered)) - 1))
    return ordered[index]


def paired_bootstrap(blocks: list[list[int]], rounds: int = 2000,
                     seed: int = 20261111) -> dict:
    """按配对块（同阵容同种子的一对镜像局）重采样整体胜率的 95% 区间。"""
    blocks = [block for block in blocks if block]
    if not blocks:
        return {'low': 0.0, 'high': 1.0, 'rounds': rounds}
    rng = random.Random(seed)
    samples = []
    for _ in range(rounds):
        drawn = [blocks[rng.randrange(len(blocks))] for _ in blocks]
        total = sum(len(block) for block in drawn)
        samples.append(sum(sum(block) for block in drawn) / total)
    samples.sort()
    return {'low': samples[max(0, math.ceil(0.025 * rounds) - 1)],
            'high': samples[max(0, math.ceil(0.975 * rounds) - 1)],
            'rounds': rounds}


def required_sample_size(baseline_rate: float = 0.5, delta: float = 0.10,
                         alpha: float = 0.05, power: float = 0.8) -> dict:
    """规范 18.4 的独立两组粗略样本量（双侧）。"""
    z_alpha = statistics.NormalDist().inv_cdf(1 - alpha / 2)
    z_beta = statistics.NormalDist().inv_cdf(power)
    p = max(0.01, min(0.99, baseline_rate))
    size = 2 * (z_alpha + z_beta) ** 2 * p * (1 - p) / (delta ** 2)
    return {'baselineRate': p, 'delta': delta, 'alpha': alpha,
            'power': power, 'perGroup': int(math.ceil(size))}


def _rate(rows: list[dict]) -> dict:
    decided = [row for row in rows if row['v2Win'] is not None]
    wins = sum(1 for row in decided if row['v2Win'])
    interval = wilson_interval(wins, len(decided))
    return {'wins': wins, 'games': len(decided),
            'rate': (wins / len(decided)) if decided else None,
            'wilson': interval}


def _latency(rows: list[dict]) -> dict:
    samples = [value for row in rows for value in row['latencies']]
    return {'samples': len(samples),
            'p50Ms': round(percentile(samples, 0.50), 3),
            'p95Ms': round(percentile(samples, 0.95), 3),
            'p99Ms': round(percentile(samples, 0.99), 3)}


def _matchup_rows(rows: list[dict], matchup: dict) -> dict:
    decided = [row for row in rows if row['v2Win'] is not None]
    seats_a = [row for row in decided if set(row['v2Seats']) == set(TEAM_A_SEATS)]
    seats_b = [row for row in decided if set(row['v2Seats']) == set(TEAM_B_SEATS)]
    blocks: dict[int, dict] = {}
    for row in decided:
        block = blocks.setdefault(row['seed'], {})
        block['A' if set(row['v2Seats']) == set(TEAM_A_SEATS) else 'B'] = row['v2Win']
    b = c = 0
    for block in blocks.values():
        if len(block) < 2 or block['A'] == block['B']:
            continue
        if block['A'] and not block['B']:
            b += 1
        elif block['B'] and not block['A']:
            c += 1
    return {'id': matchup['id'], 'name': matchup['name'],
            'seriesGroup': matchup['seriesGroup'],
            'opponentStrength': matchup['opponentStrength'],
            'teamA': list(matchup['teamA']), 'teamB': list(matchup['teamB']),
            'overall': _rate(decided),
            'bySeat': {'P1P4': _rate(seats_a), 'P2P3': _rate(seats_b)},
            'damage': _damage_summary(decided),
            'mcnemar': mcnemar_exact(b, c),
            'illegalActions': sum(row['illegalActions'] for row in rows),
            'baselineFallbacks': sum(row['baselineFallbacks'] for row in rows),
            'skillDecisions': sum(row['skillDecisions'] for row in rows),
            'ruleErrors': sum(row['ruleErrors'] for row in rows),
            'errors': [error for row in rows for error in row['errors']],
            'latency': _latency(decided),
            'unfinished': sum(1 for row in rows if not row['terminal']),
            'draws': sum(1 for row in rows
                         if row['terminal'] and row['v2Win'] is None),
            'seeds': sorted(blocks)}


def _damage_summary(rows: list[dict]) -> dict:
    """V2 与旧算法在已决局里的平均伤害输出。"""
    if not rows:
        return {'v2': 0.0, 'old': 0.0, 'games': 0}
    v2 = 0.0
    old = 0.0
    for row in rows:
        damage = row.get('damageDealt') or {}
        mine, theirs = (('A', 'B') if set(row['v2Seats']) == set(TEAM_A_SEATS)
                        else ('B', 'A'))
        v2 += float(damage.get(mine) or 0)
        old += float(damage.get(theirs) or 0)
    return {'v2': round(v2 / len(rows), 3), 'old': round(old / len(rows), 3),
            'games': len(rows)}


def _behavior_summary(items: list[dict]) -> dict:
    """跨对局汇总逐回合行为（W24）：按阵营与武将聚合。"""
    result = {}
    for side in ('V2', 'OLD'):
        totals = {key: 0 for key in (
            'turns', 'attacks', 'slashes', 'hits', 'damage', 'dodge', 'peach',
            'nullify', 'skills', 'wine', 'drawn', 'consumed', 'effectiveConsumed',
            'discarded', 'netHand', 'attackOpportunityTurns',
            'attackExecutedTurns', 'killOpportunityTurns', 'kills',
            'focusSwitches', 'attackCardTurns', 'attackCardExecutedTurns')}
        by_character: dict[str, dict] = {}
        for item in items:
            data = (item.get('summary') or {}).get(side) or {}
            for key in totals:
                totals[key] += data.get(key) or 0
            for row in item.get('turns') or []:
                if row.get('side') != side:
                    continue
                bucket = by_character.setdefault(row['character'], {
                    'turns': 0, 'attacks': 0, 'hits': 0, 'damage': 0,
                    'slashes': 0, 'skills': 0, 'consumed': 0})
                bucket['turns'] += 1
                for key in ('attacks', 'slashes', 'hits', 'damage', 'skills',
                            'consumed'):
                    bucket[key] += row.get(key) or 0
        turns = max(1, totals['turns'])
        result[side] = {
            **totals,
            'perTurn': {
                'attacks': round(totals['attacks'] / turns, 3),
                'slashes': round(totals['slashes'] / turns, 3),
                'hits': round(totals['hits'] / turns, 3),
                'damage': round(totals['damage'] / turns, 3),
                'skills': round(totals['skills'] / turns, 3),
                'drawn': round(totals['drawn'] / turns, 3),
                'discarded': round(totals['discarded'] / turns, 3),
            },
            'aur': (round(totals['attackExecutedTurns']
                          / totals['attackOpportunityTurns'], 4)
                    if totals['attackOpportunityTurns'] else None),
            'aurBroad': (round(totals['attackCardExecutedTurns']
                               / totals['attackCardTurns'], 4)
                         if totals['attackCardTurns'] else None),
            'hce': (round(totals['effectiveConsumed'] / totals['consumed'], 4)
                    if totals['consumed'] else None),
            'hitRate': (round(totals['hits'] / totals['attacks'], 4)
                        if totals['attacks'] else None),
            'byCharacter': {name: dict(values, attacks=values['attacks'],
                                       damage=values['damage'])
                            for name, values in sorted(by_character.items())},
        }
    return result


def _group(rows: list[dict], key: str) -> dict:
    buckets: dict[str, list[dict]] = {}
    for row in rows:
        buckets.setdefault(row[key], []).append(row)
    return {name: _rate(values) for name, values in sorted(buckets.items())}


def _worker(task: dict) -> dict:
    adapter = SimulatorAdapter()
    try:
        row = play_evaluation_game(adapter, task['config'], task['lineup'],
                                   task['v2Seats'], task['seed'],
                                   max_steps=task['maxSteps'],
                                   collect_behavior=task.get('behavior', False))
    except Exception as exc:  # noqa: BLE001 - 单局失败不终止整批评估
        row = {'matchup': None, 'lineup': task['lineup'],
               'v2Seats': task['v2Seats'], 'seed': task['seed'],
               'steps': 0, 'terminal': False, 'winnerTeam': None, 'v2Win': None,
               'illegalActions': 0, 'baselineFallbacks': 0, 'v2Decisions': 0,
               'skillDecisions': 0, 'ruleErrors': 0,
               'errors': [f'{type(exc).__name__}:{exc}'], 'latencies': []}
    row['matchup'] = task['matchup']
    row['seriesGroup'] = task['seriesGroup']
    row['opponentStrength'] = task['opponentStrength']
    row['variant'] = task['variant']
    return row


def _run(tasks: list[dict], workers: int) -> list[dict]:
    total = len(tasks)
    results: list[dict] = []
    if workers <= 1:
        for index, task in enumerate(tasks, 1):
            results.append(_worker(task))
            if index % 10 == 0 or index == total:
                print(f'[progress] {index}/{total}', flush=True)
        return results
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for index, row in enumerate(pool.map(_worker, tasks), 1):
            results.append(row)
            if index % 10 == 0 or index == total:
                print(f'[progress] {index}/{total}', flush=True)
    return results


def _tasks(config, matchups, seeds, max_steps, variant, behavior=False):
    tasks = []
    for matchup in matchups:
        lineup = _lineup(matchup)
        for seed in seeds:
            for seats in (TEAM_A_SEATS, TEAM_B_SEATS):
                tasks.append({'config': config, 'lineup': lineup,
                              'v2Seats': list(seats), 'seed': int(seed),
                              'maxSteps': int(max_steps), 'matchup': matchup['id'],
                              'seriesGroup': matchup['seriesGroup'],
                              'opponentStrength': matchup['opponentStrength'],
                              'variant': variant, 'behavior': behavior})
    return tasks


def evaluate(config: dict | None = None, matchups=MATCHUPS,
             seeds=(20261101, 20261102), workers: int = 1,
             max_steps: int = 600, ablations: dict | None = None,
             ablation_matchups=None, ablation_seeds=None,
             behavior: bool = False) -> dict:
    """跑完整评估并返回可序列化报告。

    默认使用规范配置 `default_config()`；`coverage_config()` 只用于快速
    冒烟（迭代上限 2，不能作为强度结论），需要时由调用方显式传入。
    """
    config = default_config() if config is None else config
    rows = _run(_tasks(config, matchups, seeds, max_steps, 'FULL',
                       behavior=behavior), workers)

    matchup_reports = []
    for matchup in matchups:
        subset = [row for row in rows if row['matchup'] == matchup['id']]
        matchup_reports.append(_matchup_rows(subset, matchup))
    adjusted = holm_bonferroni([report['mcnemar']['pValue']
                                for report in matchup_reports])
    for report, value in zip(matchup_reports, adjusted):
        report['mcnemar']['holmAdjustedP'] = value

    decided = [row for row in rows if row['v2Win'] is not None]
    overall = _rate(decided)
    blocks: dict[tuple[str, int], list[int]] = {}
    for row in decided:
        blocks.setdefault((row['matchup'], row['seed']), []).append(int(row['v2Win']))
    overall['pairedBootstrap'] = paired_bootstrap(list(blocks.values()))
    overall['unfinished'] = sum(1 for row in rows if not row['terminal'])
    overall['draws'] = sum(1 for row in rows
                           if row['terminal'] and row['v2Win'] is None)
    overall['errorGames'] = sum(1 for row in rows if row['errors'])
    overall['illegalActionRate'] = (
        sum(row['illegalActions'] for row in rows) / len(rows) if rows else 0.0)
    overall['baselineFallbackRate'] = (
        sum(row['baselineFallbacks'] for row in rows) / len(rows) if rows else 0.0)
    skill_games = sum(1 for row in decided if row['skillDecisions'] > 0
                      and row['illegalActions'] == 0)
    overall['keySkillScenarioPassRate'] = (skill_games / len(decided)
                                           if decided else 0.0)
    overall['damage'] = _damage_summary(decided)
    if behavior:
        overall['behavior'] = _behavior_summary(
            [row['behavior'] for row in rows if row.get('behavior')])

    report = {
        'schemaVersion': SCHEMA,
        'configHash': config_hash(config),
        'seeds': list(seeds),
        'maxSteps': int(max_steps),
        'matchups': matchup_reports,
        'overall': overall,
        'groups': {
            'bySeries': _group(decided, 'seriesGroup'),
            'bySeat': {'P1P4': _rate([row for row in decided
                                      if set(row['v2Seats']) == set(TEAM_A_SEATS)]),
                       'P2P3': _rate([row for row in decided
                                      if set(row['v2Seats']) == set(TEAM_B_SEATS)])},
            'byOpponentStrength': _group(decided, 'opponentStrength'),
        },
        'latency': _latency(decided),
        'sampleSize': required_sample_size(overall['rate'] or 0.5),
        'ablation': {},
        'games': [{key: row.get(key) for key in
                   ('matchup', 'seed', 'v2Seats', 'steps', 'terminal',
                    'winnerTeam', 'v2Win', 'damageDealt', 'illegalActions',
                    'baselineFallbacks', 'v2Decisions', 'skillDecisions',
                    'ruleErrors', 'errors')}
                  for row in rows],
    }
    if ablations:
        chosen = ablation_matchups or matchups
        chosen_seeds = ablation_seeds or seeds
        chosen_ids = {matchup['id'] for matchup in chosen}
        chosen_seed_set = set(chosen_seeds)
        # 消融必须与同一批对局对照：只统计相同 matchups 与 seeds 的完整版本。
        base_rows = [row for row in decided
                     if row['matchup'] in chosen_ids
                     and row['seed'] in chosen_seed_set]
        base = _rate(base_rows)
        report['ablation']['FULL'] = dict(base)
        for name, overrides in ablations.items():
            ablated = apply_overrides(config, overrides)
            ablated_rows = _run(
                _tasks(ablated, chosen, chosen_seeds, max_steps, name), workers)
            decided_variant = [row for row in ablated_rows
                               if row['v2Win'] is not None]
            summary = _rate(decided_variant)
            summary['unfinished'] = len(ablated_rows) - len(decided_variant)
            summary['illegalActions'] = sum(row['illegalActions']
                                            for row in ablated_rows)
            summary['ruleErrors'] = sum(row['ruleErrors'] for row in ablated_rows)
            summary['deltaVsFull'] = (
                None if summary['rate'] is None or base['rate'] is None
                else summary['rate'] - base['rate'])
            summary['latency'] = _latency(decided_variant)
            report['ablation'][name] = summary
            report.setdefault('ablationGames', []).extend(
                {key: row.get(key) for key in
                 ('matchup', 'seed', 'v2Seats', 'steps', 'terminal',
                  'winnerTeam', 'v2Win', 'illegalActions',
                  'baselineFallbacks', 'v2Decisions', 'skillDecisions',
                  'ruleErrors', 'errors')}
                for row in ablated_rows)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='W20 10 组 Matchup 评估')
    parser.add_argument('--seeds', type=int, default=2)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--max-steps', type=int, default=1500)
    parser.add_argument('--ablation', action='store_true')
    parser.add_argument('--ablation-seeds', type=int, default=1)
    parser.add_argument('--ablation-matchups', type=int, default=len(MATCHUPS))
    parser.add_argument('--coverage-config', action='store_true',
                        help='使用覆盖验证用的轻量配置（快速冒烟，不作为强度结论）')
    parser.add_argument('--behavior', action='store_true',
                        help='W24：额外输出逐回合行为统计（不改变对局）')
    parser.add_argument('--output', type=Path,
                        default=Path('文档资料/2v2纯算法规范_20261111/baseline/W20_evaluation.json'))
    args = parser.parse_args(argv)
    seeds = tuple(20261101 + index for index in range(args.seeds))
    ablation_seeds = tuple(20261101 + index for index in range(args.ablation_seeds))
    report = evaluate(config=coverage_config() if args.coverage_config else None,
                      seeds=seeds, workers=args.workers,
                      max_steps=args.max_steps,
                      ablations=ABLATIONS if args.ablation else None,
                      ablation_matchups=MATCHUPS[:args.ablation_matchups],
                      ablation_seeds=ablation_seeds,
                      behavior=args.behavior)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                           encoding='utf-8')
    overall = report['overall']
    print(json.dumps({'games': overall['games'], 'wins': overall['wins'],
                      'rate': overall['rate'],
                      'wilson': overall['wilson'],
                      'p95Ms': report['latency']['p95Ms'],
                      'p99Ms': report['latency']['p99Ms'],
                      'output': str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
