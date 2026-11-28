"""Validate short model-authored conditional plans; no scripted strategy scores."""
import json

PLANNER_INSTRUCTION='''你负责三国杀玩家的局面规划。只依据可见事实，不猜敌方手牌或未来摸牌。
给出2至3条不同起手动作的简短方案摘要，比较资源交换、后续可利用机会及风险，不给资源固定价值分数。
skill_dossiers.strategy_hints是用户手册的标签与配合推断，不是规则或固定策略。结合完整技能原文与当前状态核对条件、施受方向、标记、次数和阶段；同一收益命中多个标签不能重复计分，也不能启用未实现动作。比较行动会给敌方触发的摸牌、回复、反击、改判或失牌收益；必要时可付出牌或血、先下牌再进攻、转火或停手，以提高团队胜机。隐藏手牌被拆一张不等于已无闪，不能假定未知响应消失。
按reward_objective的层级判断什么才赚：首先团队终局胜利，其次敌方真实减员并避免我方减员，再看伤害/控制/救援如何推进胜利与资源收益。gain必须标明路线是“终局机会”“减员机会”还是“过程收益”，写出条件；不能用摸牌多少压过可靠获胜，也不能把濒死未救援结算当死亡。高层机会不确定时比较敌方反制与我方覆灭风险。
必须使用team_benefit_accounts计算团队收益：gain写明可确定的我方/敌方牌数、血量变化或控制收益；risk说明被响应后的成本与敌方反打风险。未知伤害只写命中分支，未知摸牌只写张数。先逐人记账再合计，不能把队友损失忽略，也不能把同队牌转移当净赚。
plan说明怎样配合队友：考虑下一正常回合顺序、队友可见牌、集中攻击同一目标和救援资源。若敌方在队友之前行动，必须考虑接续前被回血、拆控制或反杀的可能。个人过牌亏血只有在团队后续可兑现收益时才有战略意义。
队友判定区有乐不思蜀时，用拆或顺解除通常具有较高优先级：失去出牌阶段会损失一回合将手牌、技能和摸牌转化为进攻、回复、控制及支援的机会，还可能因无法用牌而弃牌。不能只按移除一张判定牌计收益。比较队友回合顺序、可见手牌、技能转化能力、当前威胁、无懈保护和重新被乐的风险；除非有更可靠终局、必要救命或其他明确更高团队收益，不应轻易放弃解除。判定可能成功，解除也不保证完整回合；出牌阶段已经确定跳过后，移除乐不能追溯恢复。
方案可包含后续意图，但只有first_candidate_id必须来自当前合法候选。未知新牌和对方响应都只能写条件分支，不能承诺未来动作合法或必中。
区分自己、队友、敌人。火攻展示不弃牌，不要求目标出闪；支付同花色牌的是火攻使用者，受伤对象仍是原目标。
核对反制方式：无懈可击只响应锦囊，不能抵消杀、火杀、雷杀或酒；杀通常由闪或适用防具响应。
以团队获胜为目标比较路线：当前能否击杀或逼出救援、敌方下一回合能否反杀、队友能否接续、资源能否及时兑现。存在可靠结束对局的路线时，优先核对它；否则比较响应成功和失败两种后果。不编造胜率数字，不把摸牌数量直接等同获胜优势。
对照对方合理的最强反制检查方案，而不是默认对方放弃响应或不会拆控制。比较直接用牌、保留/换牌、结束出牌的机会成本；区分本回合能兑现和未来不确定的收益，不能为了消耗所有合法牌而放弃更好的节奏。
核对key_resource_context中的技能资源组合及候选消耗后余量：弃牌、制衡、火攻支付、鬼道改判或主动出牌可能耗掉最后一张关键牌。比较当前收益与后续技能、防御、控判和团队救援损失；同一实体牌有多个用途也只算一张。关键牌不是永久禁用，可靠终局或必要救命可优先。
自伤、救敌方或制衡有用牌可以纳入方案，但必须说明当前可见局面里的实际用途，不能靠笼统“过牌更好”解释。
输出一个JSON对象，字段恰为routes、preferred_candidate_id、matchup_analysis。routes包含2至3个对象，每个对象恰有first_candidate_id、plan、gain、risk、replan_when五个非空字符串。
matchup_analysis为数组，必须覆盖skill_dossiers的每一名存活角色且不重复；每项恰有player、skill_ids、threat_or_synergy、response_plan。skill_ids列出该角色所有给定技能ID；后两项是至多100中文字的简短结论，说明此人的技能如何影响当前团队路线及如何配合或应对。未知技能明确写未知，不虚构；未实现技能不能当作当前可执行动作。禁止只写“发挥技能优势”等空话，需引用技能条件、当前血线、手牌数量或回合顺序。
选择路线前交叉核查：对方技能是否改变响应/距离/伤害，拆顺是否为队友破防或解除控制，是否应留桃/无懈保护关键队友；结束出牌也应列为可比较的路线，不能因能出牌就认定应使用。
配合必须合法：留闪仅保护自己，不能替队友闪；桃可在合法救援窗口救队友，酒只能自救。说明“保护队友”时必须指出实际可用的击杀、控制、无懈或救援手段，不能把自己的闪当成队友防御。
plan是短的后续意图；gain、risk说明交换及风险；replan_when说明什么新信息会改变方案。每项不超过100个中文字符。
只输出简短决策摘要，不输出详细思维过程。preferred_candidate_id必须对应其中一条方案。'''

def validate_plan(result,ids,dossiers=None):
    keys={'routes','preferred_candidate_id'} | ({'matchup_analysis'} if dossiers is not None else set())
    if not isinstance(result,dict) or set(result)!=keys:raise ValueError('invalid_plan_schema')
    if dossiers is not None:
        analysis=result['matchup_analysis'];expected={d['player']:{s['skill_id'] for s in d['skills']} for d in dossiers}
        if not isinstance(analysis,list) or len(analysis)!=len(expected):raise ValueError('incomplete_matchup_analysis')
        seen=set()
        for r in analysis:
            if not isinstance(r,dict) or set(r)!={'player','skill_ids','threat_or_synergy','response_plan'}:raise ValueError('invalid_matchup_schema')
            p=r['player']
            if not isinstance(p,str) or p not in expected or p in seen:raise ValueError('invalid_matchup_player')
            skills=r['skill_ids']
            if not isinstance(skills,list) or any(not isinstance(s,str) for s in skills) or len(skills)!=len(set(skills)) or set(skills)!=expected[p]:raise ValueError('invalid_matchup_skills')
            if any(not isinstance(r[k],str) or not r[k].strip() or len(r[k])>180 for k in ('threat_or_synergy','response_plan')):raise ValueError('invalid_matchup_summary')
            seen.add(p)
    routes=result['routes']
    if not isinstance(routes,list) or not 2<=len(routes)<=3:raise ValueError('invalid_plan_routes')
    selected=[]
    for r in routes:
        if not isinstance(r,dict) or set(r)!={'first_candidate_id','plan','gain','risk','replan_when'}:raise ValueError('invalid_plan_route_schema')
        if any(not isinstance(v,str) or not v.strip() or len(v)>180 for v in r.values()):raise ValueError('invalid_plan_summary')
        if r['first_candidate_id'] not in ids:raise ValueError('invalid_plan_candidate')
        selected.append(r['first_candidate_id'])
    if len(set(selected))!=len(selected) or result['preferred_candidate_id'] not in selected:raise ValueError('invalid_plan_selection')
    return result

def compact_context(rows):
    """Share repeated descriptions of different costs for the same operation."""
    groups={}
    for row in rows:
        shared={k:v for k,v in row.items() if k not in {'candidate_id','paid_cards','actor'}}
        key=json.dumps(shared,ensure_ascii=False,sort_keys=True)
        if key not in groups:groups[key]={'candidate_ids':[],**shared}
        groups[key]['candidate_ids'].append(row['candidate_id'])
    return list(groups.values())
