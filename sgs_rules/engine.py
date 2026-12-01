"""自研 Python 核心规则引擎（Phase 2 最小闭环）。

范围（先做差分测试需要的核心子集）：
- 4 座 2V2 队伍（座1/4 一队，座2/3 一队）；
- 回合：摸牌 2 → 出牌阶段（由策略回调决定）→ 弃牌到体力上限；
- 牌：杀（含闪响应）、桃、无中生有、决斗、顺手牵羊、过河拆桥、装备（简化）；
- 伤害/回复/阵亡；一队全灭则结束。

设计原则：纯确定性（同一 seed + 同一策略 → 同一过程），状态可序列化、可 digest，
为后续与 FreeKill 做差分测试提供对照组。
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

from .ir import CardDef, GeneralDef, load_assets
from .skill_ir import CompiledSkill, compile_all

BASIC = 'basic'
TRICK = 'trick'
EQUIP = 'equip'

# 标准牌堆配方（按资产 id；缺失的 id 自动跳过）
DECK_RECIPE = {
    'slash': 30, 'jink': 15, 'peach': 8, 'duel': 3, 'ex_nihilo': 4,
    'snatch': 2, 'dismantlement': 3, 'savage_assault': 3,
    'archery_attack': 1, 'god_salvation': 2,
    'indulgence': 3, 'supply_shortage': 2, 'lightning': 2,
    'analeptic': 5, 'fire__slash': 5, 'thunder__slash': 5,
    'nioh_shield': 2, 'vine': 2, 'eight_diagram': 2,
    'nullification': 4, 'iron_chain': 4,
}
TRICK_IDS = {'duel', 'ex_nihilo', 'snatch', 'dismantlement', 'savage_assault',
             'archery_attack', 'god_salvation', 'indulgence',
             'supply_shortage', 'lightning'}
JUDGE_CARDS = {'indulgence', 'supply_shortage', 'lightning'}
SLASH_IDS = {'slash', 'fire__slash', 'thunder__slash', 'ice__slash'}
ARMOR_NIOH = 'nioh_shield'
ARMOR_VINE = 'vine'
WINE_ID = 'analeptic'
AOE_REQUIRED_RESPONSE = {'savage_assault': 'slash', 'archery_attack': 'jink'}

# 武器攻击范围（装备 id -> range）
WEAPON_RANGE = {
    'crossbow': 1, 'qinggang_sword': 2, 'double_swords': 2, 'ice_sword': 2,
    'blade': 2, 'axe': 3, 'spear': 3, 'halberd': 4, 'fan': 4,
    'kylin_bow': 5, 'dragon_blade': 3,
}
ARMOR_IDS = {'eight_diagram', 'renwang_shield', 'vine', 'silver_lion',
             'dark_armor', 'crimson_robe'}
HORSE_IDS = {'chitu', 'dilu', 'jueying', 'dayuan', 'zixing', 'jueying_king',
             'feidian', 'hualiu', 'zhuahuang'}
DEFAULT_ATTACK_RANGE = 1
SUITS = ('spade', 'heart', 'club', 'diamond')


@dataclass
class CardInstance:
    card_id: str
    suit: str
    rank: int

    def to_dict(self) -> dict:
        return {'id': self.card_id, 'suit': self.suit, 'rank': self.rank}


@dataclass
class Player:
    seat: int
    team: int
    general: GeneralDef
    hp: int
    max_hp: int
    hand: list = field(default_factory=list)
    equipment: list = field(default_factory=list)
    judge: list = field(default_factory=list)
    chained: bool = False
    alive: bool = True
    skills: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {'seat': self.seat, 'team': self.team, 'general': self.general.id,
                'hp': self.hp, 'max_hp': self.max_hp,
                'hand': [c.to_dict() for c in self.hand],
                'equipment': [c.to_dict() for c in self.equipment],
                'judge': [c.to_dict() for c in self.judge],
                'chained': self.chained,
                'alive': self.alive}


class RuleError(RuntimeError):
    pass


class Game:
    def __init__(self, seed: int, general_ids: list[str], *, hand_size: int = 4):
        assets = load_assets()
        if len(general_ids) != 4:
            raise RuleError('需要 4 个武将')
        self.seed = int(seed)
        self.rng = random.Random(self.seed)
        self.assets = assets
        self.players: list[Player] = []
        for seat, gid in enumerate(general_ids, start=1):
            general = assets.generals.get(gid)
            if general is None:
                raise RuleError(f'未知武将: {gid}')
            self.players.append(Player(seat=seat, team=1 if seat in (1, 4) else 2,
                                       general=general, hp=general.max_hp,
                                       max_hp=general.max_hp))
        self.deck: list[CardInstance] = []
        self.discard: list[CardInstance] = []
        self._build_deck()
        self.skills_by_seat: dict[int, dict[str, CompiledSkill]] = {}
        try:
            compiled = compile_all()
        except Exception:
            compiled = {}
        for player in self.players:
            skills = {}
            for skill_id in player.general.skills:
                base = str(skill_id).rstrip('&')
                if base in compiled:
                    skills[base] = compiled[base]
            self.skills_by_seat[player.seat] = skills
            player.skills = list(skills)
        self.slash_used_turn = 0
        self.slash_used_by_seat = {}
        self.skills_used_turn: set = set()
        self.turn = 0
        self.current = 1
        self.phase = 'DRAW'
        self.winner_team: int | None = None
        self.transcript: list[dict] = []
        for player in self.players:
            for _ in range(hand_size):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
        self._log({'event': 'game_start', 'seed': self.seed,
                   'generals': general_ids})

    # ------------------------------------------------------------ deck
    def _build_deck(self):
        suit_pos = rank_pos = 0
        for card_id, copies in DECK_RECIPE.items():
            if card_id not in self.assets.cards:
                continue
            for _ in range(copies):
                self.deck.append(CardInstance(card_id, SUITS[suit_pos % 4],
                                              rank_pos % 13 + 1))
                suit_pos += 1
                rank_pos += 1
        self.rng.shuffle(self.deck)

    def _draw_one(self) -> CardInstance | None:
        if not self.deck:
            if not self.discard:
                return None
            self.deck, self.discard = self.discard, []
            self.rng.shuffle(self.deck)
        return self.deck.pop() if self.deck else None

    # ------------------------------------------------------------ helpers
    # ------------------------------------------------------------ geometry
    def distance(self, seat_a: int, seat_b: int) -> int:
        """4 座环形距离（座位相邻为 1）；马术等锁定技减距离。"""
        diff = (seat_a - seat_b) % 4
        base = min(diff, 4 - diff)
        skills = self.skills_by_seat.get(seat_a) or {}
        if 'mashu' in skills:
            base = max(1, base - 1)
        return base

    def attack_range(self, seat: int) -> int:
        player = self.player(seat)
        base = DEFAULT_ATTACK_RANGE
        for card in player.equipment:
            if card.card_id in WEAPON_RANGE:
                base = WEAPON_RANGE[card.card_id]
                break
        effect = (self.skills_by_seat.get(seat) or {}).get('danji')
        if effect is not None:
            base += int((effect.rule or {}).get('delta') or 1)
        return base

    # ------------------------------------------------------------ active skills
    def _check_skill_once(self, seat: int, skill_id: str):
        key = (seat, skill_id, self.turn)
        if key in self.skills_used_turn:
            raise RuleError(f'{skill_id} 本回合已使用过')
        self.skills_used_turn.add(key)

    def use_active_skill(self, seat: int, skill_id: str, *,
                         cards: list | None = None,
                         target_seat: int | None = None) -> dict:
        """主动技运行时：目前实现 制衡/青囊（费用牌直接按 card_id 从手牌取）。"""
        if self.phase != 'PLAY' or self.current != seat:
            raise RuleError('不是该玩家的出牌阶段')
        player = self.player(seat)
        skill = (self.skills_by_seat.get(seat) or {}).get(skill_id)
        if skill is None or skill.kind != 'ACTIVE':
            raise RuleError(f'{seat} 没有主动技 {skill_id}')
        kind = (skill.rule or {}).get('kind')
        cards = list(cards or [])
        if kind == 'discard_then_draw_same':
            self._check_skill_once(seat, skill_id)
            for card_id in cards:
                index = self.find_card(player, card_id)
                if index < 0:
                    raise RuleError(f'手里没有 {card_id}')
                self.discard.append(player.hand.pop(index))
            for _ in range(len(cards)):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
            self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                       'discard': cards, 'draw': len(cards)})
        elif kind == 'discard_then_heal_target':
            self._check_skill_once(seat, skill_id)
            if not cards:
                raise RuleError('青囊需要弃置一张手牌')
            index = self.find_card(player, cards[0])
            if index < 0:
                raise RuleError(f'手里没有 {cards[0]}')
            self.discard.append(player.hand.pop(index))
            target = self.player(target_seat or seat)
            target.hp = min(target.max_hp, target.hp + 1)
            self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                       'heal': target.seat, 'hp': target.hp})
        elif kind == 'give_card_guess_suit_then_damage':
            self._check_skill_once(seat, skill_id)
            if not cards or target_seat is None:
                raise RuleError('反间需要一张手牌和目标')
            index = self.find_card(player, cards[0])
            if index < 0:
                raise RuleError(f'手里没有 {cards[0]}')
            card = player.hand.pop(index)
            target = self.player(target_seat)
            target.hand.append(card)
            self._after_hand_lost(player)
            # 目标“猜花色”：引擎用确定性 RNG 选一个与实物不同的花色（模拟最坏情况）
            actual = card.suit
            guess = self.rng.choice([s for s in SUITS if s != actual] or SUITS)
            self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                       'give': card.to_dict(), 'target': target.seat,
                       'guess': guess, 'actual': actual})
            if guess != actual:
                self._apply_damage(player, target, 1, [], skill_id)
        elif kind == 'discard_two_heal_two':
            self._check_skill_once(seat, skill_id)
            if len(cards) < 2:
                raise RuleError('结姻需要弃置两张手牌')
            for card_id in cards[:2]:
                index = self.find_card(player, card_id)
                if index < 0:
                    raise RuleError(f'手里没有 {card_id}')
                self.discard.append(player.hand.pop(index))
            self._after_hand_lost(player)
            candidates = [p for p in self.players if p.alive and p.hp < p.max_hp]
            target = None
            if target_seat is not None:
                target = self.player(target_seat)
            elif candidates:
                target = min(candidates, key=lambda p: (p.hp, p.seat))
            if target is not None:
                heal = min(2, target.max_hp - target.hp)
                target.hp += heal
                self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                           'heal': target.seat, 'amount': heal,
                           'hp': target.hp})
        elif kind == 'give_card_heal_accum':
            if not cards:
                raise RuleError('仁德需要给出至少一张牌')
            for card_id in cards:
                index = self.find_card(player, card_id)
                if index < 0:
                    raise RuleError(f'手里没有 {card_id}')
                card = player.hand.pop(index)
                receiver = self.player(target_seat) if target_seat else (
                    next(p for p in self.players
                         if p.alive and p.seat != seat))
                receiver.hand.append(card)
                self._after_hand_lost(player)
                self._rende_count = getattr(self, '_rende_count', {})
                self._rende_count[seat] = self._rende_count.get(seat, 0) + 1
                if self._rende_count[seat] >= 2:
                    self._rende_count[seat] -= 2
                    player.hp = min(player.max_hp, player.hp + 1)
                    self._log({'event': 'skill', 'seat': seat,
                               'skill': skill_id, 'heal': 1})
        elif kind == 'discard_then_virtual_duel':
            self._check_skill_once(seat, skill_id)
            if target_seat is None:
                raise RuleError('双雄需要目标')
            if not player.hand:
                raise RuleError('双雄需要弃置一张手牌')
            cost = player.hand.pop()
            self.discard.append(cost)
            self._after_hand_lost(player)
            self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                       'target': target_seat})
            self._resolve_duel(player, self.player(target_seat))
        elif kind == 'discard_then_duel_two':
            self._check_skill_once(seat, skill_id)
            if not player.hand:
                raise RuleError('离间需要弃置一张牌')
            cost = player.hand.pop()
            self.discard.append(cost)
            self._after_hand_lost(player)
            others = [p for p in self.players if p.alive and p.seat != seat]
            if len(others) >= 2:
                first, second = others[0], others[1]
                self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                           'duel': [first.seat, second.seat]})
                self._resolve_duel(first, second)
        elif kind == 'lose_hp_damage_one':
            self._check_skill_once(seat, skill_id)
            if target_seat is None:
                raise RuleError('强袭需要目标')
            target = self.player(target_seat)
            self._check_slash_target(player, target)
            player.hp -= 1
            self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                       'hp': player.hp})
            self._apply_damage(player, target, 1, [], skill_id)
        elif kind == 'lose_hp_then_draw':
            self._check_skill_once(seat, skill_id)
            player.hp -= 1
            draws = int((skill.rule or {}).get('draw') or 2)
            for _ in range(draws):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
            self._log({'event': 'skill', 'seat': seat, 'skill': skill_id,
                       'hp': player.hp, 'draw': draws})
        else:
            raise RuleError(f'暂未实现的主动技效果: {kind}')
        self._check_death()
        return {'ok': True, 'digest': self.digest()}

    def _check_slash_target(self, attacker: Player, target: Player):
        if target.seat == attacker.seat:
            raise RuleError('不能对自己使用杀')
        if self.distance(attacker.seat, target.seat) > self.attack_range(attacker.seat):
            raise RuleError('目标超出攻击范围')

    def player(self, seat: int) -> Player:
        return self.players[seat - 1]

    def opponents_of(self, seat: int) -> list[Player]:
        team = self.player(seat).team
        return [p for p in self.players if p.alive and p.team != team]

    def _log(self, row: dict):
        self.transcript.append(row)

    def digest(self) -> str:
        payload = {
            'seed': self.seed, 'turn': self.turn, 'current': self.current,
            'phase': self.phase, 'winner': self.winner_team,
            'players': [p.to_dict() for p in self.players],
            'deck': len(self.deck), 'discard': len(self.discard),
        }
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'))
        return hashlib.sha256(text.encode('utf-8')).hexdigest()

    def snapshot(self) -> dict:
        return json.loads(json.dumps({'turn': self.turn, 'current': self.current,
                                      'phase': self.phase,
                                      'winner': self.winner_team,
                                      'players': [p.to_dict() for p in self.players],
                                      'deck': len(self.deck),
                                      'discard': len(self.discard)},
                                     ensure_ascii=False))

    # ------------------------------------------------------------ turn flow
    def _check_death(self):
        last = getattr(self, '_last_damage', None) or {}
        for player in self.players:
            if player.alive and player.hp <= 0:
                if self._try_save_dying(player):
                    continue
                player.alive = False
                player.hp = 0
                for owner in self.players:
                    if owner.alive and owner.seat != player.seat and (
                            'xingshang' in (self.skills_by_seat.get(owner.seat) or {})):
                        self._trigger('Death', owner,
                                      {'dead': player, 'killer': last.get('source')})
                self._trigger('Death', player,
                              {'dead': player, 'killer': last.get('source')})
                self.discard.extend(player.hand)
                self.discard.extend(player.equipment)
                player.hand = []
                player.equipment = []
                self._log({'event': 'death', 'seat': player.seat})

    def _try_save_dying(self, player: Player, max_peaches: int = 4) -> bool:
        # 不屈：亮出牌堆顶一张牌，点数与已有不屈牌均不同 → 回复至 1 体力
        if 'buqu' in (self.skills_by_seat.get(player.seat) or {}):
            seen = getattr(self, '_buqu_ranks', None)
            if seen is None:
                seen = self._buqu_ranks = {}
            ranks = seen.setdefault(player.seat, set())
            reveal = self._draw_one()
            if reveal is not None and reveal.rank not in ranks:
                ranks.add(reveal.rank)
                player.hp = 1
                self._log({'event': 'trigger', 'skill': 'buqu',
                           'seat': player.seat, 'card': reveal.to_dict()})
                return True
            if reveal is not None:
                self.discard.append(reveal)
        # 濒死求桃：按座位顺序，其他存活角色有【桃】则使用（确定性近似）
        for _ in range(max_peaches):
            if player.hp > 0 or not player.alive:
                break
            healer = None
            for other in self.players:
                if not other.alive or other.seat == player.seat:
                    continue
                if any(card.card_id == 'peach' for card in other.hand):
                    healer = other
                    break
            if healer is None:
                break
            index = self.find_card(healer, 'peach')
            card = healer.hand.pop(index)
            self.discard.append(card)
            self._after_hand_lost(healer)
            player.hp = min(player.max_hp, player.hp + 1)
            self._log({'event': 'dying_save', 'from': healer.seat,
                       'to': player.seat, 'hp': player.hp,
                       'card': card.to_dict()})
        return player.hp > 0
        alive_teams = {p.team for p in self.players if p.alive}
        if len(alive_teams) <= 1:
            self.winner_team = next(iter(alive_teams)) if alive_teams else None
            self.phase = 'FINISHED'

    def start_turn(self):
        if self.phase == 'FINISHED':
            return
        while not self.player(self.current).alive:
            self.current = self.current % 4 + 1
        player = self.player(self.current)
        self.turn += 1
        self.slash_used_turn = 0
        self.slash_used_by_seat = {}
        self.skills_used_turn = set()
        self._slash_bonus = {}
        self._drunk = {}
        self._skip_play = False
        skip_draw = False
        # 凿险：觉醒技（简化：田数量在屯田中累计）
        if 'zaoxian' in (self.skills_by_seat.get(player.seat) or {}):
            tian = getattr(self, '_tian_counts', {}).get(player.seat, 0)
            if tian >= 3 and not getattr(self, '_zaoxian_awake', {}).get(player.seat):
                self._zaoxian_awake = getattr(self, '_zaoxian_awake', {})
                self._zaoxian_awake[player.seat] = True
                player.max_hp = max(1, player.max_hp - 1)
                player.hp = min(player.hp, player.max_hp)
                self._log({'event': 'trigger', 'skill': 'zaoxian',
                           'seat': player.seat, 'max_hp': player.max_hp})
        # 神速：准备阶段跳过摸牌阶段，视为对一名敌人使用【杀】
        shensu_skills = self.skills_by_seat.get(player.seat) or {}
        if 'shensu' in shensu_skills:
            skip_draw = True
            enemies = [p for p in self.players
                       if p.alive and p.team != player.team]
            if enemies:
                victim = min(enemies, key=lambda p: (p.hp, p.seat))
                self._log({'event': 'trigger', 'skill': 'shensu',
                           'seat': player.seat, 'target': victim.seat})
                self._resolve_slash(player, victim)
        # 观星：准备阶段查看牌堆顶 5 张并确定性重排（桃/闪/杀优先）
        if 'guanxing' in (self.skills_by_seat.get(player.seat) or {}):
            count = 5
            peeked = []
            for _ in range(count):
                card = self._draw_one()
                if card is None:
                    break
                peeked.append(card)
            priority = {'peach': 0, 'jink': 1, 'slash': 2}
            ordered = sorted(peeked, key=lambda c: (priority.get(c.card_id, 9),
                                                    -c.rank))
            for card in reversed(ordered):
                self.deck.append(card)
            self._log({'event': 'trigger', 'skill': 'guanxing',
                       'seat': player.seat,
                       'order': [c.to_dict() for c in ordered]})
        # 洛神：准备阶段连续判定，黑色牌收入手牌，红色停止
        if 'luoshen' in (self.skills_by_seat.get(player.seat) or {}):
            for _ in range(10):
                reveal = self._draw_one()
                if reveal is None:
                    break
                if reveal.suit in ('spade', 'club'):
                    player.hand.append(reveal)
                    self._log({'event': 'trigger', 'skill': 'luoshen',
                               'seat': player.seat, 'gain': reveal.to_dict()})
                else:
                    self.discard.append(reveal)
                    self._log({'event': 'trigger', 'skill': 'luoshen',
                               'seat': player.seat, 'stop': reveal.to_dict()})
                    break
        # 判定阶段
        for judge_card in list(player.judge):
            reveal = self._draw_one()
            player.judge.remove(judge_card)
            if judge_card is not None:
                self.discard.append(judge_card)
            tiandu = 'tiandu' in (self.skills_by_seat.get(player.seat) or {})
            if reveal is not None:
                if tiandu:
                    player.hand.append(reveal)
                    self._log({'event': 'trigger', 'skill': 'tiandu',
                               'seat': player.seat, 'gain': reveal.to_dict()})
                else:
                    self.discard.append(reveal)
            suit = reveal.suit if reveal is not None else None
            rank = reveal.rank if reveal is not None else 0
            self._log({'event': 'judge', 'seat': player.seat,
                       'card': judge_card.card_id if judge_card else None,
                       'reveal': reveal.to_dict() if reveal else None})
            if (suit in ('spade', 'club')
                    and player.general.kingdom == 'wei'):
                for owner in self.players:
                    if (owner.alive and owner.seat != player.seat
                            and 'songwei' in (self.skills_by_seat.get(owner.seat) or {})):
                        drawn = self._draw_one()
                        if drawn is not None:
                            owner.hand.append(drawn)
                        self._log({'event': 'trigger', 'skill': 'songwei',
                                   'seat': owner.seat, 'draw': 1})
            if judge_card.card_id == 'indulgence' and suit != 'heart':
                self._skip_play = True
            elif judge_card.card_id == 'supply_shortage' and suit != 'club':
                skip_draw = True
            elif judge_card.card_id == 'lightning' and suit == 'spade' and 2 <= rank <= 9:
                self._apply_damage(None, player, 3, [], 'lightning')
        self.phase = 'DRAW'
        draw_count = 2
        skills = self.skills_by_seat.get(player.seat) or {}
        if 'yingzi' in skills:
            effect = skills['yingzi'].rule or {}
            draw_count += int(effect.get('draw_delta') or 1)
        if 'luoyi' in skills:
            draw_count = max(0, draw_count - 1)
            self._trigger('DrawNCards', player, {'skip_one': True})
        if 'tuxi' in skills:
            # 突袭：少摸一张，改为获取至多两名其他角色各一张手牌
            draw_count = max(0, draw_count - 1)
            targets = sorted(
                [p for p in self.players
                 if p.alive and p.seat != player.seat and p.hand],
                key=lambda p: (-len(p.hand), p.seat))[:2]
            for victim in targets:
                stolen = self.rng.choice(victim.hand)
                victim.hand.remove(stolen)
                player.hand.append(stolen)
                self._after_hand_lost(victim)
                self._log({'event': 'trigger', 'skill': 'tuxi',
                           'seat': player.seat, 'from': victim.seat,
                           'card': stolen.to_dict()})
        if not skip_draw:
            for _ in range(draw_count):
                card = self._draw_one()
                if card is not None:
                    player.hand.append(card)
        self._log({'event': 'turn_start', 'turn': self.turn, 'seat': player.seat,
                   'hand': len(player.hand)})
        self.phase = 'PLAY'

    def end_turn(self):
        if self.phase == 'FINISHED':
            return
        player = self.player(self.current)
        skills = self.skills_by_seat.get(player.seat) or {}
        if 'biyue' in skills:
            drawn = self._draw_one()
            if drawn is not None:
                player.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'biyue',
                           'seat': player.seat, 'draw': 1})
        if 'jushou' in skills:
            self._trigger('PhaseEnd', player, {})
        if 'zhengu' in skills:
            allies = [p for p in self.players
                      if p.alive and p.team == player.team and p.seat != player.seat]
            if allies:
                ally = max(allies, key=lambda p: (len(p.hand), p.seat))
                while len(ally.hand) > ally.hp:
                    self.discard.append(ally.hand.pop())
                while len(ally.hand) < ally.hp:
                    drawn = self._draw_one()
                    if drawn is None:
                        break
                    ally.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'zhengu',
                           'seat': player.seat, 'ally': ally.seat,
                           'hand': len(ally.hand)})
        if 'benghuai' in skills:
            others = [p for p in self.players if p.alive and p.seat != player.seat]
            if others and all(player.hp > p.hp for p in others):
                player.hp -= 1
                self._log({'event': 'trigger', 'skill': 'benghuai',
                           'seat': player.seat, 'hp': player.hp})
                self._check_death()
        skip_discard = ('keji' in skills
                        and self.slash_used_by_seat.get(player.seat, 0) == 0)
        limit = player.hp
        if 'shenqu' in skills:
            kingdoms = {p.general.kingdom for p in self.players if p.alive}
            limit += len(kingdoms)
        if skip_discard:
            limit = 10 ** 6
        while len(player.hand) > max(0, limit):
            card = player.hand.pop()
            self.discard.append(card)
            self._log({'event': 'discard', 'seat': player.seat, 'card': card.to_dict()})
            self._after_hand_lost(player)
        self._log({'event': 'turn_end', 'seat': player.seat})
        self.current = self.current % 4 + 1
        self._check_death()
        if self.phase != 'FINISHED':
            self.start_turn()

    # ------------------------------------------------------------ actions
    # ------------------------------------------------------------ skills
    def grant_skill(self, seat: int, skill_id: str):
        """测试/建模用：给某座位授予技能（IR 必须已编译）。"""
        compiled = compile_all().get(skill_id)
        if compiled is None:
            raise RuleError(f'未知技能 IR: {skill_id}')
        self.skills_by_seat.setdefault(seat, {})[skill_id] = compiled
        player = self.player(seat)
        if skill_id not in player.skills:
            player.skills.append(skill_id)

    def player_skill_kinds(self, seat: int) -> dict:
        return {sid: skill.kind for sid, skill in
                (self.skills_by_seat.get(seat) or {}).items()}

    def _check_slash_limit(self, player: Player):
        if 'paoxiao' in (self.skills_by_seat.get(player.seat) or {}):
            return
        if self.slash_used_turn >= 1:
            raise RuleError('本回合出杀次数已用完（无咆哮）')

    def convert_card(self, seat: int, card_id: str) -> str | None:
        """按 VIEW_AS 技能把一张手牌转化为可使用的牌（返回转化目标卡 id）。"""
        player = self.player(seat)
        index = self.find_card(player, card_id)
        if index < 0:
            return None
        card = player.hand[index]
        card_def = self.assets.cards.get(card.card_id)
        suit = card.suit
        for skill in (self.skills_by_seat.get(seat) or {}).values():
            if skill.kind != 'VIEW_AS':
                continue
            rule = skill.rule or {}
            from_rule = rule.get('from_cards') or {}
            allowed_suit = from_rule.get('suit', 'any')
            if allowed_suit == 'red' and suit not in ('heart', 'diamond'):
                continue
            if allowed_suit == 'black' and suit not in ('spade', 'club'):
                continue
            if allowed_suit not in ('any', 'red', 'black') and suit != allowed_suit:
                continue
            names = from_rule.get('names')
            if names and card.card_id not in names:
                continue
            as_card = rule.get('as_card')
            if isinstance(as_card, list):
                canonical = card_def.id if card_def else card.card_id
                if canonical == 'slash':
                    as_card = 'jink'
                elif canonical == 'jink':
                    as_card = 'slash'
                elif len(as_card) == 1:
                    as_card = as_card[0]
                else:
                    continue
            if isinstance(as_card, str) and as_card:
                return as_card
        return None

    def play_skill_card(self, seat: int, card_id: str,
                        target_seat: int | None = None) -> dict:
        """把一张手牌按 VIEW_AS 技能转化后使用（如红牌当杀）。"""
        as_card = self.convert_card(seat, card_id)
        if as_card is None:
            raise RuleError(f'{card_id} 没有可用的转化技能')
        if self.phase != 'PLAY' or self.current != seat:
            raise RuleError('不是该玩家的出牌阶段')
        player = self.player(seat)
        index = self.find_card(player, card_id)
        if index < 0:
            raise RuleError(f'{seat} 号位手里没有 {card_id}')
        if as_card == 'slash':
            self._check_slash_limit(player)
        card = player.hand.pop(index)
        self.discard.append(card)
        self._log({'event': 'play', 'seat': seat, 'card': card.to_dict(),
                   'as_card': as_card, 'target': target_seat, 'skill': True})
        self._after_hand_lost(player)
        if as_card == 'slash':
            if target_seat is None:
                raise RuleError('杀需要目标')
            self._check_slash_target(player, self.player(target_seat))
            self.slash_used_turn += 1
            self.discard.append(CardInstance('slash', 'spade', 1))
            self._resolve_slash(player, self.player(target_seat))
        elif as_card == 'peach':
            player.hp = min(player.max_hp, player.hp + 1)
            self._log({'event': 'heal', 'seat': seat, 'hp': player.hp})
        elif as_card in ('dismantlement', 'snatch'):
            if target_seat is None:
                raise RuleError(f'{as_card} 需要目标')
            self._resolve_steal(player, self.player(target_seat),
                                steal=as_card == 'snatch')
        elif as_card in ('supply_shortage', 'indulgence'):
            if target_seat is None:
                raise RuleError(f'{as_card} 需要目标')
            target = self.player(target_seat)
            target.judge.append(CardInstance(as_card, 'spade', 1))
            self._log({'event': 'play', 'seat': seat, 'as_card': as_card,
                       'target': target_seat, 'skill': True})
        elif as_card == 'jink':
            raise RuleError('闪只能用于响应，不能主动使用')
        else:
            raise RuleError(f'暂不支持转化目标 {as_card}')
        self._check_death()
        return {'ok': True, 'as_card': as_card, 'digest': self.digest()}

    def find_card(self, player: Player, card_id: str) -> int:
        for index, card in enumerate(player.hand):
            if card.card_id == card_id:
                return index
        return -1

    def _spend_nullification(self, team: int, exclude_team: int | None = None):
        """找一个属于 team 的角色打出无懈可击；返回该角色或 None。"""
        for player in self.players:
            if not player.alive or player.team != team:
                continue
            if exclude_team is not None and player.team == exclude_team:
                continue
            for index, card in enumerate(player.hand):
                if card.card_id == 'nullification':
                    player.hand.pop(index)
                    self.discard.append(card)
                    self._after_hand_lost(player)
                    return player
        return None

    def play_collateral(self, actor_seat: int, holder_seat: int,
                        victim_seat: int) -> dict:
        """借刀杀人：令持武器角色对另一角色使用【杀】，否则其武器归你。"""
        if self.phase != 'PLAY' or self.current != actor_seat:
            raise RuleError('不是该玩家的出牌阶段')
        actor = self.player(actor_seat)
        holder = self.player(holder_seat)
        victim = self.player(victim_seat)
        index = self.find_card(actor, 'collateral')
        if index < 0:
            raise RuleError('手里没有借刀杀人')
        card = actor.hand.pop(index)
        self.discard.append(card)
        self._after_hand_lost(actor)
        self._log({'event': 'play', 'seat': actor_seat, 'card': card.to_dict(),
                   'target': holder_seat, 'victim': victim_seat})
        weapon = next((c for c in holder.equipment if c.card_id in WEAPON_RANGE), None)
        slash_index = self.find_card(holder, 'slash')
        if slash_index >= 0:
            used = holder.hand.pop(slash_index)
            self.discard.append(used)
            self._after_hand_lost(holder)
            self._log({'event': 'collateral_slash', 'seat': holder.seat,
                       'target': victim.seat})
            self._resolve_slash(holder, victim)
        else:
            if weapon is not None:
                holder.equipment.remove(weapon)
                actor.hand.append(weapon)
                self._log({'event': 'collateral_weapon', 'seat': actor.seat,
                           'from': holder.seat, 'card': weapon.card_id})
        self._check_death()
        return {'ok': True, 'digest': self.digest()}

    def play_fire_attack(self, actor_seat: int, target_seat: int) -> dict:
        """火攻：目标展示一张手牌，你弃置同花色牌则造成 1 点火焰伤害。"""
        if self.phase != 'PLAY' or self.current != actor_seat:
            raise RuleError('不是该玩家的出牌阶段')
        actor = self.player(actor_seat)
        target = self.player(target_seat)
        index = self.find_card(actor, 'fire_attack')
        if index < 0:
            raise RuleError('手里没有火攻')
        card = actor.hand.pop(index)
        self.discard.append(card)
        self._after_hand_lost(actor)
        self._log({'event': 'play', 'seat': actor_seat, 'card': card.to_dict(),
                   'target': target_seat})
        if target.hand:
            revealed = target.hand[0]
            self._log({'event': 'reveal', 'seat': target.seat,
                       'card': revealed.to_dict()})
            for i, own in enumerate(actor.hand):
                if own.suit == revealed.suit:
                    actor.hand.pop(i)
                    self.discard.append(own)
                    self._after_hand_lost(actor)
                    self._log({'event': 'fire_attack_match', 'seat': actor.seat,
                               'card': own.to_dict()})
                    self._apply_damage(actor, target, 1, [], 'fire_attack',
                                       element='fire')
                    break
        self._check_death()
        return {'ok': True, 'digest': self.digest()}

    def _nullify_chain(self, actor: Player, card_id: str) -> bool:
        """无懈可击链：敌对抵消 → 己方反无懈 → 敌对再反…最终奇数张=被抵消。"""
        actor_team = actor.team
        other_team = 2 if actor_team == 1 else 1
        teams = [other_team, actor_team]
        canceled = False
        count = 0
        for round_index in range(4):
            team = teams[round_index % 2]
            player = self._spend_nullification(team)
            if player is None:
                break
            count += 1
            canceled = not canceled
            self._log({'event': 'nullify', 'seat': player.seat,
                       'card': card_id, 'round': count,
                       'canceled': canceled})
        return canceled

    def _resolve_chain(self, card_id: str, target: Player):
        target.chained = not target.chained
        self._log({'event': 'chain', 'seat': target.seat, 'chained': target.chained})

    def play_card(self, seat: int, card_id: str, target_seat: int | None = None) -> dict:
        result = self._play_card_impl(seat, card_id, target_seat)
        if (card_id in TRICK_IDS and not result.get('nullified')
                and not result.get('blocked')):
            player = self.player(seat)
            if 'jizhi' in (self.skills_by_seat.get(seat) or {}):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'jizhi',
                           'seat': seat, 'draw': 1})
        return result

    def _play_card_impl(self, seat: int, card_id: str,
                        target_seat: int | None = None) -> dict:
        if self.phase != 'PLAY' or self.current != seat:
            raise RuleError('不是该玩家的出牌阶段')
        player = self.player(seat)
        index = self.find_card(player, card_id)
        if index < 0:
            raise RuleError(f'{seat} 号位手里没有 {card_id}')
        if card_id in SLASH_IDS:
            self._check_slash_limit(player)
        card = player.hand.pop(index)
        self._after_hand_lost(player)
        if card_id in JUDGE_CARDS:
            if target_seat is None:
                raise RuleError(f'{card_id} 需要目标')
            target = self.player(target_seat)
            target.judge.append(card)
            self._log({'event': 'play', 'seat': seat, 'card': card.to_dict(),
                       'target': target_seat, 'judge': True})
            return {'ok': True, 'digest': self.digest()}
        if card_id == 'iron_chain':
            if target_seat is None:
                raise RuleError('铁索连环需要目标')
            self._resolve_chain(card_id, self.player(target_seat))
            return {'ok': True, 'digest': self.digest()}
        if card_id in TRICK_IDS and target_seat is not None:
            target = self.player(target_seat)
            if ('weimu' in (self.skills_by_seat.get(target.seat) or {})
                    and card.suit in ('spade', 'club')):
                self._log({'event': 'weimu_block', 'seat': target.seat,
                           'card': card_id})
                return {'ok': True, 'blocked': True, 'digest': self.digest()}
        if card_id in TRICK_IDS and self._nullify_chain(player, card_id):
            return {'ok': True, 'nullified': True, 'digest': self.digest()}
        self.discard.append(card)
        self._log({'event': 'play', 'seat': seat, 'card': card.to_dict(),
                   'target': target_seat})
        if card_id == WINE_ID:
            self._drunk = getattr(self, '_drunk', {})
            self._drunk[seat] = True
            self._log({'event': 'wine', 'seat': seat})
        elif card_id in SLASH_IDS:
            if target_seat is None:
                raise RuleError('杀需要目标')
            self._check_slash_target(player, self.player(target_seat))
            self.slash_used_turn += 1
            self.slash_used_by_seat[seat] = self.slash_used_by_seat.get(seat, 0) + 1
            if ('jiang' in (self.skills_by_seat.get(seat) or {})
                    and card.suit in ('heart', 'diamond')):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'jiang',
                           'seat': seat, 'draw': 1})
            self._resolve_slash(player, self.player(target_seat))
        elif card_id == 'peach':
            heal = 1
            player_skills = self.skills_by_seat.get(player.seat) or {}
            if 'jiuyuan' in player_skills and player.general.kingdom == 'wu':
                heal += 1
            player.hp = min(player.max_hp, player.hp + heal)
            self._log({'event': 'heal', 'seat': seat, 'hp': player.hp,
                       'amount': heal})
        elif card_id == 'ex_nihilo':
            for _ in range(2):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
            self._log({'event': 'draw', 'seat': seat, 'count': 2})
        elif card_id == 'duel':
            if target_seat is None:
                raise RuleError('决斗需要目标')
            if 'jiang' in (self.skills_by_seat.get(seat) or {}):
                drawn = self._draw_one()
                if drawn is not None:
                    player.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'jiang',
                           'seat': seat, 'draw': 1})
            self._resolve_duel(player, self.player(target_seat))
        elif card_id in ('snatch', 'dismantlement'):
            if target_seat is None:
                raise RuleError(f'{card_id} 需要目标')
            self._resolve_steal(player, self.player(target_seat),
                                steal=True if card_id == 'snatch' else False)
        elif card_id in AOE_REQUIRED_RESPONSE:
            required = AOE_REQUIRED_RESPONSE[card_id]
            for other in self.players:
                if other.seat == seat or not other.alive:
                    continue
                responded = (self._ask_slash(other) if required == 'slash'
                             else self._ask_jink(other))
                if not responded:
                    self._apply_damage(player, other, 1, [card])
        elif card_id in WEAPON_RANGE or card_id in ARMOR_IDS or card_id in HORSE_IDS:
            replaced = None
            if card_id in WEAPON_RANGE:
                slot = WEAPON_RANGE
            elif card_id in ARMOR_IDS:
                slot = ARMOR_IDS
            else:
                slot = HORSE_IDS
            for existing in list(player.equipment):
                if existing.card_id in slot:
                    replaced = existing
                    player.equipment.remove(existing)
                    self.discard.append(existing)
            player.equipment.append(card)
            if replaced is not None and 'xiaoji' in (
                    self.skills_by_seat.get(seat) or {}):
                for _ in range(2):
                    drawn = self._draw_one()
                    if drawn is not None:
                        player.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'xiaoji',
                           'seat': seat, 'draw': 2})
            self._log({'event': 'equip', 'seat': seat, 'card': card_id})
        elif card_id == 'god_salvation':
            for other in self.players:
                if not other.alive:
                    continue
                other.hp = min(other.max_hp, other.hp + 1)
                self._log({'event': 'heal', 'seat': other.seat, 'hp': other.hp})
        else:
            raise RuleError(f'暂不支持的牌: {card_id}')
        self._check_death()
        return {'ok': True, 'digest': self.digest()}

    def _ask_jink(self, target: Player) -> bool:
        for index, card in enumerate(target.hand):
            if card.card_id == 'jink':
                used = target.hand.pop(index)
                self.discard.append(used)
                self._log({'event': 'respond', 'seat': target.seat,
                           'card': used.to_dict()})
                return True
        # 护驾：主公技，向同队魏势力角色借一张【闪】
        if 'hujia' in (self.skills_by_seat.get(target.seat) or {}):
            for other in self.players:
                if (other.alive and other.seat != target.seat
                        and other.general.kingdom == 'wei'
                        and other.team == target.team):
                    for index, card in enumerate(other.hand):
                        if card.card_id == 'jink':
                            used = other.hand.pop(index)
                            self.discard.append(used)
                            self._after_hand_lost(other)
                            self._log({'event': 'trigger', 'skill': 'hujia',
                                       'seat': target.seat,
                                       'from': other.seat})
                            return True
        # 八卦阵：需要闪时判定，红色视为闪
        if any(card.card_id == 'eight_diagram' for card in target.equipment):
            reveal = self._draw_one()
            if reveal is not None:
                self.discard.append(reveal)
            suit = reveal.suit if reveal is not None else None
            self._log({'event': 'armor_judge', 'seat': target.seat,
                       'reveal': reveal.to_dict() if reveal else None})
            if suit in ('heart', 'diamond'):
                return True
        return False

    # ------------------------------------------------------------ triggers
    def _after_hand_lost(self, player: Player):
        """手牌变动后的触发点：连营/屯田等。"""
        self._trigger('CardLost', player, {'hand_size': len(player.hand)})
        skills = self.skills_by_seat.get(player.seat) or {}
        if 'tuntian' in skills:
            reveal = self._draw_one()
            if reveal is not None:
                if reveal.suit in ('spade', 'club'):
                    self._tian_counts = getattr(self, '_tian_counts', {})
                    self._tian_counts[player.seat] = (
                        self._tian_counts.get(player.seat, 0) + 1)
                    player.hand.append(reveal)
                    self._log({'event': 'trigger', 'skill': 'tuntian',
                               'seat': player.seat, 'gain': reveal.to_dict()})
                else:
                    self.discard.append(reveal)

    def _apply_damage(self, attacker: Player | None, target: Player, amount: int,
                      cards: list | None = None, source_skill: str | None = None,
                      element: str | None = None, chain: int = 0) -> int:
        """统一伤害入口：处理 肯伤（防伤害+摸牌）并触发 Damaged/DamageInflicted。"""
        if not target.alive or amount <= 0:
            return 0
        skills = self.skills_by_seat.get(target.seat) or {}
        kenshang = skills.get('kenshang')
        if kenshang is not None:
            key = (target.seat, 'kenshang', self.turn)
            if key not in self.skills_used_turn:
                self.skills_used_turn.add(key)
                drawn = self._draw_one()
                if drawn is not None:
                    target.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': 'kenshang',
                           'seat': target.seat, 'prevented': amount})
                return 0
        # 天香：弃红桃牌转移伤害给另一名角色
        if (chain < 2 and 'tianxiang' in (self.skills_by_seat.get(target.seat) or {})
                and target.hand):
            heart_index = next((i for i, card in enumerate(target.hand)
                                if card.suit == 'heart'), -1)
            others = [p for p in self.players
                      if p.alive and p.seat != target.seat]
            if heart_index >= 0 and others:
                cost = target.hand.pop(heart_index)
                self.discard.append(cost)
                self._after_hand_lost(target)
                receiver = min(others, key=lambda p: (p.hp, p.seat))
                self._log({'event': 'trigger', 'skill': 'tianxiang',
                           'seat': target.seat, 'to': receiver.seat,
                           'card': cost.to_dict()})
                transferred = self._apply_damage(attacker, receiver, amount,
                                                 cards, source_skill,
                                                 element, chain + 1)
                lost = max(0, receiver.max_hp - receiver.hp)
                for _ in range(lost):
                    drawn = self._draw_one()
                    if drawn is not None:
                        receiver.hand.append(drawn)
                return transferred
        target.hp -= amount
        self._last_damage = {'source': attacker, 'target': target}
        self._log({'event': 'damage',
                   'from': attacker.seat if attacker else None,
                   'to': target.seat, 'amount': amount, 'hp': target.hp,
                   'skill': source_skill, 'element': element})
        # 铁索连环：元素伤害传导到其他横置角色
        if element in ('fire', 'thunder') and target.chained:
            target.chained = False
            for other in self.players:
                if other.alive and other.seat != target.seat and other.chained:
                    other.chained = False
                    self._log({'event': 'chain_damage', 'from': target.seat,
                               'to': other.seat, 'element': element})
                    self._apply_damage(attacker, other, amount, cards,
                                       source_skill, element)
        if (attacker is not None and attacker.alive
                and 'kuanggu' in (self.skills_by_seat.get(attacker.seat) or {})
                and self.distance(attacker.seat, target.seat) <= 1):
            attacker.hp = min(attacker.max_hp, attacker.hp + 1)
            self._log({'event': 'trigger', 'skill': 'kuanggu',
                       'seat': attacker.seat, 'hp': attacker.hp})
        self._trigger('Damaged', target,
                      {'source': attacker, 'cards': list(cards or []),
                       'amount': amount})
        if attacker is not None:
            self._trigger('DamageInflicted', attacker,
                          {'target': target, 'cards': list(cards or [])})
        self._check_death()
        return amount

    def _trigger(self, timing: str, owner: Player, data: dict | None = None):
        """简易触发技分发：按 IR effect.kind 执行已支持的触发效果。"""
        if not owner.alive and timing != 'Death':
            return
        used = getattr(self, '_trigger_used', None)
        if used is None:
            used = self._trigger_used = {}
        for skill_id, skill in (self.skills_by_seat.get(owner.seat) or {}).items():
            if skill.kind not in ('TRIGGER', 'LOCKED') or timing not in skill.ir.timings:
                continue
            key = (owner.seat, skill_id, self.turn)
            if skill.ir.frequency == 'ONCE_PER_TURN' and key in used:
                continue
            used[key] = True
            kind = (skill.rule or {}).get('kind')
            if kind == 'gain_damage_source_cards':
                cards = (data or {}).get('cards') or []
                for card in cards:
                    owner.hand.append(CardInstance(card.card_id, card.suit, card.rank))
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'gain': card.card_id})
            elif kind == 'gain_one_card_from_damage_source':
                source = (data or {}).get('source')
                if source is not None and source.alive and source.hand:
                    card = source.hand.pop(0)
                    owner.hand.append(card)
                    self._after_hand_lost(source)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'steal': card.card_id})
            elif kind == 'draw_then_distribute':
                draws = int((skill.rule or {}).get('draw') or 2)
                for _ in range(draws):
                    drawn = self._draw_one()
                    if drawn is not None:
                        owner.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': skill_id,
                           'seat': owner.seat, 'draw': draws})
            elif kind == 'force_discard_on_jink':
                target = (data or {}).get('target')
                if target is not None and target.alive and target.hand:
                    card = target.hand.pop(0)
                    self.discard.append(card)
                    self._after_hand_lost(target)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'discard_from': target.seat,
                               'card': card.card_id})
            elif kind == 'gain_card_on_slash_damage':
                target = (data or {}).get('target')
                if target is not None and target.alive and target.hand:
                    card = target.hand.pop(0)
                    owner.hand.append(card)
                    self._after_hand_lost(target)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'gain': card.card_id})
            elif kind == 'force_attacker_discard':
                source = (data or {}).get('source')
                if source is not None and source.alive and source.hand:
                    card = source.hand.pop(0)
                    self.discard.append(card)
                    self._after_hand_lost(source)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'discard_from': source.seat,
                               'card': card.card_id})
            elif kind == 'heal_ally_when_damaged':
                allies = [p for p in self.players
                          if p.alive and p.team == owner.team and p.seat != owner.seat]
                if allies:
                    ally = min(allies, key=lambda p: (p.hp, p.seat))
                    ally.hp = min(ally.max_hp, ally.hp + 1)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'heal': ally.seat,
                               'hp': ally.hp})
            elif kind == 'lose_hp_then_buff_slash':
                self._slash_bonus = getattr(self, '_slash_bonus', {})
                self._slash_bonus[owner.seat] = self._slash_bonus.get(owner.seat, 0) + 1
                owner.hp -= 1
                self._log({'event': 'trigger', 'skill': skill_id,
                           'seat': owner.seat, 'hp': owner.hp, 'slash_bonus': 1})
            elif kind == 'counter_damage_if_attacker_slash':
                source = (data or {}).get('source')
                cards = (data or {}).get('cards') or []
                is_slash = any(getattr(card, 'card_id', None) == 'slash' for card in cards)
                if source is not None and source.alive and is_slash:
                    self._apply_damage(owner, source, 1, [], 'yajiao')
            elif kind == 'discard_source_then_draw':
                source = (data or {}).get('source')
                if source is not None and source.alive and source.hand:
                    card = source.hand.pop(0)
                    self.discard.append(card)
                    self._after_hand_lost(source)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'discard_from': source.seat,
                               'card': card.card_id})
                drawn = self._draw_one()
                if drawn is not None:
                    owner.hand.append(drawn)
            elif kind == 'damage_source_lose_hp':
                source = (data or {}).get('source')
                if source is not None and source.alive:
                    self._apply_damage(owner, source, 1, [], 'juechou')
            elif kind == 'gain_card_after_slash_hit':
                cards = (data or {}).get('cards') or []
                is_slash = any(getattr(card, 'card_id', None) == 'slash' for card in cards)
                if is_slash:
                    drawn = self._draw_one()
                    if drawn is not None:
                        owner.hand.append(drawn)
                        self._log({'event': 'trigger', 'skill': skill_id,
                                   'seat': owner.seat, 'draw': 1})
            elif kind == 'judge_grief_song':
                # 悲歌：弃一张牌 → 判定，按花色结算
                if not owner.hand:
                    continue
                cost = owner.hand.pop(0)
                self.discard.append(cost)
                reveal = self._draw_one()
                if reveal is not None:
                    self.discard.append(reveal)
                suit = reveal.suit if reveal is not None else None
                self._log({'event': 'trigger', 'skill': skill_id,
                           'seat': owner.seat, 'suit': suit,
                           'reveal': reveal.to_dict() if reveal else None})
                if suit == 'heart':
                    owner.hp = min(owner.max_hp, owner.hp + 1)
                elif suit == 'diamond':
                    for _ in range(2):
                        drawn = self._draw_one()
                        if drawn is not None:
                            owner.hand.append(drawn)
                elif suit == 'club':
                    source = (data or {}).get('source')
                    for _ in range(2):
                        if source is not None and source.alive and source.hand:
                            card = source.hand.pop(0)
                            self.discard.append(card)
                            self._after_hand_lost(source)
            elif kind == 'strip_killer_skills':
                killer = (data or {}).get('killer')
                if killer is not None:
                    self.skills_by_seat.pop(killer.seat, None)
                    killer.skills = []
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': killer.seat, 'stripped': True})
            elif kind == 'gain_dead_player_cards':
                dead = (data or {}).get('dead')
                if dead is not None:
                    taken = list(dead.hand) + list(dead.equipment)
                    owner.hand.extend(taken)
                    dead.hand = []
                    dead.equipment = []
                    if taken:
                        self._log({'event': 'trigger', 'skill': skill_id,
                                   'seat': owner.seat, 'taken': len(taken)})
            elif kind == 'draw_lost_hp_to_ally':
                allies = [p for p in self.players
                          if p.alive and p.team == owner.team and p.seat != owner.seat]
                if allies:
                    ally = min(allies, key=lambda p: (p.hp, p.seat))
                    lost = max(1, ally.max_hp - ally.hp)
                    for _ in range(lost):
                        drawn = self._draw_one()
                        if drawn is not None:
                            ally.hand.append(drawn)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'ally': ally.seat,
                               'draw': lost})
            elif kind == 'refill_ally_to_max_hp':
                allies = [p for p in self.players
                          if p.alive and p.team == owner.team and p.seat != owner.seat]
                if allies:
                    ally = min(allies, key=lambda p: (len(p.hand), p.seat))
                    need = min(5, max(0, ally.max_hp - len(ally.hand)))
                    for _ in range(need):
                        drawn = self._draw_one()
                        if drawn is not None:
                            ally.hand.append(drawn)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'ally': ally.seat,
                               'draw': need})
            elif kind == 'draw_three_discard_one':
                for _ in range(3):
                    drawn = self._draw_one()
                    if drawn is not None:
                        owner.hand.append(drawn)
                if owner.hand:
                    card = owner.hand.pop()
                    self.discard.append(card)
                    self._log({'event': 'trigger', 'skill': skill_id,
                               'seat': owner.seat, 'draw': 3, 'discard': 1})
            elif kind == 'draw_less_damage_more':
                self._slash_bonus = getattr(self, '_slash_bonus', {})
                self._slash_bonus[owner.seat] = self._slash_bonus.get(owner.seat, 0) + 1
            elif kind == 'draw_when_hand_empty':
                if (data or {}).get('hand_size', 1) != 0:
                    continue
                draws = int((skill.rule or {}).get('draw') or 1)
                for _ in range(draws):
                    drawn = self._draw_one()
                    if drawn is not None:
                        owner.hand.append(drawn)
                self._log({'event': 'trigger', 'skill': skill_id,
                           'seat': owner.seat, 'draw': draws})
            elif kind == 'judge_then_punish_damage_source':
                source = (data or {}).get('source')
                if source is not None and source.alive:
                    self._apply_damage(owner, source, 1, [], skill_id)

    def _resolve_slash(self, attacker: Player, target: Player):
        if not target.alive:
            return
        damage_card = self.discard[-1] if self.discard else None
        attacker_skills = self.skills_by_seat.get(attacker.seat) or {}
        wushuang = 'wushuang' in attacker_skills
        if ('kongcheng' in (self.skills_by_seat.get(target.seat) or {})
                and not target.hand):
            self._log({'event': 'kongcheng_block', 'seat': target.seat})
            return
        if 'tieqi' in attacker_skills:
            reveal = self._draw_one()
            if reveal is not None:
                self.discard.append(reveal)
            red = reveal is not None and reveal.suit in ('heart', 'diamond')
            self._log({'event': 'tieqi_judge', 'seat': attacker.seat,
                       'reveal': reveal.to_dict() if reveal else None,
                       'red': red})
            if red:
                self._apply_damage(attacker, target, 1,
                                   [damage_card] if damage_card else [])
                return
        bonus = getattr(self, '_slash_bonus', {}).get(attacker.seat, 0)
        card_id = damage_card.card_id if damage_card else 'slash'
        suit = damage_card.suit if damage_card else None
        drunk = getattr(self, '_drunk', {}).pop(attacker.seat, False)
        if drunk:
            bonus += 1
        if 'hongyan' in attacker_skills and suit == 'spade':
            suit = 'heart'
        armor_ids = {card.card_id for card in target.equipment}
        if armor_ids & {ARMOR_NIOH} and suit in ('spade', 'club'):
            self._log({'event': 'armor_block', 'seat': target.seat,
                       'armor': ARMOR_NIOH, 'card': card_id})
            return
        if armor_ids & {ARMOR_VINE} and card_id == 'slash':
            self._log({'event': 'armor_block', 'seat': target.seat,
                       'armor': ARMOR_VINE, 'card': card_id})
            return
        if armor_ids & {ARMOR_VINE} and card_id == 'fire__slash':
            bonus += 1
        element = 'fire' if card_id == 'fire__slash' else (
            'thunder' if card_id == 'thunder__slash' else None)
        if ('liuli' in (self.skills_by_seat.get(target.seat) or {})
                and target.hand and not getattr(self, '_liuli_busy', False)):
            self._liuli_busy = True
            try:
                cost = target.hand.pop(0)
                self.discard.append(cost)
                self._after_hand_lost(target)
                others = [p for p in self.players
                          if p.alive and p.seat not in (attacker.seat, target.seat)]
                if others:
                    receiver = min(others, key=lambda p: (p.hp, p.seat))
                    self._log({'event': 'trigger', 'skill': 'liuli',
                               'seat': target.seat, 'to': receiver.seat,
                               'card': cost.to_dict()})
                    self._resolve_slash(attacker, receiver)
                    return
            finally:
                self._liuli_busy = False
        attacker_skills = self.skills_by_seat.get(attacker.seat) or {}
        liegong_block = False
        if 'liegong' in attacker_skills:
            hand_count = len(target.hand)
            if hand_count >= attacker.hp or hand_count <= self.attack_range(attacker.seat):
                liegong_block = True
                self._log({'event': 'trigger', 'skill': 'liegong',
                           'seat': attacker.seat, 'target': target.seat})
        jinks_needed = 2 if wushuang else 1
        jink_count = 0
        for _ in range(jinks_needed):
            if liegong_block:
                break
            if self._ask_jink(target):
                jink_count += 1
            else:
                break
        if jink_count >= jinks_needed:
            # 贯石斧：被闪后弃两张牌，强制造成伤害
            if any(card.card_id == 'axe' for card in attacker.equipment) \
                    and len(attacker.hand) >= 2:
                for _ in range(2):
                    self.discard.append(attacker.hand.pop())
                self._after_hand_lost(attacker)
                self._log({'event': 'axe_force_hit', 'seat': attacker.seat,
                           'target': target.seat})
                self._apply_damage(attacker, target, 1 + bonus,
                                   [damage_card] if damage_card else [],
                                   element=element)
                return
            self._trigger('CardRespond', attacker, {'target': target})
            return
        self._apply_damage(attacker, target, 1 + bonus,
                           [damage_card] if damage_card else [], element=element)

    def _resolve_duel(self, attacker: Player, target: Player):
        a, b = attacker, target
        while True:
            needed = 2 if 'wushuang' in (self.skills_by_seat.get(a.seat) or {}) else 1
            got = 0
            for _ in range(needed):
                if self._ask_slash(b):
                    got += 1
                else:
                    break
            if got < needed:
                self._apply_damage(a, b, 1, [])
                return
            a, b = b, a

    def _ask_slash(self, player: Player) -> bool:
        # 激将：主公技，向同队蜀势力角色借一张【杀】
        if 'jijiang' in (self.skills_by_seat.get(player.seat) or {}):
            for other in self.players:
                if (other.alive and other.seat != player.seat
                        and other.team == player.team
                        and other.general.kingdom == 'shu'):
                    for index, card in enumerate(other.hand):
                        if card.card_id == 'slash':
                            used = other.hand.pop(index)
                            self.discard.append(used)
                            self._after_hand_lost(other)
                            self._log({'event': 'trigger', 'skill': 'jijiang',
                                       'seat': player.seat,
                                       'from': other.seat})
                            return True
        for index, card in enumerate(player.hand):
            if card.card_id == 'slash':
                used = player.hand.pop(index)
                self.discard.append(used)
                self._log({'event': 'respond', 'seat': player.seat,
                           'card': used.to_dict()})
                return True
        return False

    def _resolve_steal(self, actor: Player, target: Player, *, steal: bool):
        if 'qianxun' in (self.skills_by_seat.get(target.seat) or {}):
            self._log({'event': 'qianxun_block', 'seat': target.seat})
            return
        pool = target.hand + target.equipment
        if not pool:
            self._log({'event': 'steal_empty', 'seat': actor.seat, 'target': target.seat})
            return
        card = self.rng.choice(pool)
        lost_equipment = card not in target.hand
        if card in target.hand:
            target.hand.remove(card)
        else:
            target.equipment.remove(card)
        if lost_equipment and 'xiaoji' in (self.skills_by_seat.get(target.seat) or {}):
            for _ in range(2):
                drawn = self._draw_one()
                if drawn is not None:
                    target.hand.append(drawn)
            self._log({'event': 'trigger', 'skill': 'xiaoji',
                       'seat': target.seat, 'draw': 2})
        if card.card_id not in ('',):
            self._after_hand_lost(target)
        self.discard.append(card)
        if steal:
            actor.hand.append(card)
            self._log({'event': 'steal', 'seat': actor.seat, 'target': target.seat,
                       'card': card.to_dict()})
        else:
            self._log({'event': 'dismantle', 'seat': actor.seat, 'target': target.seat,
                       'card': card.to_dict()})

    # ------------------------------------------------------------ loop
    def run(self, policy, *, max_turns: int = 60) -> dict:
        """policy(game) -> ('end',) | ('play', card_id, target_seat|None)"""
        self.start_turn()
        guard = 0
        while self.phase != 'FINISHED' and self.turn <= max_turns and guard < max_turns * 20:
            guard += 1
            if getattr(self, '_skip_play', False):
                self._skip_play = False
                self.end_turn()
                continue
            action = policy(self)
            if action is None or action[0] == 'end':
                self.end_turn()
                continue
            if action[0] == 'play':
                _, card_id, target_seat = action
                try:
                    self.play_card(self.current, card_id, target_seat)
                except RuleError as error:
                    self._log({'event': 'illegal', 'error': str(error)})
                    self.end_turn()
        if self.phase != 'FINISHED':
            self.phase = 'TIMEOUT'
        return {'digest': self.digest(), 'winner': self.winner_team,
                'turns': self.turn, 'transcript': self.transcript}
