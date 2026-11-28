"""Simulation-only backend protocol. No native input implementation."""
from dataclasses import dataclass
from typing import Protocol
from .touch_points import TouchPoint


@dataclass(frozen=True, kw_only=True)
class InputReceipt:
    execution_id: str
    step_index: int
    object_id: str
    frame_id: str
    sent_ns: int
    acknowledged_ns: int
    accepted: bool
    simulated: bool


class InputBackend(Protocol):
    def send(self, *, execution_id: str, step_index: int,
             point: TouchPoint) -> InputReceipt: ...


class DryRunBackend:
    def __init__(self, clock):
        self.clock = clock
        self.receipts = []

    def send(self, *, execution_id, step_index, point):
        now = self.clock()
        receipt = InputReceipt(execution_id=execution_id, step_index=step_index,
            object_id=point.object_id, frame_id=point.frame_id, sent_ns=now,
            acknowledged_ns=now, accepted=True, simulated=True)
        self.receipts.append(receipt)
        return receipt
