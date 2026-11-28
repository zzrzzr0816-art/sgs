"""对局行为统计 V0.1：随日志自动产出（只读，不参与决策）。

设计：
- 由驱动层在每次 `world.step` 之后调用 `observe()`，增量读取新增事件；
- 只使用事件与公开状态，不读取隐藏手牌；
- 输出字段与 `临时文件/behavior_v01/metrics.csv` 同名，便于离线/在线共用一套口径。

口径限制（与 V0.1 文档一致）：
- 手牌转化率的分母是「自己使用 + 自己响应」的牌数，分子是能对应到
  DAMAGE/RECOVER/EQUIP/DRAW 的用牌，加上所有闪/无懈响应；
- P2「拆敌方装备」按顺手牵羊目标统计，无法区分手牌与装备；
- P3/P7/P8/N4/N6 需要技能或区域信息，素将局恒为 0。
"""
from __future__ import annotations

SLASHES = frozenset({'杀', '火杀', '雷杀'})
RESCUE = frozenset({'桃', '酒'})
DELAY = frozenset({'乐不思蜀', '兵粮寸断'})
EFFECT_EVENTS = frozenset({'DAMAGE', 'RECOVER', 'EQUIP', 'DRAW'})
TEAM_BY_SEAT = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}


def _name(payload: dict) -> str:
    view = payload.get('card_view') or {}
    return payload.get('name') or view.get('name') or ''


class BehaviorStats:
    def __init__(self, world):
        self.world = world
        self._index = 0
        self._current = None  # (card, source)
        self._linked = set()
        self._turn_actor = None
        self._cached = None
        self._kill_hook = {seat: 0 for seat in world.players}
        self._kills = {seat: 0 for seat in world.players}
        self.data = {seat: {
            'S2_ownTurnUses': 0, 'S2_outTurnResponses': 0,
            'S2_slashes': 0, 'S3_consumed': 0, 'S3_effective': 0,
            'S4_damage': 0, 'S5_recover': 0, 'S6_drawn': 0,
            'S7_skillUses': 0,
            'P1_dismantleEnemyHand': 0, 'P2_dismantleEnemyEquip': 0,
            'P3_giftMate': 0, 'P4_selfDraw': 0, 'P5_healMate': 0,
            'P6_healSelf': 0, 'P7_extraAction': 0, 'P9_responseForced': 0,
            'P10_limitEnemy': 0, 'P11_killOpportunity': 0, 'P12_kills': 0,
            'N1_discardCards': 0, 'N2_ineffectiveUses': 0,
            'N3_friendlyFire': 0, 'N4_wineWithoutSlash': 0,
            'N5_missedKill': 0, 'N6_wastedSkill': 0,
            'N7_endPhaseDiscard': 0,
        } for seat in world.players}

    # ---------------------------------------------------------------- helpers
    def _team(self, seat):
        team = getattr(self.world.players.get(seat), 'team', None)
        if team is not None:
            return team
        return TEAM_BY_SEAT.get(seat)

    def _is_enemy(self, a, b):
        return self._team(a) != self._team(b)

    def note_turn(self, seat: str, kill_opportunity: bool) -> None:
        """记录一次击杀机会（由模拟器调用，计数挂在世界对象上，跨分叉保留）。"""
        if not kill_opportunity:
            return
        counter = self.world.__dict__.setdefault('kill_opportunities', {})
        counter[seat] = counter.get(seat, 0) + 1
        if hasattr(self, '_kill_hook'):
            self._kill_hook[seat] = counter[seat]

    def _apply(self, event) -> None:
        kind = event.event_type
        payload = event.payload or {}
        source = payload.get('source') or getattr(event, 'source', None)
        target = payload.get('target') or getattr(event, 'target', None)
        card = _name(payload)
        if kind == 'TURN_START':
            self._turn_actor = payload.get('seat') or source
        if kind == 'CARD_USE':
            self._current = (card, source)
            seat = self.data.get(source)
            if seat is None:
                return
            seat['S2_ownTurnUses'] += 1
            seat['S3_consumed'] += 1
            if card in SLASHES:
                seat['S2_slashes'] += 1
            if card == '过河拆桥' and target and self._is_enemy(source, target):
                seat['P1_dismantleEnemyHand'] += 1
            if card == '顺手牵羊' and target and self._is_enemy(source, target):
                seat['P2_dismantleEnemyEquip'] += 1
            if card in DELAY and target and self._is_enemy(source, target):
                seat['P10_limitEnemy'] += 1
            return
        if kind == 'CARD_RESPONSE':
            card = card or ''
            seat = self.data.get(source)
            if seat is None or not card:
                return
            self._current = (card, source)
            seat['S2_outTurnResponses'] += 1
            seat['S3_consumed'] += 1
            if card in ('闪', '无懈可击'):
                seat['S3_effective'] += 1
            if target and self._is_enemy(source, target):
                seat['P9_responseForced'] += 1
            return
        if kind == 'DAMAGE':
            seat = self.data.get(source)
            if seat is None:
                return
            amount = int(payload.get('final_amount')
                         or payload.get('amount') or 0)
            if self._current:
                self._linked.add(self._current)
            if target and self._is_enemy(source, target):
                seat['S4_damage'] += amount
            elif target:
                seat['N3_friendlyFire'] += amount
            return
        if kind == 'DEATH':
            killer = payload.get('killer')
            if killer in self.data:
                self.data[killer]['P12_kills'] += 1
                self._kills[killer] = self._kills.get(killer, 0) + 1
            return
        if kind == 'RECOVER':
            seat = self.data.get(source)
            if seat is None:
                return
            amount = int(payload.get('actual_amount')
                         or payload.get('amount') or 0)
            if self._current:
                self._linked.add(self._current)
            if target == source:
                seat['P6_healSelf'] += amount
                seat['S5_recover'] += amount
            elif target and not self._is_enemy(source, target):
                seat['P5_healMate'] += amount
                seat['S5_recover'] += amount
            return
        if kind == 'DRAW':
            seat = self.data.get(target)
            if seat is not None:
                seat['S6_drawn'] += int(payload.get('count') or 0)
                seat['P4_selfDraw'] += int(payload.get('count') or 0)
            if self._current:
                self._linked.add(self._current)
            return
        if kind == 'CARD_MOVE':
            if payload.get('reason') == 'discard':
                seat = self.data.get(source)
                if seat is not None:
                    seat['N7_endPhaseDiscard'] += 1
            return
        if kind in ('EQUIP', 'WINE_STATE'):
            if self._current:
                self._linked.add(self._current)
            return

    def observe(self) -> None:
        events = self.world.events
        for event in events[self._index:]:
            self._apply(event)
        self._index = len(events)

    # ---------------------------------------------------------------- summary
    def summary(self) -> dict:
        if self._cached is not None:
            return self._cached
        self.observe()
        for seat, row in self.data.items():
            linked_uses = sum(1 for card, source in self._linked
                              if source == seat)
            row['S3_effective'] = min(row['S3_consumed'],
                                      row['S3_effective'] + linked_uses)
            row['S3_conversion'] = (round(row['S3_effective']
                                          / row['S3_consumed'], 3)
                                    if row['S3_consumed'] else None)
            row['N2_ineffectiveUses'] = max(
                0, row['S2_ownTurnUses'] - linked_uses)
            row['N5_missedKill'] = max(
                0, self.world.__dict__.get('kill_opportunities', {})
                .get(seat, 0) - self._kills.get(seat, 0))
            row['P11_killOpportunity'] = (
                self.world.__dict__.get('kill_opportunities', {})
                .get(seat, 0))
            row['N1_discardCards'] = row['N7_endPhaseDiscard']
            row['S1_rounds'] = int(getattr(self.world, 'turn_state', {})
                                   .get('number', 0))
        self._cached = {'seats': self.data,
                        'rounds': int(getattr(self.world, 'turn_state', {})
                                      .get('number', 0))}
        return self._cached
