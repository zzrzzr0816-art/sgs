# -*- coding: utf-8 -*-
"""计分规则表：把「文本 → 计分项」的修正规则从散落的 if 收敛成一张表。

一行一条规则，四个字段：
    id      规则名（出现在审计输出里，方便定位）
    when    命中正则
    unless  命中但应当跳过的正则（可选）
    num     when 里表示数量的分组序号（1 起，可选）；填了就能在 ops 里写 'g'
    ops     动作列表，按顺序执行：
              ('max',  项, 值)   取较大值（等价于“至少”）
              ('add',  项, 值)   累加
              ('cap',  项, 值)   取较小值（封顶）
              ('zero', 项)       清零
              ('factor', 项, 值) 乘算因子：多条命中取**最小**因子，最后统一乘一次

设计约束（和项目 AGENTS.md 一致）：
- 表里只写“文本长什么样 → 计多少”，不出现任何武将名或技能名分支；
- 新增机制 = 加一行，不改函数结构；
- 所有条目可被 _audit() 逐条列出命中次数，便于判断哪条规则从来没命中过（死规则）。
"""
import re

NUM = {'零': 0, '一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5,
       '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _num(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    value = str(value).strip()
    if value.isdigit():
        return int(value)
    return NUM.get(value)


def _value(rule, match, num_fn):
    kind = rule.get('value')
    if kind == 'g' and rule.get('num'):
        return float(num_fn(match.group(rule['num'])) or 1)
    return float(rule.get('value') or 0)


def _apply_ops(rule, match, counts, factors, num_fn):
    for op in rule['ops']:
        action, item = op[0], op[1]
        if action == 'zero':
            counts[item] = 0.0
            continue
        value = _value(rule, match, num_fn) if len(op) < 3 else float(op[2])
        if action == 'max':
            counts[item] = max(counts.get(item, 0.0), value)
        elif action == 'add':
            counts[item] = counts.get(item, 0.0) + value
        elif action == 'cap':
            counts[item] = min(counts.get(item, 0.0), value)
        elif action == 'factor':
            factors[item] = min(factors.get(item, 1.0), value)


RULES = [
    # ── 牌量 / 资源 ───────────────────────────────────────────────
    {'id': 'conditions_count', 'note': '每满足以下一项 → 按条件条数计摸牌（上限 3）',
     'when': r'每满足以下一项[^。]{0,100}',
     'num': 0, 'ops': [('max', '摸牌', 3)],
     'count': r'(?:^|[；;。\s：:])[1-9][.、)）]'},

    {'id': 'resource_points', 'note': '获得 4 点[谋略值] / N 个标记 → 按点数计资源',
     'when': r'获得([一二两三四五六\d])[点个]([^。；]{0,6}?)(?:谋略值|标记|粮|星|符|令牌|灵)',
     'num': 1, 'value': 'g', 'ops': [('max', '装备/标记')]},

    {'id': 'hand_limit', 'note': '手牌上限+N → +1 约等于半张牌的持续价值',
     'when': r'手牌上限\+?([一二三四五\d])',
     'num': 1, 'value': 'g', 'ops': [('add', '摸牌', 0.5)]},

    {'id': 'discard_per_head', 'note': '弃置至多 N 名…各一张牌 → 拆牌按人头',
     'when': r'弃置至多([一二两三四五六\d])名[^。]{0,12}?各(?:一|1)张牌',
     'num': 1, 'value': 'g', 'ops': [('add', '拆牌')]},

    {'id': 'gift_single_card', 'note': '令一名其他角色获得其中一张 / 获得你一张手牌 → 送牌半份',
     'when': r'(?:令一名其他角色获得其中一张牌|获得你一张手牌|获得你一张牌)',
     'ops': [('add', '给牌/保核', 0.5)]},

    {'id': 'gift_single_cap', 'note': '（已停用）全局封顶太粗，改为只在反间型内封顶',
     'when': r'(?!)', 'ops': []},

    # ── 成长/成器任务的解锁条件，不是技能自己打出的伤害 ──────────────
    {'id': 'mission_cum_damage', 'note': '「进学：你累计造成3点伤害」是解锁条件，不能当成本技能造成 3 点',
     'when': r'进学[^。；]{0,24}累计造成', 'ops': [('zero', '杀伤害', 0)]},

    # ── 反间型二选一 ─────────────────────────────────────────────
    {'id': 'fork_card_once', 'note': '反间型：牌只流动一次，清顺牌、给牌半份且封顶 1.0',
     'when': r'若其选择的牌不是你本次摸的牌|若此牌的花色与其所选',
     'ops': [('zero', '顺牌'), ('max', '给牌/保核', 0.5), ('cap', '给牌/保核', 1.0)]},

    {'id': 'fork_card_once_v2', 'note': '界反间式：交给队友 + 选择一项 + 失去体力，同样只算一份',
     'when': r'^(?=[\s\S]*交给一名其他角色)(?=[\s\S]*选择一项)(?=[\s\S]*失去1点体力)',
     'ops': [('zero', '顺牌'), ('max', '给牌/保核', 0.5), ('cap', '给牌/保核', 1.0)]},

    # ── 条件伤害折算 ─────────────────────────────────────────────
    {'id': 'p_suit_diff', 'note': '花色不同 ≈ 3/4',
     'when': r'花色不同|花色与其所选的花色不同', 'ops': [('factor', '直伤', 0.75)]},
    {'id': 'p_color_same', 'note': '颜色相同 ≈ 1/2',
     'when': r'颜色相同', 'ops': [('factor', '直伤', 0.5)]},
    {'id': 'p_not_drawn', 'note': '选的不是本次摸的牌 ≈ 1/2',
     'when': r'其选择的牌不是你本次摸的牌|不是本次摸的牌', 'ops': [('factor', '直伤', 0.5)]},
    {'id': 'p_two_choice', 'note': '对方二选一（弃牌 or 掉血）≈ 0.6',
     'when': r'选择一项(?=[^。]*失去[^。]{0,4}体力)', 'ops': [('factor', '直伤', 0.6)]},

    # ── 顺牌 / 送牌方向修正 ───────────────────────────────────────
    {'id': 'self_hp_loss_trigger', 'note': '“当你失去体力后”是触发条件，不是代价',
     'when': r'当你失去[^。；]{0,6}体力', 'ops': [('zero', '自损体力')]},

    {'id': 'steal_all_hand', 'note': '获得其所有手牌 → 按 4 张顺牌',
     'when': r'获得其所有手牌', 'ops': [('max', '顺牌', 4.0)]},

    {'id': 'steal_per_head', 'note': '每名其他角色区域里一张 → 2v2 按 3 张',
     'when': r'每名其他角色(?=[^。]*(?:一张牌|各一张))', 'ops': [('max', '顺牌', 3.0)]},

    {'id': 'gift_two', 'note': '至多两张手牌交给 → 给两张',
     'when': r'至多两张手牌交给', 'ops': [('max', '给牌/保核', 2.0)]},

    {'id': 'from_discard', 'note': '获得其弃置的牌是捡弃牌，不是顺牌',
     'when': r'获得其[^。；]{0,4}弃置[^。；]{0,6}牌',
     'ops': [('zero', '顺牌'), ('max', '摸牌', 2.0)]},

    {'id': 'from_pile', 'note': '从弃牌堆获得牌按摸牌算',
     'when': r'弃牌堆(?=[^。]*获得)', 'ops': [('zero', '顺牌'), ('max', '摸牌', 1.0)]},

    {'id': 'gain_random_card', 'note': '随机获得【X】取的是牌堆/随机牌，不是从对手手里拿，方向应记摸牌',
     'when': r'随机获得(?:一张)?【', 'ops': [('zero', '顺牌'), ('max', '摸牌', 0.9)]},

    {'id': 'draw_stage_not_draw', 'note': '「摸牌阶段」「摸牌数+1」是阶段名/修饰语，不是多摸牌收益，防止同一段反复累加',
     'when': r'摸牌阶段|摸牌数', 'ops': [('cap', '摸牌', 2.0)]},

    {'id': 'extra_draw_phase', 'note': '把弃牌阶段改成摸牌阶段 = 每回合多一个摸牌阶段（多摸 2 张）',
     'when': r'弃牌阶段改为摸牌阶段', 'ops': [('max', '摸牌', 3.0)]},

    {'id': 'unlimited_kill', 'note': '「使用牌无次数限制」才是无限出杀；「此杀不计入次数」只是这一张不占次数，不能给满值',
     'when': r'无次数限制', 'unless': r'选择一项',
     'ops': [('max', '多刀/额外目标', 2.0)]},

    {'id': 'heal_enemy', 'note': '先夺对方的牌、再令其回血（义绝红色分支）是对敌补偿，不是我方治疗',
     'when': r'获得此牌[^。；]{0,30}回复', 'ops': [('factor', '回血', 0.25)]},

    {'id': 'stack_repeat_damage', 'note': '枭捷型：目标“本回合受到的伤害+1”可反复施加，按 3 层常态',
     'when': r'受到的伤害\+1(?=[\s\S]*无次数限制)', 'unless': r'选择一项',
     'ops': [('max', '加伤', 3.0)]},

    {'id': 'discard_then_gain', 'note': '弃置对手手牌并从中拿走一部分 = 拆牌 + 顺牌，两份收益',
     'when': r'弃置其[^。；]{0,12}手牌[^。；]{0,24}获得其中',
     'ops': [('add', '拆牌', 1.0)]},

    {'id': 'per3_cards', 'note': '每使用或打出 3 张牌触发一次（一回合约 1 次），锁定技无发动难度',
     'when': r'每使用或打出[三3]张牌', 'ops': [('add', '摸牌', 0.9), ('zero', '发动难度')]},

    {'id': 'per5_cards', 'note': '每使用或打出 5 张牌触发一次（一回合约 0.45 次）',
     'when': r'每使用或打出[五5]张牌', 'ops': [('add', '摸牌', 0.45)]},

    {'id': 'per8_cards', 'note': '每使用或打出 8 张牌触发一次（一回合约 0.2 次）',
     'when': r'每使用或打出[八8]张牌', 'ops': [('add', '摸牌', 0.2)]},

    # ── 命中 / 多刀 ─────────────────────────────────────────────
    {'id': 'no_response', 'note': '不能响应 / 不可响应 → 强命',
     'when': r'不能被【闪】响应|不能响应|不可响应', 'ops': [('max', '强命', 1.0)]},

    {'id': 'weapon_builtin', 'note': '视为装备着【X】= 自带武器：距离 +1、无视防具算半份强命',
     'when': r'视为(?:你)?装备着【', 'ops': [('max', '距离/范围', 1.0)]},

    {'id': 'weapon_builtin_pierce', 'note': '自带武器且写明无视（防具）→ 再加半份强命',
     'when': r'视为(?:你)?装备着【[^。]{0,40}无视', 'ops': [('max', '强命', 0.5)]},

    {'id': 'pindian', 'note': '拼点类：约一半概率成立，按半份控场',
     'when': r'拼点', 'ops': [('max', '锁技能/无效', 0.5)]},

    {'id': 'mark_quoted', 'note': '获得一个「XX」标记',
     'when': r'获得(?:一|[1-9])个[“"][^”"]{1,6}[”"]标记', 'ops': [('max', '装备/标记', 1.0)]},

    {'id': 'draw_both', 'note': '你和他各摸一张 → 队友也摸牌',
     'when': r'各摸[一二两三四\d]?张牌', 'ops': [('add', '摸牌', 1.0)]},

    {'id': 'extra_kill', 'note': '可以多使用一张【杀】→ 多刀',
     'when': r'多使用一张【杀】', 'ops': [('add', '多刀/额外目标', 1.0)]},
]

_HITS = {}


def apply(text, counts, num_fn=_num):
    """按表执行修正。返回本次命中的规则 id 列表（审计用）。"""
    factors = {}
    hit = []
    for rule in RULES:
        match = re.search(rule['when'], text)
        if not match:
            continue
        if rule.get('unless') and re.search(rule['unless'], text):
            continue
        if rule.get('count'):
            # 特例：数量不在正则分组里，而是数文本里列了几条
            rule = dict(rule)
            rule['ops'] = [('max', '摸牌', min(3, max(1, len(re.findall(rule['count'], text)))))]
            _apply_ops(rule, match, counts, factors, num_fn)
        else:
            _apply_ops(rule, match, counts, factors, num_fn)
        hit.append(rule['id'])
        _HITS[rule['id']] = _HITS.get(rule['id'], 0) + 1
    for item, factor in factors.items():
        counts[item] = counts.get(item, 0.0) * factor
    return hit


def audit():
    """规则命中次数，用来找从来没命中的死规则。"""
    return sorted(_HITS.items(), key=lambda kv: -kv[1])