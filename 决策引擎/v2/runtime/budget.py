"""W17 实时预算：Anytime 搜索的时间核算与状态转移耗时估计。

规范 15.2 / 15.3：

- 预算来自 `runtime` 段（普通 200ms、复杂 500ms），是工程目标，不是硬实时保证；
- 单次状态转移不可中断，因此先测量转移耗时，保留尾部预算；
- 剩余预算不足以再容纳一次已测量过的转移时停止扩展，返回此前已验证的动作；
- 本模块只做时间核算，不产生动作，也不读取任何隐藏信息。

`SearchBudget` 同时记录两类样本：

- transition：一次“选行动者 + 决策者合法动作枚举 + 执行”的耗时，用于判断
  还能否安全开始下一次深入；
- iteration：一次完整根迭代（含 Rollout）的耗时，用于决定是否启动下一次迭代。

样本为空时不阻止第一次迭代（没有任何测量就没有依据保守），之后按 P99 估计。
"""
from __future__ import annotations

import math
import os
from time import perf_counter

DEFAULT_RESERVE_RATIO = 0.15
MIN_RESERVE_MS = 2.0
MIN_STEP_MS = 1.0
# W25 性能剖析开关：默认关闭，关闭时 `tick` 不产生任何计时开销，
# 生产配置的决策行为与关闭前完全一致。
PROFILE = os.environ.get('SGS_V2_PROFILE') == '1'


def _p99(samples: list[float]) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, int(math.ceil(0.99 * len(ordered))) - 1))
    return ordered[index]


class SearchBudget:
    """一次决策的时间窗口。`started` 以 `perf_counter()` 秒为单位。"""

    def __init__(self, budget_ms: float, reserve_ratio: float = DEFAULT_RESERVE_RATIO):
        self.budget_ms = float(budget_ms)
        self.reserve_ms = max(MIN_RESERVE_MS, self.budget_ms * float(reserve_ratio))
        self.started = perf_counter()
        self.deadline = self.started + self.budget_ms / 1000.0
        self.work_deadline = self.started + max(
            self.budget_ms - self.reserve_ms, 0.0) / 1000.0
        self.transitions: list[float] = []
        self.iterations: list[float] = []
        self.cut_off_reason: str | None = None
        self.profile_ms: dict[str, float] = {}

    # ------------------------------------------------------------- profiling
    def tick(self, phase: str, started: float) -> None:
        """累计某个阶段的耗时（仅在 SGS_V2_PROFILE=1 时生效）。"""
        if not PROFILE:
            return
        self.profile_ms[phase] = (self.profile_ms.get(phase, 0.0)
                                  + (perf_counter() - started) * 1000.0)

    # ------------------------------------------------------------------ time
    def remaining_ms(self, now: float | None = None) -> float:
        current = perf_counter() if now is None else now
        return max(0.0, (self.deadline - current) * 1000.0)

    def work_remaining_ms(self, now: float | None = None) -> float:
        current = perf_counter() if now is None else now
        return max(0.0, (self.work_deadline - current) * 1000.0)

    def expired(self, now: float | None = None) -> bool:
        """工作窗口是否已用尽（仍保留尾部预算用于选动作与校验）。"""
        current = perf_counter() if now is None else now
        return current >= self.work_deadline

    def elapsed_ms(self, now: float | None = None) -> float:
        current = perf_counter() if now is None else now
        return (current - self.started) * 1000.0

    # ------------------------------------------------------------- estimates
    def record_transition(self, duration_ms: float) -> None:
        self.transitions.append(max(0.0, float(duration_ms)))

    def record_iteration(self, duration_ms: float) -> None:
        self.iterations.append(max(0.0, float(duration_ms)))

    @property
    def p99_transition_ms(self) -> float:
        return round(_p99(self.transitions), 3)

    @property
    def p99_iteration_ms(self) -> float:
        return round(_p99(self.iterations), 3)

    def can_start_next(self, now: float | None = None) -> bool:
        """是否还能安全启动下一次迭代。

        没有任何测量时允许启动；有测量后要求工作窗口剩余时间覆盖一次
        P99 迭代耗时，否则停止扩展，把剩余预算留给动作解析与日志。
        """
        if self.expired(now):
            self.cut_off_reason = 'WORK_DEADLINE'
            return False
        estimate = self.p99_iteration_ms
        if not self.iterations:
            estimate = 0.0
        if estimate > 0.0 and self.work_remaining_ms(now) < max(estimate, MIN_STEP_MS):
            self.cut_off_reason = 'INSUFFICIENT_BUDGET_FOR_ITERATION'
            return False
        return True

    def to_dict(self) -> dict:
        return {
            'budgetMs': round(self.budget_ms, 3),
            'reserveMs': round(self.reserve_ms, 3),
            'elapsedMs': round(self.elapsed_ms(), 3),
            'remainingMs': round(self.remaining_ms(), 3),
            'p99TransitionMs': self.p99_transition_ms,
            'p99IterationMs': self.p99_iteration_ms,
            'transitionSamples': len(self.transitions),
            'iterationSamples': len(self.iterations),
            'cutOffReason': self.cut_off_reason,
            'profileMs': ({key: round(value, 3)
                           for key, value in sorted(self.profile_ms.items())}
                          if PROFILE else {}),
        }
