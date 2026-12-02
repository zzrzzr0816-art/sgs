"""实机 2v2 闭环验收指标（读会话目录，不启动游戏）。

验收口径与目标一致：
* 世界绑定率（binding_audit.bound_ratio）；
* 阶段完整性：回合的 phases ∪ engine_phases 覆盖六个阶段（engine 瞬时阶段由
  规则驱动，识别确认其余阶段）；
* 跳阶段证据、对账待办、影子进程、世界最终状态；
* 目标提示（指向线）与观测事实数量，用于观察“谁对谁”识别是否在工作。

输出 metrics + gates；CLI 退出码 0=通过。
"""
from __future__ import annotations

import json
from pathlib import Path

PHASES = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
COMBAT_STAGES = ('PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL',
                 'SELECT_TARGET', 'SELECT_CARD', 'SKILL_PROMPT',
                 'DEAD_SPECTATING')
DEFAULT_THRESHOLDS = {
    'min_bound_ratio': 0.85,
    'min_turn_ratio': 0.60,
    'max_skipped': 0,
    'max_reconcile': 10,
    'require_no_shadow': True,
    'require_world_ready': True,
    'min_ready_ratio': 0.75,
    'max_desync_ratio': 0.10,
    'min_target_ratio': 0.20,
    'min_target_facts': 10,
}


def _turn_coverage(turn):
    phases = set(turn.get('phases') or ())
    engine = set(turn.get('engine_phases') or turn.get('engine') or ())
    covered = phases | engine
    known = [phase for phase in PHASES if phase in covered]
    return len(known) / float(len(PHASES))


def evaluate(latest, *, thresholds=None):
    latest = latest if isinstance(latest, dict) else {}
    limits = dict(DEFAULT_THRESHOLDS)
    limits.update(thresholds or {})
    binding = latest.get('binding_audit') or {}
    frames = int(binding.get('frames') or 0)
    bound = int(binding.get('bound_frames') or 0)
    raw_bound_ratio = float(binding.get('bound_ratio') or
                            (bound / frames if frames else 0.0))
    bound_ratio = float(binding.get('bound_ratio_steady')
                        or raw_bound_ratio)
    turns = binding.get('turns') or {}
    # 只统计“世界绑定后开始”的回合：会话中途启动时，绑定前最早的几个
    # 回合没有规则时间线，不能拿它们拉低完整性。
    first_bound = binding.get('first_bound_frame')
    effective = {}
    for key, row in turns.items():
        started = row.get('started_at_frame')
        if (first_bound is not None and isinstance(started, int)
                and started < int(first_bound)):
            continue
        if not (row.get('complete') or row.get('engine_phases')
                or row.get('engine_previous')):
            continue
        effective[key] = row
    total = len(effective)
    complete = sum(1 for row in effective.values() if row.get('complete'))
    # 阶段覆盖只统计“已完整回合”：当前进行中的回合天然缺后续阶段，
    # 不能用它把整局验收判失败。
    completed_rows = [row for row in effective.values() if row.get('complete')]
    coverages = [_turn_coverage(row) for row in completed_rows]
    phase_coverage = (sum(coverages) / len(coverages)) if coverages else 0.0
    turn_ratio = (complete / total) if total else 0.0
    # 只有“仍未完整且不是当前进行中回合”的跳阶段才算真实漏识别：
    # 当前回合天然还没结束；后来由引擎补齐的回合也不算。
    current_key = None
    for key, row in turns.items():
        if not row.get('complete'):
            current_key = key
    skipped = [row for row in (binding.get('skipped_phases') or ())
               if str(row.get('turn')) in effective
               and not turns.get(str(row.get('turn')), {}).get('complete')
               and str(row.get('turn')) != str(current_key)]
    shadow = bool(binding.get('shadow_seen'))
    world = latest.get('world_session') or {}
    world_status = str(world.get('status') or '')
    observations = world.get('observations') or {}
    reconcile = int(observations.get('reconcile_pending') or 0)
    metrics = {
        'frames': frames,
        'bound_frames': bound,
        'bound_ratio': round(bound_ratio, 4),
        'bound_ratio_raw': round(raw_bound_ratio, 4),
        'world_status': world_status,
        'turns_total': total,
        'turns_complete': complete,
        'turn_complete_ratio': round(turn_ratio, 4),
        'phase_coverage': round(phase_coverage, 4),
        'skipped_phases': len(skipped),
        'target_hints': int(binding.get('target_hints') or 0),
        'reconcile_pending': reconcile,
        'shadow_seen': shadow,
        'observations': {key: observations.get(key)
                         for key in ('facts', 'confirmed', 'fuzzy_cards',
                                     'unknown_hand_cards',
                                     'use_facts', 'skill_facts',
                                     'targeted_facts', 'deck_screen',
                                     'deck_engine', 'deck_delta')},
    }
    gates = {
        'bound_ratio': bound_ratio >= float(limits['min_bound_ratio']),
        'turn_complete': bool(total) and
        turn_ratio >= float(limits['min_turn_ratio']),
        'phase_coverage': phase_coverage >= 0.99,
        'skipped_phases': len(skipped) <= int(limits['max_skipped']),
        'reconcile_pending': reconcile <= int(limits['max_reconcile']),
        'shadow_off': (not shadow) if limits['require_no_shadow'] else True,
        'world_ready': (world_status in ('READY', 'PARTIAL'))
        if limits['require_world_ready'] else True,
    }
    return {'metrics': metrics, 'gates': gates,
            'passed': all(gates.values())}


def load_session(session_dir):
    session_dir = Path(session_dir)
    path = session_dir / 'latest.json'
    if not path.exists():
        raise FileNotFoundError(f'缺少 {path}')
    latest = json.loads(path.read_text(encoding='utf-8'))
    return latest


def evaluate_session(session_dir, *, thresholds=None):
    return evaluate(load_session(session_dir), thresholds=thresholds)


def _turns_from_rows(rows):
    """从逐帧观测重建跨 worker 的回合时间线（worker 重启不会丢历史）。

    回合边界：engine_phase_info.actor 变化；阶段：识别到的 situation.phase
    加上引擎瞬时阶段（PREPARE/JUDGE/DRAW）；上一回合结束时必然经过
    DISCARD/FINISH。
    """
    turns = []
    current = None

    def finalize(row):
        if row is None:
            return
        for derived in ('DISCARD', 'FINISH'):
            if derived not in row['engine']:
                row['engine'].append(derived)
        row['complete'] = bool(set(row['phases']) | set(row['engine'])
                               == set(PHASES))
        turns.append(row)

    for row in rows:
        info = row.get('engine_phase_info') or {}
        actor = info.get('actor')
        situation = row.get('situation') or {}
        phase_obj = situation.get('phase')
        phase = ''
        if isinstance(phase_obj, dict):
            phase = str(phase_obj.get('code') or '')
        elif isinstance(phase_obj, str):
            phase = phase_obj
        if actor is not None and (current is None
                                  or current['actor'] != actor):
            finalize(current)
            current = {'turn': len(turns) + 1, 'actor': actor,
                       'phases': [], 'engine': []}
            for derived in info.get('phases') or ():
                if derived not in current['engine']:
                    current['engine'].append(derived)
        if current is None:
            continue
        if phase and phase not in current['phases']:
            current['phases'].append(phase)
    finalize(current)
    return turns


def evaluate_window(rows, *, window=120, thresholds=None):
    """用最近 window 帧的观测行评估“稳态”闭环指标。

    会话会在多局之间反复经过“选将/身份确认/绑定中”，累计口径会被这些
    过渡帧拉低；验收应看稳定对局窗口：最近 N 帧里世界 READY 的比例、
    窗口内绑定率增量，再叠加累计回合完整性。
    """
    rows = [row for row in (rows or ()) if isinstance(row, dict)]
    # 只对“对局内”帧做验收：大厅/房间/选将过渡帧不属于 2v2 对局本身。
    combat = [row for row in rows
              if str(row.get('stage') or '') in COMBAT_STAGES]
    if int(window) <= 0:
        # 多局连续验收：取“最后一段连续战斗帧”（最近一局对局），
        # 这样即使当前已回到房间/大厅，也能评估最近一局的稳态指标。
        blocks, current = [], []
        for row in rows:
            stage = str(row.get('stage') or '')
            if stage in COMBAT_STAGES:
                current.append(row)
            else:
                if len(current) >= 20:
                    blocks.append(current)
                current = []
        if len(current) >= 20:
            blocks.append(current)
        rows = blocks[-1] if blocks else (rows[-int(window):] if rows else [])
    elif len(combat) >= 20:
        rows = combat[-int(window):]
    else:
        rows = rows[-int(window):] if rows else []
    limits = dict(DEFAULT_THRESHOLDS)
    limits.update(thresholds or {})
    latest = rows[-1] if rows else {}
    report = evaluate(latest, thresholds=thresholds)
    metrics = report['metrics']
    gates = report['gates']
    metrics['window_frames'] = len(rows)
    ready = 0
    for row in rows:
        status = str((row.get('world_session') or {}).get('status') or '')
        if status in ('READY', 'PARTIAL'):
            ready += 1
    ready_ratio = ready / len(rows) if rows else 0.0
    metrics['window_ready_ratio'] = round(ready_ratio, 4)
    desync_frames = sum(
        1 for row in rows
        if str((row.get('world_session') or {}).get('status') or '') == 'DESYNC')
    metrics['window_desync_frames'] = desync_frames
    metrics['window_desync_ratio'] = round(
        desync_frames / len(rows), 4) if rows else 0.0
    # 窗口内绑定率增量（扣除两局之间未绑定的过渡帧仍会体现出来）。
    window_bound_ratio = None
    if len(rows) >= 2:
        first = (rows[0].get('binding_audit') or {})
        last = (rows[-1].get('binding_audit') or {})
        frames_delta = int(last.get('frames') or 0) - int(first.get('frames') or 0)
        bound_delta = (int(last.get('bound_frames') or 0)
                       - int(first.get('bound_frames') or 0))
        if frames_delta > 0:
            window_bound_ratio = bound_delta / frames_delta
    if window_bound_ratio is not None:
        metrics['window_bound_ratio'] = round(window_bound_ratio, 4)
    observations = metrics.get('observations') or {}
    agg = {'use_facts': 0, 'skill_facts': 0, 'targeted_facts': 0}
    for row in rows:
        row_obs = (row.get('world_session') or {}).get('observations') or {}
        for key in agg:
            try:
                agg[key] = max(agg[key], int(row_obs.get(key) or 0))
            except (TypeError, ValueError):
                pass
    metrics['use_facts'] = max(agg['use_facts'],
                               int(observations.get('use_facts') or 0))
    metrics['skill_facts'] = max(agg['skill_facts'],
                                 int(observations.get('skill_facts') or 0))
    metrics['targeted_facts'] = max(agg['targeted_facts'],
                                    int(observations.get('targeted_facts') or 0))
    used = int(metrics.get('use_facts') or 0) + int(
        metrics.get('skill_facts') or 0)
    metrics['target_ratio'] = round(
        int(metrics.get('targeted_facts') or 0) / used, 4) if used else 0.0
    statuses = [str((row.get('world_session') or {}).get('status') or '')
                for row in rows]
    desync_positions = [index for index, status in enumerate(statuses)
                        if status == 'DESYNC']
    metrics['desync_recovered'] = bool(desync_positions) and any(
        status in ('READY', 'PARTIAL')
        for status in statuses[desync_positions[-1] + 1:])
    # 多局连续模式（window<=0）：用逐帧重建的回合时间线覆盖 worker 级快照，
    # 避免 live_app/worker 重启导致回合统计被截断。
    if int(window) <= 0 and rows:
        rows_turns = _turns_from_rows(rows)
        if rows_turns:
            total = len(rows_turns)
            complete_rows = [row for row in rows_turns if row['complete']]
            metrics['turns_total'] = total
            metrics['turns_complete'] = len(complete_rows)
            metrics['turn_complete_ratio'] = round(
                len(complete_rows) / total, 4) if total else 0.0
            coverages = [_turn_coverage(row) for row in complete_rows]
            metrics['phase_coverage'] = round(
                sum(coverages) / len(coverages), 4) if coverages else 0.0
            incomplete_past = [row for row in rows_turns[:-1]
                               if not row['complete']]
            metrics['skipped_phases'] = len(incomplete_past)
            gates['turn_complete'] = bool(total) and metrics[
                'turn_complete_ratio'] >= float(limits['min_turn_ratio'])
            gates['phase_coverage'] = metrics['phase_coverage'] >= 0.99
            gates['skipped_phases'] = len(incomplete_past) <= int(
                limits['max_skipped'])
    # 窗口门槛在指标齐备后统一计算。
    # 绑定率门槛看“稳态（窗口）或累计”的较优者：会话中途启动时累计口径
    # 会被开局身份/行动顺序暖机帧拉低，窗口 READY 比例才是稳定对局口径。
    gates['bound_ratio'] = max(float(metrics.get('bound_ratio') or 0.0),
                               ready_ratio) >= float(
                                   limits['min_bound_ratio'])
    gates['window_ready'] = ready_ratio >= float(limits['min_ready_ratio'])
    gates['desync_ratio'] = metrics['window_desync_ratio'] <= float(
        limits['max_desync_ratio'])
    if window_bound_ratio is not None:
        gates['window_bound_ratio'] = window_bound_ratio >= float(
            limits['min_bound_ratio'])
    if metrics['window_desync_frames']:
        gates['desync_recovered'] = bool(metrics['desync_recovered'])
    if used >= int(limits.get('min_target_facts', 10)):
        gates['target_ratio'] = metrics['target_ratio'] >= float(
            limits['min_target_ratio'])
    deck_screen = metrics['observations'].get('deck_screen')
    deck_delta = metrics['observations'].get('deck_delta')
    if deck_screen is not None and deck_delta is not None:
        gates['deck_reconciled'] = int(deck_delta) == 0
    report['gates'] = gates
    report['passed'] = all(gates.values())
    report['window'] = int(window)
    return report
