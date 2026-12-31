# -*- coding: utf-8 -*-
"""价值计算器 v0（按用户给定的价值维度实现）。

只做“算价值”，不做搜索、不训练、不接 LLM：
1. 座位武将价值（武将 × 座位）
2. 对手威胁排序（主攻/防范）
3. 手牌动态价值（进攻/防御/技能材料/阶段/局势）
4. 装备价值（依赖牌堆构成）
5. 机会价值（阶段、回合）
6. 资源调配价值（五谷、仁德/遗计/明鉴类转移）

所有权重集中在 WEIGHTS，方便按实际对局校准。
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 世界模型.card_models import rule_for  # noqa: E402

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
GOLDEN = ROOT / '卡牌数据' / 'golden_2v2.json'

SEATS = ('P1', 'P2', 'P3', 'P4')
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}
SEAT_ROLE = {
    1: '先手压制',   # 一号位：先手、强攻、首轮击杀
    2: '承压反打',   # 二号位：先挨打，重防御与反打
    3: '支点配合',   # 三号位：配合、资源调配
    4: '收尾资源',   # 四号位：收尾、资源与救援
}

WEIGHTS = {
    # 基础牌值：覆盖 160 张牌堆里的全部 43 种牌，没有默认值
    'card_base': {
        '杀': 4.0, '火杀': 5.0, '雷杀': 5.0, '闪': 4.0, '桃': 4.5, '酒': 2.5,
        '决斗': 4.0, '火攻': 3.5, '南蛮入侵': 4.0, '万箭齐发': 4.0,
        '借刀杀人': 3.0, '无懈可击': 4.0, '无中生有': 4.0,
        '过河拆桥': 3.5, '顺手牵羊': 4.0, '铁索连环': 2.5,
        '乐不思蜀': 3.5, '兵粮寸断': 3.0, '闪电': 2.5,
        '五谷丰登': 2.0, '桃园结义': 3.0,
        '八卦阵': 3.5, '仁王盾': 3.0, '藤甲': 3.0, '白银狮子': 3.5,
        '诸葛连弩': 4.5, '麒麟弓': 3.5, '雌雄双股剑': 3.5,
        '青龙偃月刀': 3.5, '丈八蛇矛': 3.5, '方天画戟': 3.0,
        '贯石斧': 3.0, '寒冰剑': 3.5, '古锭刀': 3.5, '青釭剑': 4.0,
        '朱雀羽扇': 3.5,
        '赤兔': 3.0, '的卢': 2.5, '爪黄飞电': 2.5, '绝影': 2.5,
        '大宛': 2.0, '紫骍': 2.0, '骅骝': 2.0,
    },
    'rank_k_bonus': 0.0,
    'red_slash_bonus': 0.2,
    'pindian_reward': 5.0,
    'pindian_option_weight': 0.6,
    'pindian_teammate_transfer': 0.5,
    'pindian_coordination_low': 0.4,
    'pindian_defense': 0.3,
    'pindian_deny_k': 3.0,
    'pindian_low_rank_cutoff': 5,
    'phase_attack': 1.15, 'phase_defense': 0.85,
    'offturn_attack': 0.55, 'offturn_defense': 1.35,
    'low_teammate_peach': 1.8,
    'wine_burst': 1.5,
    'seat_attack': {1: 1.15, 2: 1.0, 3: 0.95, 4: 1.05},
    'seat_defense': {1: 0.95, 2: 1.15, 3: 1.0, 4: 0.95},
    'general_hp': 2.0,
    'skill_active': 2.0,
    'skill_triggered': 1.5,
    'skill_locked': 1.0,
    'skill_offense': 1.0,
    'skill_defense': 1.0,
    'skill_support': 0.5,
    'equip_armor_base': 3.0,
    'equip_weapon_base': 3.0,
    'equip_horse': 2.0,
    'wugu_team_edge': 0.0,
}

ATTACK = {'杀', '火杀', '雷杀', '决斗', '火攻', '南蛮入侵', '万箭齐发', '借刀杀人'}
DEFENSE = {'闪', '桃', '无懈可击'}
EQUIP_CATEGORIES = ('武器', '防具', '坐骑（+1）', '坐骑（-1）')


def _load_pool():
    data = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))
    return {row['id']: row for row in data['generals']}


def _load_deck():
    data = json.loads(GOLDEN.read_text(encoding='utf-8'))
    counts = Counter(copy['printed_name'] for copy in data['copies'])
    red_slash = sum(1 for copy in data['copies']
                    if copy['printed_name'] in ('杀', '火杀', '雷杀')
                    and copy['printed_suit'] in ('heart', 'diamond'))
    return counts, red_slash / max(1, sum(counts.values()))


POOL = _load_pool()
DECK, RED_SLASH_RATIO = _load_deck()


def _load_copies():
    data = json.loads(GOLDEN.read_text(encoding='utf-8'))
    return data['copies']


GOLDEN_COPIES = _load_copies()
MISSING_CARD_VALUES = sorted(set(DECK) - set(WEIGHTS['card_base']))
if MISSING_CARD_VALUES:
    raise RuntimeError(f'价值表缺少牌：{MISSING_CARD_VALUES}')


def card_coverage():
    return {'deck_names': len(DECK), 'covered': len(WEIGHTS['card_base']), 'missing': MISSING_CARD_VALUES}


def _deck_copies():
    return GOLDEN_COPIES


def _rule(name):
    try:
        return rule_for(name) or {}
    except Exception:
        return {}


def _category(name):
    return (_rule(name) or {}).get('category') or ''


def _is_equipment(name):
    category = _category(name)
    return any(tag in category for tag in ('武器', '防具', '坐骑'))


def seat_role(seat):
    return SEAT_ROLE.get(int(str(seat)[1:]), '未知')


# ---------- 1. 武将价值 ----------

def _skill_profile(template_id):
    """从运行时模板读技能类型/时机，不凭空写武将强度。"""
    try:
        from 世界模型.runtime_compiler import load_character
        template = load_character(ROOT / '武将建模', template_id)
    except Exception:
        return {'hp': 4, 'skills': []}
    skills = []
    for skill in template.get('skills') or []:
        timings = {str((item or {}).get('event') or '') for item in skill.get('timing') or []}
        skills.append({'name': skill.get('name'), 'activation_type': skill.get('activation_type'),
                       'timings': timings})
    return {'hp': int((template.get('base_state') or {}).get('max_hp') or 4), 'skills': skills}


def general_value(template_id, seat):
    profile = _skill_profile(template_id)
    value = profile['hp'] * WEIGHTS['general_hp']
    for skill in profile['skills']:
        kind = skill['activation_type']
        value += {'ACTIVE': WEIGHTS['skill_active'],
                  'TRIGGERED_OPTIONAL': WEIGHTS['skill_triggered'],
                  'TRIGGERED_MANDATORY': WEIGHTS['skill_triggered'],
                  'LOCKED': WEIGHTS['skill_locked']}.get(kind, 0.5)
        timings = skill['timings']
        if any('CARD_USE' in t or 'DAMAGE_CAUSED' in t or 'CARD_USING' in t for t in timings):
            value += WEIGHTS['skill_offense']
        if any('DAMAGE_RECEIVING' in t or 'TARGET' in t for t in timings):
            value += WEIGHTS['skill_defense']
        if any('CARD_MOVE' in t or 'DRAW' in t for t in timings):
            value += WEIGHTS['skill_support']
    role = int(str(seat)[1:])
    if role == 1:
        value *= 1.10   # 先手回合更值钱
    elif role == 2:
        value *= 0.95   # 二号位更看能不能活过第一轮
    return round(value, 2)


def general_name(template_id):
    row = POOL.get(template_id) or {}
    return row.get('name') or template_id


# ---------- 2. 对手威胁 ----------

def opponent_threats(observation, my_seat):
    my_team = TEAM_OF.get(my_seat, 0)
    rows = []
    for pid in SEATS:
        if pid == my_seat or TEAM_OF.get(pid) == my_team:
            continue
        player = observation['players'].get(pid) or {}
        if not player.get('alive'):
            continue
        base = general_value(player.get('template_id'), pid)
        threat = base + player.get('hand_count', 0) * 1.2 + player.get('hp', 0) * 1.0
        rows.append({'seat': pid, 'general': general_name(player.get('template_id')),
                     'general_value': base, 'hp': player.get('hp'),
                     'hand': player.get('hand_count'), 'threat': round(threat, 2)})
    rows.sort(key=lambda row: -row['threat'])
    return rows


# ---------- 3. 手牌价值 ----------

def _context(observation, seat):
    player = observation['players'].get(seat) or {}
    phase = str((observation.get('phase') or {}).get('phase') or '').lower()
    own_turn = phase in ('play', 'prepare', 'draw', 'judge', 'discard')
    teammate_low = any(
        (observation['players'].get(pid) or {}).get('team') == player.get('team')
        and (observation['players'].get(pid) or {}).get('alive')
        and (observation['players'].get(pid) or {}).get('hp', 4) <= 1
        for pid in SEATS
    )
    enemy_count = sum(1 for pid in SEATS
                      if (observation['players'].get(pid) or {}).get('team') != player.get('team')
                      and (observation['players'].get(pid) or {}).get('alive'))
    return {'own_turn': own_turn, 'teammate_low': teammate_low,
            'enemy_count': enemy_count, 'phase': phase}


RANK_COUNTS = Counter(copy['printed_rank'] for copy in GOLDEN_COPIES)
RANK_TOTAL = sum(RANK_COUNTS.values()) or 1


def pindian_win_prob(rank):
    """按完整牌堆点数分布，估算拼点赢的概率（同点不算赢）。"""
    if not rank:
        return 0.0
    return sum(count for value, count in RANK_COUNTS.items() if value < rank) / RANK_TOTAL


RANK_KEYWORDS = ('拼点', '逐鹿', '点数')
# 明确“小点数更好”的技能；其余按大点数处理
LOW_RANK_SKILLS = {'武威', '圭志'}


def _pindian_owners(observation):
    """场上所有带“点数/拼点/逐鹿”技能的存活武将，以及他们要高点还是低点。"""
    owners = []
    for pid, player in (observation.get('players') or {}).items():
        if not player.get('alive'):
            continue
        row = POOL.get(player.get('template_id')) or {}
        for skill in row.get('skills') or []:
            text = str(skill.get('description') or '')
            name = str(skill.get('name') or '')
            if not any(keyword in text for keyword in RANK_KEYWORDS):
                continue
            direction = 'low' if (name in LOW_RANK_SKILLS or
                                   any(word in text for word in ('不大于', '点数小', '点数低'))) else 'high'
            owners.append({'seat': pid, 'team': TEAM_OF.get(pid), 'skill': name,
                           'direction': direction, 'wants_win': direction == 'high'})
    return owners


def _field_has_pindian(observation):
    return bool(_pindian_owners(observation))


def _rank_fit(rank, direction):
    win = pindian_win_prob(rank)
    return win if direction == 'high' else 1.0 - win


def pindian_option_value(card, observation, seat, current_value):
    """点数价值：按每个技能的“大点/小点”方向计算；没有相关技能时为 0。"""
    owners = _pindian_owners(observation)
    if not owners:
        return 0.0
    rank = card.get('rank') if isinstance(card, dict) else None
    if not rank:
        return 0.0
    reward = WEIGHTS['pindian_reward']
    team = TEAM_OF.get(seat)
    our = [owner for owner in owners if owner['team'] == team]
    enemy = [owner for owner in owners if owner['team'] != team]
    premium = 0.0

    mine = [owner for owner in our if owner['seat'] == seat]
    if mine:
        # 自己就是技能所有者：按技能方向算收益
        best = max(_rank_fit(rank, owner['direction']) for owner in mine)
        net = best * reward - current_value
        premium += max(0.0, net) * WEIGHTS['pindian_option_weight']
    elif our:
        # 队友需要点数：把合适的点数留给队友
        best = max(_rank_fit(rank, owner['direction']) for owner in our)
        transfer = best * reward * WEIGHTS['pindian_teammate_transfer'] - current_value * 0.2
        premium += max(0.0, transfer)
        # 配合队友“故意不赢”：队友要高点时自己留小点；队友要小点时自己留大点
        if any(owner['direction'] == 'high' for owner in our) and rank <= WEIGHTS['pindian_low_rank_cutoff']:
            premium += WEIGHTS['pindian_coordination_low']
        if any(owner['direction'] == 'low' for owner in our) and rank >= 10:
            premium += WEIGHTS['pindian_coordination_low']
    if enemy:
        # 敌方要的点数，我们手里有同向点数时有防守/扣留价值
        best = max(_rank_fit(rank, owner['direction']) for owner in enemy)
        premium += best * reward * WEIGHTS['pindian_defense']
    return max(0.0, premium)


def card_value(card, observation, seat):
    """单张牌在当前局面下的价值；返回 (value, reasons)。牌堆 43 种牌必须全部有基础值。"""
    name = card.get('name') if isinstance(card, dict) else str(card)
    suit = (card.get('suit') if isinstance(card, dict) else None)
    rank = (card.get('rank') if isinstance(card, dict) else None)
    if name not in WEIGHTS['card_base']:
        raise KeyError(f'价值表缺少牌：{name}')
    base = WEIGHTS['card_base'][name]
    reasons = [f'基础 {base}']
    context = _context(observation, seat)
    role = int(str(seat)[1:])
    value = base

    if name in ATTACK:
        factor = WEIGHTS['phase_attack'] if context['own_turn'] else WEIGHTS['offturn_attack']
        factor *= WEIGHTS['seat_attack'].get(role, 1.0)
        value *= factor
        reasons.append(f'进攻×{factor:.2f}')
    if name in DEFENSE:
        factor = WEIGHTS['phase_defense'] if context['own_turn'] else WEIGHTS['offturn_defense']
        factor *= WEIGHTS['seat_defense'].get(role, 1.0)
        value *= factor
        reasons.append(f'防御×{factor:.2f}')
    if name == '桃' and context['teammate_low']:
        value *= WEIGHTS['low_teammate_peach']
        reasons.append('队友濒死，桃升值')
    if name == '酒' and context['own_turn']:
        value *= WEIGHTS['wine_burst']
        reasons.append('自己回合，酒可酒杀')
    if _is_equipment(name):
        value = equipment_value(name, observation, seat)['value']
        reasons = [f'装备：{equipment_value(name, observation, seat)["reason"]}']
    if name in ('杀', '火杀', '雷杀') and suit in ('heart', 'diamond'):
        value += WEIGHTS['red_slash_bonus']
        reasons.append('红杀：不受仁王盾影响')
    option = pindian_option_value(card, observation, seat, value)
    if option > 0:
        value += option
        reasons.append(f'拼点选项 +{option:.2f}（点数 {rank}）')
    return round(value, 2), reasons


def all_name_values(observation, seat):
    """牌堆里每一种牌（含不同花色/点数）在当前局面下的价值。"""
    groups = {}
    for copy in _deck_copies():
        groups.setdefault(copy['printed_name'], []).append(copy)
    rows = []
    for name, copies in groups.items():
        values = []
        for copy in copies:
            card = {'name': name, 'suit': copy['printed_suit'], 'rank': copy['printed_rank']}
            values.append(card_value(card, observation, seat)[0])
        rows.append({'card': name, 'count': len(copies),
                     'min': round(min(values), 2), 'avg': round(sum(values) / len(values), 2),
                     'max': round(max(values), 2)})
    rows.sort(key=lambda row: -row['avg'])
    return rows


def hand_value(observation, seat):
    hand = (observation['players'].get(seat) or {}).get('hand') or []
    rows = []
    for card in hand:
        value, reasons = card_value(card, observation, seat)
        rows.append({'card': card.get('name'), 'suit': card.get('suit'),
                     'rank': card.get('rank'), 'value': value, 'reasons': reasons})
    rows.sort(key=lambda row: -row['value'])
    return {'cards': rows, 'total': round(sum(row['value'] for row in rows), 2)}


def _enemy_skill_text(observation, seat):
    texts = []
    for pid in SEATS:
        player = observation['players'].get(pid) or {}
        if TEAM_OF.get(pid) == TEAM_OF.get(seat) or not player.get('alive'):
            continue
        row = POOL.get(player.get('template_id')) or {}
        for skill in row.get('skills') or []:
            texts.append(str(skill.get('description') or ''))
    return ' '.join(texts)


def mulligan_targets(observation, seat):
    """按公开敌将技能给初始手牌目标加成：拼点→K，多刀→闪，自己爆发→杀/酒。"""
    enemy_text = _enemy_skill_text(observation, seat)
    targets = {}
    if '拼点' in enemy_text:
        targets['K'] = 2.0
    if any(word in enemy_text for word in ('多刀', '额外使用', '出杀次数', '不计入次数')):
        targets['闪'] = 2.0
    own = POOL.get((observation['players'].get(seat) or {}).get('template_id')) or {}
    own_text = ' '.join(str(skill.get('description') or '') for skill in own.get('skills') or [])
    if any(word in own_text for word in ('出牌阶段', '摸牌', '杀', '决斗')):
        targets['杀'] = 1.0
        targets['酒'] = 0.8
    return targets


def mulligan_keep_value(observation, seat):
    hand = hand_value(observation, seat)
    targets = mulligan_targets(observation, seat)
    rows = []
    for row in hand['cards']:
        bonus = 0.0
        reasons = list(row['reasons'])
        if row.get('rank') == 13 and 'K' in targets:
            bonus += targets['K']
            reasons.append('敌方有拼点，K 升值')
        if row['card'] in targets:
            bonus += targets[row['card']]
            reasons.append(f'目标牌型，{row["card"]} 升值')
        rows.append({**row, 'mulligan_value': round(row['value'] + bonus, 2), 'reasons': reasons})
    rows.sort(key=lambda item: -item['mulligan_value'])
    return {'targets': targets, 'cards': rows,
            'total': round(sum(item['mulligan_value'] for item in rows), 2)}


# ---------- 4. 装备价值（依赖牌堆构成） ----------

def _deck_ratios():
    total = sum(DECK.values()) or 160
    fire = DECK.get('火杀', 0) + DECK.get('火攻', 0) + DECK.get('朱雀羽扇', 0)
    return {'fire': fire / total, 'red_slash': RED_SLASH_RATIO}


def equipment_value(name, observation, seat):
    category = _category(name)
    ratios = _deck_ratios()
    if '防具' in category:
        if name == '藤甲':
            penalty = ratios['fire'] * 12
            value = WEIGHTS['equip_armor_base'] + 1.2 - penalty
            reason = f'藤甲：火伤占比 {ratios["fire"]:.1%}，得分 {value:.2f}'
        elif name == '仁王盾':
            value = WEIGHTS['equip_armor_base'] + (0.6 - ratios['red_slash'] * 4)
            reason = f'仁王盾：红杀占比 {ratios["red_slash"]:.1%}，得分 {value:.2f}'
        elif name == '八卦阵':
            value = WEIGHTS['equip_armor_base'] + 0.8
            reason = '八卦阵：通用防御'
        else:
            value = WEIGHTS['equip_armor_base']
            reason = f'{name}：通用防具'
    elif '武器' in category:
        value = WEIGHTS['equip_weapon_base']
        reason = f'{name}：武器基础'
    else:
        value = WEIGHTS['equip_horse']
        reason = f'{name}：坐骑'
    return {'value': round(value, 2), 'reason': reason}


# ---------- 5. 机会价值 ----------

def opportunity_value(observation, seat):
    player = observation['players'].get(seat) or {}
    if not player.get('alive'):
        return {'play': 0.0, 'draw': 0.0, 'judge': 0.0, 'total': 0.0}
    hand = hand_value(observation, seat)
    attack = sum(row['value'] for row in hand['cards']
                 if row['card'] in ATTACK)
    defense = sum(row['value'] for row in hand['cards']
                  if row['card'] in DEFENSE)
    judge = sum(row['value'] for row in hand['cards']
                if row['card'] in ('乐不思蜀', '兵粮寸断', '闪电'))
    play = round(attack * 0.6 + hand['total'] * 0.2, 2)
    draw = round(sum(DECK.values()) / max(1, len(DECK)) * 2, 2)
    total = round(play + draw * 0.5 - judge * 0.3, 2)
    return {'play': play, 'draw': draw, 'judge': round(judge, 2), 'total': total}


# ---------- 6. 资源调配 ----------

def _best_fit(rank, owners, team):
    return max((_rank_fit(rank, owner['direction'])
                for owner in owners if owner['team'] == team), default=0.0)


def allocation_transfer_value(cards, giver_seat, recipient_seat, observation):
    """仁德/遗计/明鉴这类“给牌”的团队价值。"""
    team_gain = 0.0
    details = []
    owners = _pindian_owners(observation)
    same_team = TEAM_OF.get(giver_seat) == TEAM_OF.get(recipient_seat)
    for card in cards:
        before = card_value(card, observation, giver_seat)[0]
        after = card_value(card, observation, recipient_seat)[0]
        rank = card.get('rank') if isinstance(card, dict) else None
        if same_team:
            delta = after - before
            fit = _best_fit(rank, owners, TEAM_OF.get(recipient_seat)) if rank else 0.0
            if fit:
                delta += fit * WEIGHTS['pindian_reward'] * WEIGHTS['pindian_teammate_transfer']
        else:
            delta = -before
            fit = _best_fit(rank, owners, TEAM_OF.get(recipient_seat)) if rank else 0.0
            if fit:
                delta -= fit * WEIGHTS['pindian_deny_k']
        team_gain += delta
        details.append({'card': card.get('name'), 'rank': rank, 'giver': giver_seat,
                        'recipient': recipient_seat, 'delta': round(delta, 2)})
    return {'team_gain': round(team_gain, 2), 'details': details}


def wugu_value(revealed_cards, observation, user_seat):
    """五谷丰登：按座次从使用者开始依次选牌，返回团队净收益。"""
    order = [pid for pid in (SEATS[(SEATS.index(user_seat) + i) % 4] for i in range(4))
             if (observation['players'].get(pid) or {}).get('alive')]
    owners = _pindian_owners(observation)
    our_team = TEAM_OF.get(user_seat)
    enemy_team = 1 - our_team
    remaining = list(revealed_cards)
    picks = []
    for pid in order:
        if not remaining:
            break
        scored = []
        for card_index, card in enumerate(remaining):
            value = card_value(card, observation, pid)[0]
            rank = card.get('rank') if isinstance(card, dict) else None
            if rank and TEAM_OF.get(pid) == our_team:
                # 优先拿符合我方技能方向的点数，同时扣留敌方需要的点数
                value += _best_fit(rank, owners, our_team) * WEIGHTS['pindian_reward'] * 0.5
                value += _best_fit(rank, owners, enemy_team) * WEIGHTS['pindian_deny_k'] * 0.5
            scored.append((value, card_index, card, card_value(card, observation, pid)[0]))
        _, card_index, card, base_value = max(scored, key=lambda item: item[0])
        remaining.pop(card_index)
        picks.append({'seat': pid, 'card': card.get('name'),
                      'rank': card.get('rank') if isinstance(card, dict) else None,
                      'value': round(base_value, 2)})
    deny = 0.0
    if owners:
        for pick in picks:
            if TEAM_OF.get(pick['seat']) == our_team:
                continue
            rank = pick.get('rank')
            if rank:
                deny += _best_fit(rank, owners, enemy_team) * WEIGHTS['pindian_deny_k']
    our = sum(pick['value'] for pick in picks if TEAM_OF.get(pick['seat']) == our_team)
    enemy = sum(pick['value'] for pick in picks if TEAM_OF.get(pick['seat']) != our_team)
    return {'order': order, 'picks': picks, 'our_value': round(our, 2),
            'enemy_value': round(enemy, 2), 'deny_k': round(deny, 2),
            'team_net': round(our - enemy - deny, 2)}


# ---------- 汇总 ----------

def report(observation, seat):
    player = observation['players'].get(seat) or {}
    generals = {}
    for pid in SEATS:
        data = observation['players'].get(pid) or {}
        generals[pid] = {'general': general_name(data.get('template_id')),
                         'seat_role': seat_role(pid),
                         'value': general_value(data.get('template_id'), pid),
                         'alive': data.get('alive')}
    hand = hand_value(observation, seat)
    opportunity = opportunity_value(observation, seat)
    equipment_rows = []
    for item in player.get('equipment') or []:
        name = item.get('name')
        equipment_rows.append({'name': name, **equipment_value(name, observation, seat)})
    return {
        'seat': seat,
        'seat_role': seat_role(seat),
        'generals': generals,
        'opponent_threats': opponent_threats(observation, seat),
        'hand': hand,
        'equipment': equipment_rows,
        'opportunity': opportunity,
        'general_total': round(sum(row['value'] for pid, row in generals.items()
                                    if TEAM_OF.get(pid) == TEAM_OF.get(seat)), 2),
        'team_value_estimate': round(
            hand['total'] + opportunity['total']
            + sum(row['value'] for pid, row in generals.items()
                  if TEAM_OF.get(pid) == TEAM_OF.get(seat)), 2),
    }


if __name__ == '__main__':
    # 演示：开一局，打印 P1 的当前价值；--all 打印 43 种牌的完整价值表
    import argparse
    import random
    from 世界模型 import GameWorld
    from 自博弈.GameWorld训练 import biao_templates
    parser = argparse.ArgumentParser()
    parser.add_argument('--all', action='store_true', help='打印牌堆全部 43 种牌的价值')
    parser.add_argument('--seat', default='P1')
    parser.add_argument('--seed', type=int, default=17)
    args = parser.parse_args()
    templates = random.Random(args.seed).sample(biao_templates(), 4)
    world = GameWorld(templates, seed=args.seed)
    world.command('start_match', skill_choices={p + ':' + s: [False] * 100
                                                for p, s in world.standard_runtime.installed})
    observation = world.observe(args.seat)
    if args.all:
        print(json.dumps(card_coverage(), ensure_ascii=False))
        for row in all_name_values(observation, args.seat):
            print(f"{row['card']:<6} 张数={row['count']:<2} "
                  f"价值 {row['min']:.2f} / {row['avg']:.2f} / {row['max']:.2f}")
    else:
        print(json.dumps(report(observation, args.seat), ensure_ascii=False, indent=2))
