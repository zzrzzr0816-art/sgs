"""W12 评分辅助：选将、KeepScore、响应概率、牌堆计数与伤害估值。

全部函数只使用 `TaskContext` 暴露的公开信息：
- 已知牌（自己/队友手牌、公共装备与判定区、弃牌堆）；
- 公开的体力、手牌数、装备数；
- 技能目录中由 IR 推导的 `card_needs`。

未知牌只使用“牌库组成 − 已知牌”的多重集合，不读取任何位置信息。
"""
from __future__ import annotations

import math
from collections import Counter
from math import comb

from ..evaluation.base_utility import (
    BASE_UTILITY_GAIN,
    BASE_UTILITY_SCALE,
    CARD_ROLE_VALUE,
    DEFAULT_ROLE_VALUE,
    EQUIPMENT_ROLE_VALUE,
    FEATURE_WEIGHTS,
    POTENTIAL_GAIN,
    POTENTIAL_TERMINAL,
    REFERENCE_CARD_VALUE,
    REFERENCE_HAND_QUALITY,
    evaluate_features,
)

# ---- 出牌成本 ------------------------------------------------------------
# 把一张牌用于自身主要用途时的成本系数（与手牌用途宽度相乘）。
SPENT_CARD_COST = 0.05

# ---- T01 强度分量：把不可比的量映射到 [0,1] 的结构系数 -------------------
STRENGTH_HP_UNIT = 1.0
STRENGTH_ARMOR_UNIT = 0.5
STRENGTH_SKILL_UNIT = 0.5
STRENGTH_ACTIVE_UNIT = 0.25
STRENGTH_IRREVERSIBLE_UNIT = 0.05
STRENGTH_HP_REFERENCE = 4.0
STRENGTH_SKILL_REFERENCE = 3.0
STRENGTH_IRREVERSIBLE_REFERENCE = 8.0

# ---- T01 协同分量 --------------------------------------------------------
SYNERGY_SHARED_CARD = 1.0
SYNERGY_PRODUCED_FOR_ALLY = 0.75
SYNERGY_SAME_CLASS = 0.5
SYNERGY_REFERENCE = 4.0

# ---- T01 座位分量（P1..P4，规范 T01.4） ---------------------------------
SEAT_WEIGHTS = (0.40, 0.35, 0.15, 0.10)
SEAT_FIRST = 'P1'

# ---- 牌面分类 ------------------------------------------------------------
UNIVERSAL_SAVE_CARDS = frozenset({'桃', '无懈可击'})
SELF_SAVE_CARDS = frozenset({'酒'})
# 闪是防御牌，不是“可弃废牌”：弃牌与支付时必须保留。
DEFENSE_KEEP_CARDS = frozenset({'闪'})
# 出牌阶段可以主动使用的自我回复牌（桃对自己使用）。
SELF_HEAL_CARDS = frozenset({'桃'})
ATTACK_CARDS = frozenset({'杀', '火杀', '雷杀', '决斗', '火攻', '南蛮入侵',
                          '万箭齐发', '水淹七军', '借刀杀人'})
CONTROL_CARDS = frozenset({'过河拆桥', '顺手牵羊', '乐不思蜀', '兵粮寸断', '铁索连环'})
DRAW_CARDS = frozenset({'无中生有', '五谷丰登'})
EQUIPMENT_CATEGORIES = frozenset({'武器', '防具', '坐骑', '宝物', '装备牌'})
SLASH_EQUIVALENTS = frozenset({'杀', '火杀', '雷杀'})

# 伤害/救援估值时使用的常量（规范 7.2 特征公式的线性化，非策略权重）。
DEATH_HP = 1
ALIVE_SHARE = 0.5


def card_name(card: dict) -> str:
    effective = card.get('effective') or {}
    return effective.get('name') or card.get('name') or ''


def card_category(card: dict) -> str:
    effective = card.get('effective') or {}
    return effective.get('category') or card.get('category') or ''


def is_equipment(card: dict) -> bool:
    return card_category(card) in EQUIPMENT_CATEGORIES


# ---- 选将 ---------------------------------------------------------------
def character_profile(catalog, template_id: str) -> dict | None:
    character = catalog.for_character(template_id) if catalog is not None else None
    if character is None:
        return None
    base = character.get('baseState') or {}
    skills = character.get('skills') or []
    required: set[str] = set()
    produced: set[str] = set()
    for skill in skills:
        for requirement in skill.get('resourceRequirements') or []:
            selector = requirement.get('selector') or {}
            required.update(selector.get('names') or [])
            produced.update(requirement.get('outputs') or [])
    damage = sum(1 for skill in skills
                 for effect in skill.get('irreversibleEffects') or []
                 if effect.get('op') == 'DAMAGE')
    support = sum(1 for skill in skills
                  for effect in skill.get('irreversibleEffects') or []
                  if effect.get('op') in ('DRAW', 'HEAL', 'RECOVER'))
    return {
        'templateId': template_id,
        'name': character.get('name') or template_id,
        'hp': float(base.get('initial_hp', 4)),
        'armor': float(base.get('initial_armor', 0)),
        'skillCount': len(skills),
        'active': sum(1 for skill in skills
                      if skill.get('activationType') == 'ACTIVE'),
        'irreversible': sum(len(skill.get('irreversibleEffects') or [])
                            for skill in skills),
        'cardNeeds': sorted(required),
        'produced': sorted(produced),
        'damageSkills': damage,
        'supportSkills': support,
        'classes': dict(Counter(skill.get('skillClass') or 'NORMAL'
                                for skill in skills)),
    }


def strength(profile: dict) -> float:
    hp = profile['hp'] + STRENGTH_ARMOR_UNIT * profile['armor']
    skills = (STRENGTH_SKILL_UNIT * min(1.0, profile['skillCount'] / STRENGTH_SKILL_REFERENCE)
              + STRENGTH_ACTIVE_UNIT * profile['active'])
    irreversible = STRENGTH_IRREVERSIBLE_UNIT * min(
        1.0, profile['irreversible'] / STRENGTH_IRREVERSIBLE_REFERENCE)
    return (STRENGTH_HP_UNIT * (hp / STRENGTH_HP_REFERENCE)
            + skills + irreversible)


def synergy(left: dict, right: dict) -> float:
    shared = len(set(left['cardNeeds']) & set(right['cardNeeds']))
    produced = len(set(left['produced']) & set(right['cardNeeds']))
    produced += len(set(right['produced']) & set(left['cardNeeds']))
    same_class = sum(min(left['classes'].get(key, 0), right['classes'].get(key, 0))
                     for key in left['classes'])
    raw = (SYNERGY_SHARED_CARD * shared
           + SYNERGY_PRODUCED_FOR_ALLY * produced
           + SYNERGY_SAME_CLASS * same_class)
    return raw / SYNERGY_REFERENCE


def seat_value(profile: dict, seat: str, seat_order: list[str]) -> float:
    index = seat_order.index(seat) if seat in seat_order else 0
    weight = SEAT_WEIGHTS[index] if index < len(SEAT_WEIGHTS) else 0.0
    aggression = (profile['damageSkills']
                  / max(1, profile['damageSkills'] + profile['supportSkills']))
    # 先手位置奖励主动进攻，后手位置奖励支援/防守。
    if index == 0:
        return weight * aggression
    if index == len(SEAT_WEIGHTS) - 1:
        return weight * (1.0 - aggression)
    return weight * (0.5 * aggression + 0.5 * (1.0 - aggression))


def normalize(values: dict[str, float]) -> dict[str, float]:
    if not values:
        return {}
    low = min(values.values())
    high = max(values.values())
    if high - low <= 1e-12:
        return {key: 0.5 for key in values}
    return {key: (value - low) / (high - low) for key, value in values.items()}


def draft_score(profile: dict, teammate: dict | None, seat: str,
                seat_order: list[str], config: dict,
                counter: float = 0.5) -> float:
    weights = config['draft']
    return (weights['wStrength'] * strength(profile)
            + weights['wSynergy'] * (synergy(profile, teammate) if teammate else 0.0)
            + weights['wSeat'] * seat_value(profile, seat, seat_order)
            + weights['wCounter'] * counter)


def opening_score(hand: list[dict], character: dict | None, config: dict) -> dict:
    """T02：起手三选一评分（开放度 / 需求匹配 / 曲线）。"""
    weights = config['mulligan']
    required: set[str] = set()
    for skill in (character or {}).get('skills') or []:
        for requirement in skill.get('resourceRequirements') or []:
            required.update((requirement.get('selector') or {}).get('names') or [])
    names = [card_name(card) for card in hand]
    hand_size = max(1, len(hand))
    open_slots = (sum(1 for name in names if name in SLASH_EQUIVALENTS) / hand_size
                  + sum(1 for name in names if name in UNIVERSAL_SAVE_CARDS) / hand_size
                  + sum(1 for name in names if name in ATTACK_CARDS) / hand_size)
    openness = min(1.0, open_slots / 2.0)
    need_match = (sum(1 for name in names if name in required) / hand_size)
    playable = sum(1 for card in hand
                   if card_name(card) in ATTACK_CARDS
                   or card_name(card) in CONTROL_CARDS
                   or card_name(card) in DRAW_CARDS
                   or is_equipment(card))
    curve = min(1.0, playable / max(1, config['mulligan']['curveActions']))
    return {
        'openness': openness,
        'needMatch': need_match,
        'curve': curve,
        'score': (weights['wOpen'] * openness
                  + weights['wNeed'] * need_match
                  + weights['wCurve'] * curve),
    }


# ---- 手牌保留价值 -------------------------------------------------------
def role_value(card: dict) -> float:
    """牌的用途宽度，用于手牌质量、保留价值与出牌成本的统一计价。"""
    name = card_name(card)
    return CARD_ROLE_VALUE.get(
        name, EQUIPMENT_ROLE_VALUE if is_equipment(card) else DEFAULT_ROLE_VALUE)


def required_card_names(ctx) -> set[str]:
    names: set[str] = set()
    for skill in ctx.skills_of(ctx.actor):
        for requirement in skill.get('resourceRequirements') or []:
            names.update((requirement.get('selector') or {}).get('names') or [])
    return names


def keep_score(ctx, card: dict) -> float:
    """T11 KeepScore：使用牌价值 + 通用游玩价值 + 角色需求 − 可替代性。

    “通用游玩价值”取牌的用途宽度：杀/闪/桃这类每一手都能兑现的牌不能
    因为“角色技能不需要”而被当作可弃废牌，否则弃牌阶段会先丢掉防御牌
    和攻击牌，实战表现为既不还手也不闪避。
    """
    weights = ctx.config['htn']
    name = card_name(card)
    required = required_card_names(ctx)
    skills = ctx.skills_of(ctx.actor)
    use_value = 1.0 if name in required else 0.0
    optional_value = 1.0 if (name in UNIVERSAL_SAVE_CARDS
                             or name in SELF_SAVE_CARDS
                             or name in DEFENSE_KEEP_CARDS) else 0.0
    role_value_ = role_value(card)
    hits = 0
    for skill in skills:
        for requirement in skill.get('resourceRequirements') or []:
            if name in ((requirement.get('selector') or {}).get('names') or []):
                hits += 1
                break
    need = min(1.0, hits / max(1, len(skills)))
    replaceability = 1.0 - 1.0 / max(1, len(ctx.own_hand()))
    return (weights['keepWUse'] * (use_value + role_value_)
            + weights['keepWOptional'] * optional_value
            + weights['keepWNeed'] * need
            - weights['keepWCost'] * replaceability)


def spend_cost(config: dict, card: dict) -> float:
    """把一张牌用于自身主要用途时的机会成本。

    不能复用 `keep_score`：技能需求（use_value）会把“这张杀还能当技能
    材料”抬成 1.6，使 T07 认为出杀成本 0.072 高于对满体力敌人的伤害
    收益 0.054，于是整局不出杀。机会成本只应等于该牌的用途宽度。
    """
    return SPENT_CARD_COST * role_value(card)


def keep_scores(ctx) -> dict[str, float]:
    return {card['uid']: keep_score(ctx, card) for card in ctx.own_hand()}


# ---- 技能分支选项代价 ---------------------------------------------------
OPTION_DISABLE_COST = 0.02
OPTION_UNKNOWN_COST = 0.01


def option_cost(ctx, label: str) -> float:
    """把技能分支的 CHOOSE 标签换算成可比较的代价。

    标签来自技能 IR 的 `costs` 分支（如 `LOSE_HP`、`DISCARD_EQUIPMENT`、
    `DISABLE`）。代价必须与 `damage_utility` / `card_utility` 同一标尺，
    否则“弃一张牌”会被估成一张牌的 KeepScore（约 1.0），比 1 点伤害还大。
    """
    text = (label or '').upper()
    if 'HP' in text:
        return abs(damage_utility(ctx, ctx.actor, 1))
    if 'EQUIP' in text:
        count = len(ctx.public_player(ctx.actor).get('equipment') or [])
        return count * card_utility(ctx.config, EQUIPMENT_ROLE_VALUE)
    if 'DISCARD' in text or 'LOSE_CARD' in text:
        return card_utility(ctx.config, REFERENCE_CARD_VALUE)
    if 'DISABLE' in text or 'MARK' in text:
        return OPTION_DISABLE_COST
    return OPTION_UNKNOWN_COST


# ---- 响应与牌堆 ---------------------------------------------------------
def response_probability(ctx, target_id: str) -> float:
    hand = ctx.hand_count(target_id)
    settings = ctx.config['htn']
    probability = settings['unknownResponsePrior'] * (1.0 + hand) / 4.0
    probability = max(settings['responseProbabilityFloor'], min(1.0, probability))
    return probability


# ---- 公开防具/武器的攻防规则（卡牌规则常量，不是策略权重） ----------------
JUDGE_ARMOR = '八卦阵'
BLACK_SLASH_ARMOR = '仁王盾'
NORMAL_SLASH_ARMOR = '藤甲'
DAMAGE_CAP_ARMOR = '白银狮子'
ARMOR_IGNORE_WEAPON = '青釭剑'
EMPTY_HAND_WEAPON = '古锭刀'
FIRE_CONVERSION_WEAPON = '朱雀羽扇'
AOE_ARMOR_BLOCKED = frozenset({'南蛮入侵', '万箭齐发'})


def equipment_names(ctx, player_id: str) -> set[str]:
    """公开装备区的牌名；装备是明牌，可以直接用于命中率与伤害估计。"""
    names = set()
    for card in (ctx.public_player(player_id).get('equipment') or []):
        name = card_name(card)
        if isinstance(name, str) and name:
            names.add(name)
    return names


def attack_attributes(ctx, semantic, deck: dict) -> dict:
    """本次攻击的牌名、颜色、伤害属性与我方武器。

    颜色/属性决定仁王盾、藤甲是否完全挡下，以及火杀对藤甲的增伤；
    这些全部来自公开牌面与公开装备，不涉及隐藏信息。
    """
    cards = [deck[uid] for uid in semantic.cardIds if uid in deck]
    names = [name for name in (card_name(card) for card in cards)
             if isinstance(name, str) and name]
    effective = (cards[0].get('effective') or {}) if cards else {}
    color = None
    if cards:
        color = effective.get('color') or cards[0].get('color')
        if color is None:
            suit = effective.get('suit') or cards[0].get('suit')
            if suit in ('heart', 'diamond'):
                color = 'red'
            elif suit in ('spade', 'club'):
                color = 'black'
    weapons = equipment_names(ctx, ctx.actor)
    nature = 'NORMAL'
    if '火杀' in names or ('杀' in names and FIRE_CONVERSION_WEAPON in weapons):
        nature = 'FIRE'
    elif '雷杀' in names:
        nature = 'THUNDER'
    return {'names': names, 'color': color, 'nature': nature, 'weapons': weapons}


def armor_mitigation(ctx, target_id: str, attributes: dict) -> float:
    """目标公开防具对本次攻击的剩余命中系数。

    返回 0 表示被完全挡下（仁王盾挡黑杀、藤甲挡普通杀与南蛮/万箭），
    `八卦阵` 是额外的免费判定闪，按剩余牌堆红色比例折算命中率。
    """
    armor = equipment_names(ctx, target_id)
    if ARMOR_IGNORE_WEAPON in attributes.get('weapons', set()):
        armor = set()
    names = attributes.get('names') or []
    if NORMAL_SLASH_ARMOR in armor:
        if any(name in AOE_ARMOR_BLOCKED for name in names):
            return 0.0
        if '杀' in names and attributes.get('nature') == 'NORMAL':
            return 0.0
    if BLACK_SLASH_ARMOR in armor and attributes.get('color') == 'black' \
            and any(name in SLASH_EQUIVALENTS for name in names):
        return 0.0
    if JUDGE_ARMOR in armor:
        return max(0.0, 1.0 - ctx.red_card_probability())
    return 1.0


def attack_damage(ctx, target_id: str, attributes: dict) -> int:
    """本次攻击对目标的实际伤害点数（含武器与防具修正）。"""
    amount = 1
    weapons = attributes.get('weapons', set())
    armor = equipment_names(ctx, target_id)
    if ARMOR_IGNORE_WEAPON in weapons:
        armor = set()
    if EMPTY_HAND_WEAPON in weapons and ctx.hand_count(target_id) == 0:
        amount += 1
    if NORMAL_SLASH_ARMOR in armor and attributes.get('nature') == 'FIRE':
        amount += 1
    if DAMAGE_CAP_ARMOR in armor:
        amount = min(amount, 1)
    return amount


def unknown_card_counts(ctx) -> Counter:
    """牌库组成 − 已知牌；只使用公开信息。"""
    full: Counter = Counter()
    world = ctx.world
    if world is not None:
        for uid in getattr(world, 'cards', {}):
            full[world.cards[uid].printed_name] += 1
    known: Counter = Counter()
    for player_id in [ctx.actor, *ctx.allies()]:
        for card in ctx.known_hand(player_id) or []:
            known[card_name(card)] += 1
    for player_id in ctx.player_ids():
        for zone in ('equipment', 'judge'):
            for card in ctx.public_player(player_id).get(zone) or []:
                known[card_name(card)] += 1
    for card in ctx.public_state().get('discard_pile') or []:
        known[card_name(card)] += 1
    remaining: Counter = Counter()
    for name, count in full.items():
        left = count - known.get(name, 0)
        if left > 0:
            remaining[name] = left
    return remaining


def key_hit_probability(counts: Counter, key_names: set[str], draws: int) -> float:
    """不放回抽牌中至少命中一张关键牌的概率。"""
    total = sum(counts.values())
    key = sum(count for name, count in counts.items() if name in key_names)
    if total <= 0 or draws <= 0 or key <= 0:
        return 0.0
    if draws >= total:
        return 1.0
    miss = comb(total - key, draws) / comb(total, draws)
    return max(0.0, min(1.0, 1.0 - miss))


KEY_CARD_ROLE = 1.0


def card_utility(config: dict, role: float) -> float:
    """一张牌折算成与叶值同一标尺的效用增量。

    必须乘 `POTENTIAL_GAIN`：`damage_utility` / `delta` 返回的都是未饱和
    势能（tanh 原点斜率 × 加权特征和），手牌类收益如果只返回原始加权特征，
    就会比伤害小整整 1.9 倍，控制/摸牌/拆牌任务因此恒输给攻击与装备。
    """
    return (POTENTIAL_GAIN * role / REFERENCE_HAND_QUALITY
            * float(config['evaluation']['resourceWeight']))


def _card_utility(config: dict, role: float) -> float:
    return card_utility(config, role)


def key_card_utility(config: dict) -> float:
    """一张关键牌折算成与叶值同一标尺的效用增量。"""
    return _card_utility(config, KEY_CARD_ROLE)


def retained_value(config: dict, role: float) -> float:
    """牌在“手牌 → 装备区”之间转移时的保值量。

    装备牌不能当基本牌或锦囊打出，留在手里的唯一结局是最终被弃掉；装进空置
    装备栏后牌仍是自己的，只是换了区域。势能里手牌质量 z_Q 会因此下降
    `role / REFERENCE_HAND_QUALITY × resourceWeight`，用同一单价回补，
    表示这次转移不是资源损失。
    """
    return _card_utility(config, role)


def draw_utility(config: dict, draws: int) -> float:
    """摸 draws 张普通牌的效用增量。

    过牌/摸牌的收益必须用叶值标尺表达，才能和 T07 的伤害增量、T05 的
    装备增量直接比较；直接把 `p_hit × keepScore` 当作收益会让过牌任务
    在所有任务中虚高，导致引擎每回合优先过牌而几乎不出杀。
    """
    return max(0, int(draws)) * _card_utility(config, REFERENCE_CARD_VALUE)


# ---- 伤害估值（公开特征线性化） -----------------------------------------
def target_pressure(ctx, target_id: str) -> float:
    """同一阵营内的目标集火系数：剩余体力越低，1 点伤害越接近“减员”。

    同一队的两名敌人受到的伤害在势函数里只体现为该队体力总量的下降，
    与打谁无关；于是 T07 只能靠 `response_probability`（手牌越少越容易
    命中）区分目标，实战表现为把伤害摊给手牌最少的敌人，而不是集火残血。
    这里用“还需几次命中才能击杀”（剩余体力）的倒数刻画减员压力，并按
    目标所在阵营存活成员的平均值归一：只改变目标之间的相对次序，不改变
    “出一次杀 vs 装一件装备”的总体尺度，因此不需要新增可调权重。
    """
    hp = max(1, int(ctx.public_player(target_id).get('hp', 1)))
    team = ctx.team_of(target_id)
    side = [pid for pid in ctx.player_ids()
            if ctx.team_of(pid) == team
            and ctx.public_player(pid).get('alive', True)]
    if len(side) <= 1:
        return 1.0
    average = sum(1.0 / max(1, int(ctx.public_player(pid).get('hp', 1)))
                  for pid in side) / len(side)
    return (1.0 / hp) / average if average > 0 else 1.0


def damage_utility(ctx, target_id: str, damage: int = 1) -> float:
    """目标受到 damage 点伤害对我方队伍价值的增量估计。

    增量在未饱和的 U0 上计算：用 tanh 叶值差分时，局面已经明显偏向一方
    （例如我方只剩 1 点体力）会让每一击的收益都趋近 0，进攻方因此停止
    进攻。终局仍用 `POTENTIAL_TERMINAL` 保证“打死”一定压过其他动作。
    """
    features = evaluate_features(ctx.world, ctx.team_ref, ctx.config)
    z = dict(features['features'])
    weights = features['weights']
    before = POTENTIAL_GAIN * sum(weights[weight_key] * z[feature_key]
                                  for weight_key, feature_key in FEATURE_WEIGHTS)
    public = ctx.public_player(target_id)
    hp = int(public.get('hp', 0))
    # 濒死目标体力已经是 0：这次伤害就是致死点，救援窗口要按“阵亡代价”估值，
    # 不能因为 min(damage, hp) 得到 0 而认为“再挨一下无所谓”。
    dealt = min(damage, hp) if hp > 0 else (1 if damage > 0 else 0)
    if dealt <= 0:
        return 0.0
    root_team = ctx.team_of(ctx.actor)
    target_team = ctx.team_of(target_id)
    is_enemy = target_team != root_team
    side = [pid for pid in ctx.player_ids()
            if (ctx.team_of(pid) != root_team) == is_enemy]
    side_max_total = sum(max(1, int(ctx.public_player(pid).get('max_hp', 1)))
                         for pid in side)
    alive_side = sum(1 for pid in side if ctx.public_player(pid).get('alive', True))
    sign = 1.0 if is_enemy else -1.0
    # 该方体力比例下降：敌方下降 -> 我方 zH 上升；我方下降 -> zH 下降。
    z['zH'] = max(-1.0, min(1.0, z['zH'] + sign * dealt / max(1, side_max_total)))
    if hp - dealt <= 0 and alive_side:
        z['zA'] = max(-1.0, min(1.0, z['zA'] + sign * ALIVE_SHARE))
        z['zD'] = max(-1.0, min(1.0, z['zD'] + sign * 1.0 / alive_side))
    elif hp - dealt <= DEATH_HP and hp > DEATH_HP and alive_side:
        z['zD'] = max(-1.0, min(1.0, z['zD'] + sign * 1.0 / alive_side))
    after = POTENTIAL_GAIN * sum(weights[weight_key] * z[feature_key]
                                 for weight_key, feature_key in FEATURE_WEIGHTS)
    if is_enemy and hp - dealt <= 0 and alive_side <= 1:
        return POTENTIAL_TERMINAL - before
    # 集火系数只作用于同一阵营内的目标比较：队内势能差分看不出“打谁”，
    # 这里按剩余体力把伤害折算成减员进度，避免伤害被摊到满血敌人身上。
    return (after - before) * target_pressure(ctx, target_id)
