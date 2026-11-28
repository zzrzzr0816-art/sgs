"""Refresh source facts and auditable conditional partner recommendations."""
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from partner_analysis import recommendations

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SOURCE = ROOT / '三国杀武将技能大全.md'
MANUAL = ROOT / '三国杀351武将_2v2配合与AI决策手册.md'


def source_entries(text):
    matches = list(re.finditer(r'^#### (.+)$', text, re.M))
    result = []
    for i, m in enumerate(matches):
        block = text[m.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        block = re.split(r'^#{1,3} ', block, maxsplit=1, flags=re.M)[0].strip()
        meta = re.search(r'^> \*\*体力\*\* (.+?)\s+\*\*护甲\*\* (.+?)\s+\*\*标记\*\* (.+)$', block, re.M)
        if not meta:
            raise ValueError('missing_metadata:' + m[1])
        hp = re.match(r'(\d+)\s*/\s*(\d+)', meta[1])
        if not hp or int(hp[1]) > int(hp[2]):
            raise ValueError('invalid_hp:' + m[1])
        facts = block[meta.end():].strip()
        result.append(dict(name=m[1], line=text[:m.start()].count('\n') + 1,
                           metadata=meta[0], hp=meta[1], armor=meta[2], marks=meta[3], facts=facts))
    return result


GUIDE = '''## 体力、护甲与特殊状态的记录规范

本版按用户更新的技能大全记录全部351名武将的初始体力／体力上限、护甲说明和专属标记。原始字段逐字保留；例如神孙策为1/6，不能按上限6设置开局体力。源文档总说明规定所有武将初始护甲为0；条目中的“技能获得（上限5）”表示可通过技能获得，不表示开局拥有5点护甲。

标记名称不等于初始数量。“—”只表示源文档未列出专属标记，并不表示该武将没有限定技、转换状态、次数记录或获得技能。初始数量、上限、持有者、清除时机或叠加规则未明确时，记录为“原文未明确”，不得自动设为1或无限叠加。

| 状态字段 | 必须记录的内容 | 对决策的影响 |
|---|---|---|
| 体力 | 初始值、当前值、上限及上限变化 | 自损可支付量、濒死救援、回血空间；失去体力不同于受到伤害 |
| 护甲 | 初始0、当前值、获得与消耗事件 | 按技能与模式规则判断能否抵伤，不计作回复体力 |
| 数量标记 | 持有者、名称、数量、增加与移除事件 | 先结算目标及事件，再判断阈值；不能把名字当作现成资源 |
| 限定／觉醒／使命 | 未使用、已使用、未满足、成功、失败及获得技能 | 对应分支未生效时，不启用该分支能力 |
| 转换与临时状态 | 当前面、切换事件、持续区间及失效时点 | 不默认任选两面；临时增益到期必须移除 |
| 次数与事件历史 | 每阶段／回合／轮／角色次数、牌名、伤害和目标记录 | 防止重复发动与重复计算同一次收益 |

## 2v2 队友推荐方法

队伍为1号＋4号、2号＋3号；四个座位分别独立决策，仅队友选将可见，敌方选将不进入己方选将信息。同一对局不允许同将。以下推荐严格区分版本，属于依据本地技能文本的条件性分析，未给出实测胜率或强度排名。

推荐链路为：**核心的技能需求 → 辅助的实际供给 → 合法触发事件 → 核心转化 → 团队净收益 → 风险与退出条件**。同有“过牌”不代表能给队友牌；同有“回复”不代表能救队友。每条推荐注明具体技能与方向，选将后仍需按局面验证。

| 需求标签 | 实际需要 | 优先检索的供给 | 失效条件 |
|---|---|---|---|
| 多刀／杀转化 | 杀或明确允许的转化材料、攻击距离、可用次数 | 极王异定向供杀与用杀补牌；极鲁肃额外出杀；志伏皇后增次数与范围 | 缺杀、距离不足、核心被乐跳过出牌阶段、额外次数已用尽 |
| 普通锦囊发动 | 能合法使用的普通锦囊及目标 | 谋祝融定向南蛮；李遗指定类型；志张角转交已用非装备牌 | 游戏外库存耗尽、延时锦囊、仅重铸或无合法目标不能自动计作普通锦囊触发 |
| 卖血／受伤触发 | 可承受的真实伤害、回复与救援 | 安全补牌、回复、按技能允许主动触发 | 失去体力不触发受伤；防止伤害后不能默认仍有受伤收益 |
| 判定／改判 | 对应花色点数牌、判定窗口 | 界甄姬的黑牌资源与界张角鬼道 | 无替换牌、改判牌被转化花色、技能失效或没有判定窗口 |
| 递牌辅助 | 队友能立即兑现的牌与行动机会 | 多刀、转化、锦囊发动型核心 | 核心未轮到且难存活、递牌方向不合法、双方防御被抽空 |
| 下牌／干扰 | 移除会阻止核心行动的牌 | 输出核心与控制解除 | 敌方失牌收益超过己方收益；拆错区域；无法解除队友乐 |
| 失装备触发 | 装备实际离开装备区及后续补装 | 庞德公移动装备；步骘定叛；谋孙尚香在合法使命分支移动装备 | 置入不等于使用；失防具导致减员；使命未激活或已失效 |
| 出牌阶段回复 | 核心确实回复体力的事件 | SP孙尚香良助，可令回复者摸两张 | 满血未回复；事件不在受益者出牌阶段；返乡后失去良助 |

收益比较以团队获胜为最高目标，再考察减员、避免己方减员、保护关键出牌阶段、有效伤害和资源转化。牌差、回血与伤害随局面变化，不固定折算为同一个数值。先拆／顺队友的乐不思蜀通常具有较高价值，具体仍需比较即时斩杀与可用救援。

### 重点联动案例（技能文本分析）

**谋刘赪：普通锦囊与多目标供给。**【莺舞】依赖仍拥有【掠影】；普通锦囊每指定一名目标获得一个“椎”。在目标仍足够且规则允许时，南蛮入侵、万箭齐发、五谷丰登、桃园结义或指定多名目标的铁索连环可积累标记；不是只有伤害型范围锦囊才有用。锦囊结算结束达到两个“椎”时，按原文移除两个、摸一张并可虚拟杀；不能把四个标记直接当成同一次结束可连续发动两次。【掠影】的杀路径则在结算结束换摸牌与虚拟拆，形成资源循环。虚拟杀无次数限制不等于无距离限制；群体锦囊伤害队友、恢复敌人、五谷分牌与铁索传导风险要扣除。重铸铁索不当作使用锦囊指定目标；无懈响应能否触发不能未经规则核对计入。

优先比较谋祝融【巨象】：满足结束阶段条件时从游戏外给确定牌名南蛮入侵，自身免疫该牌，且可回收其他角色使用后的南蛮。游戏外总共两张要按实际区域维护，不能无限生成。其次比较志张角【众信】转交实际使用过的非装备牌，以及李遗【教化】指定锦囊类型供牌（仍不保证普通或范围锦囊）。极鲁肃【合纵】的真实额外杀可触发刘赪掠影，属于另一条启动路径。刘备、张松、界郭嘉只是有实际关键牌时的通用备选，不作为固定推荐。

**界魏延：杀供给与奇谋窗口。**【奇谋】失去X点体力，回合内减距离X且额外可用X张杀；原本一次杀在未消耗的情况下合计为1＋X次。4血失去3血可获得四次杀机会，但必须有足够杀／合法转化和攻击目标，并承担仅剩1血的风险。【狂骨】仅在对距离1以内角色造成实际伤害后，每点伤害回复1并摸1；被闪或伤害防止不能提前算回血补牌。

优先比较极王异【佐卿】直接供杀并赋予前X次使用杀摸两张；极鲁肃【虑远／合纵】供杀与真实额外出杀；SP孙尚香【良助】则在魏延出牌阶段狂骨真实回血后再摸两张，与狂骨自身摸一形成命中后的补牌循环。满血没有实际回复时不能默认良助触发。志伏皇后【危鸾】可补次数与范围，但要计入双方加值不均的耗血。

张松仍有独特的启动时点优势：【献图】在魏延出牌阶段开始递牌，不要求张松先轮到自己的正常回合。4号张松＋1号界魏延可围绕献图启动，但未击杀会让张松失去1血，新摸牌不保证是杀。曹叡明鉴的额外次数属于队友下回合，不能与本回合奇谋直接混算。各路径分别比较启动速度、持续牌源、防御保留与失败代价。

**界甄姬＋界张角：主动触发雷击。**界甄姬洛神提供牌量，黑牌可供自身倾国防御；不能把黑牌直接视为已经交给张角。甄姬可在距离、次数与目标规则允许时杀队友张角，张角使用闪触发雷击，再视资源选择鬼道控判。界张角雷击黑桃任意点数为2雷伤，梅花为回复自己1并造成1雷伤；闪电另按牌规则检查黑桃2～9。甄姬自己倾国出闪不会触发张角雷击。每次比较一杀一闪、替换牌、连环与被队友杀命中的风险；鬼道原判定牌归张角为本项目已确认补充规则，源技能文本本身未注明。

'''


def refresh():
    original = MANUAL.read_text(encoding='utf-8-sig')
    source = SOURCE.read_text(encoding='utf-8-sig')
    entries = source_entries(source)
    sections = list(re.finditer(r'^### (\d{3}) (.+)$', original, re.M))
    assert len(entries) == len(sections) == 351
    assert [e['name'] for e in entries] == [m[2] for m in sections]
    assert sum(len(re.findall(r'^【', e['facts'], re.M)) for e in entries) == 701
    ids = {e['name']: f'g{i:03d}' for i, e in enumerate(entries, 1)}
    all_tags = {}
    for j, sm in enumerate(sections,1):
        stop=sections[j].start() if j<len(sections) else original.index('\n## 覆盖核对',sm.end())
        all_tags[j]=re.findall(r'^\| ([^|]+) \| 【',original[sm.start():stop],re.M)
    def link(name):
        if isinstance(name,int):
            return f'[{entries[name-1]["name"]}](#g{name:03d})'
        assert name in ids
        return f'[{name}](#{ids[name]})'
    blocks = []
    audit = []
    end_marker = original.index('\n## 覆盖核对', sections[-1].end())
    for i, (m, entry) in enumerate(zip(sections, entries), 1):
        end = sections[i].start() if i < len(sections) else end_marker
        block = original[m.start():end]
        block = re.sub(r'\*\*体力、护甲与标记（来源事实）\*\*.*?(?=\*\*技能事实摘要)', '', block, flags=re.S)
        block = re.sub(r'\*\*资源需求与状态跟踪（推断）\*\*.*?(?=\*\*主要克制)', '', block, flags=re.S)
        block = re.sub(r'技能文档第 \d+ 行起', f"技能文档第 {entry['line']} 行起", block)
        facts = '\n'.join('- ' + line if line.startswith('【') else line for line in entry['facts'].splitlines())
        start = block.index('**技能事实摘要')
        finish = block.index('**核心玩法', start)
        block = block[:start] + '**体力、护甲与标记（来源事实）**\n\n' + entry['metadata'] + '\n\n**技能事实摘要（原文完整保留）**\n\n' + facts + '\n\n' + block[finish:]
        tags = re.findall(r'^\| ([^|]+) \| 【', block, re.M)
        text = entry['facts']
        need = '能在当前窗口使用的牌、技能支付材料与防御牌'
        if '【杀】' in text:
            need = '杀及原文允许的转化材料；同时保留闪／救援牌'
        if '普通锦囊' in text:
            need = '可合法发动技能的普通锦囊与防御牌'
        colors = [c for c in ['黑色', '红色', '黑桃', '红桃', '梅花', '方块', '装备牌'] if c in text]
        demand = f'关键资源候选：{need}。'
        if colors:
            demand += ' 原文还涉及' + '、'.join(colors) + '；须核对其是支付材料、奖励条件还是针对敌方的限制，不能一律当作留牌需求。'
        if entry['name'] == '界魏延':
            demand = '核心需求：足够杀／合法转化材料、奇谋未使用、可支付体力和距离1内的实际伤害窗口；不要用预期狂骨收益支付尚不存在的体力。'
        if entry['name'] == '谋刘赪':
            demand = '核心需求：普通锦囊（优先核验多目标牌）、合法杀与攻击距离；跟踪“椎”的当前数量，每个合法指定目标事件增加，牌结算结束按技能阈值移除两个并兑现一次收益。'
        state = '按上方原文逐项记录阶段／回合／轮次数、限定使用、觉醒／使命分支与转换面；未列专属标记不代表没有技能状态。'
        if entry['marks'] != '—':
            state = f"专属标记原文：{entry['marks']}。逐个记录持有者、数量／状态、增加、消耗、转移和清除事件；原文未给的初始数量与上限保持未明确。" + state
        n = entry["name"]
        rows, recommendation_note = recommendations(i, entries, tags, all_tags)
        recommendation = '**适合搭档类型（推断）**\n\n**具体队友候选与联动条件：**'+ recommendation_note +'\n\n'
        if rows:
            recommendation += '| 队友候选 | 需求／供给依据 | 配合路径与团队收益 | 成立条件与主要成本 |\n|---|---|---|---|\n'
        for mate, basis, path, risk in rows:
            recommendation += f'| {link(mate)} | {basis} | {path} | {risk} |\n'
            audit.append({'general':n, 'general_anchor':f'g{i:03d}', 'partner':entries[mate-1]['name'], 'partner_anchor':f'g{mate:03d}', 'basis':basis, 'path':path, 'risk':risk})
        recommendation += '\n**资源需求与状态跟踪（推断）**\n\n- ' + demand + '\n- ' + state + '\n- 关键牌可为即时获胜或救援消耗；保留价值必须与当前收益比较，不能机械禁止弃置／使用。\n\n'
        from decision_engine.hand_combos import PROFILES
        combo=next((p for gid,p in PROFILES.items() if gid.split('.',1)[1]==n),None)
        if combo:
            recommendation += '**推荐手牌与装备联动（推断）**\n\n优先比较：'+'、'.join(combo['priority_resources'])+'。\n\n'
            recommendation += ''.join('- '+line+'\n' for line in combo['analysis'])+'\n'
        a = block.index('**适合搭档类型')
        b = block.index('**主要克制', a)
        block = block[:a] + recommendation + block[b:]
        block = block.replace('技能事实未给出的数值或规则填“未知”；不得补写体力值、性别、隐藏技能或其他版本效果。', '初始体力、护甲说明与专属标记读取本条来源事实；当前状态由对局更新。原文未明确的性别、标记初值与规则记录为“未明确”，不补写其他版本效果。')
        blocks.append(block)
    front = original[:sections[0].start()]
    if '**修订版本：**' not in front:
        front = front.replace('# 三国杀武将 2v2 配合与 AI 决策手册\n', '# 三国杀武将 2v2 配合与 AI 决策手册\n\n**修订版本：**2026-10-06 · 体力、护甲、特殊状态与条件性队友推荐版。\n', 1)
    # The anchor before the first section belongs to the first section, not the front matter.
    front = re.sub(r'## 体力、护甲与特殊状态的记录规范.*?(?=## 武将索引)', '', front, flags=re.S)
    front = front.replace('未提供 2v2 完整模式规则、座次、武将体力/性别表及当前局面，不能据此生成确定胜率、强度排名或保证搭档成立。主公技等模式专属效果需另核验。', '武将初始体力、护甲说明与特殊标记已按更新的源文档完整收录；性别及未明确的模式细则仍不得推测。队友候选不代表确定胜率，主公技等模式专属效果需按2v2规则核验。')
    front = front.replace('## 武将索引', GUIDE + '## 武将索引', 1)
    missing_count=sum('本轮机制匹配未识别' in b for b in blocks)
    coverage=f'''## 推荐覆盖与待分析条目

本次共351个资料条目，其中{351-missing_count}个已有条件性队友候选，{missing_count}个仍待逐技能补充推荐。所有条目的技能、体力与标记均已收录；“没有推荐”只表示当前匹配分析未覆盖，不能解释为弱将、无配合或源资料必然缺失。覆盖数量不等于全将池组合已穷举。

推荐分析已补充辅助反向寻找核心、自身资源转化与额外阶段等路径。对尚未覆盖的复杂武将仍须逐项分析材料、触发、标记与状态，不用固定万金油填补空白。

'''
    front=front.replace('## 2v2 队友推荐方法',coverage+'## 2v2 队友推荐方法',1)
    front = front.replace('2026-10-06 · 体力、护甲、特殊状态与条件性队友推荐版。', '2026-10-06 · 全将池机制匹配修订版（取代固定递牌模板推荐）。')
    # Add source metadata to the searchable index without changing stable section anchors.
    for i, e in enumerate(entries, 1):
        pat = rf'^\| {i:03d} \| ([^|]+) \| ([^|]+) \| ([^|]+) \|.*$'
        front = re.sub(pat, lambda m: f'| {i:03d} | {m[1]} | {m[2]} | {m[3]} | {e["hp"]} | {e["marks"]} |', front, flags=re.M)
    front = re.sub(r'^\| 编号 \| 武将 \| 原文分类 \| 候选标签 \|.*$', '| 编号 | 武将 | 原文分类 | 候选标签 | 初始体力／上限 | 专属标记 |', front, flags=re.M)
    front = re.sub(r'^\|---:\|---\|---\|---\|.*$', '|---:|---|---|---|---|---|', front, flags=re.M)
    tail = original[end_marker:]
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    tail = re.sub(r'技能 Markdown SHA-256：`[^`]+`', f'技能 Markdown SHA-256：`{digest}`', tail)
    tail = tail.replace('所有条目包含事实、玩法、定位、标签、搭档类型、克制/风险和 AI 读取要点。', '所有条目包含体力／护甲／标记来源事实、完整技能、玩法、标签、具体队友候选、资源需求、状态跟踪、风险和 AI 读取要点。')
    tail = re.sub(r'^- 本手册采用统一保守文本映射.*$', '- 本手册采用统一保守文本映射并保留依据；具体推荐由需求标签与已核对供给技能生成，重点组合另作逐项说明。未执行351名武将的实战测试或穷举所有组合；候选标签需技能条件确认，不能直接作为训练标签真值。', tail, flags=re.M)
    output = front + ''.join(blocks) + tail
    assert len(re.findall(r'^### \d{3} ', output, re.M)) == 351
    assert len(re.findall(r'^> \*\*体力\*\*', output, re.M)) == 351
    assert len(re.findall(r'^- 【', output, re.M)) == 701
    assert len(re.findall(r'^\*\*具体队友候选', output, re.M)) == 351
    for e in entries:
        assert e['metadata'] in output
        for line in e['facts'].splitlines():
            if line.strip():
                assert line in output, (e['name'], line)
    if output != original:
        backup = ROOT / 'docs' / '手册历史版本'
        backup.mkdir(exist_ok=True)
        (backup / f'三国杀351武将手册_{datetime.now():%Y%m%d_%H%M%S}.md').write_text(original, encoding='utf-8')
        MANUAL.write_text(output, encoding='utf-8')
    report = dict(source_sha256=digest, generals=351, skills=701, metadata_entries=351,
                  recommendation_entries=351, partner_paths=len(audit),
                  evidence='local_source_text_analysis_not_match_winrate', recommendations=audit)
    (ROOT / 'docs' / '手册推荐核对.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k != 'recommendations'}, ensure_ascii=False))


if __name__ == '__main__':
    refresh()
