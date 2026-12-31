# -*- coding: utf-8 -*-
"""
武将能力全量解析 v3（351 将）
- 主引擎：按技能原文（raw）逐条匹配机制，折算五维；系数与手核口径一致（摸1张≈1点、1伤≈1点）。
- 选项互斥：IR 有 options 的技能，按每个分支单独解析后取最优，不累加。
- 手核覆盖：规则资产/武将能力.json 里的 25 将直接采用人工分数。
输出：规则资产/武将能力_全量.json、输出报告/武将能力_全量.csv、输出报告/武将能力_全量.md
"""
import json, csv, re, os, importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

W = dict(damage=1.3, draw=1.0, survive=0.9, control=0.7, support=0.5)
CN = {'零': 0, '一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5,
      '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
NUM = r'[一二两三四五六七八九十\d]'


def cn2i(s, default=1):
    s = str(s or '')
    m = re.search(r'\d+', s)
    if m:
        return int(m.group())
    m = re.search(r'([一二两三四五六七八九])?十([一二三四五六七八九])?', s)
    if m:
        a = CN.get(m.group(1), 1) if m.group(1) else 1
        b = CN.get(m.group(2), 0) if m.group(2) else 0
        return a * 10 + b
    for ch in s:
        if ch in CN:
            return CN[ch]
    return default


def zero():
    return dict(draw=0.0, damage=0.0, survive=0.0, control=0.0, support=0.0)


def analyze_text(txt):
    """原文 -> (五维, 命中说明列表)"""
    v = zero()
    hits = []
    t = txt or ''

    def hit(dim, val, label):
        if abs(val) < 1e-9:
            return
        v[dim] += val
        hits.append(f'{label}({dim}+{val:g})')

    # ---- 过牌 ----
    # "令他人摸牌"不属于自己的过牌，先从文本里摘掉再统计
    t2 = re.sub(r'令.{0,12}?摸' + NUM + r'+张', '', t)
    if re.search(r'摸(?:取)?等量', t2):
        hit('draw', 2.0, '摸等量牌')
    if re.search(r'多摸X张', t2):
        hit('draw', 1.8, '多摸X张')
    for m in re.finditer(r'多摸(' + NUM + r'+)张', t2):
        hit('draw', cn2i(m.group(1)), f'多摸{m.group(1)}张')
    if re.search(r'(?<!多)摸X张', t2):
        hit('draw', 1.5, '摸X张')
    for m in re.finditer(r'摸(' + NUM + r'+)张', t2):
        if '至' in t2[max(0, m.start() - 3):m.start()]:
            continue
        hit('draw', cn2i(m.group(1)), f'摸{m.group(1)}张')
    if re.search(r'摸至' + NUM + r'+张|补至' + NUM + r'+张', t2):
        hit('draw', 0.6, '摸至X张')
    if re.search(r'观看|亮出牌堆顶|展示牌堆顶', t2):
        hit('draw', 0.5, '观看/亮出牌堆')
    if re.search(r'进入弃牌堆时.{0,8}获得', t2):
        hit('draw', 0.8, '捡弃牌堆')
    if re.search(r'拼点', t2):
        hit('draw', 0.4, '拼点')
    if re.search(r'令.{0,12}?摸' + NUM + r'+张', t):
        hit('support', 0.45, '令他人摸牌')

    # ---- 转化（将X当Y使用/打出）----
    CV = {
        '杀': ('damage', 1.0), '闪': ('survive', 0.6), '桃': ('survive', 0.7),
        '酒': ('damage', 0.5), '无懈可击': ('control', 0.6),
        '无中生有': ('draw', 1.0), '过河拆桥': ('control', 1.0), '顺手牵羊': ('control', 1.0),
        '万箭齐发': ('damage', 1.3), '南蛮入侵': ('damage', 1.3), '决斗': ('damage', 1.2),
        '火攻': ('damage', 1.0), '借刀杀人': ('damage', 0.9), '铁索连环': ('control', 0.4),
        '乐不思蜀': ('control', 1.2), '兵粮寸断': ('control', 1.0),
        '桃园结义': ('survive', 0.8), '五谷丰登': ('draw', 0.8), '火计': ('damage', 1.0),
    }
    for m in re.finditer(r'当(?:做)?【?([^】，。；]{1,6}?)】?(?:使用|打出)', t):
        card = m.group(1).strip()
        if card in CV:
            dim, val = CV[card]
            hit(dim, val, f'转化【{card}】')
        elif '基本牌' in card or '锦囊牌' in card or '任意' in card:
            hit('damage', 0.7, '转化任意牌')
    if re.search(r'当任意基本牌使用', t):
        hit('damage', 0.8, '转化任意基本牌')
    for m in re.finditer(r'视为(?:对其|对这些角色)?使用一张【?([^】，。]{1,6}?)】?', t):
        card = m.group(1).strip()
        if card == '杀':
            continue  # 已在输出段单独计
        if card in CV:
            dim, val = CV[card]
            hit(dim, val, f'视为使用【{card}】')
    if re.search(r'获得此牌', t):
        hit('draw', 0.4, '回收使用的牌')
    if re.search(r'将此?(?:伤害|牌)转移给', t):
        hit('survive', 0.6, '转移伤害')
    if re.search(r'置于.{0,8}武将牌(?:上|旁)|扣置于', t):
        hit('control', 0.8, '扣牌')
    if re.search(r'移动至你区域|移动至.{0,6}区域', t):
        hit('control', 0.6, '移牌')

    # ---- 输出 ----
    for m in re.finditer(r'造成(' + NUM + r'+)点(?:火焰|雷电)?伤害', t):
        hit('damage', cn2i(m.group(1)), f'造成{m.group(1)}点伤害')
    if re.search(r'造成X点(?:火焰|雷电)?伤害', t):
        hit('damage', 1.5, '造成X点伤害')
    if re.search(r'获得' + NUM + r'+点.{0,2}护甲|护甲', t):
        hit('survive', 0.45, '护甲')
    if re.search(r'视为(?:对其|对你指定的另一名角色)?使用一张.{0,2}杀', t):
        bonus = 0.5 if re.search(r'不可响应|不能使用.{0,2}闪|无法闪避', t) else 0.0
        hit('damage', 1.0 + bonus, '视为使用杀' + ('(不可响应)' if bonus else ''))
    elif re.search(r'不能使用.{0,3}闪|不可响应|无法闪避|不能闪避', t):
        hit('damage', 0.7, '必中/不可闪')
    if re.search(r'伤害\+1|伤害值\+1', t):
        hit('damage', 0.8, '伤害+1')
    if re.search(r'每(?:使用|打出).{0,6}张牌时.{0,14}获得一张', t):
        hit('draw', 1.5, '用牌累积换牌')
    if re.search(r'无距离限制|距离-1', t):
        hit('damage', 0.2, '无距离/距离-1')
    if re.search(r'不计入次数|无次数限制|多使用一张.{0,2}杀|使用.{0,2}杀.{0,4}次数', t):
        hit('damage', 1.8, '出杀无次数限制')
    if re.search(r'额外指定|多选择一个目标|增加一个目标', t):
        hit('damage', 0.4, '额外目标')
    for m in re.finditer(r'令.{0,10}?失去(' + NUM + r'+)点体力', t):
        hit('damage', cn2i(m.group(1)) * 0.6, f'令其失去{m.group(1)}体力')

    # ---- 生存 ----
    for m in re.finditer(r'回复(' + NUM + r'+)点体力', t):
        if re.search(r'令.{0,8}回复|其他角色回复', t):
            hit('support', cn2i(m.group(1)) * 0.6, f'令其回复{m.group(1)}体力')
        else:
            hit('survive', cn2i(m.group(1)) * 0.7, f'回复{m.group(1)}体力')
    if re.search(r'手牌上限\+|手牌上限等于体力上限', t):
        hit('survive', 0.35, '手牌上限+')
    if re.search(r'防止(?:此)?伤害|抵消之|伤害-1', t):
        hit('survive', 0.6, '防止伤害')
    if re.search(r'不能成为.{0,10}目标|对你无效|不能指定你', t):
        hit('survive', 0.5, '不可被指定')
    if re.search(r'增加(' + NUM + r'+)点体力上限', t):
        hit('survive', 1.0, '体力上限+')
    if re.search(r'减少?.{0,3}点体力上限|减' + NUM + r'点体力上限', t):
        hit('survive', -0.4, '体力上限-')
    if re.search(r'脱离濒死|防止你死亡|不会死亡', t):
        hit('survive', 0.8, '防濒死')

    if re.search(r'还原|复原武将牌', t):
        hit('survive', 0.4, '复原武将牌')
    if re.search(r'伤害来源', t):
        if re.search(r'获得.{0,10}伤害来源.{0,6}一张牌', t):
            hit('control', 0.8, '反制：获得来源牌')
            hit('draw', 0.3, '')
        if re.search(r'令伤害来源.{0,24}(?:弃置|选择)', t):
            hit('control', 0.8, '反制：令来源弃牌/二选一')
    for m in re.finditer(r'(?:受到你造成的|令其受到|对其造成)(' + NUM + r'+)点伤害', t):
        hit('damage', cn2i(m.group(1)), f'反制造成{m.group(1)}伤')
    # ---- 控制 ----
    if re.search(r'弃置你与其均拥有|弃置其一张你没有的牌名|弃置其.{0,6}你没有的', t):
        hit('control', 1.2, '按牌名拆牌')
    if re.search(r'获得一张杀|获得一张【?杀】?', t):
        hit('damage', 0.4, '获得【杀】')
    for m in re.finditer(r'弃置(?:其|目标角色|其他角色|其中一名角色).{0,10}?(' + NUM + r'+)张', t):
        hit('control', cn2i(m.group(1)) * 0.6, f'弃其{m.group(1)}张')
    if re.search(r'弃置(?:其|目标角色|其他角色)一张', t):
        hit('control', 0.6, '弃其1张')
    if re.search(r'获得(?:其|其他角色|目标角色).{0,8}?牌|获得之', t):
        hit('control', 0.6, '获得其牌')
    if re.search(r'获得.{0,14}(?:其他角色|角色).{0,8}手牌', t):
        hit('control', 0.6, '获得角色手牌')
        hit('draw', 0.2, '')
    if re.search(r'需两张.{0,2}(?:闪|杀)才能抵消|每次需打出两张', t):
        hit('damage', 0.8, '双闪/双杀')
    if re.search(r'伤害视为失去体力', t):
        hit('damage', 0.5, '伤害转失去体力(穿透)')
    if re.search(r'额外的出牌阶段|额外出牌阶段', t):
        hit('draw', 0.6, '额外出牌阶段')
        hit('damage', 0.3, '')
    if re.search(r'翻面', t):
        hit('control', 1.0, '翻面')
    if re.search(r'令(?:其|该角色)跳过.{0,8}阶段', t):
        hit('control', 0.8, '令其跳阶段')
    if re.search(r'非锁定技失效', t):
        hit('control', 0.9, '非锁定技失效')
    if re.search(r'不能使用或打出|不能使用牌|不能使用.{0,4}牌', t):
        hit('control', 0.6, '限制使用')
    if re.search(r'判定', t):
        hit('control', 0.3, '判定')

    # ---- 辅助 ----
    if re.search(r'交给', t):
        hit('support', 0.5, '交给队友')
    if re.search(r'令.{0,6}获得.{0,4}技能|获得技能', t):
        hit('support', 0.6, '给技能')
    if re.search(r'获得一个相同的阶段|获得.{0,8}阶段|改为.{0,6}阶段', t):
        hit('support', 0.7, '给阶段')
    if re.search(r'谋略值', t):
        hit('draw', 0.4, '谋略值资源')
        hit('damage', 0.25, '')
    if re.search(r'成器|进学', t):
        hit('draw', 0.4, '成器/进学成长')

    return v, hits


def analyze_skill(s):
    """单技能：顶层公共效果 + 有 options 时取最优分支（逐维取大，避免重复计）"""
    raw = s.get('raw') or ''
    # 觉醒技/限定技是一次性的，不能按每回合常驻计
    mult = 1.0
    if '觉醒技' in raw:
        mult = 0.35
    elif '限定技' in raw:
        mult = 0.4
    v0, h0 = analyze_text(raw)
    if s.get('options'):
        best = None
        for o in s['options']:
            v, h = analyze_text(o.get('raw') or '')
            score = sum(v[k] * W[k] for k in v)
            if best is None or score > best[0]:
                best = (score, v, h)
        bv, bh = best[1], best[2]
        out = {}
        for k in v0:
            out[k] = max(v0[k], bv[k])
        res = out
        hits = h0 + bh
    else:
        res = dict(v0)
        hits = h0
    if mult != 1.0:
        for k in res:
            res[k] = round(res[k] * mult, 2)
        hits = [x for x in hits]
        hits.append('觉醒/限定技折减')
    return res, hits


def main():
    spec = importlib.util.spec_from_file_location('sir', '决策引擎/技能IR.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ir_map = m.load_ir()
    hp_by = {v['name']: v['hp'] for v in ir_map.values()}
    fix = json.load(open('规则资产/血量修正.json', encoding='utf-8'))

    ir = json.load(open('规则资产/技能IR_结构化.json', encoding='utf-8'))
    by = {}
    for x in ir:
        by.setdefault(x['general'], []).append(x)

    overlay = {}
    if os.path.exists('规则资产/武将能力.json'):
        overlay = json.load(open('规则资产/武将能力.json', encoding='utf-8')).get('generals', {})

    # 机制无法用通用规则表达的武将，人工补
    MANUAL = {
        '公孙渊': (dict(draw=1.0, damage=0, survive=2.0, control=3.0, support=0),
                 '【怀异】展示全部手牌、弃掉其中一种颜色的牌，然后获得至多X名其他角色各一张牌（X=弃牌数）：'
                 '一次能拆走两三个人的关键牌，手中废牌（同色）反而变成资源。'),
        '凌操': (dict(draw=2.5, damage=0, survive=2.0, control=0, support=0),
                '【独进】摸牌阶段多摸X+1张（X=装备区牌数的一半，向下取整）：'
                '起手多摸、装备成型后每回合多摸2~3张，纯过牌将，但没有转化能力。'),
        '诸葛果': (dict(draw=1.5, damage=0.5, survive=2.0, control=0, support=0),
                 '【祈禳】装备进区后随机获得一张锦囊，本回合用这张锦囊可多选一个目标：装备即过牌+拆解；'
                 '【羽化】锦囊和装备不计入手牌上限，攒牌不弃。'),
        '苏飞': (dict(draw=0, damage=0, survive=3.2, control=0, support=1.5),
                '【诤荐】指定一名角色，下回合开始其摸X张（最多5）；【告援】成为【杀】目标时弃一张牌把杀转移走：'
                '一个给队友供牌、一个保命，纯辅助+防身。'),
        '李遗': (dict(draw=0, damage=0, survive=2.0, control=0, support=2.0),
                '【教化】出牌阶段限两次，令一名角色从牌堆随机获得一张你指定类型的牌，三类集齐后还有追加效果：'
                '定向给牌，队友缺什么给什么。'),
        '极袁绍': (dict(draw=1.0, damage=1.5, survive=3.0, control=0, support=0),
                 '【盟首】受到伤害时可防止（若其本轮伤害不大于你）；【尊北】与全场逐鹿，胜者视为使用【万箭齐发】，'
                 '再摸X张：一个硬防、一个全体伤害，防御端很强。'),
        '孙翊': (dict(draw=0, damage=1.5, survive=2.0, control=1.0, support=0),
               '【躁厉】锁定只能使用本回合获得的牌，用牌攒"厉"标记，标记满后转化：'
               '手牌受限很大，靠标记补偿，属于高风险成长型。'),
        '谋貂蝉': (dict(draw=2.0, damage=2.0, survive=2.0, control=1.0, support=0),
                '【离间】选至少两名角色依次互相视为使用【决斗】，还能令男性角色临时获得技能；'
                '【闭月】结束阶段摸X+1张（X=本回合受伤角色数）并令一名其他角色弃X张：'
                '一个强制内耗、一个稳定过牌+拆牌。'),
        '极郭嘉': (dict(draw=1.5, damage=0.8, survive=1.5, control=0, support=0),
                '【算略】每回合限一次消耗1点谋略值，把一张牌当本回合上一张基本牌/锦囊使用；'
                '【定策】开局3点谋略，每回合按用牌类型数补：资源循环，但3血身板、爆发有限。'),
        '吴国太': (dict(draw=0.5, damage=0, survive=3.0, control=0, support=0.5),
                '【甘露】弃一张手牌换一张装备或移动场上装备；【补益】濒死时展示其手牌，非基本牌则弃掉回1血：'
                '一个装备自足、一个能救人，纯功能向。'),
        '星魏延': (dict(draw=1.0, damage=4.0, survive=2.5, control=0, support=0),
                '【孤厉】全部手牌当一张无视防具、无距离无次数限制的杀，结算后摸至体力值，没打中就掉1血；'
                '【骜肆】对攻击范围内造成伤害后本阶段不受次数限制，首次伤害回1血：'
                '吃手牌数量的爆发将，回合末能补回手牌。'),
        '刘繇': (dict(draw=0.5, damage=1.5, survive=2.0, control=0, support=0),
               '【戡难】出牌阶段可与没拼过的人拼点，赢了下一张杀伤害基数+1（可叠到+5）：'
               '靠拼点滚伤害，但拼点本身消耗手牌。'),
        '郭女王': (dict(draw=0, damage=1.0, survive=2.0, control=3.5, support=0),
                 '【易宠】指定花色，拿走其装备区该花色全部牌+该花色一张手牌，并给其挂"雀"标记；'
                 '【诬诽】你的伤害可以算作"雀"角色造成的，且可令其吃1点无来源伤害：'
                 '拆装备+嫁祸，控制非常强。'),
        '董承': (dict(draw=0.5, damage=1.5, survive=2.0, control=0, support=0),
               '【承诏】回合内获得过两张手牌即可拼点，赢了视为对其使用无视防具的杀：'
               '触发门槛低，但依赖拼点胜负。'),
        '吕岱': (dict(draw=0, damage=2.0, survive=2.5, control=0, support=0),
               '【勤国】回合内用装备牌后视为使用一张普通杀（不计次数），装备数等于体力时回1血：'
               '装备驱动型输出，越打装备越稳。'),
        '孙茹': (dict(draw=0, damage=1.0, survive=2.6, control=0, support=0),
               '【影箭】准备阶段白送一张无距离杀；【释衅】火焰伤害直接免掉：'
               '一个稳定小刀，一个硬抗火伤。'),
        '志徐氏': (dict(draw=1.5, damage=0.8, survive=2.5, control=1.5, support=0),
                '【勠仇】受伤后三选一：全场连环、连环角色各摸X+1张、下一张杀额外结算X次；'
                '【誓诛】回复1血并解锁"勠仇"出牌阶段可用或杀多指定一个目标：'
                '卖血换收益，越受伤越强。'),
        '极姜维': (dict(draw=1.0, damage=1.5, survive=2.0, control=0, support=0),
                '【鼓进】回合内没被指定为目标就攒2点谋略值，挡掉杀再攒2点；'
                '【屈谋】自锁基本牌/锦囊牌，换来下三张无距离、无次数、多一个目标：'
                '资源型爆发，节奏感强但操作要求高。'),
        '曹操': (dict(draw=1.0, damage=0.3, survive=2.0, control=0, support=0),
               '【奸雄】回合内你用的牌造成伤害后可以拿回这张牌（同名限一次）：'
               '强锦囊（南蛮、万箭、决斗）能重复利用，本质是回收资源。'),
        '小乔': (dict(draw=1.0, damage=0, survive=4.0, control=0, support=0),
               '【天香】受伤害时弃一张红桃手牌，把伤害转给别人，并让被转的人摸等于你已损体力的牌；'
               '【红颜】黑桃当红桃：伤害全转移，防御极硬，但3血且吃红桃。'),
        '夏侯惇': (dict(draw=0, damage=0.8, survive=2.0, control=1.5, support=0),
                '【刚烈】受伤后判定，非红桃则伤害源二选一：弃两张手牌，或吃1点伤害：'
                '打你就有反噬，逼对手不敢乱打。'),
        '界刘禅': (dict(draw=0, damage=0, survive=3.0, control=0, support=2.0),
                '【享乐】被杀指定后，对方不弃一张基本牌就无效；【放权】跳出牌阶段换手牌上限=体力，'
                '回合结束可令队友多一个回合：纯让回合的辅助。'),
        '刘禅': (dict(draw=0, damage=0, survive=3.0, control=0, support=1.8),
               '【享乐】被杀指定后对方不弃基本牌则无效；【放权】跳出牌阶段，弃一张手牌让队友多一个回合：'
               '自己不打，把回合交给核心。'),
        '界夏侯渊': (dict(draw=0, damage=2.0, survive=2.0, control=0, support=0),
                 '【神速】三选一：跳判定+摸牌、跳出牌、跳弃牌并失1血，每选一项视为使用一张无视距离防具的杀：'
                 '用阶段换刀，比谋版简单，也没有"不弃牌"的额外收益。'),
        '夏侯渊': (dict(draw=0, damage=1.8, survive=2.0, control=0, support=0),
               '【神速】两选一：跳判定+摸牌、或跳出牌，各换一张无视距离防具的杀：'
               '老版本，只能换一刀，还要少摸两张。'),
        '贾诩': (dict(draw=0, damage=2.0, survive=2.3, control=2.0, support=0),
               '【完杀】回合内非濒死角色不能吃桃，还能令一人先失1血后回1血；'
               '【乱武】限定技：全场要么对最近的人出杀，要么失1血；【帷幕】不能被黑色锦囊指定：'
               '斩杀线极高，靠禁疗+逼内耗。'),
        '陈到': (dict(draw=0, damage=1.5, survive=2.0, control=0, support=0),
               '【往烈】出牌阶段第一张牌无距离；用牌时可令其不可响应，代价是本回合不能再出牌：'
               '一张必中的关键牌，然后停手。'),
        'SP马超': (dict(draw=0, damage=3.0, survive=2.0, control=0, support=0),
                '【追击】对体力不高于你的角色距离视为1，体力不低于你的角色无法响应你的杀；'
                '【誓仇】杀可额外指定X个目标（X=已损失体力，至少1），没打中还能收回这张杀：'
                '越残越凶的多目标强攻。'),
        '卞夫人': (dict(draw=1.0, damage=0, survive=1.5, control=0, support=1.5),
                '【挽危】弃至多3张手牌，令一名角色摸等量，类型全不同再回1血；'
                '【约俭】结束阶段手牌不足体力值就补到体力值：给队友供牌，自己也能续手牌。'),
    }

    out = {}
    PATCH = {}
    if os.path.exists('规则资产/武将能力_补丁.json'):
        PATCH = json.load(open('规则资产/武将能力_补丁.json', encoding='utf-8'))
    for name, skills in by.items():
        hp = hp_by.get(name, 4)
        if name in fix and isinstance(fix[name], dict):
            hp = fix[name].get('hp', hp)
        if name in overlay:
            g = overlay[name]
            out[name] = dict(hp=g['hp'], ability=g['ability'], total=g['total'],
                             basis=g['basis'], source='手核', hits=[])
            continue
        if name in PATCH:
            p = PATCH[name]
            a = {k: p['ability'].get(k, 0) for k in ('draw', 'damage', 'survive', 'control', 'support')}
            out[name] = dict(hp=hp, ability=a, total=round(sum(a[k] * W[k] for k in a), 2),
                             basis=p['basis'], source='人工', hits=[])
            continue
        if name in MANUAL:
            a, b = MANUAL[name]
            out[name] = dict(hp=hp, ability=a, total=round(sum(a[k] * W[k] for k in a), 2),
                             basis=b, source='人工', hits=[])
            continue
        v = zero()
        parts = []
        for s in skills:
            sv, hits = analyze_skill(s)
            for k in v:
                v[k] += sv[k]
            parts.append(f'【{s["skill"]}】' + ('、'.join(hits) if hits else '机制未识别'))
        # 技能净收益几乎为零 -> 说明机制没被读懂，标待核，不冒充弱将
        gain = v['draw'] + v['damage'] + v['control'] + v['support']
        unknown = (all(p.endswith('机制未识别') for p in parts) if parts else True) or gain < 0.5
        # 版本序人工校正：自动引擎对这些版本的机制判读偏差已确认，用核对值覆盖
        ADJ = {
            '谋徐晃': (0, 1.5, 2.0, 2.5, 0.3),
            '谋孙权': (3.8, 0, 2.0, 0, 0),
            '谋赵云': (3.0, 1.5, 2.0, 0, 0),
            '谋黄盖': (2.0, 3.0, 3.0, 0, 0),
            '界甄姬': (1.5, 0, 2.1, 0, 0),
            '界刘备': (0, 0, 2.0, 0, 1.5),
            '界曹操': (1.2, 0, 2.0, 0.6, 0),
            '界小乔': (0.5, 0, 4.0, 1.0, 0),
        }
        if name in ADJ:
            a = dict(zip(['draw', 'damage', 'survive', 'control', 'support'], ADJ[name]))
            out[name] = dict(hp=hp, ability=a, total=round(sum(a[k] * W[k] for k in a), 2),
                             basis='　'.join(parts) + '　（版本序校正：已人工核对五维）',
                             source='人工', hits=parts)
            continue
        # 血量本身构成生存基础：与手核口径一致（survive 基础 = 体力 × 0.5）
        v['survive'] += hp * 0.5
        # 标包（无前缀）技能频率低、缺爆发，整体压一档，符合"谋>极>界>标"
        if not name.startswith(('谋', '极', '界', '神', '星', '志', 'SP', 'OL')):
            for k in v:
                v[k] *= 0.85
        if unknown:
            v['draw'] += 0.6
            v['damage'] += 0.4
        for k in v:
            v[k] = round(max(0.0, min(5.0, v[k])), 2)
        total = round(sum(v[k] * W[k] for k in v), 2)
        out[name] = dict(hp=hp, ability=v, total=total, basis='　'.join(parts),
                         source='待核' if unknown else '自动', hits=parts)
        continue

    json.dump({'_schema': dict(w=W, note='手核=人工核对；自动=原文规则折算'), 'generals': out},
              open('规则资产/武将能力_全量.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    rows = sorted(out.items(), key=lambda kv: -kv[1]['total'])
    with open('输出报告/武将能力_全量.csv', 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['排名', '武将', '体力', '过牌', '输出', '生存', '控制', '辅助', '总分', '来源', '依据'])
        for i, (n, g) in enumerate(rows, 1):
            a = g['ability']
            w.writerow([i, n, g['hp'], a['draw'], a['damage'], a['survive'],
                        a['control'], a['support'], g['total'], g['source'], g['basis']])

    with open('输出报告/武将能力_全量.md', 'w', encoding='utf-8') as f:
        f.write('# 武将能力全量表（351 将）\n\n')
        f.write('总分 = 输出×1.3 + 过牌×1.0 + 生存×0.9 + 控制×0.7 + 辅助×0.5\n\n')
        f.write('`手核` = 已逐条人工核对；`自动` = 原文机制折算，可见每将命中了哪些机制，便于复核。\n\n')
        f.write('| 排名 | 武将 | 血 | 过牌 | 输出 | 生存 | 控制 | 辅助 | 总分 | 来源 |\n')
        f.write('|---:|---|---:|---:|---:|---:|---:|---:|---:|---|\n')
        for i, (n, g) in enumerate(rows, 1):
            a = g['ability']
            f.write(f'| {i} | {n} | {g["hp"]} | {a["draw"]} | {a["damage"]} | {a["survive"]} '
                    f'| {a["control"]} | {a["support"]} | {g["total"]} | {g["source"]} |\n')
        f.write('\n---\n\n## 逐将机制明细\n\n')
        for i, (n, g) in enumerate(rows, 1):
            a = g['ability']
            f.write(f'### {i}. {n}　{g["hp"]} 血　{g["total"]} 分　`{g["source"]}`\n\n')
            f.write(f'过牌 {a["draw"]} ｜ 输出 {a["damage"]} ｜ 生存 {a["survive"]} '
                    f'｜ 控制 {a["control"]} ｜ 辅助 {a["support"]}\n\n')
            f.write(g['basis'] + '\n\n')

    # 自动 vs 手核 校准
    diff = []
    for n, g in out.items():
        if g['source'] != '手核' or n not in by:
            continue
        v = zero()
        for s in by[n]:
            sv, _ = analyze_skill(s)
            for k in v:
                v[k] += sv[k]
        v['survive'] += g['hp'] * 0.5
        for k in v:
            v[k] = max(0.0, min(5.0, v[k]))
        auto = sum(v[k] * W[k] for k in v)
        diff.append((n, round(auto, 2), g['total'], round(auto - g['total'], 2)))

    print('武将数', len(out), '手核', sum(1 for g in out.values() if g['source'] == '手核'))
    print()
    print('=== 自动引擎在 25 个手核将上的偏差（auto - 手核）===')
    for n, a, h, d in sorted(diff, key=lambda x: -abs(x[3])):
        print(f'{n:<8} 自动 {a:<7} 手核 {h:<7} 差 {d}')
    if diff:
        mae = sum(abs(d[3]) for d in diff) / len(diff)
        print('平均绝对偏差', round(mae, 2))
    print()
    print(f'{"排名":<4}{"武将":<10}{"血":<4}{"过牌":<6}{"输出":<6}{"生存":<6}{"控制":<6}{"辅助":<6}{"总分":<7}来源')
    for i, (n, g) in enumerate(rows[:30], 1):
        a = g['ability']
        print(f'{i:<4}{n:<10}{g["hp"]:<4}{a["draw"]:<6}{a["damage"]:<6}{a["survive"]:<6}'
              f'{a["control"]:<6}{a["support"]:<6}{g["total"]:<7}{g["source"]}')
    print('  ...')
    for i, (n, g) in enumerate(rows[-8:], len(rows) - 7):
        a = g['ability']
        print(f'{i:<4}{n:<10}{g["hp"]:<4}{a["draw"]:<6}{a["damage"]:<6}{a["survive"]:<6}'
              f'{a["control"]:<6}{a["support"]:<6}{g["total"]:<7}{g["source"]}')


if __name__ == '__main__':
    main()
