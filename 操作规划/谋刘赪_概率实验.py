# -*- coding: utf-8 -*-
"""谋刘赪残局概率实验：黑屏手牌采样 + 动作序列枚举 + 期望收益。

这是操作规划的算法原型，不是最终 GameWorld 集成：
- 只用这副牌/这几个技能做验证；
- 手牌未知，按 160 张牌堆采样；
- 动作序列枚举后逐样本模拟，比较期望伤害/掉血/牌差。
"""
from __future__ import annotations

import itertools
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / '卡牌数据' / 'golden_2v2.json').read_text(encoding='utf-8'))
COPIES = CATALOG['copies']

MY_HP = 3
ENEMY_HP = {'界张角': 3, '张飞': 4}
ALLY_HP = {'界刘禅': 3}
HAND_SIZES = {'界张角': 4, '张飞': 4, '界刘禅': 5}


@dataclass
class Card:
    name: str
    suit: str
    color: str
    rank: int | None = None


def card_from_copy(copy: dict) -> Card:
    return Card(copy['printed_name'], copy.get('printed_suit') or '',
                copy.get('color') or '', copy.get('printed_rank'))


@dataclass
class State:
    my_hand: list[Card]
    enemy_hands: dict[str, list[Card]]
    hp: dict[str, int] = field(default_factory=lambda: {'我': MY_HP, **ENEMY_HP, **ALLY_HP})
    marks: int = 0
    equipped: bool = False
    log: list[str] = field(default_factory=list)
    dead: bool = False
    invalid: bool = False
    rng: random.Random | None = None


def has(hand, name):
    return any(card.name == name for card in hand)


def take(hand, name):
    for index, card in enumerate(hand):
        if card.name == name:
            return hand.pop(index)
    return None


def count(hand, name):
    return sum(1 for card in hand if card.name == name)


def black_cards(hand):
    return [card for card in hand if card.color == 'black']


def discard_policy(target_hand, target_name):
    """被雌雄：优先弃非闪，其次闪；没牌就让对方摸。"""
    for index, card in enumerate(target_hand):
        if card.name != '闪':
            return target_hand.pop(index)
    if target_hand:
        return target_hand.pop(0)
    return None


def judge_spade(state):
    """简化判定：牌堆黑桃比例约 40/160。"""
    return state.rng.random() < 0.25


def thunder(state, target_name):
    """张角用闪后的雷击；有黑桃=2，有黑=1+回血，否则随机判定。"""
    hand = state.enemy_hands.get(target_name) or []
    if target_name != '界张角':
        return
    black = black_cards(hand)
    if any(card.suit == 'spade' for card in black):
        state.hp['我'] -= 2
        state.log.append('张角鬼道黑桃：雷击2')
        return
    if black:
        state.hp['我'] -= 1
        state.hp[target_name] += 1
        state.log.append('张角鬼道梅花：雷击1并回血')
        return
    if judge_spade(state):
        state.hp['我'] -= 2
        state.log.append('张角判定黑桃：雷击2')
    elif state.rng.random() < 0.25:
        state.hp['我'] -= 1
        state.hp[target_name] += 1
        state.log.append('张角判定梅花：雷击1并回血')
    else:
        state.log.append('张角判定非黑：雷击落空')


def respond_shan(state, target_name):
    hand = state.enemy_hands.get(target_name) or []
    if has(hand, '闪'):
        take(hand, '闪')
        if target_name == '界张角':
            thunder(state, target_name)
        return True
    return False


def damage(state, target_name, amount=1):
    if target_name in state.hp:
        state.hp[target_name] -= amount


def check_dead(state):
    if state.hp['我'] <= 0:
        state.dead = True


def draw_one(state):
    # 从剩余牌堆近似抽一张；不严格移除对手手牌，用于牌差估计
    copy = state.rng.choice(COPIES)
    state.my_hand.append(card_from_copy(copy))


def free_chai(state, target_name, depth=0):
    """掠影免费过河拆桥。"""
    if depth > 4:
        return
    hand = state.enemy_hands.get(target_name) or []
    if hand:
        hand.pop(state.rng.randrange(len(hand)))
        state.log.append(f'免费拆{target_name}')
    state.marks += 1
    if state.marks >= 2:
        state.marks -= 2
        draw_one(state)
        free_sha(state, '界张角' if state.hp['界张角'] > 0 else '张飞', depth + 1)


def free_sha(state, target_name, depth=0):
    """莺舞免费杀。"""
    if depth > 4:
        return
    if not can_sha(state, target_name):
        target_name = '界张角'
    if not can_sha(state, target_name):
        return
    state.marks += 1
    state.log.append(f'免费杀{target_name}')
    if not respond_shan(state, target_name):
        damage(state, target_name, 1)
    if state.marks >= 2:
        state.marks -= 2
        draw_one(state)
        free_chai(state, '界张角' if state.hp['界张角'] > 0 else '张飞', depth + 1)


def can_sha(state, target_name):
    """1 号位到 3 号位距离 2；默认攻击范围 1，需要武器（雌雄）才能杀张飞。"""
    if target_name == '张飞':
        return state.equipped
    return True


def play_sha(state, target_name):
    if not can_sha(state, target_name):
        state.invalid = True
        return
    take(state.my_hand, '杀')
    state.marks += 1
    state.log.append(f'杀{target_name}')
    if state.equipped:
        discarded = discard_policy(state.enemy_hands.get(target_name) or [], target_name)
        if discarded is not None:
            state.log.append(f'{target_name}弃{discarded.name}')
        else:
            draw_one(state)
    if not respond_shan(state, target_name):
        damage(state, target_name, 1)
    if state.marks >= 2:
        state.marks -= 2
        draw_one(state)
        free_chai(state, '界张角' if state.hp['界张角'] > 0 else '张飞')


def play_chai(state, target_name):
    take(state.my_hand, '过河拆桥')
    state.marks += 1
    hand = state.enemy_hands.get(target_name) or []
    if hand:
        hand.pop(state.rng.randrange(len(hand)))
    state.log.append(f'拆{target_name}')
    if state.marks >= 2:
        state.marks -= 2
        draw_one(state)
        free_sha(state, '界张角' if state.hp['界张角'] > 0 else '张飞')


def play_wanjian(state):
    take(state.my_hand, '万箭齐发')
    targets = ['界张角', '张飞', '界刘禅']
    state.marks += sum(1 for name in targets if state.hp[name] > 0)
    state.log.append('万箭齐发')
    for name in targets:
        if state.hp[name] <= 0:
            continue
        if not respond_shan(state, name):
            damage(state, name, 1)
    if state.marks >= 2:
        state.marks -= 2
        draw_one(state)
        free_sha(state, '界张角' if state.hp['界张角'] > 0 else '张飞')


def play_wugu(state):
    take(state.my_hand, '五谷丰登')
    state.marks += 1
    revealed = [card_from_copy(state.rng.choice(COPIES)) for _ in range(4)]
    priority = ['酒', '杀', '闪', '桃', '无懈可击']
    pick = None
    for name in priority:
        pick = next((card for card in revealed if card.name == name), None)
        if pick:
            break
    pick = pick or revealed[0]
    state.my_hand.append(pick)
    state.log.append(f'五谷拿{pick.name}')
    if state.marks >= 2:
        state.marks -= 2
        draw_one(state)
        free_sha(state, '界张角' if state.hp['界张角'] > 0 else '张飞')


def clone(state):
    return State([Card(c.name, c.suit, c.color, c.rank) for c in state.my_hand],
                 {name: [Card(c.name, c.suit, c.color, c.rank) for c in hand]
                  for name, hand in state.enemy_hands.items()},
                 dict(state.hp), state.marks, state.equipped, list(state.log), state.dead)


def evaluate(state):
    if state.invalid:
        return -5.0
    if state.dead or state.hp['我'] <= 0:
        return -20.0
    enemy_damage = (3 - max(0, state.hp['界张角'])) + (4 - max(0, state.hp['张飞']))
    kills = int(state.hp['界张角'] <= 0) + int(state.hp['张飞'] <= 0)
    ally_damage = 3 - max(0, state.hp['界刘禅'])
    card_adv = len(state.my_hand) - 5
    return (enemy_damage * 1.0 + kills * 3.0 - (3 - max(0, state.hp['我'])) * 1.5
            - ally_damage * 0.8 + card_adv * 0.2 + state.marks * 0.1)


def run_sequence(sequence, enemy_hands, my_hand, rng):
    state = State(
        [Card(c.name, c.suit, c.color, c.rank) for c in my_hand],
        {name: [Card(c.name, c.suit, c.color, c.rank) for c in hand]
         for name, hand in enemy_hands.items()},
        rng=rng)
    for action in sequence:
        if state.invalid or state.dead or state.hp['我'] <= 0:
            break
        kind = action[0]
        if kind == 'equip':
            state.equipped = True
        elif kind == 'sha':
            if has(state.my_hand, '杀'):
                play_sha(state, action[1])
        elif kind == 'sha_extra':
            if has(state.my_hand, '杀'):
                play_sha(state, action[1])
        elif kind == 'chai':
            if has(state.my_hand, '过河拆桥'):
                play_chai(state, action[1])
        elif kind == 'wanjian':
            if has(state.my_hand, '万箭齐发'):
                play_wanjian(state)
        elif kind == 'wugu':
            if has(state.my_hand, '五谷丰登'):
                play_wugu(state)
    return evaluate(state), state


def sample_enemy_hands(my_hand_cards, rng):
    # 去掉我的已知牌后，从剩余牌堆采样
    remaining = []
    used = list(my_hand_cards)
    for copy in COPIES:
        card = card_from_copy(copy)
        if used and any(c.name == card.name for c in used):
            used.pop(next(i for i, c in enumerate(used) if c.name == card.name))
            continue
        remaining.append(card)
    rng.shuffle(remaining)
    hands = {}
    cursor = 0
    for name, size in HAND_SIZES.items():
        hands[name] = remaining[cursor:cursor + size]
        cursor += size
    return hands


def sequence_candidates():
    cards = ['equip', 'sha', 'sha_extra', 'chai', 'wanjian', 'wugu']
    sequences = []
    for length in range(0, 7):
        for perm in itertools.permutations(cards, length):
            # 装备/五谷/万箭无目标；杀、拆分别选张角/张飞
            targets = [[]]
            for action in perm:
                if action in ('sha', 'sha_extra', 'chai'):
                    targets = [t + [(action, name)] for t in targets for name in ('界张角', '张飞')]
                else:
                    targets = [t + [(action,)] for t in targets]
            sequences.extend(targets)
    return sequences


def main():
    rng = random.Random(20261212)
    my_hand = [Card(name, '', '') for name in
               ('万箭齐发', '杀', '雌雄双股剑', '过河拆桥', '五谷丰登')]
    sequences = sequence_candidates()
    print('候选序列', len(sequences), '样本数 300')
    results = []
    for sequence in sequences:
        score = 0.0
        hp_loss = 0
        enemy_damage = 0
        for _ in range(300):
            hands = sample_enemy_hands(my_hand, rng)
            value, state = run_sequence(sequence, hands, my_hand, rng)
            score += value
            hp_loss += 3 - max(0, state.hp['我'])
            enemy_damage += ((3 - max(0, state.hp['界张角'])) +
                             (4 - max(0, state.hp['张飞'])))
        results.append((score / 300, hp_loss / 300, enemy_damage / 300, sequence))
    results.sort(key=lambda row: -row[0])
    for score, hp_loss, damage, sequence in results[:12]:
        text = ' → '.join(action[0] + (f'({action[1]})' if len(action) > 1 else '')
                          for action in sequence) or '（不出）'
        print(f'{score:6.2f}  伤害{damage:.2f}  掉血{hp_loss:.2f}  {text}')


if __name__ == '__main__':
    main()
