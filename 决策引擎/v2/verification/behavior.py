"""W24：逐回合行为统计（只读评测驱动层，不参与决策）。

统计口径（全部来自 `world.events` 与每步的手牌/合法动作快照）：

- 摸牌/出牌/弃牌/技能材料：按手牌 uid 的前后差集归因，不解析动作语义；
- 出杀（攻击）= 使用 `杀/火杀/雷杀`；有效命中 = 该步产生了来源为本人的 DAMAGE；
- 攻击机会 = 本回合某个决策点上存在「对存活敌人的攻击牌使用」合法动作；
  攻击机会利用率 AUR = 执行过攻击的回合数 / 有攻击机会的回合数；
- 手牌转化效率 HCE = 产生有效效果的消耗牌 / 总消耗牌；有效效果指该步事件里
  出现 DAMAGE/RECOVER/EQUIP/JUDGE/SKILL_ACTIVATE 或对他人区域的 CARD_MOVE
  （被闪抵消、被无懈抵消的步骤不计）；
- 击杀机会 = 存在「对体力 ≤ 1 的敌人使用攻击牌」的合法动作；
- 停滞回合 = 全场无伤害的回合。
"""
from __future__ import annotations

ATTACKS = frozenset({'杀', '火杀', '雷杀', '决斗', '火攻', '南蛮入侵',
                     '万箭齐发', '水淹七军', '借刀杀人'})
SLASHES = frozenset({'杀', '火杀', '雷杀'})
DEFENSE = {'闪': 'dodge', '桃': 'peach', '无懈可击': 'nullify'}
EFFECT_EVENTS = frozenset({'DAMAGE', 'RECOVER', 'EQUIP', 'JUDGE',
                           'JUDGMENT', 'SKILL_ACTIVATE'})
# 控制类效果：把牌从敌方区域移走（过河拆桥/顺手牵羊/判定区清理）。
STEAL_REASONS = frozenset({'discard', 'gain', 'steal', 'transfer', 'move'})
# 固定座次分队：P1/P4 为 0 队，P2/P3 为 1 队。
TEAM_BY_SEAT = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}


def _payload(event) -> dict:
    return event.payload or {}


def _card_name(payload: dict) -> str:
    view = payload.get('card_view') or {}
    return payload.get('name') or view.get('name') or ''


class BehaviorCollector:
    """按回合累计双方行为；在评测驱动里逐步喂入事件。"""

    def __init__(self, world, v2_seats, hand_of, character_of, name_of):
        self.v2_seats = set(v2_seats)
        self._hand_of = hand_of
        self._character_of = character_of
        self._name_of = name_of
        self.round = 0
        self.rows: dict[tuple, dict] = {}
        self.damage_by_target: dict[tuple, dict] = {}
        self._hand_before: dict[str, set] = {}
        self._events_seen = len(world.events)
        self._seats = set(world.players)
        self._started: set[tuple] = set()

    # ---- 基础 -----------------------------------------------------------
    @staticmethod
    def _team(pid: str) -> int:
        return TEAM_BY_SEAT.get(pid, 0)

    def _row(self, pid: str) -> dict:
        key = (self.round, pid)
        row = self.rows.get(key)
        if row is None:
            row = {
                'round': self.round, 'pid': pid,
                'side': 'V2' if pid in self.v2_seats else 'OLD',
                'character': self._character_of(pid),
                'handStart': 0, 'handEnd': 0, 'hpStart': 0, 'drawn': 0,
                'consumed': 0, 'wine': 0,
                'effectiveConsumed': 0, 'discarded': 0, 'plays': 0,
                'skills': 0, 'attacks': 0, 'slashes': 0, 'hits': 0,
                'damage': 0, 'dodge': 0, 'peach': 0, 'nullify': 0,
                'attackOpportunity': False, 'attacked': False,
                'hadAttackCard': False,
                'killOpportunity': False, 'kills': 0,
            }
            self.rows[key] = row
        return row

    # ---- 每步 -----------------------------------------------------------
    def _row_of(self, seat, fallback: str) -> dict:
        if isinstance(seat, str) and seat in self._seats:
            return self._row(seat)
        return self._row(fallback)

    def before_step(self, world, pid: str, actions: list) -> None:
        row = self._row(pid)
        hand = set(self._hand_of(pid))
        self._hand_before[pid] = hand
        key = (self.round, pid)
        if key not in self._started:
            self._started.add(key)
            row['handStart'] = len(hand)
            row['hpStart'] = world.players[pid].hp
            row['hadAttackCard'] = any(self._name_of(uid) in ATTACKS
                                       for uid in hand)
        has_enemy = any(self._team(other) != self._team(pid)
                        and world.players[other].hp > 0
                        for other in world.players)
        for action in actions:
            if action.get('type') != 'USE_CARD':
                continue
            params = action.get('parameters') or {}
            uids = list(params.get('cards') or [])
            if params.get('uid'):
                uids.append(params['uid'])
            names = [self._name_of(uid) for uid in uids]
            if not any(name in ATTACKS for name in names):
                continue
            targets = [target for target in params.get('targets') or []
                       if isinstance(target, str)]
            if targets:
                row['attackOpportunity'] = True
                if any(world.players.get(target) is not None
                       and world.players[target].hp <= 1 for target in targets):
                    row['killOpportunity'] = True
            elif has_enemy:
                row['attackOpportunity'] = True

    def after_step(self, world, pid: str) -> None:
        row = self._row(pid)
        before = self._hand_before.get(pid, set())
        after = set(self._hand_of(pid))
        consumed = before - after
        row['drawn'] += len(after - before)
        row['consumed'] += len(consumed)
        row['handEnd'] = len(after)
        new_events = world.events[self._events_seen:]
        self._events_seen = len(world.events)
        effective = False
        for event in new_events:
            payload = _payload(event)
            kind = event.event_type
            if kind == 'TURN_START':
                self.round = int(payload.get('round_number') or self.round)
                continue
            source = payload.get('source') or getattr(event, 'source', None)
            target = payload.get('target') or getattr(event, 'target', None)
            owner = self._row_of(source, pid)
            if kind in ('CARD_USE', 'CARD_RESPONSE'):
                name = _card_name(payload)
                if kind == 'CARD_USE':
                    owner['plays'] += 1
                    if name in ATTACKS:
                        owner['attacks'] += 1
                        owner['attacked'] = True
                        if name in SLASHES:
                            owner['slashes'] += 1
                if name in DEFENSE:
                    owner[DEFENSE[name]] += 1
                    if kind == 'CARD_RESPONSE' and name in ('闪', '无懈可击'):
                        # 成功的响应本身产生效果（免除伤害/抵消锦囊）。
                        effective = True
                if name == '酒':
                    owner['wine'] += 1
            elif kind == 'SKILL_ACTIVATE':
                owner['skills'] += 1
            elif kind == 'DAMAGE':
                amount = int(payload.get('final_amount')
                             or payload.get('amount') or 0)
                name = _card_name(payload)
                owner['damage'] += amount
                if name in ATTACKS or name in SLASHES:
                    owner['hits'] += 1
                if target in world.players:
                    bucket = self.damage_by_target.setdefault(
                        (self.round, self._team(owner['pid'])), {})
                    bucket[target] = bucket.get(target, 0) + amount
            elif kind == 'CARD_MOVE':
                if (payload.get('reason') == 'discard'
                        and (payload.get('from') or {})):
                    owner['discarded'] += len(payload.get('cards') or [])
                # 只有“本次行动者把敌方区域的牌移走”才算控制生效；
                # 防守方在响应链里交出的【闪】不计为攻击方的有效效果。
                if (owner['pid'] == pid
                        and payload.get('reason') in STEAL_REASONS
                        and (payload.get('from') or {})
                        and not self._own_zone(payload, pid)):
                    effective = True
            elif kind == 'DEATH':
                owner['kills'] += 1
            if kind in EFFECT_EVENTS:
                effective = True
        if effective:
            row['effectiveConsumed'] += len(consumed)

    def _own_zone(self, payload: dict, pid: str) -> bool:
        for zone in (payload.get('from') or {}).values():
            if isinstance(zone, list) and len(zone) >= 2 and zone[1] == pid:
                return True
        return False

    # ---- 汇总 -----------------------------------------------------------
    def finish(self, rounds: int) -> dict:
        turns = sorted(self.rows.values(), key=lambda row: (row['round'],
                                                            row['pid']))
        focus: dict[str, list] = {'V2': [], 'OLD': [], 'V2Switches': 0,
                                  'OLDSwitches': 0}
        for team in (0, 1):
            timeline = []
            for (round_, team_of_bucket), bucket in sorted(
                    self.damage_by_target.items()):
                if team_of_bucket != team or not bucket:
                    continue
                timeline.append((round_, max(bucket.items(),
                                             key=lambda item: item[1])[0]))
            seats = [seat for seat, value in TEAM_BY_SEAT.items()
                     if value == team]
            side = 'V2' if set(seats) <= self.v2_seats else 'OLD'
            switches = 0
            previous = None
            for _round, target in timeline:
                if previous is not None and target != previous:
                    switches += 1
                previous = target
            focus[side] = [target for _round, target in timeline]
            focus[side + 'Switches'] = switches
        rounds_with_damage = {round_ for (round_, _team), bucket
                              in self.damage_by_target.items() if bucket}
        summary = {}
        for side in ('V2', 'OLD'):
            rows = [row for row in turns if row['side'] == side]
            consumed = sum(row['consumed'] for row in rows)
            effective = sum(row['effectiveConsumed'] for row in rows)
            opportunity = [row for row in rows if row['attackOpportunity']]
            executed = [row for row in opportunity if row['attacked']]
            summary[side] = {
                'turns': len(rows),
                'attacks': sum(row['attacks'] for row in rows),
                'slashes': sum(row['slashes'] for row in rows),
                'hits': sum(row['hits'] for row in rows),
                'damage': sum(row['damage'] for row in rows),
                'dodge': sum(row['dodge'] for row in rows),
                'peach': sum(row['peach'] for row in rows),
                'nullify': sum(row['nullify'] for row in rows),
                'skills': sum(row['skills'] for row in rows),
                'wine': sum(row['wine'] for row in rows),
                'drawn': sum(row['drawn'] for row in rows),
                'consumed': consumed,
                'effectiveConsumed': effective,
                'discarded': sum(row['discarded'] for row in rows),
                'netHand': sum(row['handEnd'] - row['handStart'] for row in rows),
                'attackOpportunityTurns': len(opportunity),
                'attackExecutedTurns': len(executed),
                'attackCardTurns': sum(1 for row in rows if row['hadAttackCard']),
                'attackCardExecutedTurns': sum(1 for row in rows
                                               if row['hadAttackCard']
                                               and row['attacked']),
                'aur': (len(executed) / len(opportunity)) if opportunity else None,
                'aurBroad': (sum(1 for row in rows if row['hadAttackCard']
                                 and row['attacked'])
                             / max(1, sum(1 for row in rows
                                          if row['hadAttackCard']))),
                'hce': (effective / consumed) if consumed else None,
                'killOpportunityTurns': sum(1 for row in rows
                                            if row['killOpportunity']),
                'kills': sum(row['kills'] for row in rows),
                'focus': focus.get(side, []),
                'focusSwitches': focus.get(side + 'Switches', 0),
            }
        return {'rounds': rounds,
                'stagnantRounds': max(0, rounds - len(rounds_with_damage)),
                'summary': summary,
                'turns': turns}
