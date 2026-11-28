"""Export executable model snapshots and current algorithm mechanics to Markdown."""
import ast
import hashlib
import inspect
import json
import sys
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model.core import GameWorld,Card,CharacterInstance,PlayerEntity,Event,Modifier,ResponseWindow,Zone
from world_model.timing import EVENTS,WINDOWS,QUERIES,ACTIVATION_TYPES
from world_model.zone_policy import ZONE_POLICY
from world_model.card_scope import TERMS,CARD_EFFECT_SCOPES,DEFAULT_OWN_COST_ZONES
from world_model.virtual_policy import DEFAULT_TRANSFORMATION
from world_model.lifecycle_contracts import FLOWS
from world_model.skill_branches import RESOLUTION_FLOWS
from world_model.runtime_compiler import load_character
from decision_engine.fast_focus_search import FastFocusSearch
from decision_engine.aggressive_resource_search import AggressiveResourceSearch


def main():
    models=ROOT/'模型'
    index=json.loads((models/'角色索引.json').read_text(encoding='utf8'))
    runtime_index=json.loads((models/'运行角色索引.json').read_text(encoding='utf8'))
    characters=[load_character(models,row['template_id']) for row in runtime_index['characters']]
    partial=[]
    for row in index['characters']:
        if row['execution_status']=='EXECUTABLE':continue
        source=json.loads((models/row['path']).read_text(encoding='utf8'))
        if any(s['status']=='EXECUTABLE' for s in source['skills']):
            compiled=load_character(models,row['template_id'],strict=False)
            partial.append(compiled)
    cards=json.loads((models/'卡牌/运行时卡牌模型.json').read_text(encoding='utf8'))
    blocks=[]
    def put(s=''):blocks.append(s)
    def code(v,lang='json'):
        put('```'+lang+'\n'+(v if isinstance(v,str) else json.dumps(v,ensure_ascii=False,indent=2))+'\n```')
    def link(relative):return '['+relative+']('+str(ROOT/relative).replace('\\','/')+')'
    put('# 三国杀2v2：当前世界、角色、卡牌模型与算法机制导出')
    put('导出日期：2026-10-09。工作区：`D:\\sgs`。本文件按当前本地代码及运行模型生成；是开发快照，不是所有规则均已完成的声明。角色与卡牌附录保留实际结构化规则，不用策略文字替代技能IR。')
    put('## 1. 当前范围与结构')
    counts={'source_characters':len(index['characters']),
            'source_skills':index['stats']['skills'],'compiled_characters':len(characters),
            'compiled_skills':sum(len(c['skills']) for c in characters),
            'partial_characters':len(partial),'partial_executable_skills':sum(sum(s['status']=='EXECUTABLE' for s in c['skills']) for c in partial),
            'physical_cards':len(cards['physical_instances']),'card_definitions':len(cards['rules']),
            'virtual_templates':len(cards['virtual_templates'])}
    code(counts)
    put('完整可执行角色是标包26将和张角。司马师仅已实现部分技能，不能作为完整角色验收。其余来源档案的存在，不代表可执行。严格模式拒绝没有已编译完整角色的对局。Policy/Value训练未启动；当前对局入口使用纯算法，模型调用为0。')
    code('Source / Authoring Character\n    -> Runtime Compiler -> Runtime Character + Skill IR + card_needs\n    -> CharacterInstance\nCard Contract + Physical / Virtual Card\n    -> GameWorld -> observe / legal_actions / step\n    -> FastFocusSearch / AggressiveResourceSearch','text')
    put('原文、证据和修订信息保留在 `.source.json`；正常对局加载编译后的角色。运行模板仍可能含角色专用 rule_notes，具体见附录；它们不是通用世界规则，也不能代替IR执行。')
    put('## 2. 世界模型：实际状态结构')
    put('`GameWorld`是确定性事件驱动规则引擎，不是神经网络。当前由同一个世界持有比赛、回合、阶段、座次、区域、事件/结算栈、使用计数、修改器、响应窗口、待结算牌/技能/传导和RNG。并非初始设计中的每个Manager名称都有独立类；实际模块以本节文件和数据为准。')
    for cls in (Card,CharacterInstance,PlayerEntity,Event,Modifier,ResponseWindow):
        put('### '+cls.__name__);code(inspect.getsource(cls),'python')
    put('### 2.1 模式配置、座次、阵营与距离')
    code(GameWorld.PROFILE)
    put('P1/P4是队伍0，P2/P3是队伍1。初始手牌4/4/4/5；P1首个正常摸牌阶段摸1，其余通常摸2。该模式配置来源记录为用户确认，client_version尚未绑定。默认队友手牌可见，这是模式配置，敌方隐藏手牌不进入普通观察。')
    put('座次与角色身份/阵营分离。换座后按新的座次继续轮转，队友关系保持；死亡角色跳过。世界的当前座次顺序定义为逆时针。')
    code(inspect.getsource(GameWorld.distance)+'\n'+inspect.getsource(GameWorld.attack_range)+'\n'+inspect.getsource(GameWorld.hand_limit),'python')
    put('### 2.2 区域与词义')
    code({'zones':[z.value for z in Zone],'zone_policy':ZONE_POLICY,'terms':TERMS,
          'card_effect_scopes':CARD_EFFECT_SCOPES,'default_own_cost_zones':DEFAULT_OWN_COST_ZONES})
    put('手牌在回合内不按容量即时丢弃；正常弃牌阶段按当前体力及修正后的上限弃牌。装备每槽一张；判定区按后放先判，跳过判定阶段则保留。翻面跳过回合时不会单独执行判定。特殊区按技能保留，死亡时经技能优先结算后处理剩余牌。PROCESSING/TABLE按来源结算清理，回合结束只在没有待结算链时进行兜底清理，不是把装备/判定/特殊区全部清空。')
    put('### 2.3 全局时机注册表')
    code({'activation_types':sorted(ACTIVATION_TYPES),'events':sorted(EVENTS),'windows':sorted(WINDOWS),'queries':sorted(QUERIES)})
    put('注册表中的节点不表示每次操作都必定经过。中断、跳过、响应成功、防止、濒死和死亡会改变路径。每个技能引用具体节点及条件，不能仅写PLAY或自由文字时机。')
    put('### 2.4 生命周期、条件分支与子事件')
    code({'world_flows':FLOWS,'skill_resolution_flows':RESOLUTION_FLOWS,'card_lifecycles':cards['lifecycles']})
    put('伤害、失去体力、回复体力分别建模，共用HP_CHANGE子事件。实际伤害处理完濒死救援/死亡后，才进入造成/受到伤害后的节点；不能先跑伤害后技能再求桃。杀响应、防具、改判、技能转移、无懈与救援均进入同一个世界。')
    put('### 2.5 传导、拼点、无懈、死亡及替换')
    code(inspect.getsource(GameWorld.chain_order),'python')
    put('属性传导：直接受伤者优先；伤害来源也横置且存活时排第二，再逆时针处理其他横置存活角色。传导仍生成统一伤害事件，不直接扣血。')
    put('拼点双方须存活且有手牌，各选一张，目标不可拒绝。发起方交牌不算使用/打出/弃置；受邀方按打出牌处理，经过PLAY_DECLARE/CARD_PLAYING/PLAY_FINISHED。有效点数1–13，经修改后比较，平点为TIE；剩余处理区材料进入弃牌堆。拼点内核有实现，但不等于所有未来拼点技能和AI选牌窗口已接入。')
    put('无懈按当前单个目标的效果结算，可以无懈上一张无懈。救援与无懈按动作实际到达顺序接收；当前模拟驱动依次扫描座次提交动作，不等于真实多人客户端并发点击系统。救援酒仅自身可用。')
    put('死亡技能从当前回合角色起按当前逆时针座次处理，再处理剩余所属牌。回合外多角色同时触发、没有当前回合角色时，内核会拒绝尚未定义的排序情况。')
    put('支持换座与角色替换原语，身份替换可保留既有体力上限；获得技能和具体武将的全部替换机制仍需单独建模。不能因为有原语就认定鲍三娘等尚未编译角色完成。')
    put('### 2.6 合法动作、观察与回放')
    code('obs = world.observe("P1")\nlegal = world.legal_actions("P1")\naction, details = algorithm.choose(world, "P1")\nworld.step(action)\nassert world.digest() == world.replay().digest()','python')
    put('观察输出身份、座次、队友/敌人、距离、公开区域、角色IR、技能状态、当前事件/窗口与公开历史；敌方未公开手牌和牌堆顺序隐藏。动作包含actor、type、operation、parameters、revision、action_id；过期/伪造动作拒绝。管理命令与AI操作接口分离。')
    put('已经修复：起始禁止目标在支付费用前报RuleError，实体/虚拟牌的非法目标都不会通过候选探测；中途合法用牌被技能取消仍保留正常事件流程。失败的实时命令事务回滚；模拟分支隔离。回放依赖相同初始模板版本、seed和动作/技能选择记录。')
    put('`legal_actions`提供世界合法列表；快速算法根候选是其中的策略子集，递牌不展开全部子集，日志必须标注该范围。日志验收中的all_actions_legal只检查动作在引擎候选中，不能当作外部独立规则裁判证明。')
    put('## 3. 角色模型、技能分类和编译')
    put('`skill_class`保留普通NORMAL、锁定LOCKED、限定LIMITED、觉醒AWAKEN的来源标签；`activation_type`保留主动、可选/强制触发、转化、持续修改等执行方式。普通技不等于主动技，强制触发不自动等于锁定技，阶段限一次不等于限定技。当前没有已完成的觉醒角色机制，存在分类值不等于觉醒逻辑已实现。')
    put('限定标签必须与IR limited一致，当前限定技要求limit=1、limit_scope=MATCH。锁定技不能含optional触发。Lord/Special是时机系统已有类型，不代表2v2所有身份技已实现。')
    put('每技能保留精确timing、event_branches、IR中的条件/费用/目标/效果、usage_limit及resolution_links。event_branches通过ir_path引用同一规则，避免复制条件与效果。Runtime Compiler校验来源/规则绑定、节点、分支及哈希；改源规则需重新编译，运行模板不可随意改写。')
    put('card_needs由技能IR推导材料、响应/触发牌、判定配合和条件装备联动，仅作为决策辅助。装备联动不是必备；这些需求不修改规则合法性，不直接命令刘备递牌。角色按包/子类目录组织，扩充角色应走同一编译器和解释器。')
    put('### 3.1 已完整编译角色清单')
    put('| 模板路径 | 初始/上限 | 性别/阵营 | 技能及类型 |\n|---|---|---|---|')
    for c in characters:
        b=c['base_state'];skills='；'.join(s['name']+' ['+s['skill_class']+'/'+s['activation_type']+']' for s in c['skills'])
        put(f"| {c['template_id']} | {b['initial_hp']}/{b['max_hp']} | {b['gender']}/{b['faction']} | {skills} |")
    put('### 3.2 部分可执行角色')
    for c in partial:
        put(c['template_id']+'：'+ '；'.join(s['name']+'='+s['status'] for s in c['skills']))
        code({'template_id':c['template_id'],'execution_status':c['execution_status'],
              'skills':[s for s in c['skills'] if s['status']=='EXECUTABLE']})
    put('## 4. 卡牌模型及虚拟牌政策')
    put('实体牌持有唯一uid、牌定义ID、印刷牌名、花色、点数、类别。有效属性由统一上下文修改器查询，不能覆盖印刷值；判定、拼点、使用/响应按具体技能作用范围查询。每牌名的合同声明时机、费用、目标、次数、响应、效果、装备/延时分支及执行器。合同通过共享Python规则执行，合同存在不代表独立通用IR虚拟机能执行所有op。')
    code(DEFAULT_TRANSFORMATION)
    put('默认转化虚拟牌无花色，点数UNRESOLVED；材料有效颜色一致时继承颜色，红黑混合为无色。特定转化可以声明单牌继承等政策。颜色与花色不强制绑定；无花色但黑色是合法虚拟状态。两黑丈八杀可被仁王盾防止，红黑混合不能；八卦阵视为闪可进入张角雷击触发。')
    put('每个牌名均有虚拟模板，但不代表都能凭空生成：需来源技能和当前窗口许可，仍走正常次数、目标与材料验证。虚拟持续装备目前标记不支持；延时牌需实体承载。虚拟点数尚未裁定的情形明确保持未解决，不能自行猜1或材料和。')
    put('关键牌规则：杀每出牌阶段基础1次，修正器可增量/解除；不计次数的追加使用通过独立权限和count_increment处理并保留来源。主动酒每回合一次，只增强下一张杀，不回血，不独立加收益；自救酒用于自身濒死回复。火攻要求弃同花色手牌。拆/顺手范围手牌、装备、判定；场上只指装备和判定。兵/乐/闪电在判定阶段按顺序处理，跳判定则不判。')
    put('## 5. 当前纯算法机制（代码实际状态）')
    code({'default_runner':'scripts/run_aggressive_algorithm_match.py','fast_version':'fast-focus/1.2',
          'resource_version':'resource-search/3.2','fast':FastFocusSearch().settings(),'deep':AggressiveResourceSearch().settings()})
    put('### 5.1 最终收益函数')
    code('score = terminal + elimination + resources + play_opportunity + discard_projection\nresources = sum(team_sign[p] * (2 * max(0, hp[p]) + owned_cards[p]))\nowned_cards = HAND + EQUIPMENT + SPECIAL_ZONE\nterminal = +1_000_000 if team_wins else -1_000_000 if team_loses else 0\nelimination = 100 * enemy_deaths - 120 * ally_deaths\nattack_pressure = 0\ncard_quality_in_final_score = 0','python')
    put('最终按状态净变化记资源：敵方失1血+2，酒杀实际失2血+4；己方掉血扣分，己方得牌/回血加分，敌方反向。牌消耗也扣分，不重复按动作发奖；队友间递牌本身不增加团队总牌量。确认死亡才计减员，濒死须走救援。判定区不计可支配拥有牌。')
    put('出牌机会被乐/翻面等剥夺时，按牌与转换IR估计损失；该项是策略估计，不是规则。正常保留攻击牌不重复奖励输出潜力。快速模式对当前出牌角色超上限手牌投影弃牌损失，已知跳过弃牌则不投影；投影不伪造牌移动，未完全涵盖所有弃牌触发收益。')
    put('### 5.2 候选、搜索和预算')
    put('快速模式根候选按廉价hint和低血敌人优先值3/max(1,hp)排序，最多6类；PASS/结束阶段保留。family保留牌/技能及目标组合，当前铁索多个组合可能占满名额。最終选择已完成短搜索中分数最高者，同分按目标优先、hint及结束阶段比较。hint只用于筛选/平分，不是最终真实收益。')
    put('默认1个公开信息手牌假设、每根/每样本24节点、后续主动动作0步；当前响应/技能窗口继续展开，但受节点/深度/简化结算额度限制，不能声称永不截断。主动酒与特定破坏空手保护的递牌额外看1步。一般复杂角色连续主动操作没有自适应无限展望。自动节点不占层数、统一关联动作预算等是讨论方向，尚未全面实现。')
    put('1000毫秒为合作式预算，在检查点停止；合法候选枚举、单次命令和副本创建不可强制抢占，可能超时。超时丢弃未完成候选，用已完成候选；一个也未完成时走公开hint回退。深度模式保留3样本、1024节点、6后续主动动作等更大参数，不是当前默认。')
    put('递牌方案从TRANSFER_SELECTED及接收者card_needs生成：需要材料批次、保留闪/无懈选项、富余牌批次。条件满足时连弩可加入转换材料批次。对敌递牌仅在隔离模拟查询前后prohibited_names变化且有可用攻击牌时生成；验证过声明空手保护的测试，并未完成全部空城武将。')
    put('### 5.3 隐藏手牌、模拟隔离与日志')
    put('HandBelief用自身/模式允许的队友手牌、公开装备判定弃牌、展示/使用/响应、公开移动及手牌数量生成假设。PASS只作软证据，不等于没闪；获新牌后削弱旧证据。粒子提案与重采样的概率尚未用真实数据校准，响应概率统计主要针对实体牌。未知敵方材料可能使雷击/天香等反制漏入样本；没有确定最优保证。')
    put('模拟共享只读规则与冻结实体牌，分支隔离。使用alpha-beta和稳定状态缓存；只缓存无待结算窗口/自定义处理器等且无预算截断、非界限结果的局面。新历史依赖机制需复审缓存条件。')
    put('日志保存候选范围、参数、实际耗时、未评估候选、截断原因、选中假设序列和评分分量。假设序列是解释记录，不能直接当真实未来命令。准确率未测量；回放一致、测试通过、对局获胜与最优决策是不同证据。')
    put('## 6. 最近验证与当前困境')
    put('最近一次代码修复后的全量验证记录为616项通过、84.677秒；本次导出未重新运行测试。原谦逊故障局面修复后进入第31回合、回放一致；这不等于整盘重测已经通过。')
    put('新组合黄盖+大乔对张角+小乔：40回合上限未分胜负；751动作、129决策、中位117.98ms、最大471.13ms，总232.708秒、回放一致。13次决策有截断；338个策略候选未搜索，不包含生成前省略组合。')
    put('发现：杀大乔→流离到小乔→天香转回黄盖，预估+1、实际该杀结算后队伍牌血差-1；样本漏掉反制。铁索组合挤占不同动作的搜索覆盖，残局收尾不足。未发现禁止目标重复使用复发或酒增伤残留。张角无闪响应、黄盖未苦肉，本盘不能覆盖这两者决策。曾把酒误读成桃的判断已撤回，不列为算法缺陷。')
    put('世界、角色、卡牌完整覆盖仍需逐机制验收；当前未实现全部351将。复杂角色的算法适配尚未完成。不能把score标为当前回合最优，也不能用格式验证或假设轨迹当训练标签。')
    for rel in ('模拟日志/禁止目标修复验证_20261008/修复报告.md','模拟日志/新组合问题筛查_20261008/筛查报告.md','模拟日志/新组合问题筛查_20261008/对局日志.md'):
        put('- '+link(rel))
    put('## 7. 实现文件索引')
    for rel in ('world_model/core.py','world_model/timing.py','world_model/lifecycle_contracts.py','world_model/agent_api.py','world_model/card_rules.py','world_model/card_models.py','world_model/card_scope.py','world_model/virtual_policy.py','world_model/runtime_compiler.py','world_model/standard_runtime.py','world_model/skill_branches.py','world_model/card_needs.py','decision_engine/fast_focus_search.py','decision_engine/aggressive_resource_search.py','decision_engine/transfer_plans.py','decision_engine/hand_belief.py','decision_engine/simulation_copy.py','scripts/run_aggressive_algorithm_match.py'):
        put('- '+link(rel))
    put('## 附录A：全部已完整编译角色运行模型')
    put('以下为当前运行JSON快照，保留技能时机、分支、规则IR、需求数据及已有角色备注。')
    for c in characters:put('### '+c['template_id']);code(c)
    put('## 附录B：160张实体牌实例')
    put('| UID | 牌名 | 花色 | 点数 | 定义/规则引用 |\n|---|---|---|---|---|')
    for c in cards['physical_instances']:
        put(f"| {c['catalog_copy_id']} | {c['printed_name']} | {c['printed_suit']} | {c['printed_rank']} | {c['card_id']} |")
    put('## 附录C：全部牌名规则合同及对应虚拟模板')
    virtual={v['rule_ref']:v for v in cards['virtual_templates']}
    for r in cards['rules']:put('### '+r['name']);code({'rule':r,'virtual_template':virtual[r['id']]})
    put('## 附录D：快照来源与校验')
    paths=[models/'角色索引.json',models/'运行角色索引.json',models/'卡牌/运行时卡牌模型.json']
    paths += [models/row['path'] for row in runtime_index['characters']]
    paths += [ROOT/'world_model/core.py',ROOT/'world_model/runtime_compiler.py',ROOT/'decision_engine/fast_focus_search.py',ROOT/'decision_engine/aggressive_resource_search.py']
    code([{'path':str(p.relative_to(ROOT)).replace('\\','/'),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths])
    output=ROOT/'文档/当前世界角色卡牌与算法机制_20261009.md';output.parent.mkdir(exist_ok=True)
    text='\n\n'.join(blocks)+'\n'
    output.write_text(text,encoding='utf8')
    assert len(cards['physical_instances'])==160 and len(cards['rules'])==len(cards['virtual_templates'])==43
    assert all('skill_class' in s and 'activation_type' in s and 'timing' in s for c in characters for s in c['skills'])
    assert text.count('```')%2==0
    print(json.dumps({'path':str(output),'bytes':output.stat().st_size,'lines':len(text.splitlines()),'counts':counts},ensure_ascii=True))


if __name__=='__main__':main()
