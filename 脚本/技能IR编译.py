# -*- coding: utf-8 -*-
"""技能 IR 编译器：原文 -> 结构化 IR。

铁律（对应项目约定）：
  1. 时机必须落到标准 EVENT / WINDOW ID，禁止自由字符串；
  2. 条件、费用、目标、效果、次数、持续时间必须是独立字段，不许揉进一句话；
  3. 分支必须拆成 options[]，每个分支自己带条件与效果；
  4. 解析不出来的，写进 gaps[] 并标 partial/fail —— 不猜、不用默认值填。

输出：
  规则资产/枚举_标准.json          封闭枚举表
  规则资产/技能IR_结构化.json       706 技能的结构化结果
  输出报告/IR编译覆盖率.md          覆盖率、gap 分布、样例
"""
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parent.parent
ASSET = ROOT / '规则资产'
REPORT = ROOT / '输出报告'

# ---------------------------------------------------------------- 标准枚举
EVENTS = {
    'EVENT.PHASE_START': '阶段开始时',
    'EVENT.PHASE_END': '阶段结束时',
    'EVENT.TURN_START': '回合开始时',
    'EVENT.TURN_END': '回合结束后',
    'EVENT.DAMAGE_TAKEN': '受到伤害时/后',
    'EVENT.DAMAGE_DEAL': '造成伤害后',
    'EVENT.CARD_USE': '使用牌时',
    'EVENT.CARD_TARGETED': '成为牌的目标后',
    'EVENT.CARD_TARGET_SELECT': '使用牌指定目标后',
    'EVENT.CARD_DISCARD': '牌被弃置后',
    'EVENT.CARD_DRAW': '摸牌后',
    'EVENT.CARD_GAIN': '获得牌后',
    'EVENT.JUDGE_POINT': '拼点后',
    'EVENT.JUDGE_RESULT': '判定结果生效后',
    'EVENT.DYING': '进入濒死状态时',
    'EVENT.DEATH': '角色死亡时',
    'EVENT.HP_CHANGE': '体力值变化后',
    'EVENT.SKILL_USE': '技能发动后',
    'EVENT.EQUIP_LOSE': '失去装备后',
    'EVENT.CARD_LOSE': '失去牌后',
    'EVENT.CARD_RESPOND': '需要打出/响应时',
    'EVENT.TURN_OTHER': '他人回合内',
    'EVENT.PASSIVE': '常驻（锁定技，无触发时机）',
}
WINDOWS = {
    'WINDOW.BEFORE': '结算前',
    'WINDOW.AFTER_RESOLVE': '结算后',
    'WINDOW.ENTER': '进入时',
    'WINDOW.DURING': '结算中',
}
OWNERS = {'SELF': '自己', 'OTHER': '其他角色', 'ANY': '任意角色'}
LIMITS = {
    'LIMIT.ONCE_PER_PHASE': '每阶段一次',
    'LIMIT.ONCE_PER_TURN': '每回合一次',
    'LIMIT.ONCE_PER_ROUND': '每轮一次',
    'LIMIT.ONCE_PER_GAME': '整局一次（限定/觉醒）',
    'LIMIT.UNLIMITED': '无次数限制',
    'LIMIT.NONE': '无限制（锁定/被动）',
}
LIMIT_SCOPES = {'SINGLE': '整体一次', 'PER_OPTION': '每项各一次'}
DURATIONS = {
    'DURATION.INSTANT': '即时',
    'DURATION.THIS_PHASE': '本阶段',
    'DURATION.THIS_TURN': '本回合',
    'DURATION.NEXT_STRIKE': '下一张【杀】',
    'DURATION.UNTIL_NEXT_TURN': '直到下回合开始',
    'DURATION.GAME': '本局游戏',
    'DURATION.STATE': '状态持续（横置/横置解除等）',
}
EFFECT_TYPES = {
    'DAMAGE': '造成伤害', 'HEAL': '回复体力', 'DRAW': '摸牌', 'DISCARD': '弃置牌',
    'GAIN': '获得牌', 'GIVE': '交给牌', 'STEAL': '获得他人牌', 'LINK': '横置/连环',
    'CONTROL_FLIP': '翻面', 'CONTROL_SKIP': '跳过阶段', 'CONVERT': '牌转化',
    'DISTANCE': '距离修正', 'STRIKE_LIMIT': '出杀次数', 'STRIKE_REPEAT': '杀额外结算',
    'EXTRA_TARGET': '额外目标', 'DAMAGE_BOOST': '加伤', 'DAMAGE_PREVENT': '免伤',
    'HP_MAX': '体力上限变更', 'HP_LOSE': '失去体力', 'HAND_LIMIT': '手牌上限',
    'RESTRICT': '限制对方行动', 'SKILL_GRANT': '获得/拥有技能', 'JUDGE_MODIFY': '改判',
    'MARK': '标记/记录', 'IMMUNE': '免疫/无效', 'SKILL_UPGRADE': '技能升级',
    'EXTRA_PHASE': '额外出牌阶段', 'MULTI_STRIKE': '强命（需多张闪/杀抵消）',
    'SWAP': '交换（手牌/座次/区域）', 'RESOURCE': '资源值（谋略值等）',
    'EQUIP_USE': '获得并使用装备',
    'TRANSFER_TARGET': '转移目标', 'TRANSFER_DAMAGE': '转移伤害', 'PEEK': '观看牌',
    'CANCEL_TARGET': '取消目标', 'RECAST': '重铸', 'DECLARE': '声明牌名',
    'RETARGET': '改指目标', 'RECORD': '记录/计次', 'EQUIP_AS': '视为装备',
}
KINDS = {'locked': '锁定技', 'active': '主动技', 'triggered': '触发技',
         'awakening': '觉醒技', 'limited': '限定技', 'mission': '使命技'}

# 中文数字全局字符类：之前只写到「三/两」，导致「摸四张」「失去一点体力」全部漏解析
CN = r'[一二两三四五六七八九十]'

# ---------------------------------------------------------------- 时机表
# 顺序敏感：先具体后笼统。命中即停（一个技能取第一个主时机，其余进 secondary）。
TIMING_RULES = [
    (r'准备阶段', 'EVENT.PHASE_START', 'WINDOW.BEFORE', 'SELF', 'PHASE.PREPARE'),
    (r'判定阶段', 'EVENT.PHASE_START', 'WINDOW.BEFORE', 'SELF', 'PHASE.JUDGE'),
    (r'摸牌阶段', 'EVENT.PHASE_START', 'WINDOW.BEFORE', 'SELF', 'PHASE.DRAW'),
    (r'出牌阶段结束时', 'EVENT.PHASE_END', 'WINDOW.AFTER_RESOLVE', 'SELF', 'PHASE.PLAY'),
    (r'出牌阶段', 'EVENT.PHASE_START', 'WINDOW.DURING', 'SELF', 'PHASE.PLAY'),
    (r'弃牌阶段', 'EVENT.PHASE_START', 'WINDOW.BEFORE', 'SELF', 'PHASE.DISCARD'),
    (r'结束阶段', 'EVENT.PHASE_START', 'WINDOW.BEFORE', 'SELF', 'PHASE.END'),
    (r'回合开始时', 'EVENT.TURN_START', 'WINDOW.BEFORE', 'SELF', None),
    (r'回合结束后|回合结束时', 'EVENT.TURN_END', 'WINDOW.AFTER_RESOLVE', 'OTHER', None),
    (r'当你受到[^。]{0,12}伤害(?:后|时)', 'EVENT.DAMAGE_TAKEN', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'受到[^。]{0,6}伤害后', 'EVENT.DAMAGE_TAKEN', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'造成[^。]{0,12}伤害(?:后|时)', 'EVENT.DAMAGE_DEAL', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'当你成为[^。]{0,16}目标后', 'EVENT.CARD_TARGETED', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'成为[^。]{0,16}目标后', 'EVENT.CARD_TARGETED', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'使用牌指定[^。]{0,12}为目标后', 'EVENT.CARD_TARGETED', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'使用[^。]{0,6}牌指定[^。]{0,10}目标后', 'EVENT.CARD_TARGET_SELECT', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'当[^。]{0,12}受到[^。]{0,10}伤害时', 'EVENT.DAMAGE_TAKEN', 'WINDOW.DURING', 'OTHER', None),
    (r'使用【杀】指定[^。]{0,10}为目标后', 'EVENT.CARD_TARGET_SELECT', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'拼点后', 'EVENT.JUDGE_POINT', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'判定牌生效前', 'EVENT.JUDGE_RESULT', 'WINDOW.BEFORE', 'SELF', None),
    (r'判定(?:牌)?(?:结果)?(?:生效)?后', 'EVENT.JUDGE_RESULT', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'失去[^。]{0,12}牌后', 'EVENT.CARD_LOSE', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'弃置[^。]{0,16}后', 'EVENT.CARD_DISCARD', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'因弃置而失去', 'EVENT.CARD_DISCARD', 'WINDOW.AFTER_RESOLVE', 'OTHER', None),
    (r'摸[^。]{0,10}张牌后', 'EVENT.CARD_DRAW', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'获得[^。]{0,12}后', 'EVENT.CARD_GAIN', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'濒死状态?时?', 'EVENT.DYING', 'WINDOW.ENTER', 'SELF', None),
    (r'死亡时|死亡后', 'EVENT.DEATH', 'WINDOW.ENTER', 'SELF', None),
    (r'失去装备区', 'EVENT.EQUIP_LOSE', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'体力值?发生变化', 'EVENT.HP_CHANGE', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'使用(?:或打出)?[^。]{0,8}牌时', 'EVENT.CARD_USE', 'WINDOW.DURING', 'SELF', None),
    (r'使用(?:或打出)?[^。]{0,10}牌后', 'EVENT.CARD_USE', 'WINDOW.AFTER_RESOLVE', 'SELF', None),
    (r'其他角色的回合', 'EVENT.TURN_START', 'WINDOW.DURING', 'OTHER', None),
    (r'你的回合外', 'EVENT.TURN_OTHER', 'WINDOW.DURING', 'OTHER', None),
    (r'需要打出[^。]{0,10}时', 'EVENT.CARD_RESPOND', 'WINDOW.BEFORE', 'SELF', None),
    (r'进行拼点|用[^。]{0,8}拼点', 'EVENT.JUDGE_POINT', 'WINDOW.DURING', 'SELF', None),
]

# ---------------------------------------------------------------- 限制表
LIMIT_RULES = [
    (r'出牌阶段限一次', 'LIMIT.ONCE_PER_PHASE', 'SINGLE'),
    (r'每轮每项(?:各)?限一次|每项每轮限一次', 'LIMIT.ONCE_PER_ROUND', 'PER_OPTION'),
    (r'每轮(?:各)?限一次', 'LIMIT.ONCE_PER_ROUND', 'SINGLE'),
    (r'每回合每项(?:各)?限一次|每项每回合限一次', 'LIMIT.ONCE_PER_TURN', 'PER_OPTION'),
    (r'每回合各限一次|每回合限一次', 'LIMIT.ONCE_PER_TURN', 'SINGLE'),
    (r'每项限一次|各选一项|每项一次', 'LIMIT.ONCE_PER_TURN', 'PER_OPTION'),
    (r'每轮', 'LIMIT.ONCE_PER_ROUND', 'SINGLE'),
    (r'限定技', 'LIMIT.ONCE_PER_GAME', 'SINGLE'),
    (r'觉醒技', 'LIMIT.ONCE_PER_GAME', 'SINGLE'),
    (r'每局游戏限一次', 'LIMIT.ONCE_PER_GAME', 'SINGLE'),
    (r'限一次', 'LIMIT.ONCE_PER_TURN', 'SINGLE'),
    (r'无次数限制', 'LIMIT.UNLIMITED', 'SINGLE'),
]

# ---------------------------------------------------------------- 效果表
# 每条：(正则, 效果类型)，可带命名组 amount/target/var/card
EFFECT_RULES = [
    # ===== 最高优先级：具体句式，必须先于笼统规则命中 =====
    # 「你可分配3点火焰伤害」——把总伤害拆给若干目标，整条必须算进来
    (r'分配\s*(?P<amount>\d+|[Xx])\s*点(?:的)?(?:火焰|雷电|普通|属性)?伤害', 'DAMAGE'),
    # 「令一名其他角色获得一个相同的阶段」——给别人一个阶段，是强收益，不是自跳
    (r'令[^。；]{0,12}?获得[^。；]{0,8}?阶段', 'EXTRA_PHASE'),
    # 「视为你对自己使用【无中生有】」「视为该角色对你使用【过河拆桥】」
    (r'视为(?:你)?(?:对自己|对自身)使用(?:一张)?【(?P<card>[^】]{1,6})】', 'CONVERT'),
    # 「对其使用一张无视距离和防具的【杀】」= 主动出一刀
    (r'(?:可|可以)?对其使用(?:一张)?[^。；]{0,16}?【(?P<card>杀|决斗)】', 'DAMAGE'),
    # 「依次对其使用牌堆中所有的【杀】」= 连续多刀
    (r'对其使用牌堆中所有的【杀】', 'DAMAGE'),
    # 「将之交给」「交给任意角色」「将X张手牌交给」
    (r'将之交给', 'GIVE'),
    (r'交给任意角色', 'GIVE'),
    (r'将\s*[Xx\d一二两三四五六七八九十]+\s*张[^。；]{0,10}?交给', 'GIVE'),
    (r'分配给任意角色', 'GIVE'),
    (r'将此牌交给你', 'GIVE'),
    # 「不能使用或打出你声明的此类手牌」「无法使用【桃】」
    (r'不能使用或打出[^。；]{0,14}?手牌', 'RESTRICT'),
    (r'无法使用【', 'RESTRICT'),
    (r'无法响应[^。；]{0,8}?【', 'RESTRICT'),
    # 「不能成为其他角色使用普通锦囊牌的目标」
    (r'不能(?:再)?成为[^。；]{0,26}?的目标', 'IMMUNE'),
    # 「摸牌阶段摸牌数+1」
    (r'摸牌数\s*\+\s*\d', 'DRAW'),
    # 「将下个弃牌阶段改为摸牌阶段」
    (r'将[^。；]{0,10}?阶段改为[^。；]{0,8}?阶段', 'EXTRA_PHASE'),
    # 「展示牌堆顶X张牌」「亮出牌堆顶等量的牌」「观看牌堆底的一张牌」
    (r'展示牌堆顶[^。；]{0,10}?张牌', 'PEEK'),
    (r'亮出牌堆顶[^。；]{0,10}?张牌', 'PEEK'),
    (r'亮出牌堆顶等量的牌', 'PEEK'),
    (r'展示牌堆顶至多[Xx\d' + CN + r']+张牌', 'PEEK'),
    (r'观看牌堆底[^。；]{0,12}', 'PEEK'),
    # 「获得其中一种颜色的所有牌」「获得其中的红色牌」「获得展示的牌」「获得对方的展示牌」
    (r'获得其中一种颜色的所有牌', 'DRAW'),
    (r'获得其中的(?:红色|黑色)牌', 'DRAW'),
    (r'获得展示的牌', 'DRAW'),
    (r'获得对方的展示牌', 'GAIN'),
    (r'获得一张【', 'GAIN'),
    (r'随机获得一张【', 'GAIN'),
    # 「只能当做红桃牌」「只能当做普通【杀】使用」「当做任意普通锦囊牌使用」
    (r'只能当做[^。；]{0,10}?【(?P<card>[^】]{1,6})】', 'CONVERT'),
    (r'只能当做[^。；]{0,10}?牌', 'CONVERT'),
    (r'当(?:做|作)(?:任意|所有|任一)[^。；]{0,14}?牌?[^。；]{0,4}?(?:使用|打出)', 'CONVERT'),
    # 「视为使用一张普通锦囊牌」「视为使用你出牌阶段内使用过的…基本牌」
    (r'视为使用(?:一张)?(?:普通锦囊牌|基本牌|锦囊牌)', 'CONVERT'),
    (r'视为使用[^。；]{0,26}?(?:基本牌|普通锦囊牌)', 'CONVERT'),
    # 「此伤害调整为1」
    (r'伤害调整为\s*\d', 'DAMAGE_PREVENT'),
    # 「获得1个“洛神”标记」
    (r'获得\s*(?P<amount>\d+|[Xx])\s*个[“"][^”"]{1,8}[”"]\s*标记', 'MARK'),
    # 「你失去一点体力」「其失去一点体力」
    (r'失[去]?\s*(?P<amount>\d+|' + CN + r')\s*点体力', 'HP_LOSE'),
    (r'令其使用一张手牌', 'RESTRICT'),
    # 「其可以替你打出一张【杀】」= 队友代你响应，等于多一层防御
    (r'替你打出[^。；]{0,8}【杀】', 'DAMAGE_PREVENT'),

    (r'对[^。；]{0,16}造成\s*(?P<amount>\d+|[X一二三])\s*点(?:火焰|雷电|普通|属性)?伤害', 'DAMAGE'),
    (r'造成\s*(?P<amount>\d+|[X一二三])\s*点(?:火焰|雷电|普通|属性)?伤害', 'DAMAGE'),
    (r'(?:令|使)[^。；]{0,18}?受到\s*(?P<amount>\d+|[Xx一二两三四五六七八九十])\s*点(?:无来源)?(?:的)?(?:非)?(?:火焰|雷电|普通|属性)?伤害', 'DAMAGE'),
    (r'受到\s*(?P<amount>\d+|[Xx一二两三四五六七八九十])\s*点(?:无来源)?(?:的)?(?:非)?(?:火焰|雷电|普通|属性)?伤害', 'DAMAGE_TAKEN_REF'),
    (r'回复\s*(?P<amount>' + CN + r'|\d+|[XYZxyz])\s*点体力', 'HEAL'),
    (r'摸\s*(?P<amount>[Xx\d一二两三四五六七八九十][\+\-\d]{0,3})\s*张牌', 'DRAW'),
    (r'摸至\s*(?P<amount>\d+|[Xx一二两三四五六七八九十])\s*张', 'DRAW'),
    (r'摸[^。；]{0,10}?等同[^。；]{0,12}?的牌', 'DRAW'),
    (r'收回[^。；]{0,12}?装备区的[^。；]{0,6}?牌', 'GAIN'),
    (r'弃置[^。；]{0,24}?(?P<amount>\d+|' + CN + r')\s*张[^。；]{0,4}?牌', 'DISCARD'),
    (r'弃置其[^。；]{0,6}未展示的手牌', 'DISCARD'),
    (r'获得其中[^。；]{0,4}非基本牌', 'GAIN'),
    (r'随机获得[^。；]{0,10}?一张(?:手牌|牌)', 'STEAL'),
    (r'获得[^。；]{0,20}?(?P<amount>\d+|' + CN + r')\s*张(?:手牌|牌)', 'GAIN'),
    (r'交给[^。；]{0,12}?(?P<amount>' + CN + r'|\d+)\s*张', 'GIVE'),
    (r'横置|进入[“"]?连环状态', 'LINK'),
    (r'翻面', 'CONTROL_FLIP'),
    (r'跳过[^。；]{0,12}阶段', 'CONTROL_SKIP'),
    (r'将[^。；]{0,14}当【(?P<card>[^】]{1,6})】[^。；]{0,12}?使用', 'CONVERT'),
    (r'视为使用(?:一张)?[^。；]{0,14}?【(?P<card>[^】]{1,6})】', 'CONVERT'),
    (r'视为使用(?:一张)?【(?P<card>[^】]{1,6})】', 'CONVERT'),
    (r'当(?:做|作)?【(?P<card>[^】]{1,6})】使用', 'CONVERT'),
    (r'当【(?P<card>[^】]{1,6})】(?:使用|打出)', 'CONVERT'),
    (r'转移给[^。；]{0,24}', 'TRANSFER_TARGET'),
    (r'将此伤害转移[^。；]{0,16}', 'TRANSFER_DAMAGE'),
    (r'观看牌堆顶[^。；]{0,12}', 'PEEK'),
    (r'观看[^。；]{0,10}手牌', 'PEEK'),
    (r'取消(?:所有)?目标', 'CANCEL_TARGET'),
    (r'重铸', 'RECAST'),
    (r'令此牌无效|此牌无效', 'IMMUNE'),
    (r'声明(?:一种|一个)?[^。；]{0,14}?(?:牌名|基本牌|锦囊牌)', 'DECLARE'),
    (r'改为随机指定[^。；]{0,12}', 'RETARGET'),
    (r'额外指定(?P<amount>X|\d+|[一两二])个目标', 'EXTRA_TARGET'),
    (r'次数(?:和|与|及)距离[^。；]{0,4}限制', ['STRIKE_LIMIT', 'DISTANCE']),
    (r'无距离(?:和次数)?限制', 'DISTANCE'),
    (r'无视(?:其)?防具', 'DISTANCE'),
    (r'额外结算\s*(?P<amount>\d+|X)\s*次', 'STRIKE_REPEAT'),
    (r'额外指定(?:一|1)个目标', 'EXTRA_TARGET'),
    (r'伤害\s*\+\s*(?P<amount>\d+)', 'DAMAGE_BOOST'),
    # 光环型修正：「此伤害值+1」「此回复值+1」作用于之后每一张牌，不是一次性效果
    (r'此伤害值\s*\+\s*\d|此伤害\s*\+\s*\d', 'DAMAGE_BOOST'),
    (r'此回复值\s*\+\s*\d|此回复\s*\+\s*\d', 'HEAL'),
    # 「本回合其成为你使用的【杀】的额外目标」
    (r'成为[^。；]{0,16}?的额外目标', 'EXTRA_TARGET'),
    (r'视为使用(?:一张)?【酒】', 'DAMAGE_BOOST'),
    (r'将?手牌摸至体力上限', 'DRAW'),
    (r'记录(?:一个|1个)?基本牌(?:牌)?名', 'RECORD'),
    (r'防止[^。；]{0,8}伤害', 'DAMAGE_PREVENT'),
    (r'减\s*1\s*点体力上限|减少\s*1\s*点体力上限', 'HP_MAX'),
    (r'加\s*1\s*点体力上限|增加\s*1\s*点体力上限', 'HP_MAX'),
    (r'失去\s*(?P<amount>\d+)\s*点体力', 'HP_LOSE'),
    (r'手牌上限\s*(?:\+|增加)', 'HAND_LIMIT'),
    (r'不能(?:再)?(?:对其|对你)?使用牌|无法使用牌', 'RESTRICT'),
    (r'拥有技能[^；。]{0,12}', 'SKILL_GRANT'),
    (r'获得技能[^；。]{0,12}', 'SKILL_GRANT'),
    (r'更改判定|替换判定|代(?:替|的牌代替)', 'JUDGE_MODIFY'),
    (r'将判定结果改为|判定结果改为|改为由你指定', 'JUDGE_MODIFY'),
    (r'获得造成此伤害的牌|获得之|获得此牌', 'GAIN'),
    (r'由一级升为二级|升为二级|升级为', 'SKILL_UPGRADE'),
    (r'此牌对你无效|对你无效|对其无效', 'IMMUNE'),
    (r'获得(?:一个)?[“"][^”"]{1,8}[”"]标记', 'MARK'),
    (r'置于武将牌上', 'MARK'),
    (r'距离\s*[-+]\s*\d', 'DISTANCE'),
    (r'随机获得[^。；]{0,18}?一张[^。；]{0,12}?牌', 'GAIN'),
    (r'记录[^。；]{0,14}?(?:类型|牌名|花色|点数)', 'RECORD'),
    (r'不计入[^。；]{0,10}手牌数', 'HAND_LIMIT'),
    (r'视为失去体力', 'HP_LOSE'),
    (r'置于其武将牌上', 'DISCARD'),
    (r'置于(?:你)?武将牌上', 'MARK'),
    (r'移去[^。；]{0,10}[”"][^”"]{0,6}[”"]', 'MARK'),
    (r'视为你装备着[^。；]{0,12}', 'EQUIP_AS'),
    (r'获得[^。；]{0,14}?技能', 'SKILL_GRANT'),

    # ---- 以下为通用句式补齐：原文不带数量词、带修饰语、语序倒置的写法 ----
    # 「将任意张手牌交给一名其他角色」：数量词在动词前
    (r'将[^。；]{0,18}?(?:所有|任意张?|全部)[^。；]{0,8}?交给', 'GIVE'),
    # 「将一半的手牌（向下取整）交给手牌最少的一名其他角色」——不是「X张」句式
    (r'将[^。；]{0,22}?(?:手牌|牌)[^。；]{0,8}?交给[^。；]{0,14}?(?:其他角色|一名角色|角色)', 'GIVE'),
    # 「获得其所有牌」「获得其中任意张」：无数字
    (r'获得其所有牌', 'GAIN'),
    (r'获得其中[^。；]{0,8}?任意张', 'GAIN'),
    (r'随机获得[^。；]{0,20}?(?:各一张|各1张|其中)', 'GAIN'),
    # 「将所有手牌当任意一张普通锦囊牌使用」「当任意基本牌使用或打出」
    (r'当(?:任意|所有|任一)[^。；]{0,12}?牌(?:使用|打出)', 'CONVERT'),
    (r'视为(?:你)?(?:对[^。；]{0,6}?)?使用(?:此|该|一张)基本牌', 'CONVERT'),
    # 「距离时-X」「计算与其他角色距离时-X」
    (r'距离\s*(?:时)?\s*[-+]\s*\d', 'DISTANCE'),
    (r'距离时\s*-', 'DISTANCE'),
    # 「此伤害-1」「伤害值基数+1」
    (r'伤害(?:值)?(?:基数)?\s*-\s*\d', 'DAMAGE_PREVENT'),
    (r'伤害(?:值)?(?:基数)?\s*\+\s*\d', 'DAMAGE_BOOST'),
    # 「造成0-2点随机伤害」：范围取平均
    (r'造成\s*(?P<amount>\d)\s*[-~]\s*\d\s*点(?:随机)?(?:火焰|雷电|普通)?伤害', 'DAMAGE'),
    # 「增加一个目标或减少一个目标」
    (r'(?:增加|额外指定)(?:一|1)个目标', 'EXTRA_TARGET'),
    (r'减少(?:一|1)个目标', 'CANCEL_TARGET'),
    # 「执行一个额外的出牌阶段」
    (r'额外的出牌阶段|额外出牌阶段', 'EXTRA_PHASE'),
    # 「将其至多X张牌扣置于…武将牌旁」：控顶/扣押
    (r'扣置于[^。；]{0,16}', 'DISCARD'),
    (r'将[^。；]{0,16}?置于牌堆顶', 'RECORD'),
    # 「不能使用或打出手牌」「不能被选择为…目标」
    (r'不能使用或打出手牌', 'RESTRICT'),
    (r'不能被选择为[^。；]{0,12}?的目标', 'IMMUNE'),
    (r'不能被选择为[^。；]{0,30}?的目标', 'IMMUNE'),

    # ---- 强命：需多张【闪】/【杀】才能抵消（吕布系【无双】、麹义【伏骑】）----
    (r'需[两二2]\s*张【闪】才能抵消', 'MULTI_STRIKE'),
    (r'每次需打出[两二2]\s*张【杀】', 'MULTI_STRIKE'),
    (r'不能响应你(?:对其)?使用的', 'RESTRICT'),

    # ---- 视为对某角色使用【杀】：中间带「对其」，之前被漏掉 ----
    (r'视为(?:你)?对其使用(?:一张)?[^。；]{0,10}?【(?P<card>[^】]{1,6})】', 'CONVERT'),
    (r'视为对[^。；]{0,10}?使用(?:一张)?[^。；]{0,6}?【(?P<card>[^】]{1,6})】', 'CONVERT'),

    # ---- 制衡型：弃任意张再摸等量（孙权【制衡】、周鲂【断发】）----
    (r'弃置任意张[^。；]{0,8}?牌?[^。；]{0,4}?然后摸等量', 'DISCARD'),
    (r'摸等量的牌|摸等量', 'DRAW'),
    (r'弃置任意张', 'DISCARD'),

    # ---- 摸牌变体：摸至多 / 摸至 / 亮出牌堆顶后获得其中 ----
    (r'摸至多\s*(?P<amount>[Xx\d一二三])?\s*张牌', 'DRAW'),
    (r'将手牌数?摸至', 'DRAW'),
    (r'将体力(?:值)?回复至', 'HEAL'),
    (r'亮出牌堆顶[^。；]{0,16}?张牌', 'PEEK'),
    (r'获得其中[^。；]{0,14}?的牌|获得其中(?:每种花色的)?牌', 'DRAW'),
    (r'获得其中的非装备牌', 'DRAW'),

    # ---- 交换：手牌 / 座次 ----
    (r'交换[^。；]{0,18}?手牌', 'SWAP'),
    (r'交换[^。；]{0,12}?座次', 'SWAP'),
    (r'交换[^。；]{0,18}?的牌', 'SWAP'),

    # ---- 资源值（谋略值等）----
    (r'获得\s*(?P<amount>\d+|[Xx])\s*点\s*[\[【“]?谋略值', 'RESOURCE'),
    (r'消耗\s*(?P<amount>\d+|[Xx])\s*点谋略值', 'RESOURCE'),

    # ---- 距离修正：X 变量 / 视为1 ----
    (r'计算与[^。；]{0,10}?的距离\s*[-+]\s*[Xx\d]', 'DISTANCE'),
    (r'计算与[^。；]{0,10}?的距离视为\s*\d', 'DISTANCE'),
    (r'计算与[^。；]{0,12}?距离\s*[-+]\s*[Xx\d]', 'DISTANCE'),

    # ---- 判定/出牌替换 ----
    (r'打出一张[^。；]{0,6}?牌替换之|替换之', 'JUDGE_MODIFY'),
    (r'改为从牌堆底摸牌', 'DRAW'),

    # ---- 防止 / 取消 ----
    (r'则防止之|你可以防止之|防止之', 'DAMAGE_PREVENT'),
    (r'取消之', 'IMMUNE'),
    (r'此牌对你无效|对你无效', 'IMMUNE'),

    # ---- 出杀/出牌次数 ----
    (r'使用【杀】无次数限制|出杀次数无限制', 'STRIKE_LIMIT'),
    (r'不计入次数|不计入使用次数', 'STRIKE_LIMIT'),

    # ---- 标记（枚）----
    (r'获得\s*(?P<amount>\d+|[Xx])\s*枚[^。；]{0,6}?标记', 'MARK'),

    # ---- 装备 ----
    (r'随机获得并使用一张装备', 'EQUIP_USE'),
    (r'随机使用牌堆中的[^。；]{0,10}?装备牌', 'EQUIP_USE'),
    (r'弃置装备区[^。；]{0,10}?牌', 'DISCARD'),

    # ---- 拼点收益 ----
    (r'用牌堆顶牌进行拼点', 'PEEK'),

    # ---- 交给 / 获得对手的牌 ----
    (r'将此牌交给你', 'GIVE'),
    (r'你可以获得其使用或打出的牌', 'GAIN'),
    (r'分配给任意角色', 'GIVE'),
    (r'将(?:随机[三二一\d]张)?被弃置的牌交给', 'GIVE'),
]

NUM_MAP = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
           '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}

# 牌名不是技能。数据源里混进了牌面说明条目（如孙寒华【闪】），编译时丢掉。
CARD_NAMES = {'杀', '闪', '桃', '酒', '无懈可击', '决斗', '过河拆桥', '顺手牵羊',
              '无中生有', '南蛮入侵', '万箭齐发', '桃园结义', '五谷丰登', '借刀杀人',
              '铁索连环', '火攻', '乐不思蜀', '兵粮寸断', '闪电', '刺杀', '顺手牵'}


def _num(s):
    if not s:
        return None
    s = s.strip()
    if re.fullmatch(r'[XxYyZz](?:[+\-]\d)?', s):
        return s          # 变量表达式，原样保留，交给计分层按变量求值
    if s in NUM_MAP:
        return NUM_MAP[s]
    if s.isdigit():
        return int(s)
    return s


def _kind(text):
    if '锁定技' in text:
        return 'locked'
    if '觉醒技' in text:
        return 'awakening'
    if '限定技' in text:
        return 'limited'
    if '使命技' in text:
        return 'mission'
    if re.search(r'出牌阶段|准备阶段|结束阶段|弃牌阶段|摸牌阶段|判定阶段', text):
        return 'active'
    if re.search(r'当|后|时', text):
        return 'triggered'
    return 'active'


def _timing(text):
    for pat, ev, win, owner, phase in TIMING_RULES:
        m = re.search(pat, text)
        if m:
            return dict(event=ev, window=win, owner=owner, phase=phase,
                        matched=m.group(0))
    return None


def _limit(text):
    # 引号里是引用别人的技能名（「勠仇增加“出牌阶段限一次”时机」），不能当本技能的频率
    t = re.sub(r'[“"][^”"]{0,24}[”"]', '　', text)
    for pat, lim, scope in LIMIT_RULES:
        m = re.search(pat, t)
        if m:
            return dict(type=lim, scope=scope, matched=m.group(0))
    return dict(type='LIMIT.NONE', scope='SINGLE', matched='')


def _duration(text):
    for pat, dur in ((r'直到回合结束|本回合|此回合', 'DURATION.THIS_TURN'),
                     (r'本阶段|此阶段', 'DURATION.THIS_PHASE'),
                     (r'下一张|下一次', 'DURATION.NEXT_STRIKE'),
                     (r'直到你下回合开始', 'DURATION.UNTIL_NEXT_TURN'),
                     (r'本局游戏|永久', 'DURATION.GAME'),
                     (r'连环状态|横置', 'DURATION.STATE')):
        if re.search(pat, text):
            return dur
    return 'DURATION.INSTANT'


def _conditions(text):
    out = []
    for m in re.finditer(r'(若[^，。；：]{2,30}|除非[^，。；：]{2,30}|如果[^，。；：]{2,30})', text):
        out.append(m.group(1).strip())
    return out


def _variables(text):
    out = {}
    for m in re.finditer(r'X为([^，。；）)]{1,24})', text):
        out['X'] = m.group(1).strip()
    for m in re.finditer(r'[（(]?(?:Y|Z)为([^，。；）)]{1,24})', text):
        out.setdefault('Y', m.group(1).strip())
    return out


def _split_options(text):
    """「选择一项：1.…；2.…」或「1.… 2.…」拆分支。返回 [(标签, 正文)]。"""
    marks = list(re.finditer(r'(?:^|[：；，\s])(\d)\s*[.．、]\s*', text))
    if len(marks) < 2:
        # 「若此牌为：黑色，…；红色，…」——颜色/花色二选一，和数字分支等价。
        # 不拆开就会把红黑两支的效果全加在一起（界关羽义绝就是这样虚高的）。
        cm = list(re.finditer(
            r'(?:黑色|红色|方块|梅花|黑桃|红桃|奇数|偶数|红|黑)\s*[，,]', text))
        if len(cm) >= 2 and re.search(r'若[^。；]{0,12}[：:]', text):
            segs = []
            for i, m in enumerate(cm):
                start = m.end()
                end = cm[i + 1].start() if i + 1 < len(cm) else len(text)
                body = text[start:end].strip('；;，,。 ')
                if body:
                    segs.append((m.group(0)[:2], body))
            return segs if len(segs) >= 2 else []
        return []
    segs = []
    for idx, m in enumerate(marks):
        start = m.end()
        end = marks[idx + 1].start() if idx + 1 < len(marks) else len(text)
        body = text[start:end].strip('；;，,。 ')
        if body:
            segs.append((m.group(1), body))
    if len(segs) < 2:
        return []
    # 「你每选择一项，便视为使用一张无视距离和防具的【杀】」这类句子对每个
    # 分支都生效，但被切分时只会落在最后一个分支里。必须复制回所有分支，
    # 否则选项 1、2 会丢掉全部收益。
    pub = ''
    pm = re.search(r'(?:你)?每(?:次)?选择(?:一项|一下|其中)', text)
    if pm:
        pub = text[pm.start():].strip('；;，,。 ')
    if pub:
        fixed = []
        for k, b in segs:
            b = b.replace(pub, '').strip('；;，,。 ')
            fixed.append((k, (b + '。' + pub).strip('。')))
        return fixed
    return segs


def _effects(text, ctx=None):
    """按规则抽效果；命中片段被消费掉，避免同一句话被算两次。

    ctx 是整段技能原文。用于判定「受到X点伤害」的受伤者是谁：
      「令所有其他角色依次选择一项：…2.受到2点火焰伤害」= 别人受伤，算收益；
      「你受到X点无来源伤害」= 自己受伤，是代价，跳过。
    """
    work = text
    ctx = ctx or text
    out = []
    # 「当你失去1点体力后，你摸三张牌」——这是触发时机，不是代价。
    # 不先挖掉，会被 HP_LOSE 规则当成自残罚分（界黄盖诈降、谋黄盖苦肉都栽在这）。
    work = re.sub(r'当[^。；]{0,18}?失去[^。；]{0,10}?点体力(?:后|时)', '　', work)
    # 存在「令…选择一项 / 令…受到」时，句中被省略的主语是被指定的其他角色
    # 句中被省略的受伤主体，是被指定的其他角色；只有「你/自己」才是代价。
    # 「该角色选择一项：2.受到1点伤害」「目标角色受到…」都属前者，不能只认「令」。
    other_hurts = bool(re.search(
        r'(?:令|使)[^。；]{0,26}?(?:选择一项|依次选择|各选择|受到)'
        r'|(?:该角色|目标角色|其他角色|其)[^。；]{0,20}?(?:选择一项|受到)', ctx))
    for pat, etype in EFFECT_RULES:
        types = etype if isinstance(etype, (list, tuple)) else [etype]
        for m in list(re.finditer(pat, work)):
            if 'DAMAGE_TAKEN_REF' in types:
                if not other_hurts:
                    continue
                types = ['DAMAGE']
            for one in types:
                item = dict(type=one, text=m.group(0))
                if 'amount' in (m.groupdict() or {}):
                    item['amount'] = _num(m.group('amount'))
                if 'card' in (m.groupdict() or {}):
                    item['card'] = m.group('card')
                # 「摸至四张」是补到四张，不是摸四张；计分层按增量折算
                if '摸至' in m.group(0):
                    item['to_target'] = True
                out.append(item)
        work = re.sub(pat, '　', work)
    return out, work


def _clean(text):
    """剥离数据源里的括号注释与截图来源说明，它们不是技能规则。"""
    t = re.sub(r'（注[:：][^）]*）', '', text)
    t = re.sub(r'（技能标签[:：][^）]*）', '', t)
    t = re.sub(r'（[^）]{0,60}描述取自[^）]*）', '', t)
    t = re.sub(r'描述取自[^。]{0,40}。(?:）)?', '', t)
    return t.strip('　 \n，。')


def compile_skill(general, pack, skill):
    raw = _clean((skill.get('description') or '').strip())
    name = skill.get('name')
    ir = dict(general=general, pack=pack, skill=name, raw=raw)
    gaps = []
    # 使命技「失败后获得的技能，描述取自截图」是失败路径的衍生技，不是独立强度
    if re.match(r'^失败后获得的技能', raw) or '失败后获得的技能，描述取自' in (skill.get('description') or ''):
        ir['derived'] = True

    # 「进学：你累计造成3点伤害」是成长机制的解锁条件，不是本技能打出 3 点伤害。
    # 单独拆成 requirement，绝不进 effects。
    req = []
    for m in re.finditer(r'进学[：:]\s*([^。；]+)', raw):
        req.append(m.group(1).strip())
    if req:
        raw = re.sub(r'进学[：:]\s*[^。；]+', '', raw).strip('　 ，。')
        ir['raw'] = raw
    ir['requirement'] = req

    if len(raw) < 8 or re.fullmatch(r'[^。]{0,24}获得的技能[，。]?', raw):
        ir.update(effects=[], options=[], timing=None, condition=[], variable={})
        ir['parse'] = dict(status='data_missing', gaps=['原文缺失'], coverage=0.0)
        return ir

    timing = _timing(raw)
    if timing is None and '锁定技' in raw:
        # 锁定技的常驻效果（马术距离-1、禁酒禁酒）没有触发时机，归 PASSIVE，不是解析失败
        timing = dict(event='EVENT.PASSIVE', window='WINDOW.DURING', owner='SELF',
                      phase=None, matched='锁定技')
    if timing is None:
        # 纯转化/常驻效果（武圣、龙胆、国色）本来就没有触发时机，也是 PASSIVE；
        # 只有文本里明明写了「当…时/后」却没命中规则，才算解析缺口。
        timing = dict(event='EVENT.PASSIVE', window='WINDOW.DURING', owner='SELF',
                      phase=None, matched='')
        if re.search(r'当[^。]{0,30}(?:时|后)|阶段|回合', raw):
            gaps.append('时机未识别')

    # 分支：有编号列表就按分支编译，每个分支独立抽效果
    opts = _split_options(raw)
    options = []
    if opts:
        for label, body in opts:
            eff, _rest = _effects(body, ctx=raw)
            options.append(dict(id=label, raw=body,
                                condition=_conditions(body),
                                effects=eff))
    ir.update(
        kind=_kind(raw),
        timing=timing,
        limit=_limit(raw),
        duration=_duration(raw),
        condition=_conditions(raw),
        variable=_variables(raw),
        options=options,
    )

    if options:
        # 分支文本之外的公共效果（如誓诛的「回复1点体力」）不能因为拆了分支就丢掉
        rest = raw
        for _label, _body in opts:
            rest = rest.replace(_body, '　')
        common, _w = _effects(rest, ctx=raw)
        ir['effects'] = common
        effetive = common + [e for o in options for e in o['effects']]
    else:
        effetive, rest_work = _effects(raw)
        ir['effects'] = effetive

    if not effetive:
        gaps.append('效果未识别')

    if timing is not None and effetive:
        status = 'ok'
    elif timing is not None or effetive:
        status = 'partial'
    else:
        status = 'fail'
    if any(not e.get('amount') and e['type'] in ('DAMAGE', 'DRAW', 'DISCARD', 'HEAL')
           for e in effetive):
        gaps.append('数量未解析')
    cov = 0.0
    if raw:
        cov = round(min(1.0, len(effetive) / max(1.0, raw.count('，') + raw.count('。') + 1)), 2)
    ir['parse'] = dict(status=status, gaps=sorted(set(gaps)), coverage=cov)
    return ir


def main():
    pool = json.loads((ASSET / '小程序武将池.json').read_text(encoding='utf-8'))
    out = []
    skipped = []
    for g in pool['generals']:
        for s in g.get('skills') or []:
            if s.get('name') in CARD_NAMES:
                # 数据源把牌面说明当成技能条目收进来了（孙寒华【闪】），它不是技能
                skipped.append((g['name'], s.get('name')))
                continue
            r = compile_skill(g['name'], g.get('pack'), s)
            if r.get('derived'):
                # 「失败后获得的技能，描述取自…」：衍生技，标记但保留
                r['parse']['status'] = 'derived'
            out.append(r)
    if skipped:
        print('跳过伪技能条目 %d 个：%s' % (len(skipped), skipped[:8]))

    (ASSET / '技能IR_结构化.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    (ASSET / '枚举_标准.json').write_text(json.dumps(dict(
        EVENT=EVENTS, WINDOW=WINDOWS, OWNER=OWNERS, LIMIT=LIMITS,
        LIMIT_SCOPE=LIMIT_SCOPES, DURATION=DURATIONS,
        EFFECT=EFFECT_TYPES, KIND=KINDS), ensure_ascii=False, indent=1), encoding='utf-8')

    total = len(out)
    cnt = {}
    for r in out:
        cnt[r['parse']['status']] = cnt.get(r['parse']['status'], 0) + 1
    gap_cnt = {}
    for r in out:
        for g in r['parse']['gaps']:
            gap_cnt[g] = gap_cnt.get(g, 0) + 1
    eff_cnt = {}
    for r in out:
        for e in r['effects']:
            eff_cnt[e['type']] = eff_cnt.get(e['type'], 0) + 1
        for o in r.get('options') or []:
            for e in o['effects']:
                eff_cnt[e['type']] = eff_cnt.get(e['type'], 0) + 1
    ev_cnt = {}
    for r in out:
        t = r.get('timing') or {}
        ev_cnt[t.get('event', '未识别')] = ev_cnt.get(t.get('event', '未识别'), 0) + 1

    lines = ['# 技能 IR 编译覆盖率', '',
             '结论：共 %d 个技能，ok %d / partial %d / fail %d。' % (
                 total, cnt.get('ok', 0), cnt.get('partial', 0), cnt.get('fail', 0)), '',
             '## gap 分布', '', '| gap | 技能数 |', '|---|---:|']
    for k, v in sorted(gap_cnt.items(), key=lambda x: -x[1]):
        lines.append('| %s | %d |' % (k, v))
    lines += ['', '## 效果类型分布', '', '| 效果 | 次数 |', '|---|---:|']
    for k, v in sorted(eff_cnt.items(), key=lambda x: -x[1]):
        lines.append('| %s | %d |' % (k, v))
    lines += ['', '## 时机分布', '', '| EVENT | 技能数 |', '|---|---:|']
    for k, v in sorted(ev_cnt.items(), key=lambda x: -x[1]):
        lines.append('| %s | %d |' % (k, v))
    lines += ['', '## 样例（志徐氏）', '', '```json']
    sample = [r for r in out if r['general'] == '志徐氏']
    lines.append(json.dumps(sample, ensure_ascii=False, indent=1)[:2400])
    lines += ['```']
    (REPORT / 'IR编译覆盖率.md').write_text('\n'.join(lines), encoding='utf-8')

    print('skills', total, 'ok', cnt.get('ok', 0), 'partial', cnt.get('partial', 0),
          'fail', cnt.get('fail', 0))
    print('输出', ASSET / '技能IR_结构化.json')


if __name__ == '__main__':
    main()