"""Read-only project export for algorithm research. No providers, videos or secrets."""
from collections import Counter
from dataclasses import fields
import inspect
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld
from world_model.core import Card,CharacterInstance,PlayerEntity,Event,Modifier,ResponseWindow,Zone
from world_model.runtime_compiler import compile_character,load_character,digest,load_rule_character
from world_model.timing import EVENTS,WINDOWS,QUERIES,PHASES,ACTIVATION_TYPES
from world_model.zone_policy import ZONE_POLICY
from world_model.card_scope import TERMS,CARD_EFFECT_SCOPES,DEFAULT_OWN_COST_ZONES
from world_model.lifecycle_contracts import FLOWS
from world_model.skill_branches import RESOLUTION_FLOWS
from world_model.virtual_policy import DEFAULT_TRANSFORMATION

DATE='2026-10-18'
OUT=ROOT/'研究资料/深度研究_算法方案_20261018'

def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def code(obj,lang='json'):
    return '\n```'+lang+'\n'+(obj if isinstance(obj,str) else json.dumps(obj,ensure_ascii=False,indent=2))+'\n```\n'
def write(name,text):
    (OUT/name).write_text(text,encoding='utf-8')

def deduplicate(value):
    counts=Counter()
    def key(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    def scan(v):
        if isinstance(v,(dict,list)):
            counts[key(v)]+=1
            for child in (v.values() if isinstance(v,dict) else v):scan(child)
    scan(value)
    definitions={};known={}
    def pack(v):
        if not isinstance(v,(dict,list)):return v
        signature=key(v)
        shared=len(signature)>=100 and counts[signature]>1
        if shared and signature in known:return {'$ref':'#/definitions/'+known[signature]}
        cooked={k:pack(c) for k,c in v.items()} if isinstance(v,dict) else [pack(c) for c in v]
        if shared:
            name='D'+str(len(definitions)+1).zfill(5);known[signature]=name;definitions[name]=cooked
            return {'$ref':'#/definitions/'+name}
        return cooked
    data=pack(value)
    return dict(schema_version='research-lossless-dedup/1.0',definitions=definitions,data=data)

def expand(value,definitions):
    if isinstance(value,dict):
        if set(value)=={'$ref'} and value['$ref'].startswith('#/definitions/'):
            return expand(definitions[value['$ref'].rsplit('/',1)[-1]],definitions)
        return {k:expand(v,definitions) for k,v in value.items()}
    if isinstance(value,list):return [expand(v,definitions) for v in value]
    return value

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    raw=OUT/'结构化资料';raw.mkdir(exist_ok=True)
    models=ROOT/'模型'
    index=read(models/'角色索引.json');runtime_index=read(models/'运行角色索引.json');supp_index=read(models/'规则IR/索引.json')
    sources={row['template_id']:read(models/row['path']) for row in index['characters']}
    runtime={row['template_id']:load_character(models,row['template_id']) for row in runtime_index['characters']}
    supplemental={row['template_id']:load_rule_character(models,row['template_id']) for row in supp_index['characters']}
    rows_by_tid={r['template_id']:r for r in index['characters']}
    runtime_skills={s['skill_id']:s for c in runtime.values() for s in c['skills']}
    supp_skills={s['skill_id']:s for c in supplemental.values() for s in c['skills']}
    assert len(sources)==len(index['characters'])
    all_ids=[s['skill_id'] for c in sources.values() for s in c['skills']]
    assert len(set(all_ids))==len(all_ids)
    assert set(supp_skills)<=set(all_ids) and set(runtime_skills)<=set(all_ids)
    def status(tid,s):
        if s['skill_id'] in runtime_skills:return '完整角色运行层已接入（非全分支验收声明）'
        if s['status']=='EXECUTABLE':return '单技能已有实现，所属角色未完整接入'
        if s['skill_id'] in supp_skills:return '补充规则已结构化，尚未安装到运行引擎'
        return '原文已收录，尚无可执行技能实现'
    validation=[]
    for tid,c in runtime.items():
        assert digest(compile_character(sources[tid]))==digest(c),tid
        w=GameWorld([tid]*4)
        validation.append(dict(template_id=tid,source_runtime_equal=True,installation_probe='PASS_NOT_FULL_BRANCH_EXECUTION'))
    counts=dict(source_characters=len(sources),source_skills=len(all_ids),runtime_characters=len(runtime),runtime_skills=len(runtime_skills),
        source_declared_executable_skills=sum(s['status']=='EXECUTABLE' for c in sources.values() for s in c['skills']),
        supplemental_characters=len(supplemental),supplemental_skills=len(supp_skills),
        not_full_runtime_characters=len(sources)-len(runtime))
    counts['skill_status_counts']=dict(Counter(status(tid,s) for tid,c in sources.items() for s in c['skills']))
    cards=read(models/'卡牌/运行时卡牌模型.json')
    counts.update(card_definitions=len(cards['rules']),physical_cards=len(cards['physical_instances']),virtual_templates=len(cards['virtual_templates']))
    roster=[]
    lines=['# 全部武将与技能：原文及实现边界',f'快照日期：{DATE}。以下{len(sources)}将、{len(all_ids)}技能逐条由当前来源档案导出。',
           '技能原文是用户提供版本，不能凭通用三国杀记忆替换。相同名称的普通/谋/极/志版本用完整template_id及skill_id区分。',
           '“已接入运行层”不等于所有分支、阵容或真实客户端均已验证；“结构化”不等于能在GameWorld执行。',code(counts),'## 角色目录','|角色ID|整将运行|技能数|补充结构化|','|---|---|---|---|']
    for tid,c in sources.items():
        lines.append(f'|{tid}|'+('已接入' if tid in runtime else '未完整接入')+f'|{len(c["skills"])}|'+('有，未安装' if tid in supplemental else '无')+'|')
    for tid,c in sources.items():
        entry=dict(template_id=tid,name=c.get('display_name'),source_path=rows_by_tid[tid]['path'],
            full_runtime_installed=tid in runtime,authoring=c,runtime=runtime.get(tid),supplemental=supplemental.get(tid),
            skills=[dict(skill_id=s['skill_id'],name=s['name'],implementation_status=status(tid,s),source=s,runtime=runtime_skills.get(s['skill_id']),supplemental=supp_skills.get(s['skill_id'])) for s in c['skills']])
        roster.append(entry)
        lines += ['\n## '+tid,('整将：已接入完整运行角色。' if tid in runtime else '整将：未完整接入，不能作为完整可执行角色参与正式模拟。'),
            '来源：`模型/'+rows_by_tid[tid]['path']+'`', '### 基础状态',code(c['base_state'])]
        for s in c['skills']:
            sid=s['skill_id'];lines+=['### 【'+s['name']+'】 · '+sid,'**状态：'+status(tid,s)+'**','原文：\n\n'+s['source_text'],
                '结构化完整字段：见07文件中 `sources['+tid+'].skills` 对应skill_id；已安装技能另见 `runtime`，未安装补充规则见 `supplemental`。原始未去重JSON保存在结构化资料目录。']
        if tid in supplemental:
            lines+=['### 补充规则的角色级依赖/缺口',code({k:v for k,v in supplemental[tid].items() if k in ('modeling_status','execution_status','runtime_requirements','game_runtime_compatible')})]
    write('02_全部351武将701技能_实现状态.md','\n\n'.join(lines)+'\n')
    (raw/'全部角色与技能.json').write_text(json.dumps(dict(schema_version='research-roster-export/1.0',date=DATE,counts=counts,characters=roster,supplemental_index=supp_index),ensure_ascii=False,indent=2),encoding='utf-8')
    # Lossless structural interning keeps every rule field/branch while avoiding
    # repeated source prose and shared contracts in research context.
    ir_payload=dict(sources={tid:dict(template_id=tid,general_id=c['general_id'],skills=c['skills']) for tid,c in sources.items()},runtime=runtime,supplemental=supplemental)
    packed=deduplicate(ir_payload)
    assert expand(packed['data'],packed['definitions'])==ir_payload
    write('07_全部技能IR与材料依赖_无损去重引用.md',
        '# 全部技能结构与运行IR：无损去重引用\n\n本文件与02的701技能一一对应。`sources`保存完整来源技能字段，`runtime`保存28完整运行角色，`supplemental`保存未安装的44角色补充规则。所有时机、费用、目标、效果、分支、计次、持续时间和card_needs保留。\n\n'
        '仅对完全相同的JSON子树做引用替换，`{"$ref":"#/definitions/D00001"}`表示查本文件definitions中的对应对象；递归展开即可恢复逐字段相同的数据。导出时已逐字段验证展开结果等于原始数据。`$ref`只是本研究文件的存储引用，不是新增Skill IR语义，不能直接作为运行模板加载。原始未去重JSON也随包提供。\n'+code(packed))
    world=dict(date=DATE,semantics='CURRENT_EXECUTABLE_SLICE_NOT_FULL_GAME_CERTIFICATION',profile=GameWorld.PROFILE,
        mode_config=read(models/'世界/规则配置.json'),user_clarifications=read(models/'世界/用户确认规则.json'),
        phases=list(PHASES),activation_types=sorted(ACTIVATION_TYPES),events=sorted(EVENTS),windows=sorted(WINDOWS),queries=sorted(QUERIES),
        zone_policy=ZONE_POLICY,terms=TERMS,card_effect_scopes=CARD_EFFECT_SCOPES,default_own_cost_zones=DEFAULT_OWN_COST_ZONES,
        world_flows=FLOWS,skill_resolution_flows=RESOLUTION_FLOWS,default_transformation=DEFAULT_TRANSFORMATION,
        runtime_card_contracts=cards,authoring_card_models=read(models/'世界/卡牌模型.json'))
    (raw/'世界与卡牌规则.json').write_text(json.dumps(world,ensure_ascii=False,indent=2),encoding='utf-8')
    world_lines=['# 当前世界模型与卡牌规则',f'快照日期：{DATE}。来源为当前 world_model/ 与 模型/，不是另一个原型工程。',
        '## 定位与边界','GameWorld 是确定性、事件驱动的结构化规则引擎，不是训练好的神经网络。当前正式对局以strict=True加载完整运行角色，覆盖标识仍为RULE_SLICE。原文归档、补充结构化模型、运行安装、完整分支测试必须分开。',
        '## 模式与信息','固定2v2，初始P1/P4一队，P2/P3一队；换座不改变队友关系。配置4/4/4/5张初始手牌、P1首次普通回合摸1张、通常摸2张。来源为用户确认，client_version仍未绑定，不能自行替换成其他平台规则。当前observe允许队友手牌可见；未来双端协同应从两端各自实际可见信息汇总，未知/过期信息仍未知。',
        code({'runtime_profile':world['profile'],'mode_config':world['mode_config'],'user_clarifications':world['user_clarifications']}),
        '## 核心状态数据结构']
    for cls in (Card,CharacterInstance,PlayerEntity,Event,Modifier,ResponseWindow):world_lines+=['### '+cls.__name__,code(inspect.getsource(cls),'python')]
    world_lines += ['## 区域、标准时机、生命周期与虚拟属性',code({k:world[k] for k in ('phases','activation_types','events','windows','queries','zone_policy','terms','card_effect_scopes','default_own_cost_zones','world_flows','skill_resolution_flows','default_transformation')}),
        '## 玩家操作接口','算法只读observe得到的观察和当前legal_actions，返回一个当前候选；step重新校验并执行。响应可能由非回合所属者行动，不能把响应者标成新回合所属者。动作ID受当前revision约束，旧候选不可直接重用。',
        code('observation = world.observe(player)\nactions = world.legal_actions(player)\nselected_action = policy.choose(observation, actions)\nworld.step(selected_action)','python'),
        '跨阶段/回合技能必须保留标准时机、费用、分支、挂起/恢复、计次和持续时间。card_needs由Runtime Compiler推导，是决策辅助数据，不改变合法性，装备联动不是必备，不直接要求递牌。',
        '## 尚未解决或不能据此声称完成的部分',
        '- 未完整接入323个角色；已有28角色的安装探针不证明其全部分支/组合正确。44将98技能的补充结构化规则尚未安装。\n- 部分转化牌点数仍UNRESOLVED；部分性别/势力字段可能null。不得猜测。\n- 无当前回合角色时多角色同时触发的排序、未枚举的交互选择、未来未实现卡牌/技能机制会被拒绝，不代表引擎已支持全部玩法。\n- 引擎内核原语存在，不等于每个技能和玩家操作窗口已经接入。\n- 现有模拟驱动按座次扫描动作；这不是双游戏客户端并发控制已经完成。\n- 全知模拟回放可看四人手牌，属于调试视角，禁止作为实际算法输入。',
        '## 最近的验证记录（会话内既有结果，本次未重跑整套）',
        '核心专项197项通过、4项失败、88个子测试通过：3个失败是旧统计仍写27将/43技能；另1个是谋周瑜反间缺rule_notes字段。不据此断言反间结算错误，也不宣称全量验收通过。最近一局40回合786步终局，只证明该路径可跑通。',
        '本次资料导出额外只读检查：全部运行角色来源编译结果与运行文件一致、28角色安装探针可通过；未执行全部角色技能分支。',code(validation),
        '## 全部运行卡牌合同、实体牌、虚拟模板与生命周期',code(cards)]
    write('01_世界模型与卡牌规则.md','\n\n'.join(world_lines)+'\n')
    # Full primary implementation, without credentials, user logs or media.
    world_paths=sorted((ROOT/'world_model').glob('*.py'))+sorted((ROOT/'world_model').glob('*.json'))
    implementation=['# 世界模型完整实现代码快照',f'日期：{DATE}。这些是当前主引擎实现；与01文档和02角色数据配合阅读。']
    for path in world_paths:implementation+=['## '+path.relative_to(ROOT).as_posix(),code(path.read_text(encoding='utf-8-sig'),'json' if path.suffix=='.json' else 'python')]
    write('05_世界模型实现代码.md','\n\n'.join(implementation)+'\n')
    algorithm_files=['play_policy.py','play_tactics.py','play_interactions.py','play_projection.py','play_skill_chains.py',
        'fast_focus_search.py','aggressive_resource_search.py','maximum_gain_search.py','transfer_plans.py','hand_belief.py','simulation_copy.py','team_focus_policy.py']
    alg=['# 现有算法实现：研究参考，不是预定方案',f'日期：{DATE}。用户尚未选择搜索、启发式或学习方案，请独立比较，不要因为仓库已有某方案就视为用户认可。']
    for name in algorithm_files:
        path=ROOT/'decision_engine'/name
        if path.exists():alg+=['## '+path.relative_to(ROOT).as_posix(),code(path.read_text(encoding='utf-8-sig'),'python')]
    write('06_算法实现代码_选读.md','\n\n'.join(alg)+'\n')
    benchmark_path=ROOT/'experiments/winrate/team_focus_v1_comparison.json'
    benchmark=read(benchmark_path) if benchmark_path.exists() else None
    write('04_现有算法与工程接口.md','''# 现有算法与工程接口
当前是纯本地算法；没有已训练的Policy/Value权重可据此宣称成熟AI。

- `decision_engine/play_policy.py`：观察驱动的启发式，逐候选保留评分项和未知项；UNASSESSED不伪造评分，分数不是胜率。
- `fast_focus_search.py`、`aggressive_resource_search.py`、`maximum_gain_search.py`：既有搜索候选。完整状态对象、抽样信念、剪枝、根候选覆盖及超时如何处理，需要研究核查，不能因为已有类名就认定信息隔离和十秒闭环已达标。
- `team_focus_policy.py`：上一轮自行开发的实验候选。用户要求先讨论后已停止新增算法开发，不作为默认或最终方向。22项测试通过只验证窄范围行为；换边对照结果见下文，不能推断真实胜率优势。
- `world.observe(player)`：只读观察，包含己方可见手牌和公开信息；`world.legal_actions(player)`：当前完整合法动作；`world.step(action)`：校验并结算。
- 本地算法插件 `build()` 返回带 `name`、`choose(world, player, actions)` 的对象，返回 `(action, report)`。这个旧接口传入完整world对象并不构成强制隔离，正式双端算法应设计可见信息边界，不能直接拿全知世界真值评分。
- `simulator/sim_gui.py`：模拟器，四角色可分别选算法，保存动作/状态回放。默认基线仍为play_policy；模拟器不能代替真实屏幕识别、双窗口输入和反馈验收。
- `experiments/winrate/selfplay.py`：对照评测入口，固定种子与阵容、换边比较。CPU计算受现有规则覆盖与模拟性能影响。

研究应给出兼容现有引擎和插件接口的分阶段建议，不要求照搬现有参数、架构或启发式权重。不要先扩大外围界面和标注工程。

## 实验候选已有小样本结果
'''+code(benchmark or {'status':'无可用本地记录'})+'\n样本量很小，无统计显著性结论，不是训练后策略或真实游戏胜率。\n')
    write('03_完整研究提示词.md',RESEARCH_PROMPT)
    write('00_先读_提交说明与实现状态.md',f'''# 深度研究提交包
快照日期：{DATE}。本包只读导出当前项目，不修改规则、角色或算法，不发起模型/API请求。请只阅读本目录文件，不需要访问我的电脑路径。

## 先看实现边界
{code(counts)}
- 351将701技能原文收录不等于351将可执行。完整运行层28将45技能。
- 来源档案中另有司马师“败移”单技能实现，整将未完成；因此来源EXECUTABLE技能共46，不能误写为46个完整运行技能。
- 44将98技能已有补充结构化模型，但NOT_INSTALLED；它们仍属于非完整运行角色，不与28将相加冒充已接入。
- 剩余实现状态逐条写在02文档和结构化资料中。已安装不等于已验证全部分支。

## 推荐提交顺序
1. 将 `03_完整研究提示词.md` 的全文粘贴为研究请求。
2. 上传 `00_先读_提交说明与实现状态.md`、`01_世界模型与卡牌规则.md`、`02_全部351武将701技能_实现状态.md`、`04_现有算法与工程接口.md`、`05_世界模型实现代码.md`、`07_全部技能IR与材料依赖_无损去重引用.md`。
3. `06_算法实现代码_选读.md` 可一并上传供现有搜索实现核查；它不是预定设计方向。
4. 结构化资料目录中的JSON是未去重原始备份，已上传07时无需重复上传，以免重复占用上下文。需要逐字段核对时再附，JSON与Markdown来自同一份读取结果。
5. ZIP仅为方便整体保存；若工具不能读取ZIP，按上述文件逐个上传，不要只上传ZIP。

## 研究任务的用户约束
目标为一台电脑运行两个同局游戏客户端，双方是队友，共享自己/队友手牌与公开信息。没有额外“点击查看手牌”的运行步骤。每次操作窗口只有十秒，必须涵盖识别、状态更新、协同、决策、点击和反馈；算法用时应尽可能短。算法具体方案尚未定，需要研究比较后再与用户讨论。

## 准确性与来源
以本包结构化模式、用户确认规则、确切template_id和技能原文为准，不用通常版本记忆替换本项目。时间/费用/分支/挂起/计次/有效期未因导出去除。旧说明书中的26/27将、41/43技能是历史值，本包实时索引统计优先。身份、牌区和时机结构定义见01及05。

本次导出检查结果见 `导出校验.json`：覆盖/唯一性、全部来源原文完整、运行源一致、安装探针、JSON块解析。不声称本次重跑了全部游戏规则测试。

排除内容：API密钥、提供方配置、个人聊天记录、浏览器状态、原始录像、训练图片、模型权重及含手牌的整局回放。本包未上传任何资料到外部服务。
''')
    # Validate counts, source fidelity, full structured blocks, and no placeholders.
    assert counts['source_characters']==351 and counts['source_skills']==701
    text=(OUT/'02_全部351武将701技能_实现状态.md').read_text(encoding='utf-8')
    assert all(s['source_text'] in text for c in sources.values() for s in c['skills'])
    import re
    block_count=0
    for path in OUT.glob('*.md'):
        content=path.read_text(encoding='utf-8')
        assert content.count('```')%2==0,path.name
        for block in re.findall(r'```json\n(.*?)\n```',content,re.S):json.loads(block);block_count+=1
    audit=dict(date=DATE,counts=counts,all_skill_ids_unique=True,all_source_text_present=True,
        runtime_source_match=True,runtime_installation_probes=validation,json_blocks_parsed=block_count,
        lossless_ir_roundtrip=True,full_branch_execution_certified=False,provider_calls=0,media_included=False,
        files=[dict(path=p.relative_to(OUT).as_posix(),bytes=p.stat().st_size) for p in sorted(OUT.rglob('*')) if p.is_file()])
    (OUT/'导出校验.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
    archive=OUT.with_suffix('.zip')
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for path in sorted(OUT.rglob('*')):
            if path.is_file():z.write(path,path.relative_to(OUT.parent))
    print(json.dumps(dict(folder=str(OUT),zip=str(archive),counts=counts,json_blocks=block_count),ensure_ascii=False))


RESEARCH_PROMPT='''# 研究任务：基于现有三国杀世界模型和全武将技能，设计低延迟双端协同决策算法

请先读附件00的真实实现状态，再读01世界与卡牌、02全武将技能、04现有接口、05世界实现代码和07完整技能IR；06现有算法代码供选读。07通过本文件definitions里的$ref对完全相同结构做无损去重，递归展开后规则字段、时机和分支完全保留，不是技能摘要。需要时用原始结构化JSON精确核对。请产出可实施的算法研究方案，而不是直接替我开发，也不要默认我已经选择了某种算法路线。最终方案需先与我讨论再实施。

## 一、我真正要做的系统

我希望在一台Windows电脑上运行两个游戏客户端，两端控制同一局2v2中的两个队友。系统从两个客户端的正常连续画面取得信息，维护同一场牌局的连续状态，结合结构化世界规则和角色技能，协同决定双方出牌、响应、技能和关键选择。目标是在真实操作时间内尽快作出高质量决策，而不只是把一局模拟跑完。

世界模型是本地确定性规则引擎，不是视觉神经网络，也不是训练好的策略模型。所有武将技能原文已提供，但只有部分可运行。请明确区分“当前可做”“需要新增通用规则原语”“需要角色Skill IR接入”和“需要数据/训练才能做”。不得假设全部351将已经可以用于模拟训练。

## 二、信息范围（硬约束）

1. 算法可以使用两个己方角色各自可见的手牌，以及公开信息。两端共享自己的观测，形成己方联合信息；对手手牌只能使用张数、公开展示过且仍能合法追踪的牌面及明确标注的信念估计。未知身份和失去追踪的信息保持未知，不把推测当事实。
2. 不允许读取对手隐藏手牌、牌堆顺序、未来摸牌或模拟引擎全知真值。世界模型的全知仿真状态/回放可以用于调试、评测，但不得直接作为实战决策输入。若算法使用抽样隐藏状态，必须只由可见信息生成；区分抽样状态与真实状态，说明如何防止信息泄漏和策略融合问题。
3. 理想状态是两台客户端持续正常对局采集，不需要玩家额外打开手牌窗口，也不要设计每回合“点击查看队友手牌”的流程。
4. 两端可能不同步、遮挡、漏帧、识别不确定或短暂失联。需要来源、时间戳、确认状态、未知值与过期规则，以及冲突消解方式。

## 三、十秒是端到端总窗口（硬约束）

每次操作只有十秒，十秒内要完成画面采集与识别、事件/状态还原、双端同步、算法决策、鼠标/键盘操作、反馈确认和必要纠错。不能把十秒全部分给搜索，更不能把“算法十秒”说成“整个系统十秒”。我希望每次决策越快越好。

请给出可测量的延迟预算和动态截止机制：
- 从什么画面/事件开始计时，使用什么时钟；剩余时间如何估计，未知时如何保守处理。
- 区分本次首个可行动作延迟与最终精化决策延迟，报告P50/P95/P99或相应目标及测量方法。没有本机实测时，数字只能是建议目标，不得当作已达到。
- 如何先快速给出合法备用动作，再利用可用余量改善；何时停止计算、预留点击和反馈时间。不能把未完成搜索的部分排名宣称全局最优。
- 哪些计算在对手回合、动画、等待响应期间可提前做，哪些必须等当前确认状态；缓存如何复用、失效和取消。
- 新事件、队友行动、过期识别或界面变化出现时，如何撤销旧计划并基于新revision重算。
- 系统最坏情况下如何在截止前返回稳妥选择或明确放弃，不执行已过期、前提未知或窗口不匹配的动作。
- 请分别分析单机CPU并行、两端竞争资源、视觉与搜索争抢CPU/GPU、队列积压等影响；硬件资料未提供，指出需要哪些测量，不虚构机器性能。

## 四、双端协同与完整操作范围

请比较“中央联合决策、两端执行”与“每端局部策略加中央协调”等可行架构，讨论单机本地通信、共享信念状态、队友意图、同一响应机会的竞争、资源分配、救援先后与失联降级。

需要覆盖：回合内主动出牌、回合外/其他角色回合中的响应出牌、无懈与反无懈、濒死救援、技能触发、选牌/选目标、弃牌、判定配合、跨阶段和跨回合效果。回合所属角色与当前响应者不同，不能把响应者误当作新回合角色。

同一局中的两个客户端可能先后看见不同状态。请设计单步提交/确认、互斥或序列化机制，避免重复响应、双端抢点、队友计划互相失效；前一动作未确认时，不盲目连续点击后续步骤。不要擅自假设真实游戏提供可直接调用的状态API。

## 五、世界模型和技能的使用方式

规则以结构化代码/Skill IR为准，不能改写成自由文字后由模型临场解释规则。技能的标准Event/Window/Query ID、条件、费用、目标、效果、次数、持续时间、分支、挂起与恢复全部保留。普通、谋、极、志等同名角色必须用确切身份区分。

请提出如何从现有结构化规则中推导或复用：合法候选、候选等价类、资源需求、条件性装备联动、技能链、队友配合机会、行动后价值与危险。`card_needs`仅是决策辅助，不得改变合法性，不得把条件性装备视为必备，不得直接命令递牌。

使用现有 `observe / legal_actions / step` 边界。研究要审视旧插件把完整world对象交给算法的接口，正式方案应限制实战信息访问。若需要搜索副本，明确哪些状态来自观察、哪些来自样本、如何进入现有引擎，不能直接复制真实对手隐牌去搜索。

现有数据中的null、UNRESOLVED、UNCOMPILED和NOT_INSTALLED都不能自动填成普通版三国杀规则。尤其虚拟牌点数、技能缺口、不同平台变体和未定义时序，必须列明依赖及处理方式。不要因为时机词表里注册了一个ID，就声称其全路径已执行。

## 六、请独立比较算法路线，不先替我定案

请比较并给出适用边界与组合方案，至少包括：
1. 结构化启发式/战术规则与候选排序；
2. 世界模型上的短程搜索、对手/队友响应建模、宏动作或组合序列；
3. 不完全信息搜索/采样方法及其信息泄漏、策略融合、样本与延迟成本；
4. 离线自我对弈、策略/价值学习或蒸馏，以及在当前规则覆盖下是否值得先做；
5. 提前计算、跨窗口复用、混合决策与可中断算法。

不要求机械地选择某一方法。给出首版、扩展版、理想版的取舍，解释为何适合“己方两手已知、敌方隐牌、双端同机、十秒端到端、角色机制很多”。评分不是胜率，条件收益不是确定结果；不要把所有合法候选均枚举与全部未来分支穷举混为一谈。现有实验team_focus_v1不是我已认可的方向，也没有证明优于基线。

## 七、验证方案与交付形式

请输出以下内容：
A. 先用我能理解的话说明推荐架构与核心思考方式，列出2–3个主要方案的比较和选择依据。
B. 数据流与模块边界：双画面观察→连续联合状态/信念→合法动作→双人协调→决策→执行→反馈；区分当前已有与需要新增。
C. 一次决策的完整伪代码/接口设计，包含截止时间、备用动作、状态版本、取消、反馈与重试。不是自由文字规则执行器。
D. 技能机制分类与通用算法适配方法，给出明确角色/skill_id作为例子；避免为351个角色各写一套互不相通算法。未实现机制单列依赖，不谎称马上能测全角色。
E. 时间预算表、性能分析、缓存/预计算策略、同机双端资源安排和测试方法；标出所有假设与未实测数字。
F. 行动质量评估：同阵容同种子换边、多种阵容/种子、保留测试集、合法率、超时率、未确认误操作率、救援/响应/协同失误与收益；明确样本量和置信区间，区分真实录像、作者合成场景、模拟对局和真实客户端结果。不用单局或少量对局宣传胜率。
G. 分阶段实施清单：先给最小可用算法闭环，再扩展；每阶段写修改模块、输入输出、验收、风险、所需数据、工时范围和算力/API/训练成本。没有依据时给带假设的区间，不承诺固定完成时间或零成本。
H. 必须由我决定的问题清单，以及需补充的规则/硬件/游戏窗口信息。把确实缺失的资料列出来，不猜测。

如引用论文、开源方案或当前工具，请给原始论文/官方文档链接，区分已验证事实、你推导的建议与尚待实验的假设。优先复用适合的现有技术，但必须说明与本项目结构化世界模型、完整技能时序及低延迟要求如何衔接。不要自动生成新代码、调用我的模型API或启动开发任务。
'''

if __name__=='__main__':main()
