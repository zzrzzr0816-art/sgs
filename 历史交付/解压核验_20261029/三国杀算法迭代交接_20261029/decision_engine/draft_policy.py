"""Model-led role and seat-aware team drafting from exact supplied skill texts."""
from copy import deepcopy
from itertools import permutations
import json
from .model_policy import AIError
from .skills import IMPLEMENTED_GENERALS,REVISION,SOURCE_HASHES
from .strategy_handbook import strategy_hints

DRAFT_SYSTEM='''你负责三国杀2v2团队选将，只依据给定技能原文、机制说明、可选组合和已知敌方武将。
先分析每个候选的团队职责，再比较不同座次组合。职责可以重叠：输出核心、供牌辅助、保护救援、控制、资源核心。
strategy_hints为用户手册的标签、搭档与风险推断，仅用于检索配合；必须按完整技能原文核对条件、施受方向、当前技能状态和座次，不给组合标签叠加固定分数。
必须说明具体技能怎样供给杀/距离/次数/伤害/摸牌/回血等资源，谁消耗成本，谁兑现收益。不能凭名气或外部同名版本补技能。
根据首轮与下一轮行动顺序分析供牌是否赶得上核心出手。四号位在一号位首回合之后行动，不能把四号位供牌写成一号位首回合已有资源；但可能为其下一回合准备。
区分限定爆发、持续收益、过牌与净增牌；击杀会减少敌方后续行动，但四杀不等于四次命中。考虑闪、救援、控制、距离、核心暴毙和技能条件。初始手牌牌名未知，供牌意图不能保证必有杀。
已知敌将逐个考虑克制；未知敌将只描述风险，不猜具体将。不可执行的技能组合可以分析为选将建议，但不得声称已能模拟验证。
输出JSON，只有roles、comparisons、preferred_pair_id三个字段。
roles覆盖所有候选且不重复，每项只有general_id、roles、basis；roles为上述职责标签的非空数组，basis为具体技能依据简短中文。
comparisons包含2至3条不同合法pair_id，每项只有pair_id、synergy、timing、risk；以短句给出配合收益、首次能兑现的回合和失败风险，不输出胜率数字。
preferred_pair_id必须是comparisons中的一个pair_id。每项说明字符串最多180字符。只给决策摘要，不输出详细思维过程。'''

class DraftPolicy:
    def __init__(self,provider,library):self.provider=provider;self.library=library;self.audit=[]
    def entry(self,gid):
        e=self.library.get_general(gid,product_id='wechat_miniprogram_target',ruleset_version=REVISION,
                                  mode_id='2v2',skill_revision=REVISION)
        if not e:raise AIError('draft_unknown_general_or_revision')
        return {'general_id':gid,'name':e['display_name'],'source_sha256':e['source']['sha256'],
                'skills':[{k:s[k] for k in ('skill_id','display_name','rule_text')} for s in e['skills']],
                'mechanism_notes':e.get('source_notes',[]),'source_issues':e.get('source_issues',[]),
                'strategy_hints':strategy_hints(e),
                'execution_supported':gid in IMPLEMENTED_GENERALS and e['source']['sha256']==SOURCE_HASHES[gid]}
    def choose_team(self,available,team_positions=(1,4),known_enemy_generals=()):
        if not isinstance(available,(list,tuple)) or not 2<=len(available)<=16 or len(set(available))!=len(available):
            raise AIError('draft_pool_requires_2_to_16_unique_generals')
        if tuple(team_positions) not in ((1,4),(2,3)):raise AIError('unsupported_draft_team_positions')
        entries=[self.entry(g) for g in available]
        enemies=[self.entry(g) for g in known_enemy_generals]
        if set(available)&set(known_enemy_generals):raise AIError('draft_pool_contains_taken_enemy_general')
        pairs=[{'pair_id':f'G{i:03d}','assignments':dict(zip(map(str,team_positions),pair))}
               for i,pair in enumerate(permutations(available,2))]
        packet={'available_generals':entries,'known_enemy_generals':enemies,'legal_pairs':pairs,
            'team_positions':list(team_positions),'normal_turn_order':[1,2,3,4],
            'initial_hand_by_position':{'1':4,'2':4,'3':4,'4':5},'first_normal_draw_by_position':{'1':1,'2':2,'3':2,'4':2},
            'unknown':['initial_card_names','future_draws','unrevealed_enemy_picks'],
            'scope':'仅评估此次明确提供的可选将池；不推断刷新、禁将或隐藏选将规则。'}
        result=self.provider.complete([{'role':'system','content':DRAFT_SYSTEM},
            {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],max_output_tokens=self.provider.config.reasoning_max_tokens,reasoning=True)
        self.validate(result,available,pairs)
        chosen=next(p for p in pairs if p['pair_id']==result['preferred_pair_id'])
        output={'selection':deepcopy(chosen),'analysis':result,'source':'llm',
                'execution_supported':all(self.entry(g)['execution_supported'] for g in chosen['assignments'].values()),
                'provider':deepcopy(self.provider.last_metadata)}
        self.audit.append({'request':packet,'result':deepcopy(output)})
        return output
    @staticmethod
    def validate(result,available,pairs):
        labels={'输出核心','供牌辅助','保护救援','控制','资源核心'}
        if not isinstance(result,dict) or set(result)!={'roles','comparisons','preferred_pair_id'}:raise AIError('invalid_draft_schema')
        roles=result['roles'];seen=set()
        if not isinstance(roles,list) or len(roles)!=len(available):raise AIError('incomplete_draft_roles')
        for row in roles:
            if not isinstance(row,dict) or set(row)!={'general_id','roles','basis'}:raise AIError('invalid_draft_role_schema')
            gid=row['general_id'];rs=row['roles']
            if not isinstance(gid,str) or gid not in available or gid in seen:raise AIError('invalid_draft_general')
            if not isinstance(rs,list) or not rs or any(not isinstance(r,str) or r not in labels for r in rs) or len(set(rs))!=len(rs):raise AIError('invalid_draft_roles')
            if not isinstance(row['basis'],str) or not row['basis'].strip() or len(row['basis'])>180:raise AIError('invalid_draft_basis')
            seen.add(gid)
        comparisons=result['comparisons'];legal={p['pair_id'] for p in pairs};seen=set()
        if not isinstance(comparisons,list) or not 2<=len(comparisons)<=3:raise AIError('invalid_draft_comparisons')
        for row in comparisons:
            if not isinstance(row,dict) or set(row)!={'pair_id','synergy','timing','risk'}:raise AIError('invalid_draft_comparison_schema')
            pid=row['pair_id']
            if not isinstance(pid,str) or pid not in legal or pid in seen:raise AIError('invalid_draft_pair')
            if any(not isinstance(row[k],str) or not row[k].strip() or len(row[k])>180 for k in ('synergy','timing','risk')):raise AIError('invalid_draft_summary')
            seen.add(pid)
        if not isinstance(result['preferred_pair_id'],str) or result['preferred_pair_id'] not in seen:raise AIError('invalid_draft_selection')
