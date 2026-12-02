"""Shared rule-data interpreter. Characters are data, not Python game loops."""
from .core import RuleError, UnsupportedRule


class SkillChoiceRequired(RuleError):
    def __init__(self, owner, skill, event, request=None,world=None):
        import copy
        self.owner, self.skill, self.event_id = owner, skill, event.event_id
        self.request=request or {'type':'activate_or_pass'}
        self.event=copy.deepcopy(event)
        self.decision_world=copy.deepcopy(world) if world is not None and getattr(world,'_agent_interactive',False) else None
        super().__init__(f'Explicit skill choice required: {owner} {skill} at {event.event_id}')


def ref(path): return {'ref': path}
def expr(op, *args): return {'op': op, 'args': list(args)}

OWNER=ref('owner'); SOURCE=ref('event.source'); TARGET=ref('event.target')
ONE_DRAW={'op':'DRAW','player':OWNER,'count':1}

def trigger_quota(w,owner,sid,program):
    scope=program.get('limit_scope','TURN')
    if scope=='ROUND':
        from .active_mechanisms import round_info
        number=round_info(w)[0]
    elif scope=='MATCH':number=0
    elif scope=='PHASE':number=w.phase_state['number']
    else:number=w.turn_state['number']
    return (owner,sid,'trigger',scope.lower(),number)

# Declarative instructions shared across every package. No general-name branches.
PROGRAMS = {
    '败移': {'active':True,'limited':True,'limit':1,'limit_scope':'MATCH',
             'condition':expr('ANY_WOUNDED_LIVING'),'target':{'count':2,'other':True},
             'effects':[{'op':'SWAP_SEATS','players':ref('args.target')}]},
    '苦肉': {'active': True, 'effects':[{'op':'LOSE_HP','target':OWNER,'amount':1},{'op':'DRAW','player':OWNER,'count':2}]},
    '青囊': {'active':True,'limit':1,'cards':{'zones':['HAND'],'min':1,'max':1},
        'target':{'wounded':True,'other':False},'costs':[{'op':'DISCARD_SELECTED'}],
        'effects':[{'op':'RECOVER','target':ref('args.target'),'amount':1}]},
    '制衡': {'active':True,'limit':1,'cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':'AVAILABLE'},
        'costs':[{'op':'DISCARD_SELECTED'}],
        'effects':[{'op':'DRAW','player':OWNER,'count':expr('SELECTED_COUNT')}]},
    '结姻': {'active':True,'limit':1,'cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1},
        'target':{'male':True,'other':False},'costs':[{'op':'DISCARD_SELECTED'}],
        'effects':[ONE_DRAW,{'op':'DRAW','player':ref('args.target'),'count':1}]},
    '仁德': {'active':True,'cards':{'zones':['HAND'],'min':1,'max':'AVAILABLE'},
        'target':{'other':True},
        'effects':[{'op':'TRANSFER_SELECTED','player':ref('args.target')}],
        'listeners':[
            {'stage':'AFTER_CARD_MOVE','optional':False,
             'when':expr('AND',expr('EQ',ref('event.skill'),ref('skill_id')),expr('EQ',SOURCE,OWNER)),
             'effects':[{'op':'COUNTER_ADD','counter':'cards_given','scope':'PHASE','value':expr('LOST_HAND_COUNT',OWNER)}]},
            {'stage':'COUNTER_CHANGED','optional':False,
             'when':expr('AND',expr('EQ',ref('event.skill'),ref('skill_id')),expr('EQ',ref('event.payload.counter'),'cards_given'),
                 expr('EQ',SOURCE,OWNER),
                 expr('GT',2,ref('event.payload.old')),expr('GE',ref('event.payload.new'),2)),
             'effects':[{'op':'OPEN_VIRTUAL_CARD_CHOICE','allowed_names':['杀','火杀','雷杀','桃','酒']}]}]},
    '武圣': {'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'color':'red','outputs':['杀']}},
    '倾国': {'conversion':{'zones':['HAND'],'count':1,'color':'black','outputs':['闪']}},
    '急救': {'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'color':'red','outputs':['桃'],'outside_turn':True}},
    '龙胆': {'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,
        'name_map':{'杀':'闪','火杀':'闪','雷杀':'闪','闪':'杀'},'outputs':['杀','闪']}},
    '蛇矛': {'conversion':{'zones':['HAND'],'count':2,'outputs':['杀'],'active_phase':True,
        'phase_limit':1,'distance_unlimited':True}},
    '国色': {'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'suit':'diamond','outputs':['乐不思蜀'],'category':'锦囊牌'}},
    '奇袭': {'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'color':'black','outputs':['过河拆桥'],'category':'锦囊牌'}},
    '裸衣': {'stage':'DAMAGE_CAUSING','optional':True,
        'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('OWNER_USED_DAMAGE_CARD'),expr('IN',expr('DAMAGE_CARD_NAME'),['杀','火杀','雷杀','决斗']),
            expr('GT',expr('OWN_CARD_COUNT',OWNER),0)),
        'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1},
        'effects':[{'op':'DISCARD_SELECTED'},{'op':'EVENT_ADD','field':'amount','value':1}]},
    '天香': {'stage':'DAMAGE_RECEIVING','optional':True,
        'when':expr('AND',expr('EQ',TARGET,OWNER),expr('GT',expr('HEART_HAND_COUNT',OWNER),0)),
        'choice_cards':{'zones':['HAND'],'min':1,'max':1,'suit':'heart'},
        'effects':[{'op':'DISCARD_SELECTED'},{'op':'TRANSFER_DAMAGE_TO_CHOSEN_OTHER'},
            {'op':'POST_DAMAGE_LOST_HP_DRAW'}]},
    '反馈': {'stage':'AFTER_DAMAGE','optional':True,
        'when':expr('AND',expr('EQ',TARGET,OWNER),expr('LIVING',SOURCE),expr('GT',expr('OWN_CARD_COUNT',SOURCE),0)),
        'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1,'owner':SOURCE},
        'effects':[{'op':'GAIN_SELECTED','player':OWNER}]},
    '集智': {'stage':'CARD_USING','optional':True,
        'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('EQ',ref('event.payload.card_view.category'),'锦囊牌'),
            expr('NOT_IN',ref('event.payload.name'),['乐不思蜀','兵粮寸断','闪电'])), 'effects':[ONE_DRAW]},
    '枭姬': {'stage':'AFTER_CARD_MOVE','optional':True,
        'when':expr('GT',expr('LOST_EQUIPMENT_COUNT',OWNER),0),
        'repeat':expr('LOST_EQUIPMENT_COUNT',OWNER),
        'effects':[{'op':'DRAW','player':OWNER,'count':2}]},
    '天妒': {'stage':'JUDGMENT_RESULT','optional':True,'when':expr('EQ',TARGET,OWNER),
        'effects':[{'op':'GAIN_JUDGMENT','player':OWNER}]},
    '连营': {'stage':'AFTER_CARD_MOVE','optional':True,
        'when':expr('AND',expr('GT',expr('LOST_HAND_COUNT',OWNER),0),expr('EQ',expr('HAND_COUNT',OWNER),0)),
        'effects':[ONE_DRAW]},
    '克己': {'stage':'CARD_USING','optional':False,
        'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('EQ',ref('world.turn_state.actor'),OWNER),
            expr('EQ',ref('world.phase_state.phase'),'PLAY'),expr('EQ',ref('event.payload.card_view.category'),'基本牌')),
        'effects':[ONE_DRAW,{'op':'MODIFIER','property':'hand_limit','operation':'ADD','value':1,'expires':'TURN_END','player':OWNER}]},
    '英姿': {'stage':'DRAW_MODIFY','optional':True,
        'when':expr('AND',expr('EQ',TARGET,OWNER),expr('EQ',ref('event.payload.reason'),'phase_draw')),
        'effects':[{'op':'EVENT_ADD','field':'count','value':1}]},
    '耀武': {'stage':'TARGET_CONFIRMED','optional':False,
        'when':expr('AND',expr('EQ',TARGET,OWNER),expr('IN',ref('event.payload.card_view.name'),['杀','火杀','雷杀'])),
        'effects':[{'op':'IF','condition':expr('EQ',ref('event.payload.card_view.color'),'red'),
            'then':[{'op':'TARGET_FLAG','field':'no_response','value':True}], 'else':[ONE_DRAW]}]},
    '烈弓': {'queries':[{'property':'slash_distance_unlimited','value':True}],
        'stage':'TARGET_CONFIRMED','optional':False,
        'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('IN',ref('event.payload.card_view.name'),['杀','火杀','雷杀']),
            expr('GE',expr('HAND_COUNT',OWNER),expr('HAND_COUNT',TARGET))),
        'effects':[{'op':'TARGET_FLAG','field':'no_dodge','value':True}]},
    '马术': {'queries':[{'property':'distance','operation':'ADD','value':-1}]},
    '咆哮': {'queries':[{'property':'slash_limit','operation':'SET','value':None}]},
    '奇才': {'queries':[{'property':'trick_distance_unlimited','value':True}]},
    '谦逊': {'queries':[{'property':'prohibited_names','value':['顺手牵羊','乐不思蜀']}]},
    '无双': {'queries':[{'property':'slash_response_count','value':2},{'property':'duel_response_count','value':2}]},
    '红颜': {'card_properties':[{'property':'suit','from':'spade','to':'heart'}]},
    '妄尊': {'stage':'PHASE_START_PREPARE','optional':False,
        'when':expr('AND',expr('NE',SOURCE,OWNER),expr('GT',expr('HP',SOURCE),expr('HP',OWNER))),
        'effects':[ONE_DRAW,{'op':'IF','condition':expr('UNIQUE_MAX_HP',SOURCE),
            'then':[{'op':'MODIFIER','property':'hand_limit','operation':'ADD','value':-1,'expires':'TURN_END','player':SOURCE}]}]},
    '洛神': {'stage':'PHASE_START_PREPARE','optional':True,'when':expr('EQ',SOURCE,OWNER),
        'effects':[{'op':'JUDGE_WHILE','condition':expr('EQ',ref('judgment.color'),'black'),
            'success':[{'op':'GAIN_LAST_JUDGMENT','player':OWNER}]}]},
    '奸雄': {'stage':'AFTER_DAMAGE','optional':True,
        'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('EQ',ref('world.turn_state.actor'),OWNER),
            expr('OWNER_USED_DAMAGE_CARD'),expr('NOT_SAME_NAME_USED'),expr('GT',expr('OBTAINABLE_DAMAGE_CARD_COUNT'),0)),
        'effects':[{'op':'GAIN_DAMAGE_SUBCARDS'}]},
    '鬼才': {'stage':'JUDGMENT_REPLACE','optional':True,
        'when':expr('GT',expr('HAND_COUNT',OWNER),0),
        'choice_cards':{'zones':['HAND'],'min':1,'max':1},
        'effects':[{'op':'REPLACE_JUDGMENT_WITH_PLAYED_HAND'}]},
    '雷击': {'listeners':[
        {'stage':stage,'optional':True,
         'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('EQ',ref('event.payload.card_view.name'),'闪')),
         'choice_target':{'living':True,'other':False},
         'effects':[{'op':'JUDGE_BRANCH','player':ref('args.target'),'branches':[
             {'condition':expr('EQ',ref('judgment.suit'),'spade'),
              'effects':[{'op':'DAMAGE','source':OWNER,'target':ref('args.target'),'amount':2,'nature':'THUNDER'}]}]}]}
        for stage in ('CARD_USING','CARD_PLAYING')]},
    '鬼道': {'stage':'JUDGMENT_REPLACE','optional':True,
        'when':expr('GT',expr('OWN_CARD_COUNT',OWNER),0),
        'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1,'color':'black'},
        'effects':[{'op':'REPLACE_JUDGMENT_WITH_PLAYED_CARD','old_destination':'HAND'}]},
    '刚烈': {'stage':'AFTER_DAMAGE','optional':True,'when':expr('EQ',TARGET,OWNER),
        'effects':[{'op':'JUDGE_BRANCH','branches':[
            {'condition':expr('NE',ref('judgment.suit'),'heart'),
                'effects':[{'op':'SOURCE_DISCARD_TWO_OR_DAMAGE'}]}]}]},
    '铁骑': {'stage':'TARGET_CONFIRMED','optional':True,
        'when':expr('AND',expr('EQ',SOURCE,OWNER),expr('IN',ref('event.payload.card_view.name'),['杀','火杀','雷杀'])),
        'effects':[{'op':'JUDGE_BRANCH','branches':[
            {'condition':expr('EQ',ref('judgment.color'),'red'),'effects':[{'op':'TARGET_FLAG','field':'no_dodge','value':True}]},
            {'condition':expr('EQ',ref('judgment.color'),'black'),'effects':[{'op':'GAIN_LAST_JUDGMENT','player':OWNER}]}]}]},
    '流离': {'stage':'BECOME_TARGET_CONFIRMING','optional':True,
        'when':expr('AND',expr('EQ',TARGET,OWNER),expr('IN',ref('event.payload.card_view.name'),['杀','火杀','雷杀']),expr('GT',expr('OWN_CARD_COUNT',OWNER),0)),
        'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1},
        'effects':[{'op':'DISCARD_SELECTED'},{'op':'REDIRECT_TO_CHOSEN_IN_OWNER_RANGE'}]},
    '同疾': {'stage':'BECOME_TARGET_CONFIRMING','optional':True,'choice_player':TARGET,
        'when':expr('AND',expr('NE',TARGET,OWNER),expr('NE',SOURCE,OWNER),
            expr('IN',ref('event.payload.card_view.name'),['杀','火杀','雷杀']),
            expr('IN_ATTACK_RANGE',TARGET,OWNER),expr('GT',expr('OWN_CARD_COUNT',TARGET),0)),
        'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1,'owner':TARGET},
        'effects':[{'op':'GAIN_SELECTED','player':OWNER},{'op':'REDIRECT_TO_OWNER'}]},
    '遗计': {'stage':'AFTER_DAMAGE','optional':True,'when':expr('EQ',TARGET,OWNER),
        'repeat':ref('event.payload.final_amount'),
        'effects':[{'op':'ALLOCATE_TOP','count':2}]},
    '反间': {'active':True,'limit':1,'requires_hand':True,'target':{'other':True},
        'effects':[{'op':'TARGET_SUIT_RANDOM_HAND'}]},
    '青龙': {'queries':[{'property':'attack_range','value':3,'if_no_weapon':True},
        {'property':'slash_followup_on_dodge','value':True,'if_no_weapon':True}]},
    '青釭': {'queries':[{'property':'attack_range','value':2,'if_no_weapon':True},
        {'property':'ignore_armor','value':True,'if_no_weapon':True}]},
}


from .virtual_policy import DEFAULT_TRANSFORMATION
from .trial_skill_programs import PROGRAMS as TRIAL_PROGRAMS
PROGRAMS.update(TRIAL_PROGRAMS)
from .advanced_skill_programs import PROGRAMS as ADVANCED_PROGRAMS
PROGRAMS.update(ADVANCED_PROGRAMS)
from .myth_skill_programs import PROGRAMS as MYTH_PROGRAMS
PROGRAMS.update(MYTH_PROGRAMS)
from .limited_mou_programs import PROGRAMS as LIMITED_MOU_PROGRAMS
PROGRAMS.update(LIMITED_MOU_PROGRAMS)
from .myriad_skill_programs import PROGRAMS as MYRIAD_PROGRAMS
PROGRAMS.update(MYRIAD_PROGRAMS)
from .limited_shi_programs import PROGRAMS as LIMITED_SHI_PROGRAMS
PROGRAMS.update(LIMITED_SHI_PROGRAMS)
from .jie_skill_programs import PROGRAMS as JIE_PROGRAMS
PROGRAMS.update(JIE_PROGRAMS)
from .yi_skill_programs import PROGRAMS as YI_PROGRAMS
PROGRAMS.update(YI_PROGRAMS)
from .yijiang_skill_programs import PROGRAMS as YIJIANG_PROGRAMS
PROGRAMS.update(YIJIANG_PROGRAMS)
from .limited_sp_programs import PROGRAMS as LIMITED_SP_PROGRAMS
PROGRAMS.update(LIMITED_SP_PROGRAMS)
from .limited_jie_programs import PROGRAMS as LIMITED_JIE_PROGRAMS
PROGRAMS.update(LIMITED_JIE_PROGRAMS)
from .limited_xuan_programs import PROGRAMS as LIMITED_XUAN_PROGRAMS
PROGRAMS.update(LIMITED_XUAN_PROGRAMS)
from .limited_zhu_programs import PROGRAMS as LIMITED_ZHU_PROGRAMS
PROGRAMS.update(LIMITED_ZHU_PROGRAMS)
from .wanxiang_qian_programs import PROGRAMS as WANXIANG_QIAN_PROGRAMS
PROGRAMS.update(WANXIANG_QIAN_PROGRAMS)
from .wanxiang_dui_programs import PROGRAMS as WANXIANG_DUI_PROGRAMS
PROGRAMS.update(WANXIANG_DUI_PROGRAMS)
from .wanxiang_kan_programs import PROGRAMS as WANXIANG_KAN_PROGRAMS
PROGRAMS.update(WANXIANG_KAN_PROGRAMS)
from .wanxiang_kun_programs import PROGRAMS as WANXIANG_KUN_PROGRAMS
PROGRAMS.update(WANXIANG_KUN_PROGRAMS)
from .wanxiang_xun_programs import PROGRAMS as WANXIANG_XUN_PROGRAMS
PROGRAMS.update(WANXIANG_XUN_PROGRAMS)
from .wanxiang_li_programs import PROGRAMS as WANXIANG_LI_PROGRAMS
PROGRAMS.update(WANXIANG_LI_PROGRAMS)
from .ji_series_programs import PROGRAMS as JI_SERIES_PROGRAMS
PROGRAMS.update(JI_SERIES_PROGRAMS)
from .wanxiang_gen_programs import PROGRAMS as WANXIANG_GEN_PROGRAMS
PROGRAMS.update(WANXIANG_GEN_PROGRAMS)
from .wanxiang_zhen_programs import PROGRAMS as WANXIANG_ZHEN_PROGRAMS
PROGRAMS.update(WANXIANG_ZHEN_PROGRAMS)
for _program in PROGRAMS.values():
    if 'conversion' in _program:
        # 默认转换牌不携带花色/点数；技能若显式声明继承策略（例如方块【杀】
        # 需要识别原牌花色），保留它自己的 attribute_policy。
        _program['conversion'].setdefault('attribute_policy',dict(DEFAULT_TRANSFORMATION))


class StandardRuntime:
    def __init__(self):
        self.installed = {}  # (owner, skill_id) -> source-linked rule data

    def eval(self, value, ctx):
        if isinstance(value,list): return [self.eval(v,ctx) for v in value]
        if not isinstance(value,dict): return value
        if 'ref' in value:
            node=ctx
            for part in value['ref'].split('.'):
                node=node.get(part) if isinstance(node,dict) else getattr(node,part,None)
                if node is None: return None
            return node
        op=value['op']; raw=value.get('args',[])
        # 短路求值：同一事件类型上并存多个监听者时，前置条件可能已经排除本例，
        # 后续比较不得再读取与本事件无关的载荷字段（例如节奏计数为字符串）。
        if op=='AND': return all(self.eval(v,ctx) for v in raw)
        if op=='OR': return any(self.eval(v,ctx) for v in raw)
        args=[self.eval(v,ctx) for v in raw]
        if op=='EQ': return args[0]==args[1]
        if op=='NE': return args[0]!=args[1]
        if op=='IN': return args[0] in args[1]
        if op=='NOT_IN': return args[0] not in args[1]
        if op=='GE': return args[0]>=args[1]
        if op=='GT': return args[0]>args[1]
        if op=='LE': return args[0]<=args[1]
        if op=='LT': return args[0]<args[1]
        if op=='MUL': return args[0]*args[1]
        if op=='ADD': return sum(args)
        if op=='CAP': return min(args[0],args[1])
        if op=='MIN': return min(args)
        if op=='MAX': return max(args)
        # 向下取整除法：技能文本里的“X的一半”“每两张牌”等数量表述。
        if op=='DIV': return int(args[0]//args[1])
        w=ctx['world']; e=ctx.get('event')
        if op=='ALL_OTHER_LIVING_IN_ATTACK_RANGE':
            return all(pid==ctx['owner'] or not p.alive or w.distance(ctx['owner'],pid)<=w.attack_range(ctx['owner']) for pid,p in w.players.items())
        if op=='USED_CATEGORY_COUNT':
            from .history_conversion_mechanisms import categories
            return len(categories(w,ctx['owner']))
        if op=='EQUAL_PREVIOUS_USED_RANK_IN_PLAY':
            from .history_conversion_mechanisms import equal_rank_in_play
            return equal_rank_in_play(w,e,ctx['owner'])
        if op=='ANY_WOUNDED_LIVING': return any(p.alive and p.hp<p.max_hp for p in w.players.values())
        if op=='DAMAGE_CARD_NAME':
            if e.payload.get('card_view',{}).get('name'): return e.payload['card_view']['name']
            uid=e.card
            if isinstance(uid,str) and uid in w.cards: return w.effective(uid,'name',e.source)
            return e.payload.get('card_view',{}).get('name')
        if op=='LIVING': return args[0] in w.players and w.players[args[0]].alive
        if op=='OWN_CARD_COUNT':
            return sum(len(v) for k,v in w.zones.items() if k[1]==args[0] and k[0] in ('HAND','EQUIPMENT'))
        if op=='SELECTED_COUNT': return len(ctx['args']['cards'])
        if op=='HP': return w.players[args[0]].hp
        if op=='HEART_HAND_COUNT': return sum(w.effective(uid,'suit',args[0])=='heart' for uid in w.cards_in(args[0],'手牌'))
        if op=='UNIQUE_MAX_HP':
            return all(p.hp<w.players[args[0]].hp for pid,p in w.players.items() if pid!=args[0] and p.alive)
        if op=='IN_ATTACK_RANGE': return w.distance(args[0],args[1])<=w.attack_range(args[0])
        if op=='OWNER_USED_DAMAGE_CARD':
            return any(x.event_id==e.payload.get('card_use') and x.event_type=='CARD_USE' and x.source==ctx['owner'] for x in w.events)
        if op=='NOT_SAME_NAME_USED':
            name=self.eval(expr('DAMAGE_CARD_NAME'),ctx)
            return not w.usage_counter.get((ctx['owner'],'奸雄',name,'phase',w.phase_state['number']),0)
        if op=='OBTAINABLE_DAMAGE_CARD_COUNT':
            return sum(w.locate(uid)[0] in ('PROCESSING','DISCARD_PILE','TABLE') for uid in e.payload.get('subcards',[]))
        if op=='HAND_COUNT': return len(w.cards_in(args[0],'手牌'))
        if op=='EQUIPMENT_COUNT': return len(w.players[args[0]].equipment_slots)
        if op=='MARK': return w.read_mark(args[0],args[2] if len(args)>2 else ctx['skill_id'],args[1])
        if op=='RESOURCE':return w.players[args[0]].character.marks.get(args[1],0)
        if op=='FIRST_USED_CATEGORY_IN_PLAY':
            from .resource_rhythm_mechanisms import first_category
            return first_category(w,e,ctx['owner'])
        if op=='FIRST_SELF_TARGET_USE_IN_TURN':
            from .advanced_mechanisms import first_self_target_use
            return first_self_target_use(w,e,ctx['owner'])
        if op=='REVEAL_CONTROL_AVAILABLE':
            from .advanced_mechanisms import reveal_control_available
            return reveal_control_available(w,ctx['owner'],ctx['skill_id'],self.installed[(ctx['owner'],ctx['skill_id'])]['program'])
        if op=='ROUND_SKILL_AVAILABLE':
            from .active_mechanisms import available
            sid=ctx['skill_id']
            return available(w,ctx['owner'],sid,self.installed[(ctx['owner'],sid)]['program'])
        if op in ('LOST_HAND_COUNT','LOST_EQUIPMENT_COUNT'):
            zone='HAND' if op=='LOST_HAND_COUNT' else 'EQUIPMENT'
            return sum(1 for uid,old in e.payload.get('from',{}).items()
                if old[0]==zone and old[1]==args[0] and tuple(e.payload['to'])!=tuple(old))
        if op=='SELECTED_ALL_OF_ZONE':
            # “弃置了所有手牌”一类条件：本次选择的牌覆盖了该区域的全部牌。
            return bool(ctx['args'].get('cards')) and set(w.cards_in(ctx['owner'],args[0]))<=set(ctx['args']['cards'])
        if op=='TURN_DISCARD_COUNT':
            return w.turn_marks.get(('#world','#used_or_responded_to_discard','turn'),0)
        from .ji_runtime_extensions import expression
        handled,result=expression(op,w,ctx,args)
        if handled:return result
        raise UnsupportedRule(f'Unknown rule expression: {op}')

    def enabled(self,w,owner,sid):
        p=w.players[owner]
        data=self.installed.get((owner,sid))
        if data and data['program'].get('enabled_when') and not self.eval(data['program']['enabled_when'],{'world':w,'owner':owner,'skill_id':sid,'event':None,'args':{}}):return False
        skill=next((s for s in w.templates[p.character.template_id]['skills'] if s['skill_id']==sid),None)
        if skill is None and sid in p.character.acquired_skills:skill=data
        # A granted-only skill exists in the template so an awakening or a
        # transfer can install it later, but it is inert until actually gained.
        if skill and skill.get('granted_only') and sid not in p.character.acquired_skills:return False
        if skill and skill.get('skill_class')!='LOCKED' and any(m.property=='nonlocked_skills_disabled' and m.player==owner and m.value for m in w.modifiers):return False
        return p.alive and sid not in p.character.disabled_skills and (sid in p.character.acquired_skills or any(
            s['skill_id']==sid for s in w.templates[p.character.template_id]['skills']))

    def install(self,w,owner,skills=None,template_id=None):
        template=w.templates[template_id or w.players[owner].character.template_id]
        if skills is None:
            requested=[s for s in template['skills'] if not s.get('granted_only')]
        else:
            requested=[s for s in template['skills'] if s['name'] in skills or s['skill_id'] in skills]
            if len(requested)!=len(set(skills)):
                raise RuleError('Unknown/duplicate requested skill')
        for s in requested:
            from .timing import validate_contract,contract_for
            from .skill_branches import validate_branches
            from .program_registry import resolve_program
            validate_branches(s)
            validate_contract(s)
            if s.get('status')!='EXECUTABLE' or 'source_text' in s:
                raise UnsupportedRule(f"Skill not executable: {s['name']}")
            program=resolve_program(s['skill_id'],s['name'],template_id=template['template_id'],
                general_id=template['general_id'],executable_ir=s['executable_ir'])
            if any(s.get(key)!=value for key,value in contract_for(program).items()):
                raise UnsupportedRule('Skill activation/timing differs from reviewed program')
        for s in requested:
            key=(owner,s['skill_id'])
            if key in self.installed: continue
            from .runtime_compiler import digest
            program=s['executable_ir']
            self.installed[key]={'program':program,'name':s['name'],'skill_class':s.get('skill_class'),'program_sha256':digest(program),
                'activation_type':s['activation_type'],'timing':s['timing'],'event_branches':s['event_branches']}
            if program.get('initial_state'):
                import copy
                w.players[owner].character.skill_state.setdefault(s['skill_id'],copy.deepcopy(program['initial_state']))
            w._native_skill_ids.add(s['skill_id'])
            from .skill_branches import resolve
            hooks=[(b,resolve(program,b['ir_path'])) for b in s['event_branches']
                   if b['activation_type'] in ('TRIGGERED_OPTIONAL','TRIGGERED_MANDATORY')]
            for branch,hook in hooks:
                sid=s['skill_id']
                def handler(world,event,owner=owner,sid=sid,program=hook):
                    runtime=world.standard_runtime
                    if not program.get('persistent_rule') and not runtime.enabled(world,owner,sid): return
                    ctx={'world':world,'owner':owner,'skill_id':sid,'event':event,'args':{}}
                    if not runtime.eval(program['when'],ctx): return
                    quota=trigger_quota(world,owner,sid,program)
                    if program.get('limit') and world.usage_counter.get(quota,0)>=program['limit']:return
                    repetitions=runtime.eval_repeat(program.get('repeat',1),ctx)
                    for _ in range(repetitions):
                        if program.get('limit') and world.usage_counter.get(quota,0)>=program['limit']:break
                        if program.get('optional'):
                            decision_player=runtime.eval(program.get('choice_player',OWNER),ctx)
                            choices=world._skill_choices.get(decision_player+':'+sid,[])
                            if not choices: raise SkillChoiceRequired(decision_player,sid,event,
                                {'type':'activate_or_pass','skill_owner':owner},world=world)
                            answer=choices.pop(0)
                            activate=answer.get('activate') if isinstance(answer,dict) else answer
                            if activate not in (True,False): raise RuleError('Optional skill choice requires activate boolean')
                            event.payload.setdefault('skill_choices',[]).append({'owner':owner,'skill':sid,'answer':answer})
                            if not activate: continue
                            ctx['args']=dict(answer) if isinstance(answer,dict) else {}
                            if 'choice_cards' in program:
                                if not isinstance(answer,dict): raise RuleError('Skill requires explicit selected cards')
                                ctx['args']['cards']=answer.get('cards',[])
                                runtime.validate_cards(world,program['choice_cards'],ctx['args']['cards'],ctx)
                            if 'choice_target' in program:
                                target=ctx['args'].get('target')
                                if target not in world.players or not world.players[target].alive:
                                    raise RuleError('Skill requires a living target')
                                if program['choice_target'].get('other') and target==owner:
                                    raise RuleError('Skill requires another target')
                        if program.get('limit'):world.usage_counter[quota]=world.usage_counter.get(quota,0)+1
                        for index,effect in enumerate(program['effects']):
                            before=world.pending_ids()
                            runtime.effects(world,[effect],ctx,sid)
                            dependencies=world.pending_ids()-before
                            remaining=program['effects'][index+1:]
                            if remaining and (world.resolution_stack or dependencies):
                                continuation=world._new('SKILL_CONTINUATION',owner,skill=sid)
                                world.pending_skills[continuation.event_id]={'owner':owner,'sid':sid,'remaining':remaining,
                                    'args':ctx['args'],'context_event_id':event.event_id,'dependencies':list(dependencies),
                                    'continue_after_owner_death':program.get('continue_after_owner_death',program.get('persistent_rule',False))}
                                continuation.status='SUSPENDED';world.event_stack.pop()
                                break
                def applicable(world,event,owner=owner,sid=sid,program=hook):
                    quota=trigger_quota(world,owner,sid,program)
                    return (not program.get('limit') or world.usage_counter.get(quota,0)<program['limit']) and (program.get('persistent_rule') or world.standard_runtime.enabled(world,owner,sid)) and world.standard_runtime.eval(program['when'],
                        {'world':world,'owner':owner,'skill_id':sid,'event':event,'args':{}})
                handler.applicable=applicable
                w.triggers.register(branch['timing']['event'],s['skill_id'],handler,priority=s.get('priority',0),owner=owner)

    def query(self,w,property,owner,value,provenance=None):
        for (pid,sid),data in self.installed.items():
            if pid!=owner or not self.enabled(w,pid,sid): continue
            for q in data['program'].get('queries',[]):
                if q['property']!=property: continue
                if q.get('when') and not self.eval(q['when'],{'world':w,'owner':owner,'args':{},'event':None,'skill_id':sid}):continue
                if q.get('if_no_weapon') and 'weapon' in w.players[owner].equipment_slots: continue
                old=value
                try:
                    w.triggered_skills.add(sid)
                except AttributeError:
                    w.triggered_skills={sid}
                qvalue=self.eval(q['value'],{'world':w,'owner':owner,'skill_id':sid,'args':{},'event':None})
                value=(None if value is None else value+qvalue) if q.get('operation')=='ADD' else qvalue
                if provenance is not None:
                    provenance.append({'rule':property,'operation':q.get('operation','SET'),'value':q['value'],
                        'before':old,'after':value,'source_skill':sid,'owner':pid,'source_kind':'CHARACTER_SKILL'})
        return value

    def target_distance(self,w,owner,target,value):
        for (pid,sid),data in self.installed.items():
            if pid!=owner or not self.enabled(w,pid,sid):continue
            for rule in data['program'].get('distance_rules',[]):
                if rule.get('target_no_mount') and any(k in w.players[target].equipment_slots for k in ('offensive_mount','defensive_mount')):continue
                if rule.get('when') and not self.eval(rule['when'],
                        {'world':w,'owner':owner,'target':target,'skill_id':sid,'args':{},'event':None}):continue
                value=rule['value']
                try:
                    w.triggered_skills.add(sid)
                except AttributeError:
                    w.triggered_skills={sid}
        return value

    def incoming_distance(self,w,source,target,value):
        """目标侧修正：其他角色计算到 target 的距离。

        distance_rules 中 incoming=True 的条目属于 target 的锁定技
        （例如飞影），只在他人计算距离时生效，不改变 target 自己的距离。
        """
        for (pid,sid),data in self.installed.items():
            if pid!=target or not self.enabled(w,pid,sid):continue
            for rule in data['program'].get('distance_rules',[]):
                if not rule.get('incoming'): continue
                if rule.get('when') and not self.eval(rule['when'],
                        {'world':w,'owner':target,'target':target,'skill_id':sid,'args':{},'event':None}):
                    continue
                value+=rule['value']
        return value

    def card_property(self,w,owner,uid,property,value,context):
        location=w.locate(uid)
        owned=location[1]==owner
        judgment_subject=(context=='judgment' and location[0]=='PROCESSING')
        if not owned and not judgment_subject: return value
        for (pid,sid),data in self.installed.items():
            if pid!=owner or not self.enabled(w,pid,sid): continue
            for rule in data['program'].get('card_properties',[]):
                if rule['property']==property and value==rule['from']:
                    try: w.triggered_skills.add(sid)
                    except AttributeError: w.triggered_skills={sid}
                    value=rule['to']
        return value

    def effects(self,w,effects,ctx,sid):
        try:
            triggered = getattr(w, 'triggered_skills', None)
            if triggered is None:
                triggered = w.triggered_skills = set()
            triggered.add(sid)
        except Exception:
            pass
        ctx=dict(ctx,skill_id=sid)
        for effect in effects:
            op=effect['op']
            val=lambda field: self.eval(effect[field],ctx)
            if op=='SWAP_SEATS': w.swap_seats(*val('players'),skill=sid)
            elif op=='SKIP_PHASE': w.skip_phase(val('player'),effect['phase'],skill=sid)
            elif op=='SKIP_CURRENT_PHASE': w.skip_current_phase(val('player'),skill=sid)
            elif op=='TURN_OVER': w.turn_over(val('player'),skill=sid)
            elif op=='DRAW': w.draw(val('player'),val('count'))
            elif op=='RESOURCE_ADD':
                from .advanced_mechanisms import resource_add
                resource_add(w,val('player'),effect['resource'],val('value'),sid)
            elif op=='RESOURCE_MODE_RESOLVE':
                from .resource_rhythm_mechanisms import resolve_mode
                resolve_mode(self,w,ctx,sid,effect)
            elif op in ('DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE','USE_DECLARED_VIRTUAL_CARD'):
                from .response_suppression_mechanisms import discard_or_suppress,use_virtual
                (discard_or_suppress if op=='DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE' else use_virtual)(w,ctx,sid,effect)
            elif op in ('REVEAL_ONE_THEN_OFFER_OR_SLASH','PAY_ESCALATING_DISCARD','DISCARD_TARGET_THEN_COMPARE_RANKS'):
                from .offer_discard_mechanisms import offer,pay,discard_target
                {'REVEAL_ONE_THEN_OFFER_OR_SLASH':offer,'PAY_ESCALATING_DISCARD':pay,'DISCARD_TARGET_THEN_COMPARE_RANKS':discard_target}[op](w,ctx,sid)
            elif op=='RANDOM_GAIN_SELECTED_RANK':
                from .history_conversion_mechanisms import gain_rank
                gain_rank(w,ctx,sid)
            elif op=='RHYTHM_TRANSFER':
                from .resource_rhythm_mechanisms import transfer
                transfer(self,w,ctx,sid)
            elif op=='FLIP_RHYTHM_RESET_QUOTA':
                from .resource_rhythm_mechanisms import flip
                flip(w,ctx,sid,effect)
            elif op=='RESERVE_NEXT_DAMAGE_BONUS':
                from .advanced_mechanisms import reserve_next_bonus
                reserve_next_bonus(w,ctx,sid,effect['mark'])
            elif op=='REVEAL_HANDS_THEN_CONTROL':
                from .advanced_mechanisms import reveal_control
                reveal_control(self,w,ctx,sid)
            elif op=='DISCARD_ONE_EACH':
                from .advanced_mechanisms import discard_one_each
                discard_one_each(w,ctx,sid,effect)
            elif op=='OPTIONAL_SAME_COLOR_DAMAGE':
                from .advanced_mechanisms import optional_same_color
                optional_same_color(w,ctx,sid,effect)
            elif op=='DAMAGE_SELECTED_AT':
                from .advanced_mechanisms import damage_selected
                damage_selected(w,ctx,sid,effect)
            elif op=='FIND_GAIN':
                # A hidden deck search has no player choice and exposes only
                # the gained cards. Exhausted matches give fewer cards.
                if effect['selection']!='FIRST_IN_ZONE_ORDER' or effect['zones']!=['DRAW_PILE']:
                    raise UnsupportedRule('Unsupported hidden search selection')
                names=effect['selector']['names']
                selected=[uid for uid in w.zones[('DRAW_PILE',None,None)]
                          if w.cards[uid].printed_name in names][:val('count')]
                if selected:w.move_cards(selected,'HAND',val('player'),reason='skill_gain',actor=ctx['owner'],source_skill=sid)
            elif op=='DISCARD_FIELD_FOR_VIRTUAL':
                from .active_mechanisms import discard_for_virtual
                discard_for_virtual(self,w,ctx,sid)
            elif op=='AFTER_VIRTUAL_TARGET_BONUS':
                from .active_mechanisms import after_virtual
                after_virtual(self,w,ctx,sid)
            elif op=='SIMULTANEOUS_REVEAL_UNTIL_CATEGORY_MATCH':
                from .active_mechanisms import reveal_until_match
                reveal_until_match(self,w,ctx,sid,effect)
            elif op=='DRAW_REVEAL_TRANSFER':
                target=val('target')
                if target==ctx['owner'] or target not in w.players or not w.players[target].alive:
                    raise RuleError('Transfer requires another living recipient')
                drawn=w.draw(ctx['owner'],effect['draw_count'])
                if len(drawn)!=effect['draw_count']: raise RuleError('Required new card could not be drawn')
                w._stage(ctx['event'],'CHOICE_WINDOW_OPEN')
                owner_choices=w._skill_choices.get(ctx['owner']+':'+sid,[])
                if not owner_choices:
                    raise SkillChoiceRequired(ctx['owner'],sid,ctx['event'],
                        {'type':'reveal_with_drawn','skill_owner':ctx['owner'],'count':effect['reveal_count'],
                         'required':drawn if effect.get('include_drawn') else [],
                         'candidates':w.cards_in(ctx['owner'],'手牌')},world=w)
                answer=owner_choices.pop(0)
                cards=answer.get('cards',[]) if isinstance(answer,dict) else []
                self.validate_cards(w,{'zones':['HAND'],'min':effect['reveal_count'],
                    'max':effect['reveal_count']},cards,ctx)
                if effect.get('include_drawn') and not set(drawn)<=set(cards):
                    raise RuleError('Revealed cards must include the newly drawn UID')
                w._stage(ctx['event'],'CHOICE_WINDOW_CLOSE')
                reveal=w._new('CARD_REVEAL',source=ctx['owner'],target=target,
                    payload={'cards':cards,'visible_to':list(w.players),'hand_owner':ctx['owner']},skill=sid)
                w._stage(reveal,'CARD_REVEALED');w._end(reveal)
                target_choices=w._skill_choices.get(target+':'+sid,[])
                w._stage(ctx['event'],'CHOICE_WINDOW_OPEN')
                if not target_choices:
                    raise SkillChoiceRequired(target,sid,ctx['event'],
                        {'type':'choose_revealed_card','skill_owner':ctx['owner'],'candidates':cards},world=w)
                chosen=target_choices.pop(0)
                if not isinstance(chosen,str) or chosen not in cards:
                    raise RuleError('Recipient must choose one of the revealed UIDs')
                w._stage(ctx['event'],'CHOICE_WINDOW_CLOSE')
                w.move_cards([chosen],'HAND',target,reason='skill_gain',actor=target)
                if chosen not in drawn: w.lose_hp(target,effect['old_card_lose_hp'],source=ctx['owner'])
            elif op=='DAMAGE': w.damage(val('source'),val('target'),amount=val('amount'),nature=effect.get('nature','NORMAL'),skill=sid)
            elif op=='RECOVER': w.recover(val('target'),val('amount'),source=ctx['owner'])
            elif op=='LOSE_HP': w.lose_hp(val('target'),val('amount'),source=ctx['owner'])
            elif op=='DISCARD_SELECTED': w.move_cards(ctx['args']['cards'],'DISCARD_PILE',reason='discard',actor=ctx['owner'])
            elif op=='GAIN_SELECTED': w.move_cards(ctx['args']['cards'],'HAND',val('player'),reason='skill_gain',actor=ctx['owner'])
            elif op=='TRANSFER_SELECTED':
                w.move_cards(ctx['args']['cards'],'HAND',val('player'),reason='give',actor=ctx['owner'],source_skill=sid,skill_event=ctx['event'].event_id)
                if ctx['args'].get('reward') is not None and not ctx['event'].payload.get('reward_available'):
                    raise RuleError('Reward only at cumulative second card')
            elif op=='COUNTER_ADD':
                if effect['scope']!='PHASE': raise UnsupportedRule('Counter scope needs an implemented world scope')
                key=(ctx['owner'],sid,effect['counter'].lower(),w.phase_state['number'])
                old=w.usage_counter.get(key,0); new=old+val('value'); w.usage_counter[key]=new
                changed=w._new('COUNTER',ctx['owner'],payload={'counter':effect['counter'],'scope':effect['scope'],'old':old,'new':new,
                    'skill_event':ctx['event'].payload.get('skill_event')},skill=sid)
                w._stage(changed,'COUNTER_CHANGED'); w._end(changed)
            elif op=='OPEN_VIRTUAL_CARD_CHOICE':
                root=next(e for e in w.events if e.event_id==ctx['event'].payload['skill_event'])
                root.payload['reward_available']=True
                reward=root.payload.get('reward')
                choice=w._new('CHOICE_WINDOW',ctx['owner'],payload={'kind':'VIRTUAL_BASIC_CARD','cards':effect['allowed_names']},skill=sid)
                w._stage(choice,'CHOICE_WINDOW_OPEN')
                if reward is None and getattr(w,'_agent_interactive',False):
                    answers=w._skill_choices.get(ctx['owner']+':'+sid,[])
                    if not answers:
                        raise SkillChoiceRequired(ctx['owner'],sid,choice,
                            {'type':'virtual_basic_card','allowed_names':effect['allowed_names']},world=w)
                    answer=answers.pop(0)
                    reward=answer if answer is not False else None
                if reward is not None:
                    if not isinstance(reward,dict) or reward.get('name') not in effect['allowed_names']: raise RuleError('Invalid virtual basic-card reward')
                    virtual=w.virtual_card(reward['name'],[])
                    virtual.update(category='基本牌',source_skill=sid,rank_verification='pending')
                    w.use_card(ctx['owner'],virtual,reward.get('targets',[]))
                choice.payload['result']=reward if reward is not None else 'PASS'
                w._stage(choice,'CHOICE_WINDOW_CLOSE'); w._end(choice)
            elif op=='ALLOCATE_TOP':
                cards=w.take_top_cards(effect['count'])
                count=len(cards)
                recipients=ctx['args'].get('allocation')
                if recipients is None:
                    choices=w._skill_choices.get(ctx['owner']+':'+sid,[])
                    if not choices: raise SkillChoiceRequired(ctx['owner'],sid,ctx['event'],
                        {'type':'allocate_viewed_cards','cards':cards,'recipients':[pid for pid,p in w.players.items() if p.alive]},world=w)
                    recipients=choices.pop(0)
                if not isinstance(recipients,list) or len(recipients)!=count or any(pid not in w.players or not w.players[pid].alive for pid in recipients):
                    raise RuleError('Supply one living recipient for each viewed top card')
                reveal=w._new('PRIVATE_VIEW',source=ctx['owner'],payload={'cards':cards,'visible_to':[ctx['owner']]},skill=sid)
                w._stage(reveal,'PRIVATE_VIEW')
                for uid,pid in zip(cards,recipients): w.move_cards([uid],'HAND',pid,reason='skill_allocate',actor=ctx['owner'])
                w._end(reveal)
            elif op=='TARGET_SUIT_RANDOM_HAND':
                target=ctx['args']['target']
                choices=w._skill_choices.get(target+':'+sid,[])
                if not choices: raise SkillChoiceRequired(target,sid,ctx['event'],{'type':'choose_suit','skill_owner':ctx['owner']},world=w)
                suit=choices.pop(0)
                if suit not in ('spade','heart','club','diamond'): raise RuleError('Target must choose a suit')
                uid=w.rng.choice(w.cards_in(ctx['owner'],'手牌'))
                actual=w.effective(uid,'suit',ctx['owner'])
                ctx['event'].payload.update(target_suit_choice=suit,random_card=uid,actual_suit=actual)
                w.move_cards([uid],'HAND',target,reason='skill_gain',actor=target)
                if actual!=suit: w.damage(ctx['owner'],target,amount=1,skill=sid)
            elif op=='TRANSFER_DAMAGE_TO_CHOSEN_OTHER':
                target=ctx['args'].get('target')
                if target not in w.players or not w.players[target].alive or target==ctx['owner']:
                    raise RuleError('Damage transfer requires another living target')
                parent=ctx['event']
                transfer=w._new('DAMAGE_TRANSFER',ctx['owner'],target,{'damage_event':parent.event_id,'old_target':parent.target},skill=sid)
                parent.target=target
                parent.payload.setdefault('transfer_history',[]).append({'from':ctx['owner'],'to':target,'skill':sid})
                w._stage(transfer,'DAMAGE_TRANSFERRED'); w._end(transfer)
            elif op=='POST_DAMAGE_LOST_HP_DRAW': ctx['event'].payload.setdefault('post_damage_draws',[]).append(ctx['event'].target)
            elif op=='GAIN_DAMAGE_SUBCARDS':
                event=ctx['event']; name=self.eval(expr('DAMAGE_CARD_NAME'),ctx)
                cards=[uid for uid in event.payload['subcards'] if w.locate(uid)[0] in ('PROCESSING','DISCARD_PILE','TABLE')]
                w.move_cards(cards,'HAND',ctx['owner'],reason='skill_gain',actor=ctx['owner'])
                w.usage_counter[(ctx['owner'],'奸雄',name,'phase',w.phase_state['number'])]=1
            elif op in ('REPLACE_JUDGMENT_WITH_PLAYED_HAND','REPLACE_JUDGMENT_WITH_PLAYED_CARD'):
                w.replace_judgment_card(ctx['event'],ctx['owner'],ctx['args']['cards'][0],
                                       old_destination=effect.get('old_destination','DISCARD_PILE'),skill=sid)
            elif op=='SOURCE_DISCARD_TWO_OR_DAMAGE':
                source=ctx['event'].source
                if source not in w.players or not w.players[source].alive: continue
                choices=w._skill_choices.get(source+':'+sid,[])
                if not choices: raise SkillChoiceRequired(source,sid,ctx['event'],{'type':'discard_two_or_take_damage',
                    'can_discard_two':len(w.cards_in(source,'手牌'))>=2},world=w)
                answer=choices.pop(0)
                if answer=='damage': w.damage(ctx['owner'],source,amount=1,skill=sid)
                elif isinstance(answer,dict) and answer.get('operation')=='discard':
                    cards=answer.get('cards',[])
                    self.validate_cards(w,{'zones':['HAND'],'min':2,'max':2,'owner':source},cards,ctx)
                    w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=source)
                else: raise RuleError('Ganglie source must explicitly choose damage or two hand-card discard')
            elif op=='GAIN_ALL_HAND':
                target=val('target')
                if target not in w.players or not w.players[target].alive:
                    raise RuleError('Invalid all-hand target')
                receiver=val('player') if 'player' in effect else ctx['owner']
                uids=list(w.cards_in(target,'手牌'))
                if uids:
                    w.move_cards(uids,'HAND',receiver,reason='skill_gain',actor=ctx['owner'],source_skill=sid)
                ctx['args']['gained_all_hand']=len(uids)
                if ctx.get('event') is not None:
                    ctx['event'].payload['gained_all_hand']=len(uids)
            elif op=='MODIFIER':
                args={k:self.eval(v,ctx) for k,v in effect.items() if k!='op'}
                w.add_modifier(**args,source_skill=sid)
            elif op in ('SET_MARK','ADD_MARK'):
                if effect.get('scope')!='TURN': raise UnsupportedRule('Only TURN-scoped marks are implemented')
                player=val('player') if 'player' in effect else ctx['owner']
                value=val('value')
                if op=='ADD_MARK': value+=w.read_mark(player,sid,effect['mark'])
                w.write_mark(player,sid,effect['mark'],value)
            elif op=='EVENT_ADD': ctx['event'].payload[effect['field']]+=val('value')
            elif op=='EVENT_SET': ctx['event'].payload[effect['field']]=val('value')
            elif op=='TARGET_FLAG': ctx['event'].payload[effect['field']]=val('value')
            elif op=='GAIN_JUDGMENT':
                uid=ctx['event'].payload['card']
                if w.locate(uid)[0]=='PROCESSING': w.move_cards([uid],'HAND',val('player'),reason='skill_gain',actor=ctx['owner'])
            elif op=='GAIN_LAST_JUDGMENT':
                uid=ctx['judgment']['card']
                if w.locate(uid)[0]=='PROCESSING': w.move_cards([uid],'HAND',val('player'),reason='skill_gain',actor=ctx['owner'])
            elif op in ('JUDGE_BRANCH','JUDGE_WHILE'):
                for _ in range(len(w.cards)+1):
                    conditions=[b['condition'] for b in effect['branches']] if op=='JUDGE_BRANCH' else [effect['condition']]
                    ctx['judgment']=w.judge(self.eval(effect.get('player',OWNER),ctx),retain=True,
                        purpose={'kind':'SKILL','source_skill':sid,'source_player':ctx['owner'],'conditions':conditions})
                    if op=='JUDGE_BRANCH':
                        for branch in effect['branches']:
                            if self.eval(branch['condition'],ctx): self.effects(w,branch['effects'],ctx,sid)
                    else:
                        success=self.eval(effect['condition'],ctx)
                        if success: self.effects(w,effect['success'],ctx,sid)
                    uid=ctx['judgment']['card']
                    if w.locate(uid)[0]=='PROCESSING': w.move_cards([uid],'DISCARD_PILE',reason='judgment_cleanup')
                    if op=='JUDGE_BRANCH' or not success: break
                    choices=w._skill_choices.get(ctx['owner']+':'+sid,[])
                    if not choices: raise SkillChoiceRequired(ctx['owner'],sid,ctx['event'],{'type':'continue_judgment','last_result':dict(ctx['judgment'])},world=w)
                    again=choices.pop(0)
                    if again not in (True,False): raise RuleError('Judgment continuation choice must be boolean')
                    ctx['event'].payload.setdefault('repeat_choices',[]).append(again)
                    if not again: break
                else: raise UnsupportedRule('Judgment repeat exceeds engine limit')
            elif op=='REDIRECT_TO_CHOSEN_IN_OWNER_RANGE':
                target=ctx['args'].get('target'); e=ctx['event']
                if target not in w.players or not w.players[target].alive or target in (ctx['owner'],e.source):
                    raise RuleError('Invalid redirected slash target')
                if w.distance(ctx['owner'],target)>w.attack_range(ctx['owner']): raise RuleError('Redirected target outside owner range after cost')
                e.target=target
            elif op=='REDIRECT_TO_OWNER':
                e=ctx['event']
                if w.distance(e.target,ctx['owner'])>w.attack_range(e.target): raise RuleError('Tongji recipient outside giver range after cost')
                e.target=ctx['owner']
            elif op=='IF':
                self.effects(w,effect['then'] if self.eval(effect['condition'],ctx) else effect.get('else',[]),ctx,sid)
            else:
                from .ji_runtime_extensions import effect as extension_effect
                if not extension_effect(op,self,w,ctx,sid,effect):raise UnsupportedRule(f'Unknown rule primitive: {op}')

    def eval_repeat(self,value,ctx):
        """Counted continuation: a list is iterated per element and repeats the value."""
        if isinstance(value,list):
            for item in value:
                repeated=self.eval_repeat(item,ctx)
                if repeated:return repeated
            return 0
        if isinstance(value,dict) and value.get('op')=='FOREACH':
            count=self.eval(value['count'],ctx)
            if not isinstance(count,(int,float)) or count<0: raise RuleError('FOREACH count must be nonnegative')
            if int(count)!=count: raise RuleError('FOREACH count must be an integer')
            repeated=0
            for index in range(int(count)):
                self.effects(ctx['world'],value['effects'],{**ctx,'args':{**ctx['args'],'index':index}},ctx['skill_id'])
                repeated+=self.eval(value.get('repeat',0),ctx)
            return repeated
        return self.eval(value,ctx)

    def validate_cards(self,w,rule,cards,ctx):
        owner=self.eval(rule.get('owner',OWNER),ctx)
        from .active_mechanisms import material_pool
        candidates=material_pool(w,owner,rule)
        maximum=len(candidates) if rule['max']=='AVAILABLE' else rule['max']
        if len(cards)!=len(set(cards)) or not rule['min']<=len(cards)<=maximum:
            raise RuleError('Invalid skill cost count')
        if any(uid not in candidates for uid in cards):
            raise RuleError('Invalid skill card zone/owner')
        if rule.get('suit') and any(w.effective(uid,'suit',owner)!=rule['suit'] for uid in cards):
            raise RuleError('Wrong skill cost suit')
        if rule.get('color') and any(w.effective(uid,'color',owner)!=rule['color'] for uid in cards):
            raise RuleError('Wrong skill cost color')
        if rule.get('same_color') and len({w.effective(uid,'color',owner) for uid in cards})>1:
            raise RuleError('Skill cost cards must share one color')
        if rule.get('categories') and any(w.effective(uid,'category',owner) not in rule['categories'] for uid in cards):
            raise RuleError('Wrong skill material category')
        if rule.get('names') and any(w.effective(uid,'name',owner) not in rule['names'] for uid in cards):
            raise RuleError('Wrong skill material name')

    def activate(self,w,owner,skill,cards=None,target=None,reward=None):
        matches=[(sid,data) for (pid,sid),data in self.installed.items() if pid==owner and (sid==skill or data['name']==skill)]
        if len(matches)!=1: raise RuleError('Skill not installed')
        sid,data=matches[0]; program=data['program']
        if not program.get('active') or not self.enabled(w,owner,sid): raise RuleError('Skill cannot be activated')
        if not any(w.skill_window_available(owner,b['timing']) for b in data['event_branches']
                   if b['activation_type'] in ('ACTIVE','LIMITED')): raise RuleError('No legal skill timing window')
        if w.turn_state['actor']!=owner or w.phase_state['phase']!='PLAY' or w.resolution_stack or w.pending_uses or w.pending_skills or w.pending_draws or w.pending_chains:
            raise RuleError('Active skill requires unblocked owner play phase')
        cards=list(cards or [])
        rule=program.get('cards')
        if rule:
            self.validate_cards(w,rule,cards,{'owner':owner,'world':w,'args':{}})
        elif cards and not program.get('escalating_discard'): raise RuleError('Skill has no card cost')
        if program.get('requires_hand') and not w.cards_in(owner,'手牌'):
            raise RuleError('Skill requires hand cards')
        if program.get('condition') and not self.eval(program['condition'],{'world':w,'owner':owner,'skill_id':sid,'args':{}}):
            raise RuleError('Skill condition not satisfied')
        if 'target' in program:
            rule=program['target']
            targets=target if (rule.get('count') or 'min' in rule) and isinstance(target,list) else [target]
            if not rule.get('min',rule.get('count',1))<=len(targets)<=rule.get('max',rule.get('count',1)) or len(set(targets))!=len(targets): raise RuleError('Invalid skill target count')
            if rule.get('adjacent_pair') and len(targets)==2:
                alive=[p for p in w.seat_order if w.players[p].alive]
                if any(p not in alive for p in targets) or (alive.index(targets[0])-alive.index(targets[1]))%len(alive) not in (1,len(alive)-1):
                    raise RuleError('Skill targets must be adjacent living seats')
            for pid in targets:
                if pid not in w.players or not w.players[pid].alive: raise RuleError('Invalid skill target')
                if rule.get('wounded') and w.players[pid].hp>=w.players[pid].max_hp: raise RuleError('Target must be wounded')
                if rule.get('other') and pid==owner: raise RuleError('Target must be another player')
                if rule.get('in_attack_range') and w.distance(owner,pid)>w.attack_range(owner):
                    raise RuleError('Target outside attack range')
                if rule.get('requires_hand') and not w.cards_in(pid,'手牌'):raise RuleError('Target needs hand cards')
                if rule.get('requires_cards') and not w.cards_in_zones(pid,rule.get('card_zones',['HAND','EQUIPMENT'])):raise RuleError('Target needs discardable cards')
                if 'hand_delta_max' in rule and abs(len(w.cards_in(owner,'手牌'))-len(w.cards_in(pid,'手牌')))>rule['hand_delta_max']:
                    raise RuleError('Target hand count difference exceeds skill limit')
                if rule.get('male'):
                    gender=w.gender_of(pid)
                    if gender is None: raise UnsupportedRule('Target gender not provided')
                    if gender!='male': raise RuleError('Target must be male')
                if rule.get('without_mark') and w.players[pid].character.marks.get(rule['without_mark'],0):
                    raise RuleError('Target already has the mark')
                if rule.get('exclude_phase_recipients') and w.usage_counter.get(
                        (owner,sid,'recipient',w.phase_state['number'],pid),0):
                    raise RuleError('Target already received this skill this phase')
        elif target is not None: raise RuleError('Skill has no target')
        scope=program.get('limit_scope','PHASE')
        key=((owner,sid,'match') if scope=='MATCH' else
             (owner,sid,'turn',w.turn_state['number']) if scope=='TURN' else
             (owner,sid,'phase',w.phase_state['number']))
        if program.get('limit_per_target'):
            # “对每名角色限一次”：次数按目标分别计。
            key=key+(tuple(target) if isinstance(target,list) else target,)
        limit=self.eval(program.get('limit'),{'world':w,'owner':owner,'skill_id':sid,'args':{}})
        if limit is not None and (type(limit) is not int or limit<1): raise RuleError('Invalid skill quota')
        if limit is not None and w.usage_counter.get(key,0)>=limit: raise RuleError('Skill quota exhausted')
        payload={'cards':cards,'skill_id':sid,'reward':reward}
        if isinstance(target,list): payload['targets']=target
        event=w._new('SKILL_ACTIVATE',owner,None if isinstance(target,list) else target,payload,skill=sid)
        w._stage(event,'PHASE_ACTIVE_WINDOW')
        w._stage(event,'SKILL_ACTIVATE')
        ctx={'world':w,'owner':owner,'event':event,'args':{'cards':cards,'target':target,'reward':reward}}
        self.effects(w,program.get('costs',[]),ctx,sid)
        if limit is not None: w.usage_counter[key]=w.usage_counter.get(key,0)+1
        sequence=program['effects']
        for i,effect in enumerate(sequence):
            before=w.pending_ids()
            self.effects(w,[effect],ctx,sid)
            dependencies=w.pending_ids()-before
            if w.resolution_stack or dependencies:
                w.pending_skills[event.event_id]={'owner':owner,'sid':sid,'remaining':sequence[i+1:],'args':ctx['args'],
                    'dependencies':list(dependencies),
                    'continue_after_owner_death':program.get('continue_after_owner_death',False)}
                event.status='SUSPENDED'
                w.event_stack.pop()
                return event.event_id
        w._stage(event,'SKILL_END'); w._end(event)
        return event.event_id

    def use_conversion(self,w,owner,skill,cards,targets=None,window_id=None,rescue_target=None,name=None):
        matches=[(sid,data) for (pid,sid),data in self.installed.items() if pid==owner and (sid==skill or data['name']==skill)]
        if len(matches)!=1: raise RuleError('Conversion skill not installed')
        sid,data=matches[0]; rule=data['program'].get('conversion')
        if not rule or not self.enabled(w,owner,sid): raise RuleError('Conversion unavailable')
        if not any(w.skill_window_available(owner,b['timing'],window_id,rescue_target) for b in data['event_branches']
                   if b['activation_type']=='TRANSFORMATION'):
            raise RuleError('Conversion cannot be used at this world timing')
        self.validate_cards(w,{'zones':rule['zones'],'min':rule.get('min_count',rule['count']),
            'max':rule['count'],'categories':rule.get('categories'),'names':rule.get('names')},
            cards,{'owner':owner})
        if rule.get('outside_turn') and w.turn_state['actor']==owner:
            raise RuleError('Skill only usable outside owner turn')
        if rule.get('active_phase') and (w.turn_state['actor']!=owner or w.phase_state['phase']!='PLAY' or window_id or rescue_target):
            raise RuleError('Conversion only usable in owner play phase')
        if rule.get('color') and any(w.effective(uid,'color',owner)!=rule['color'] for uid in cards):
            raise RuleError('Wrong conversion material color')
        if rule.get('suit') and any(w.effective(uid,'suit',owner)!=rule['suit'] for uid in cards):
            raise RuleError('Wrong conversion material suit')
        if rule.get('suit_match') and len({w.effective(uid,'suit',owner) for uid in cards})!=1:
            raise RuleError('Conversion materials must share one suit')
        if rule.get('color_match') and len({w.effective(uid,'color',owner) for uid in cards})!=1:
            raise RuleError('Conversion materials must share one color')
        outputs=rule['outputs']
        tier_awake=bool(rule.get('awakened_when') and self.eval(
            rule['awakened_when'],
            {'world':w,'owner':owner,'skill_id':sid,'args':{},'event':None}))
        if tier_awake and rule.get('tier_outputs'):
            # 觉醒后的转化：可选输出由当前回合已用牌名动态决定。
            available=self.eval(rule['tier_outputs'],
                {'world':w,'owner':owner,'skill_id':sid,'args':{},'event':None}) or []
            if name not in available:
                raise RuleError('Conversion output unavailable this turn')
            outputs=list(available)
        elif rule.get('history'):
            from .history_conversion_mechanisms import validate_and_charge
            validate_and_charge(w,owner,sid,rule,cards,name,window_id)
        else:
            if rule.get('color_outputs'):
                expected=rule['color_outputs'].get(w.effective(cards[0],'color',owner))
            elif rule.get('suit_map'):
                expected=rule['suit_map'].get(w.effective(cards[0],'suit',owner))
            elif rule.get('name_map'):
                expected=rule['name_map'].get(w.effective(cards[0],'name',owner))
            else:
                expected=outputs[0]
            if expected is None:raise RuleError('Conversion material attribute has no declared output')
            if name is not None and name!=expected:raise RuleError('Unexpected conversion output')
            name=expected
        if name not in outputs: raise RuleError('Wrong conversion material name')
        key=(owner,sid,'phase',w.phase_state['number'])
        if rule.get('phase_limit') and w.usage_counter.get(key,0)>=rule['phase_limit']:
            raise RuleError('Conversion phase quota exhausted')
        if rule.get('conversion_enabled_when') and not self.eval(
                rule['conversion_enabled_when'],
                {'world':w,'owner':owner,'skill_id':sid,'event':None,'args':{}}):
            raise RuleError('Conversion requires its declared turn state')
        from .ji_runtime_extensions import prepare_conversion
        prepare_conversion(self,w,owner,sid,data['program'],cards,name)
        virtual=w.transformed_card(owner,name,cards,rule['attribute_policy'],context='response' if window_id else 'use')
        if rule.get('category_from_card'):
            from .card_models import rule_for
            output_category=rule_for(name)['category']
        elif rule.get('history'):
            from .card_models import rule_for
            output_category=rule_for(name)['category']
        else:output_category=rule.get('category','基本牌')
        virtual.update(category=output_category,source_skill=sid,rank_verification='pending',
            allowed_material_zones=rule['zones'],distance_unlimited=rule.get('distance_unlimited',False))
        if rule.get('count_bonus') and len(cards)==rule['count']:
            # “若你以此法使用了两张红色牌，则此牌回复值或伤害值+1”：按整份材料数生效。
            virtual.update(rule['count_bonus'])
        bonus_by_color=(rule.get('count_bonus_by_color') or {}).get(
            w.effective(cards[0],'color',owner))
        if bonus_by_color and len(cards)==rule['count']:
            virtual.update(bonus_by_color)
        exempt=bool(rule.get('quota_exempt') and not window_id and name in ('杀','火杀','雷杀'))
        if exempt:
            # “以此法使用的【杀】不计入次数且无次数限制”：走通用豁免通道，只作用于本次转化牌。
            w.grant_rule_charge(owner,'card_count_exempt',1)
            w.grant_rule_charge(owner,'slash_limit_unlimited',1)
        try:
            if window_id:
                result=w.respond(window_id,virtual)
            elif rescue_target:
                result=w.rescue(owner,rescue_target,virtual)
            else:
                result=w.use_card(owner,virtual,list(targets or []))
        except Exception:
            if exempt:
                w.clear_rule_charge(owner,'card_count_exempt')
                w.clear_rule_charge(owner,'slash_limit_unlimited')
            raise
        if rule.get('phase_limit'): w.usage_counter[key]=w.usage_counter.get(key,0)+1
        if rule.get('track_used') and tier_awake:
            state=w.players[owner].character.skill_state.setdefault(sid,{})
            if state.get('turn')!=w.turn_state['number']:
                state['turn']=w.turn_state['number'];state['used']=[]
            state['used'].append(name)
        return result

    def resume(self,w,event_id):
        if event_id not in w.pending_skills or not w.continuation_ready(w.pending_skills[event_id]): raise RuleError('Skill cannot resume')
        pending=w.pending_skills.pop(event_id)
        event=next(e for e in w.events if e.event_id==event_id)
        if not any(e is event for e in w.event_stack):
            w.event_stack.append(event)
        if (w.players[pending['owner']].alive or pending.get('continue_after_owner_death')) and not w.match_state['ended']:
            context=next(e for e in w.events if e.event_id==pending.get('context_event_id',event_id))
            ctx={'world':w,'event':context,'owner':pending['owner'],'args':pending['args']}
            for i,effect in enumerate(pending['remaining']):
                before=w.pending_ids()
                self.effects(w,[effect],ctx,pending['sid'])
                dependencies=w.pending_ids()-before
                if w.resolution_stack or dependencies:
                    pending.update(remaining=pending['remaining'][i+1:],dependencies=list(dependencies))
                    w.pending_skills[event_id]=pending;event.status='SUSPENDED';w.event_stack.pop();return
        w._stage(event,'SKILL_END'); w._end(event)

        ctx=dict(ctx,skill_id=sid)
        for effect in effects:
            op=effect['op']
            val=lambda field: self.eval(effect[field],ctx)
            if op=='SWAP_SEATS': w.swap_seats(*val('players'),skill=sid)
            elif op=='SKIP_PHASE': w.skip_phase(val('player'),effect['phase'],skill=sid)
            elif op=='SKIP_CURRENT_PHASE': w.skip_current_phase(val('player'),skill=sid)
            elif op=='TURN_OVER': w.turn_over(val('player'),skill=sid)
            elif op=='DRAW': w.draw(val('player'),val('count'))
            elif op=='RESOURCE_ADD':
                from .advanced_mechanisms import resource_add
                resource_add(w,val('player'),effect['resource'],val('value'),sid)
            elif op=='RESOURCE_MODE_RESOLVE':
                from .resource_rhythm_mechanisms import resolve_mode
                resolve_mode(self,w,ctx,sid,effect)
            elif op in ('DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE','USE_DECLARED_VIRTUAL_CARD'):
                from .response_suppression_mechanisms import discard_or_suppress,use_virtual
                (discard_or_suppress if op=='DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE' else use_virtual)(w,ctx,sid,effect)
            elif op in ('REVEAL_ONE_THEN_OFFER_OR_SLASH','PAY_ESCALATING_DISCARD','DISCARD_TARGET_THEN_COMPARE_RANKS'):
                from .offer_discard_mechanisms import offer,pay,discard_target
                {'REVEAL_ONE_THEN_OFFER_OR_SLASH':offer,'PAY_ESCALATING_DISCARD':pay,'DISCARD_TARGET_THEN_COMPARE_RANKS':discard_target}[op](w,ctx,sid)
            elif op=='RANDOM_GAIN_SELECTED_RANK':
                from .history_conversion_mechanisms import gain_rank
                gain_rank(w,ctx,sid)
            elif op=='RHYTHM_TRANSFER':
                from .resource_rhythm_mechanisms import transfer
                transfer(self,w,ctx,sid)
            elif op=='FLIP_RHYTHM_RESET_QUOTA':
                from .resource_rhythm_mechanisms import flip
                flip(w,ctx,sid,effect)
            elif op=='RESERVE_NEXT_DAMAGE_BONUS':
                from .advanced_mechanisms import reserve_next_bonus
                reserve_next_bonus(w,ctx,sid,effect['mark'])
            elif op=='REVEAL_HANDS_THEN_CONTROL':
                from .advanced_mechanisms import reveal_control
                reveal_control(self,w,ctx,sid)
            elif op=='DISCARD_ONE_EACH':
                from .advanced_mechanisms import discard_one_each
                discard_one_each(w,ctx,sid,effect)
            elif op=='OPTIONAL_SAME_COLOR_DAMAGE':
                from .advanced_mechanisms import optional_same_color
                optional_same_color(w,ctx,sid,effect)
            elif op=='DAMAGE_SELECTED_AT':
                from .advanced_mechanisms import damage_selected
                damage_selected(w,ctx,sid,effect)
            elif op=='FIND_GAIN':
                # A hidden deck search has no player choice and exposes only
                # the gained cards. Exhausted matches give fewer cards.
                if effect['selection']!='FIRST_IN_ZONE_ORDER' or effect['zones']!=['DRAW_PILE']:
                    raise UnsupportedRule('Unsupported hidden search selection')
                names=effect['selector']['names']
                selected=[uid for uid in w.zones[('DRAW_PILE',None,None)]
                          if w.cards[uid].printed_name in names][:val('count')]
                if selected:w.move_cards(selected,'HAND',val('player'),reason='skill_gain',actor=ctx['owner'],source_skill=sid)
            elif op=='DISCARD_FIELD_FOR_VIRTUAL':
                from .active_mechanisms import discard_for_virtual
                discard_for_virtual(self,w,ctx,sid)
            elif op=='AFTER_VIRTUAL_TARGET_BONUS':
                from .active_mechanisms import after_virtual
                after_virtual(self,w,ctx,sid)
            elif op=='SIMULTANEOUS_REVEAL_UNTIL_CATEGORY_MATCH':
                from .active_mechanisms import reveal_until_match
                reveal_until_match(self,w,ctx,sid,effect)
            elif op=='DRAW_REVEAL_TRANSFER':
                target=val('target')
                if target==ctx['owner'] or target not in w.players or not w.players[target].alive:
                    raise RuleError('Transfer requires another living recipient')
                drawn=w.draw(ctx['owner'],effect['draw_count'])
                if len(drawn)!=effect['draw_count']: raise RuleError('Required new card could not be drawn')
                w._stage(ctx['event'],'CHOICE_WINDOW_OPEN')
                owner_choices=w._skill_choices.get(ctx['owner']+':'+sid,[])
                if not owner_choices:
                    raise SkillChoiceRequired(ctx['owner'],sid,ctx['event'],
                        {'type':'reveal_with_drawn','skill_owner':ctx['owner'],'count':effect['reveal_count'],
                         'required':drawn if effect.get('include_drawn') else [],
                         'candidates':w.cards_in(ctx['owner'],'手牌')},world=w)
                answer=owner_choices.pop(0)
                cards=answer.get('cards',[]) if isinstance(answer,dict) else []
                self.validate_cards(w,{'zones':['HAND'],'min':effect['reveal_count'],
                    'max':effect['reveal_count']},cards,ctx)
                if effect.get('include_drawn') and not set(drawn)<=set(cards):
                    raise RuleError('Revealed cards must include the newly drawn UID')
                w._stage(ctx['event'],'CHOICE_WINDOW_CLOSE')
                reveal=w._new('CARD_REVEAL',source=ctx['owner'],target=target,
                    payload={'cards':cards,'visible_to':list(w.players),'hand_owner':ctx['owner']},skill=sid)
                w._stage(reveal,'CARD_REVEALED');w._end(reveal)
                target_choices=w._skill_choices.get(target+':'+sid,[])
                w._stage(ctx['event'],'CHOICE_WINDOW_OPEN')
                if not target_choices:
                    raise SkillChoiceRequired(target,sid,ctx['event'],
                        {'type':'choose_revealed_card','skill_owner':ctx['owner'],'candidates':cards},world=w)
                chosen=target_choices.pop(0)
                if not isinstance(chosen,str) or chosen not in cards:
                    raise RuleError('Recipient must choose one of the revealed UIDs')
                w._stage(ctx['event'],'CHOICE_WINDOW_CLOSE')
                w.move_cards([chosen],'HAND',target,reason='skill_gain',actor=target)
                if chosen not in drawn: w.lose_hp(target,effect['old_card_lose_hp'],source=ctx['owner'])
            elif op=='DAMAGE': w.damage(val('source'),val('target'),amount=val('amount'),nature=effect.get('nature','NORMAL'),skill=sid)
            elif op=='RECOVER': w.recover(val('target'),val('amount'),source=ctx['owner'])
            elif op=='LOSE_HP': w.lose_hp(val('target'),val('amount'),source=ctx['owner'])
            elif op=='DISCARD_SELECTED': w.move_cards(ctx['args']['cards'],'DISCARD_PILE',reason='discard',actor=ctx['owner'])
            elif op=='GAIN_SELECTED': w.move_cards(ctx['args']['cards'],'HAND',val('player'),reason='skill_gain',actor=ctx['owner'])
            elif op=='TRANSFER_SELECTED':
                w.move_cards(ctx['args']['cards'],'HAND',val('player'),reason='give',actor=ctx['owner'],source_skill=sid,skill_event=ctx['event'].event_id)
                if ctx['args'].get('reward') is not None and not ctx['event'].payload.get('reward_available'):
                    raise RuleError('Reward only at cumulative second card')
            elif op=='COUNTER_ADD':
                if effect['scope']!='PHASE': raise UnsupportedRule('Counter scope needs an implemented world scope')
                key=(ctx['owner'],sid,effect['counter'].lower(),w.phase_state['number'])
                old=w.usage_counter.get(key,0); new=old+val('value'); w.usage_counter[key]=new
                changed=w._new('COUNTER',ctx['owner'],payload={'counter':effect['counter'],'scope':effect['scope'],'old':old,'new':new,
                    'skill_event':ctx['event'].payload.get('skill_event')},skill=sid)
                w._stage(changed,'COUNTER_CHANGED'); w._end(changed)
            elif op=='OPEN_VIRTUAL_CARD_CHOICE':
                root=next(e for e in w.events if e.event_id==ctx['event'].payload['skill_event'])
                root.payload['reward_available']=True
                reward=root.payload.get('reward')
                choice=w._new('CHOICE_WINDOW',ctx['owner'],payload={'kind':'VIRTUAL_BASIC_CARD','cards':effect['allowed_names']},skill=sid)
                w._stage(choice,'CHOICE_WINDOW_OPEN')
                if reward is None and getattr(w,'_agent_interactive',False):
                    answers=w._skill_choices.get(ctx['owner']+':'+sid,[])
                    if not answers:
                        raise SkillChoiceRequired(ctx['owner'],sid,choice,
                            {'type':'virtual_basic_card','allowed_names':effect['allowed_names']},world=w)
                    answer=answers.pop(0)
                    reward=answer if answer is not False else None
                if reward is not None:
                    if not isinstance(reward,dict) or reward.get('name') not in effect['allowed_names']: raise RuleError('Invalid virtual basic-card reward')
                    virtual=w.virtual_card(reward['name'],[])
                    virtual.update(category='基本牌',source_skill=sid,rank_verification='pending')
                    w.use_card(ctx['owner'],virtual,reward.get('targets',[]))
                choice.payload['result']=reward if reward is not None else 'PASS'
                w._stage(choice,'CHOICE_WINDOW_CLOSE'); w._end(choice)
            elif op=='ALLOCATE_TOP':
                cards=w.take_top_cards(effect['count'])
                count=len(cards)
                recipients=ctx['args'].get('allocation')
                if recipients is None:
                    choices=w._skill_choices.get(ctx['owner']+':'+sid,[])
                    if not choices: raise SkillChoiceRequired(ctx['owner'],sid,ctx['event'],
                        {'type':'allocate_viewed_cards','cards':cards,'recipients':[pid for pid,p in w.players.items() if p.alive]},world=w)
                    recipients=choices.pop(0)
                if not isinstance(recipients,list) or len(recipients)!=count or any(pid not in w.players or not w.players[pid].alive for pid in recipients):
                    raise RuleError('Supply one living recipient for each viewed top card')
                reveal=w._new('PRIVATE_VIEW',source=ctx['owner'],payload={'cards':cards,'visible_to':[ctx['owner']]},skill=sid)
                w._stage(reveal,'PRIVATE_VIEW')
                for uid,pid in zip(cards,recipients): w.move_cards([uid],'HAND',pid,reason='skill_allocate',actor=ctx['owner'])
                w._end(reveal)
            elif op=='TARGET_SUIT_RANDOM_HAND':
                target=ctx['args']['target']
                choices=w._skill_choices.get(target+':'+sid,[])
                if not choices: raise SkillChoiceRequired(target,sid,ctx['event'],{'type':'choose_suit','skill_owner':ctx['owner']},world=w)
                suit=choices.pop(0)
                if suit not in ('spade','heart','club','diamond'): raise RuleError('Target must choose a suit')
                uid=w.rng.choice(w.cards_in(ctx['owner'],'手牌'))
                actual=w.effective(uid,'suit',ctx['owner'])
                ctx['event'].payload.update(target_suit_choice=suit,random_card=uid,actual_suit=actual)
                w.move_cards([uid],'HAND',target,reason='skill_gain',actor=target)
                if actual!=suit: w.damage(ctx['owner'],target,amount=1,skill=sid)
            elif op=='TRANSFER_DAMAGE_TO_CHOSEN_OTHER':
                target=ctx['args'].get('target')
                if target not in w.players or not w.players[target].alive or target==ctx['owner']:
                    raise RuleError('Damage transfer requires another living target')
                parent=ctx['event']
                transfer=w._new('DAMAGE_TRANSFER',ctx['owner'],target,{'damage_event':parent.event_id,'old_target':parent.target},skill=sid)
                parent.target=target
                parent.payload.setdefault('transfer_history',[]).append({'from':ctx['owner'],'to':target,'skill':sid})
                w._stage(transfer,'DAMAGE_TRANSFERRED'); w._end(transfer)
            elif op=='POST_DAMAGE_LOST_HP_DRAW': ctx['event'].payload.setdefault('post_damage_draws',[]).append(ctx['event'].target)
            elif op=='GAIN_DAMAGE_SUBCARDS':
                event=ctx['event']; name=self.eval(expr('DAMAGE_CARD_NAME'),ctx)
                cards=[uid for uid in event.payload['subcards'] if w.locate(uid)[0] in ('PROCESSING','DISCARD_PILE','TABLE')]
                w.move_cards(cards,'HAND',ctx['owner'],reason='skill_gain',actor=ctx['owner'])
                w.usage_counter[(ctx['owner'],'奸雄',name,'phase',w.phase_state['number'])]=1
            elif op in ('REPLACE_JUDGMENT_WITH_PLAYED_HAND','REPLACE_JUDGMENT_WITH_PLAYED_CARD'):
                w.replace_judgment_card(ctx['event'],ctx['owner'],ctx['args']['cards'][0],
                                       old_destination=effect.get('old_destination','DISCARD_PILE'),skill=sid)
            elif op=='SOURCE_DISCARD_TWO_OR_DAMAGE':
                source=ctx['event'].source
                if source not in w.players or not w.players[source].alive: continue
                choices=w._skill_choices.get(source+':'+sid,[])
                if not choices: raise SkillChoiceRequired(source,sid,ctx['event'],{'type':'discard_two_or_take_damage',
                    'can_discard_two':len(w.cards_in(source,'手牌'))>=2},world=w)
                answer=choices.pop(0)
                if answer=='damage': w.damage(ctx['owner'],source,amount=1,skill=sid)
                elif isinstance(answer,dict) and answer.get('operation')=='discard':
                    cards=answer.get('cards',[])
                    self.validate_cards(w,{'zones':['HAND'],'min':2,'max':2,'owner':source},cards,ctx)
                    w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=source)
                else: raise RuleError('Ganglie source must explicitly choose damage or two hand-card discard')
            elif op=='GAIN_ALL_HAND':
                target=val('target')
                if target not in w.players or not w.players[target].alive:
                    raise RuleError('Invalid all-hand target')
                receiver=val('player') if 'player' in effect else ctx['owner']
                uids=list(w.cards_in(target,'手牌'))
                if uids:
                    w.move_cards(uids,'HAND',receiver,reason='skill_gain',actor=ctx['owner'],source_skill=sid)
                ctx['args']['gained_all_hand']=len(uids)
                if ctx.get('event') is not None:
                    ctx['event'].payload['gained_all_hand']=len(uids)
            elif op=='MODIFIER':
                args={k:self.eval(v,ctx) for k,v in effect.items() if k!='op'}
                w.add_modifier(**args,source_skill=sid)
            elif op in ('SET_MARK','ADD_MARK'):
                if effect.get('scope')!='TURN': raise UnsupportedRule('Only TURN-scoped marks are implemented')
                player=val('player') if 'player' in effect else ctx['owner']
                value=val('value')
                if op=='ADD_MARK': value+=w.read_mark(player,sid,effect['mark'])
                w.write_mark(player,sid,effect['mark'],value)
            elif op=='EVENT_ADD': ctx['event'].payload[effect['field']]+=val('value')
            elif op=='EVENT_SET': ctx['event'].payload[effect['field']]=val('value')
            elif op=='TARGET_FLAG': ctx['event'].payload[effect['field']]=val('value')
            elif op=='GAIN_JUDGMENT':
                uid=ctx['event'].payload['card']
                if w.locate(uid)[0]=='PROCESSING': w.move_cards([uid],'HAND',val('player'),reason='skill_gain',actor=ctx['owner'])
            elif op=='GAIN_LAST_JUDGMENT':
                uid=ctx['judgment']['card']
                if w.locate(uid)[0]=='PROCESSING': w.move_cards([uid],'HAND',val('player'),reason='skill_gain',actor=ctx['owner'])
            elif op in ('JUDGE_BRANCH','JUDGE_WHILE'):
                for _ in range(len(w.cards)+1):
                    conditions=[b['condition'] for b in effect['branches']] if op=='JUDGE_BRANCH' else [effect['condition']]
                    ctx['judgment']=w.judge(self.eval(effect.get('player',OWNER),ctx),retain=True,
                        purpose={'kind':'SKILL','source_skill':sid,'source_player':ctx['owner'],'conditions':conditions})
                    if op=='JUDGE_BRANCH':
                        for branch in effect['branches']:
                            if self.eval(branch['condition'],ctx): self.effects(w,branch['effects'],ctx,sid)
                    else:
                        success=self.eval(effect['condition'],ctx)
                        if success: self.effects(w,effect['success'],ctx,sid)
                    uid=ctx['judgment']['card']
                    if w.locate(uid)[0]=='PROCESSING': w.move_cards([uid],'DISCARD_PILE',reason='judgment_cleanup')
                    if op=='JUDGE_BRANCH' or not success: break
                    choices=w._skill_choices.get(ctx['owner']+':'+sid,[])
                    if not choices: raise SkillChoiceRequired(ctx['owner'],sid,ctx['event'],{'type':'continue_judgment','last_result':dict(ctx['judgment'])},world=w)
                    again=choices.pop(0)
                    if again not in (True,False): raise RuleError('Judgment continuation choice must be boolean')
                    ctx['event'].payload.setdefault('repeat_choices',[]).append(again)
                    if not again: break
                else: raise UnsupportedRule('Judgment repeat exceeds engine limit')
            elif op=='REDIRECT_TO_CHOSEN_IN_OWNER_RANGE':
                target=ctx['args'].get('target'); e=ctx['event']
                if target not in w.players or not w.players[target].alive or target in (ctx['owner'],e.source):
                    raise RuleError('Invalid redirected slash target')
                if w.distance(ctx['owner'],target)>w.attack_range(ctx['owner']): raise RuleError('Redirected target outside owner range after cost')
                e.target=target
            elif op=='REDIRECT_TO_OWNER':
                e=ctx['event']
                if w.distance(e.target,ctx['owner'])>w.attack_range(e.target): raise RuleError('Tongji recipient outside giver range after cost')
                e.target=ctx['owner']
            elif op=='IF':
                self.effects(w,effect['then'] if self.eval(effect['condition'],ctx) else effect.get('else',[]),ctx,sid)
            else:
                from .ji_runtime_extensions import effect as extension_effect
                if not extension_effect(op,self,w,ctx,sid,effect):raise UnsupportedRule(f'Unknown rule primitive: {op}')

    def eval_repeat(self,value,ctx):
        """Counted continuation: a list is iterated per element and repeats the value."""
        if isinstance(value,list):
            for item in value:
                repeated=self.eval_repeat(item,ctx)
                if repeated:return repeated
            return 0
        if isinstance(value,dict) and value.get('op')=='FOREACH':
            count=self.eval(value['count'],ctx)
            if not isinstance(count,(int,float)) or count<0: raise RuleError('FOREACH count must be nonnegative')
            if int(count)!=count: raise RuleError('FOREACH count must be an integer')
            repeated=0
            for index in range(int(count)):
                self.effects(ctx['world'],value['effects'],{**ctx,'args':{**ctx['args'],'index':index}},ctx['skill_id'])
                repeated+=self.eval(value.get('repeat',0),ctx)
            return repeated
        return self.eval(value,ctx)

    def validate_cards(self,w,rule,cards,ctx):
        owner=self.eval(rule.get('owner',OWNER),ctx)
        from .active_mechanisms import material_pool
        candidates=material_pool(w,owner,rule)
        maximum=len(candidates) if rule['max']=='AVAILABLE' else rule['max']
        if len(cards)!=len(set(cards)) or not rule['min']<=len(cards)<=maximum:
            raise RuleError('Invalid skill cost count')
        if any(uid not in candidates for uid in cards):
            raise RuleError('Invalid skill card zone/owner')
        if rule.get('suit') and any(w.effective(uid,'suit',owner)!=rule['suit'] for uid in cards):
            raise RuleError('Wrong skill cost suit')
        if rule.get('color') and any(w.effective(uid,'color',owner)!=rule['color'] for uid in cards):
            raise RuleError('Wrong skill cost color')
        if rule.get('same_color') and len({w.effective(uid,'color',owner) for uid in cards})>1:
            raise RuleError('Skill cost cards must share one color')
        if rule.get('categories') and any(w.effective(uid,'category',owner) not in rule['categories'] for uid in cards):
            raise RuleError('Wrong skill material category')
        if rule.get('names') and any(w.effective(uid,'name',owner) not in rule['names'] for uid in cards):
            raise RuleError('Wrong skill material name')

    def activate(self,w,owner,skill,cards=None,target=None,reward=None):
        matches=[(sid,data) for (pid,sid),data in self.installed.items() if pid==owner and (sid==skill or data['name']==skill)]
        if len(matches)!=1: raise RuleError('Skill not installed')
        sid,data=matches[0]; program=data['program']
        if not program.get('active') or not self.enabled(w,owner,sid): raise RuleError('Skill cannot be activated')
        if not any(w.skill_window_available(owner,b['timing']) for b in data['event_branches']
                   if b['activation_type'] in ('ACTIVE','LIMITED')): raise RuleError('No legal skill timing window')
        if w.turn_state['actor']!=owner or w.phase_state['phase']!='PLAY' or w.resolution_stack or w.pending_uses or w.pending_skills or w.pending_draws or w.pending_chains:
            raise RuleError('Active skill requires unblocked owner play phase')
        cards=list(cards or [])
        rule=program.get('cards')
        if rule:
            self.validate_cards(w,rule,cards,{'owner':owner,'world':w,'args':{}})
        elif cards and not program.get('escalating_discard'): raise RuleError('Skill has no card cost')
        if program.get('requires_hand') and not w.cards_in(owner,'手牌'):
            raise RuleError('Skill requires hand cards')
        if program.get('condition') and not self.eval(program['condition'],{'world':w,'owner':owner,'skill_id':sid,'args':{}}):
            raise RuleError('Skill condition not satisfied')
        if 'target' in program:
            rule=program['target']
            targets=target if (rule.get('count') or 'min' in rule) and isinstance(target,list) else [target]
            if not rule.get('min',rule.get('count',1))<=len(targets)<=rule.get('max',rule.get('count',1)) or len(set(targets))!=len(targets): raise RuleError('Invalid skill target count')
            if rule.get('adjacent_pair') and len(targets)==2:
                alive=[p for p in w.seat_order if w.players[p].alive]
                if any(p not in alive for p in targets) or (alive.index(targets[0])-alive.index(targets[1]))%len(alive) not in (1,len(alive)-1):
                    raise RuleError('Skill targets must be adjacent living seats')
            for pid in targets:
                if pid not in w.players or not w.players[pid].alive: raise RuleError('Invalid skill target')
                if rule.get('wounded') and w.players[pid].hp>=w.players[pid].max_hp: raise RuleError('Target must be wounded')
                if rule.get('other') and pid==owner: raise RuleError('Target must be another player')
                if rule.get('in_attack_range') and w.distance(owner,pid)>w.attack_range(owner):
                    raise RuleError('Target outside attack range')
                if rule.get('requires_hand') and not w.cards_in(pid,'手牌'):raise RuleError('Target needs hand cards')
                if rule.get('requires_cards') and not w.cards_in_zones(pid,rule.get('card_zones',['HAND','EQUIPMENT'])):raise RuleError('Target needs discardable cards')
                if 'hand_delta_max' in rule and abs(len(w.cards_in(owner,'手牌'))-len(w.cards_in(pid,'手牌')))>rule['hand_delta_max']:
                    raise RuleError('Target hand count difference exceeds skill limit')
                if rule.get('male'):
                    gender=w.gender_of(pid)
                    if gender is None: raise UnsupportedRule('Target gender not provided')
                    if gender!='male': raise RuleError('Target must be male')
                if rule.get('without_mark') and w.players[pid].character.marks.get(rule['without_mark'],0):
                    raise RuleError('Target already has the mark')
                if rule.get('exclude_phase_recipients') and w.usage_counter.get(
                        (owner,sid,'recipient',w.phase_state['number'],pid),0):
                    raise RuleError('Target already received this skill this phase')
        elif target is not None: raise RuleError('Skill has no target')
        scope=program.get('limit_scope','PHASE')
        key=((owner,sid,'match') if scope=='MATCH' else
             (owner,sid,'turn',w.turn_state['number']) if scope=='TURN' else
             (owner,sid,'phase',w.phase_state['number']))
        if program.get('limit_per_target'):
            # “对每名角色限一次”：次数按目标分别计。
            key=key+(tuple(target) if isinstance(target,list) else target,)
        limit=self.eval(program.get('limit'),{'world':w,'owner':owner,'skill_id':sid,'args':{}})
        if limit is not None and (type(limit) is not int or limit<1): raise RuleError('Invalid skill quota')
        if limit is not None and w.usage_counter.get(key,0)>=limit: raise RuleError('Skill quota exhausted')
        payload={'cards':cards,'skill_id':sid,'reward':reward}
        if isinstance(target,list): payload['targets']=target
        event=w._new('SKILL_ACTIVATE',owner,None if isinstance(target,list) else target,payload,skill=sid)
        w._stage(event,'PHASE_ACTIVE_WINDOW')
        w._stage(event,'SKILL_ACTIVATE')
        ctx={'world':w,'owner':owner,'event':event,'args':{'cards':cards,'target':target,'reward':reward}}
        self.effects(w,program.get('costs',[]),ctx,sid)
        if limit is not None: w.usage_counter[key]=w.usage_counter.get(key,0)+1
        sequence=program['effects']
        for i,effect in enumerate(sequence):
            before=w.pending_ids()
            self.effects(w,[effect],ctx,sid)
            dependencies=w.pending_ids()-before
            if w.resolution_stack or dependencies:
                w.pending_skills[event.event_id]={'owner':owner,'sid':sid,'remaining':sequence[i+1:],'args':ctx['args'],
                    'dependencies':list(dependencies),
                    'continue_after_owner_death':program.get('continue_after_owner_death',False)}
                event.status='SUSPENDED'
                w.event_stack.pop()
                return event.event_id
        w._stage(event,'SKILL_END'); w._end(event)
        return event.event_id

    def use_conversion(self,w,owner,skill,cards,targets=None,window_id=None,rescue_target=None,name=None):
        matches=[(sid,data) for (pid,sid),data in self.installed.items() if pid==owner and (sid==skill or data['name']==skill)]
        if len(matches)!=1: raise RuleError('Conversion skill not installed')
        sid,data=matches[0]; rule=data['program'].get('conversion')
        if not rule or not self.enabled(w,owner,sid): raise RuleError('Conversion unavailable')
        if not any(w.skill_window_available(owner,b['timing'],window_id,rescue_target) for b in data['event_branches']
                   if b['activation_type']=='TRANSFORMATION'):
            raise RuleError('Conversion cannot be used at this world timing')
        self.validate_cards(w,{'zones':rule['zones'],'min':rule.get('min_count',rule['count']),
            'max':rule['count'],'categories':rule.get('categories'),'names':rule.get('names')},
            cards,{'owner':owner})
        if rule.get('outside_turn') and w.turn_state['actor']==owner:
            raise RuleError('Skill only usable outside owner turn')
        if rule.get('active_phase') and (w.turn_state['actor']!=owner or w.phase_state['phase']!='PLAY' or window_id or rescue_target):
            raise RuleError('Conversion only usable in owner play phase')
        if rule.get('color') and any(w.effective(uid,'color',owner)!=rule['color'] for uid in cards):
            raise RuleError('Wrong conversion material color')
        if rule.get('suit') and any(w.effective(uid,'suit',owner)!=rule['suit'] for uid in cards):
            raise RuleError('Wrong conversion material suit')
        if rule.get('suit_match') and len({w.effective(uid,'suit',owner) for uid in cards})!=1:
            raise RuleError('Conversion materials must share one suit')
        if rule.get('color_match') and len({w.effective(uid,'color',owner) for uid in cards})!=1:
            raise RuleError('Conversion materials must share one color')
        outputs=rule['outputs']
        tier_awake=bool(rule.get('awakened_when') and self.eval(
            rule['awakened_when'],
            {'world':w,'owner':owner,'skill_id':sid,'args':{},'event':None}))
        if tier_awake and rule.get('tier_outputs'):
            # 觉醒后的转化：可选输出由当前回合已用牌名动态决定。
            available=self.eval(rule['tier_outputs'],
                {'world':w,'owner':owner,'skill_id':sid,'args':{},'event':None}) or []
            if name not in available:
                raise RuleError('Conversion output unavailable this turn')
            outputs=list(available)
        elif rule.get('history'):
            from .history_conversion_mechanisms import validate_and_charge
            validate_and_charge(w,owner,sid,rule,cards,name,window_id)
        else:
            if rule.get('color_outputs'):
                expected=rule['color_outputs'].get(w.effective(cards[0],'color',owner))
            elif rule.get('suit_map'):
                expected=rule['suit_map'].get(w.effective(cards[0],'suit',owner))
            elif rule.get('name_map'):
                expected=rule['name_map'].get(w.effective(cards[0],'name',owner))
            else:
                expected=outputs[0]
            if expected is None:raise RuleError('Conversion material attribute has no declared output')
            if name is not None and name!=expected:raise RuleError('Unexpected conversion output')
            name=expected
        if name not in outputs: raise RuleError('Wrong conversion material name')
        key=(owner,sid,'phase',w.phase_state['number'])
        if rule.get('phase_limit') and w.usage_counter.get(key,0)>=rule['phase_limit']:
            raise RuleError('Conversion phase quota exhausted')
        if rule.get('conversion_enabled_when') and not self.eval(
                rule['conversion_enabled_when'],
                {'world':w,'owner':owner,'skill_id':sid,'event':None,'args':{}}):
            raise RuleError('Conversion requires its declared turn state')
        from .ji_runtime_extensions import prepare_conversion
        prepare_conversion(self,w,owner,sid,data['program'],cards,name)
        virtual=w.transformed_card(owner,name,cards,rule['attribute_policy'],context='response' if window_id else 'use')
        if rule.get('category_from_card'):
            from .card_models import rule_for
            output_category=rule_for(name)['category']
        elif rule.get('history'):
            from .card_models import rule_for
            output_category=rule_for(name)['category']
        else:output_category=rule.get('category','基本牌')
        virtual.update(category=output_category,source_skill=sid,rank_verification='pending',
            allowed_material_zones=rule['zones'],distance_unlimited=rule.get('distance_unlimited',False))
        if rule.get('count_bonus') and len(cards)==rule['count']:
            # “若你以此法使用了两张红色牌，则此牌回复值或伤害值+1”：按整份材料数生效。
            virtual.update(rule['count_bonus'])
        bonus_by_color=(rule.get('count_bonus_by_color') or {}).get(
            w.effective(cards[0],'color',owner))
        if bonus_by_color and len(cards)==rule['count']:
            virtual.update(bonus_by_color)
        exempt=bool(rule.get('quota_exempt') and not window_id and name in ('杀','火杀','雷杀'))
        if exempt:
            # “以此法使用的【杀】不计入次数且无次数限制”：走通用豁免通道，只作用于本次转化牌。
            w.grant_rule_charge(owner,'card_count_exempt',1)
            w.grant_rule_charge(owner,'slash_limit_unlimited',1)
        try:
            if window_id:
                result=w.respond(window_id,virtual)
            elif rescue_target:
                result=w.rescue(owner,rescue_target,virtual)
            else:
                result=w.use_card(owner,virtual,list(targets or []))
        except Exception:
            if exempt:
                w.clear_rule_charge(owner,'card_count_exempt')
                w.clear_rule_charge(owner,'slash_limit_unlimited')
            raise
        if rule.get('phase_limit'): w.usage_counter[key]=w.usage_counter.get(key,0)+1
        if rule.get('track_used') and tier_awake:
            state=w.players[owner].character.skill_state.setdefault(sid,{})
            if state.get('turn')!=w.turn_state['number']:
                state['turn']=w.turn_state['number'];state['used']=[]
            state['used'].append(name)
        return result

    def resume(self,w,event_id):
        if event_id not in w.pending_skills or not w.continuation_ready(w.pending_skills[event_id]): raise RuleError('Skill cannot resume')
        pending=w.pending_skills.pop(event_id)
        event=next(e for e in w.events if e.event_id==event_id)
        w.event_stack.append(event)
        if (w.players[pending['owner']].alive or pending.get('continue_after_owner_death')) and not w.match_state['ended']:
            context=next(e for e in w.events if e.event_id==pending.get('context_event_id',event_id))
            ctx={'world':w,'event':context,'owner':pending['owner'],'args':pending['args']}
            for i,effect in enumerate(pending['remaining']):
                before=w.pending_ids()
                self.effects(w,[effect],ctx,pending['sid'])
                dependencies=w.pending_ids()-before
                if w.resolution_stack or dependencies:
                    pending.update(remaining=pending['remaining'][i+1:],dependencies=list(dependencies))
                    w.pending_skills[event_id]=pending;event.status='SUSPENDED';w.event_stack.pop();return
        w._stage(event,'SKILL_END'); w._end(event)
