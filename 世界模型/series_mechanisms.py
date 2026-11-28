"""Pure rule primitives confirmed by the user's five mechanism screenshots."""
from dataclasses import dataclass
from .core import RuleError


def nonnegative(value):
    if type(value) is not int or value < 0:
        raise RuleError('Expected a nonnegative integer')
    return value


def resolve_zhulu(ranks):
    """Ranks must already include applicable pindian modifiers; no invented cap."""
    if not isinstance(ranks, dict) or len(ranks) < 2 or any(type(v) is not int or v < 1 for v in ranks.values()):
        raise RuleError('Zhulu requires at least two participants with numeric ranks')
    highest = max(ranks.values())
    top = [p for p, rank in ranks.items() if rank == highest]
    winner = top[0] if len(top) == 1 else None
    return {'winner': winner, 'non_winners': [p for p in ranks if p != winner],
            'unique_highest': winner is not None}


def strong_attack_plan(options, strong_id, delete_id):
    options = list(options)
    if len(options) != len(set(options)) or strong_id not in options:
        raise RuleError('Invalid strong-attack option set')
    if len(options) <= 2:
        raise RuleError('Strong attack unavailable with only one other option')
    if delete_id == strong_id or delete_id not in options:
        raise RuleError('Must delete an existing non-strong option')
    return {'execution_order': [strong_id] + [x for x in options if x != strong_id],
            'delete_after_resolution': delete_id,
            'remaining_options': [x for x in options if x != delete_id]}


def fenwu_limit(damage_dealt, damage_received):
    return min(5, nonnegative(damage_dealt) + nonnegative(damage_received) + 1)


def fenwu_available(used, damage_dealt, damage_received):
    return nonnegative(used) < fenwu_limit(damage_dealt, damage_received)


@dataclass(frozen=True)
class WillState:
    mode: str = 'XI'
    shifts: int = 0

    def shift(self, *, unlimited=False):
        if self.mode not in ('XI', 'JIN') or nonnegative(self.shifts) >= 1 and not unlimited:
            raise RuleError('Will-shift limit exhausted or invalid state')
        return WillState('JIN' if self.mode == 'XI' else 'XI', self.shifts + 1)


@dataclass(frozen=True)
class GrowthState:
    uses: int = 0
    advancement_ready: bool = False

    def advance(self):
        return GrowthState(nonnegative(self.uses), True)

    def activate(self, maximum):
        nonnegative(self.uses)
        maximum = nonnegative(maximum)
        if self.uses >= maximum:
            raise RuleError('Growth skill match limit exhausted')
        if self.uses > 0 and not self.advancement_ready:
            raise RuleError('Another growth use requires advancement')
        return GrowthState(self.uses + 1, False)
