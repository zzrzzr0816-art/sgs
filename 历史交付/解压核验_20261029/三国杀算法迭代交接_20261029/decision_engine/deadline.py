"""One evidence-anchored monotonic deadline, including input and confirmation."""
from dataclasses import dataclass

from screen_bridge.pipeline_contracts import Frame, MAX_ACTION_NS


class DeadlineExpired(RuntimeError):
    pass


@dataclass(frozen=True, slots=True, kw_only=True)
class WindowDeadline:
    first_seen_ns: int
    deadline_ns: int
    execution_reserve_ns: int

    def __post_init__(self):
        if any(type(v) is not int or v < 0 for v in
               (self.first_seen_ns, self.deadline_ns, self.execution_reserve_ns)):
            raise ValueError('deadline values must be nonnegative integer nanoseconds')
        duration = self.deadline_ns - self.first_seen_ns
        if not 0 < duration <= MAX_ACTION_NS:
            raise ValueError('window budget must be >0 and <=10 seconds')
        if not 0 < self.execution_reserve_ns < duration:
            raise ValueError('reserve must leave time for planning and execution')

    @classmethod
    def from_frame(cls, first_window_frame: Frame, *, execution_reserve_ns: int,
                   budget_ns: int = MAX_ACTION_NS):
        if first_window_frame.time_domain != 'MONOTONIC':
            raise ValueError('VIDEO_PTS is not a monotonic execution clock')
        return cls(first_seen_ns=first_window_frame.time_ns,
                   deadline_ns=first_window_frame.time_ns + budget_ns,
                   execution_reserve_ns=execution_reserve_ns)

    @property
    def planning_deadline_ns(self):
        return self.deadline_ns - self.execution_reserve_ns

    def remaining_ns(self, now_ns: int, *, planning: bool = True):
        if type(now_ns) is not int or now_ns < self.first_seen_ns:
            raise ValueError('clock precedes first window evidence')
        end = self.planning_deadline_ns if planning else self.deadline_ns
        return max(0, end - now_ns)

    def check(self, now_ns: int, *, planning: bool = True):
        if self.remaining_ns(now_ns, planning=planning) == 0:
            raise DeadlineExpired('PLANNING_DEADLINE' if planning else 'ACTION_DEADLINE')
