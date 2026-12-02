"""世界绑定与阶段完整性审计（实机 2v2 验收用）。

记录每帧的“世界是否绑定/约束是否可信/阶段与回合/目标提示/对账待办”，
并检测**阶段跳过**（同一回合内 PREPARE→JUDGE→DRAW→PLAY→DISCARD→FINISH
的顺序不允许跳段）。输出可序列化快照，供 latest.json 与验收脚本使用。

设计上只读帧摘要，不做识别，也不改引擎；worker 每帧喂一次即可。
"""
from __future__ import annotations

import time

PHASE_ORDER = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
_SCHEMA = 'sgs-binding-audit/1'


def _norm_phase(value):
    if not value:
        return None
    text = str(value).upper()
    for phase in PHASE_ORDER:
        if phase in text:
            return phase
    return None


class BindingAudit:
    def __init__(self):
        self.frames = 0
        self.bound_frames = 0
        self.started_at = time.time()
        self.turns: dict[int, dict] = {}
        self.skipped: list[dict] = []
        self.target_hints = 0
        self.target_hints_frames = 0
        self.reconcile_pending = 0
        self.shadow_seen = False
        self.last_turn = None
        self.last_phase = None
        self.last_reason = ''
        self._actor = None
        self._turn_counter = 0
        self._first_bound_frame = None
        self._bound_after = 0

    def observe(self, *, turn=None, phase=None, world_bound=False,
                constraints_ok=True, stage=None, target_hints=0,
                reconcile_pending=0, shadow=False, reason='', actor=None,
                engine_phases=(), engine_previous=()):
        """喂入一帧摘要；turn/phase 为 None 表示当前帧不可判定（保留缺口）。"""
        self.frames += 1
        if world_bound and constraints_ok:
            self.bound_frames += 1
            if self._first_bound_frame is None:
                self._first_bound_frame = self.frames - 1
            self._bound_after += 1
        if shadow:
            self.shadow_seen = True
        hints = int(target_hints or 0)
        if hints:
            self.target_hints += hints
            self.target_hints_frames += 1
        self.reconcile_pending += int(reconcile_pending or 0)
        if reason:
            self.last_reason = str(reason)
        try:
            turn_no = None if turn is None else str(turn)
        except (TypeError, ValueError):
            turn_no = None
        # 用“行动者切换”切分回合：识别层给的 round 可能缺失/滞后，
        # 但一名角色开始行动是可靠的回合边界。
        if actor is not None:
            actor_key = str(actor)
            previous_key = self._actor
            if (previous_key is not None and previous_key != actor_key
                    and self.last_turn is not None
                    and self.last_turn in self.turns):
                row = self.turns[self.last_turn]
                # 上一名角色的回合已经结束：规则上 DISCARD/FINISH 必然经过，
                # 即使识别没看到（弃牌/结束无可见横幅）也由引擎补记。
                for derived in tuple(engine_previous or ()) + ('DISCARD',
                                                               'FINISH'):
                    derived_phase = _norm_phase(derived)
                    if (derived_phase and derived_phase
                            not in row.setdefault('engine_phases', [])):
                        row['engine_phases'].append(derived_phase)
            if self._actor is None:
                self._turn_counter = max(1, self._turn_counter)
            elif actor_key != self._actor:
                self._turn_counter += 1
            self._actor = actor_key
            turn_no = self._turn_counter
        phase_no = _norm_phase(phase)
        if phase_no is None:
            return
        if turn_no is None:
            # 回合未知时用上一帧回合延续，避免把同一回合拆成多段。
            turn_no = self.last_turn if self.last_turn is not None else '1'
        if self.last_turn is not None and turn_no != self.last_turn:
            self._finish_turn(self.last_turn, stage)
            self.last_phase = None
        row = self.turns.setdefault(turn_no, {'phases': [], 'stage': stage,
                                              'engine_phases': [],
                                              'started_at_frame': self.frames,
                                              'started_at': round(time.time(), 3)})
        for derived in engine_phases or ():
            derived_phase = _norm_phase(derived)
            if derived_phase and derived_phase not in row['engine_phases']:
                row['engine_phases'].append(derived_phase)
        if phase_no not in row['phases']:
            row['phases'].append(phase_no)
        if self.last_phase and phase_no != self.last_phase:
            prev = PHASE_ORDER.index(self.last_phase)
            current = PHASE_ORDER.index(phase_no)
            if current > prev + 1:
                missing = list(PHASE_ORDER[prev + 1:current])
                self.skipped.append({'turn': turn_no, 'from': self.last_phase,
                                     'to': phase_no, 'missing': missing,
                                     'stage': stage,
                                     'at': round(time.time(), 3)})
        self.last_turn = turn_no
        self.last_phase = phase_no

    def _finish_turn(self, turn_no, stage=None):
        row = self.turns.get(turn_no)
        if not row:
            return
        row['complete'] = row['phases'] == list(PHASE_ORDER)
        row['missing'] = [phase for phase in PHASE_ORDER
                          if phase not in row['phases']]
        row['finished_at'] = round(time.time(), 3)

    def finish(self):
        if self.last_turn is not None:
            self._finish_turn(self.last_turn)

    def snapshot(self):
        turns = {}
        for turn_no, row in self.turns.items():
            phases = list(row['phases'])
            engine = list(row.get('engine_phases') or [])
            complete = set(phases) | set(engine) == set(PHASE_ORDER)
            turns[str(turn_no)] = {
                'phases': phases,
                'engine_phases': engine,
                'started_at_frame': row.get('started_at_frame'),
                'complete': complete,
                'missing': [phase for phase in PHASE_ORDER
                            if phase not in phases
                            and phase not in engine]}
        complete = sum(1 for row in turns.values() if row['complete'])
        return {
            'schema': _SCHEMA,
            'frames': self.frames,
            'bound_frames': self.bound_frames,
            'bound_ratio': round(self.bound_frames / self.frames, 4)
            if self.frames else 0.0,
            'first_bound_frame': self._first_bound_frame,
            'bound_ratio_steady': (round(
                self._bound_after / (self.frames - self._first_bound_frame), 4)
                if self._first_bound_frame is not None
                and self.frames > self._first_bound_frame else 0.0),
            'turns': turns,
            'turns_complete': complete,
            'turns_total': len(self.turns),
            'skipped_phases': list(self.skipped[-20:]),
            'target_hints': self.target_hints,
            'target_hint_frames': self.target_hints_frames,
            'reconcile_pending': self.reconcile_pending,
            'shadow_seen': self.shadow_seen,
            'last_reason': self.last_reason,
            'elapsed_s': round(time.time() - self.started_at, 1),
        }

    def to_dict(self):
        return self.snapshot()
