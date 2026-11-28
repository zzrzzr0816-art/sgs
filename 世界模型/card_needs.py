"""Compile declarative card dependencies; never used by rule legality checks."""
from copy import deepcopy

SLASH=['杀','火杀','雷杀']

def requirements(program):
    needs=[]
    def add(role,selector,**extra):
        # mandatory 必须是显式布尔值；未声明的派生依赖默认可选，装备联动永远不是必备。
        entry={'role':role,'selector':selector,'mandatory':bool(extra.pop('mandatory',False)),**extra}
        if entry not in needs:needs.append(entry)
    def selection(rule,role,path):
        if not rule:return
        selector={k:deepcopy(v) for k,v in rule.items() if k in ('zones','color','suit','names','categories','count','min','max')}
        # 技能自身声明要选择的牌是发动/结算材料，缺牌时该技能不可用。
        add(role,selector,ir_path=path,mandatory=True)
    selection(program.get('cards'),'ACTIVE_SELECTION',['cards'])
    if program.get('escalating_discard'):
        spec=program['escalating_discard']
        add('ACTIVE_SELECTION',{'zones':deepcopy(spec['zones']),'count':{'base':spec['base'],'increment':spec['increment'],'counter_scope':spec['scope']}},
            ir_path=['escalating_discard'],conditions=['ROUND_DAMAGE_BUDGET','LOWER_TOTAL_RANK_CAN_ENABLE_CONDITIONAL_THUNDER_DAMAGE'],mandatory=False)
    if program.get('hand_offer'):
        add('TRIGGER_CARD',{'zones':['HAND'],'owner':'OTHER_PLAYER'},ir_path=['hand_offer'],mandatory=False,
            conditions=['REVEAL_ACTUAL_CARD_BEFORE_TARGET_CHOOSES','NORMAL_SLASH_DISTANCE_AND_PROHIBITIONS','NOT_A_FORCED_TEAM_GIFT'])
    if program.get('distance_rules'):
        add('TARGET_CONDITION',{'equipment_slots':['offensive_mount','defensive_mount'],'requires_empty':True},
            ir_path=['distance_rules'],mandatory=False,conditions=['ONLY_WHILE_SOURCE_SKILL_ENABLED'])
    if program.get('field_virtual'):
        add('CONVERSION_MATERIAL',{'zones':['HAND','EQUIPMENT','JUDGE'],
            'scope':program['cards']['scope']},ir_path=['field_virtual'],
            outputs=deepcopy(program['field_virtual']['outputs']),mandatory=False,
            conditions=['OWN_HAND_OR_PUBLIC_FIELD','RECHECK_ROUND_DAMAGE_QUOTA',
                        'OWN_MATERIAL_QUOTA_EXEMPT','NON_EQUIPMENT_DISABLES_UNTIL_TURN_END'],
            external_resource_risk=True)
    if program.get('requires_hand'):add('ACTIVE_PRECONDITION',{'zones':['HAND'],'min':1},ir_path=['requires_hand'],mandatory=True)
    conversion=program.get('conversion')
    if conversion:
        selection(conversion,'CONVERSION_MATERIAL',['conversion'])
        if conversion.get('name_map'):
            needs[-1]['selector']['names']=list(conversion['name_map'])
        needs[-1]['outputs']=deepcopy(conversion.get('outputs',[]))
        if conversion.get('history'):
            needs[-1]['conditions']=['CHECK_LIVE_HISTORY_AND_MATERIAL_RANK','USE_ONLY_NOT_PLAY','ONE_TURN_QUOTA_WITH_IR_RESET']
            needs[-1]['history']=deepcopy(conversion['history'])
        if any(n in SLASH for n in conversion.get('outputs',[])):
            add('EQUIPMENT_SYNERGY',{'names':['诸葛连弩']},ir_path=['conversion'],mandatory=False,
                conditions=['CAN_EQUIP','LEGAL_TARGET_AFTER_EQUIP','CHECK_REPLACED_EQUIPMENT_EFFECTS',
                            'MULTIPLE_LEGAL_SLASHES','SLASH_QUOTA_IS_BOTTLENECK'],benefit='SLASH_QUOTA_UNBOUNDED')
    hooks=([([],program)] if 'stage' in program else [])+[( ['listeners',i],h) for i,h in enumerate(program.get('listeners',[]))]
    if program.get('rank_gain'):
        add('GAIN_CARD',{'rank':{'range':[1,13],'mode':'USED_OR_UNUSED_IN_TURN'}},ir_path=['rank_gain'],
            mandatory=False,conditions=['INDEPENDENT_MODE_PHASE_QUOTAS','HIDDEN_DECK_RANDOM_MATCH_OR_NO_CARD'])
    def owner_role(value):
        if isinstance(value,dict):
            args=value.get('args',[])
            if value.get('op')=='EQ' and {'ref':'owner'} in args:
                if {'ref':'event.source'} in args:return 'SELF_SOURCE'
                if {'ref':'event.target'} in args:return 'SELF_TARGET'
            for item in value.values():
                found=owner_role(item)
                if found:return found
        elif isinstance(value,list):
            for item in value:
                found=owner_role(item)
                if found:return found
        return None
    for path,h in hooks:
        selection(h.get('choice_cards'),'TRIGGER_SELECTION',path+['choice_cards'])
        def walk(value,p):
            if isinstance(value,dict):
                if value.get('op') in ('EQ','IN'):
                    args=value.get('args',[])
                    if args and args[0]=={'ref':'event.payload.card_view.name'} and len(args)==2:
                        names=args[1] if isinstance(args[1],list) else [args[1]]
                        role=owner_role(h.get('when')) or 'EVENT_DEFINED'
                        add('TRIGGER_CARD',{'names':names},ir_path=p,event_actor_role=role,
                            resource_direction='SELF_USE_OR_PLAY' if role=='SELF_SOURCE' else 'INCOMING_EVENT_CARD' if role=='SELF_TARGET' else 'EVENT_DEFINED',
                            conditions=['MATCH_SKILL_EVENT_AND_OWNER'])
                        if names==['闪'] and role=='SELF_SOURCE':
                            add('EQUIPMENT_SYNERGY',{'names':['八卦阵']},ir_path=p,mandatory=False,
                                conditions=['OWN_DODGE_RESPONSE_WINDOW','ARMOR_NOT_IGNORED','RED_FINAL_JUDGMENT'],
                                benefit='VIRTUAL_DODGE_CAN_TRIGGER_SKILL')
                for key,item in value.items():walk(item,p+[key])
            elif isinstance(value,list):
                for i,item in enumerate(value):walk(item,p+[i])
        walk(h.get('when'),path+['when'])
    for i,q in enumerate(program.get('queries',[])):
        if q['property'] in ('slash_limit','slash_followup_on_dodge','slash_distance_unlimited','slash_response_count','slash_extra_target_count','ignore_armor'):
            add('SKILL_PAYOFF_RESOURCE',{'zones':['HAND'],'names':SLASH},ir_path=['queries',i],
                conditions=['LEGAL_SLASH_TARGET_EXISTS'])
        if q['property']=='duel_response_count':add('SKILL_PAYOFF_RESOURCE',{'names':['决斗']},ir_path=['queries',i])
    for i,p in enumerate(program.get('card_properties',[])):
        add('ATTRIBUTE_SYNERGY',{'attribute':p['property'],'from':p['from'],'to':p['to']},ir_path=['card_properties',i],mandatory=False)
    def effects(value,path):
        if isinstance(value,dict):
            op=value.get('op')
            if op=='RHYTHM_TRANSFER':
                add('TRANSFER_RESOURCE',{'zones':['HAND'],'count':1,'owner':'RHYTHM_DEPENDENT_DONOR'},ir_path=path,
                    conditions=['DONOR_CHOOSES','COMPARE_AFTER_TRANSFER','RHYTHM_AND_PHASE_QUOTA'],mandatory=False)
            if op=='FLIP_RHYTHM_RESET_QUOTA':
                add('TRIGGER_CARD',{'category':'NOT_PREVIOUSLY_USED_THIS_TURN','operation':'USE_CARD'},ir_path=path,
                    conditions=['PLAY_PHASE','SELF_USE_NOT_PLAY','EQUIPMENT_IS_ONE_CATEGORY'],mandatory=False)
            if op=='RESOURCE_MODE_RESOLVE':
                add('MATERIAL_SELECTION',{'zones':['HAND','EQUIPMENT'],'count_per_participant':1},ir_path=path,
                    conditions=['DISCARD_MODE_ONLY','EACH_PLAYER_SELECTS_OWN_COST','RESOURCE_HAND_THRESHOLD'],mandatory=False)
            if op=='REVEAL_HANDS_THEN_CONTROL':
                add('REVEALED_HAND_CONTROL',{'zones':['HAND'],'name_relation':['COMMON_NAME','OTHER_UNIQUE']},
                    ir_path=path,mandatory=False,conditions=['REVEAL_BOTH_HANDS_FIRST','RECHECK_MODE_PHASE_QUOTA'],
                    resource_direction='SYMMETRIC_COMMON_NAME_COST_OR_OTHER_UNIQUE_REMOVAL')
            if op=='DISCARD_ONE_EACH':
                add('OTHER_PLAYER_SELECTION',{'zones':deepcopy(value['zones']),'count_per_target':1},
                    ir_path=path,mandatory=False,conditions=['ADJACENT_TARGETS','HIDDEN_HAND_REFS_OPAQUE','COLOR_CHECK_AFTER_SELECTION'])
            if op=='GAIN_ONE_FROM_EACH_OTHER':
                add('GAIN_CARD',{'zones':deepcopy(value.get('zones') or ['HAND','EQUIPMENT','JUDGE']),
                    'count_per_other_player':1},ir_path=path,mandatory=False,
                    conditions=['EACH_OTHER_LIVING_PLAYER','HIDDEN_HAND_REFS_OPAQUE','SKIP_EMPTY_AREAS'])
            if op=='DRAW_TO':
                add('SKILL_PAYOFF_RESOURCE',{'zones':['DRAW_PILE'],
                    'count_expression':deepcopy(value.get('limit'))},ir_path=path,mandatory=False,
                    conditions=['RULE_DERIVED_COUNT','NO_DRAW_WHEN_ALREADY_AT_LIMIT'])
            if op=='RESERVE_NEXT_DAMAGE_BONUS':
                add('DAMAGE_PAYOFF_RESOURCE',{'damage_source':'SELF'},ir_path=path,mandatory=False,
                    conditions=['AFTER_FIRST_SELF_TARGET_USE','NEXT_ACTUAL_DAMAGE_BEFORE_TURN_END'],
                    resource_direction='DAMAGE_ANY_SOURCE_CARD_OR_SKILL_NOT_MANDATORY_MATERIAL')
            if op=='FIND_GAIN':
                add('SKILL_PAYOFF_RESOURCE',deepcopy(value['selector']),ir_path=path,
                    resource_direction='DECK_GAIN_NOT_HAND_COST',mandatory=False,
                    conditions=['MATCHING_CARD_REMAINS_IN_DECLARED_ZONES'])
            if op=='DRAW_REVEAL_TRANSFER':
                add('REVEAL_MATERIAL',{'zones':['HAND'],'count':value['reveal_count']},
                    ir_path=path,mandatory=False,
                    conditions=['AFTER_ACTUAL_DRAW','INCLUDE_ACTUAL_NEW_UID','RECIPIENT_SELECTS'],
                    required_draw_count=value['draw_count'])
            args=value.get('args',[])
            if (op=='GE' and len(args)==2 and isinstance(args[0],dict)
                    and args[0].get('op')=='EQUIPMENT_COUNT'
                    and args[0].get('args')==[{'ref':'owner'}]
                    and type(args[1]) is int and args[1]>0):
                add('EQUIPMENT_SYNERGY',{'zones':['EQUIPMENT'],'min':args[1]},
                    ir_path=path,mandatory=False,
                    conditions=['COUNT_EQUIPPED_AT_SKILL_TIMING','CHECK_SKILL_CONDITIONS'],
                    benefit='CONDITIONAL_SKILL_THRESHOLD')
            if op=='TRANSFER_SELECTED':add('TRANSFER_RESOURCE',{'zones':['HAND'],'min':1},ir_path=path,conditions=['RECIPIENT_CARD_NEEDS_AND_DEFENSE_RESERVE'])
            if op in ('REPLACE_JUDGMENT_WITH_PLAYED_CARD','REPLACE_JUDGMENT_WITH_PLAYED_HAND'):
                add('JUDGMENT_REPLACEMENT',{'zones':['HAND','EQUIPMENT'] if op.endswith('_CARD') else ['HAND'],
                    **({'color':'black'} if op.endswith('_CARD') else {})},ir_path=path,conditions=['FINAL_JUDGMENT_CONDITION_MATCH'])
            if op in ('JUDGE_BRANCH','JUDGE_WHILE'):
                add('JUDGMENT_SUPPORT',{'attribute_conditions':deepcopy(value.get('branches',[{'condition':value.get('condition')}]))},
                    ir_path=path,requires='JUDGMENT_REPLACEMENT_PERMISSION',mandatory=False)
                # Conditions only; effect programs already live in executable_ir.
                needs[-1]['selector']['attribute_conditions']=[b['condition'] for b in value.get('branches',[{'condition':value.get('condition')}])]
            for key,item in value.items():effects(item,path+[key])
        elif isinstance(value,list):
            for i,item in enumerate(value):effects(item,path+[i])
    effects(program,[])
    from .ji_runtime_extensions import requirements as extension_requirements
    needs.extend(extension_requirements(program))
    return {'schema_version':'card-needs/1.0','semantics':'DECISION_SUPPORT_NOT_LEGALITY_OR_GIFT_COMMAND','requirements':needs}

def compile_needs(skills):
    result={s['skill_id']:requirements(s['executable_ir']) for s in skills if s['status']=='EXECUTABLE'}
    # Derive cross-skill judgment-material support from reviewed IR predicates.
    predicates=[r['selector']['attribute_conditions'] for n in result.values() for r in n['requirements'] if r['role']=='JUDGMENT_SUPPORT']
    for n in result.values():
        for r in list(n['requirements']):
            if r['role']=='JUDGMENT_REPLACEMENT' and predicates:
                n['requirements'].append({'role':'OWN_SKILL_JUDGMENT_SYNERGY','selector':deepcopy(r['selector']),
                    'ir_path':deepcopy(r['ir_path']),
                    'desired_judgment_conditions':deepcopy(predicates),'attribute_context':'JUDGED_PLAYER_FINAL_ATTRIBUTES',
                    'conditions':['REPLACEMENT_PERMISSION','MATERIAL_LEGAL','FINAL_CONDITION_MATCH'],'mandatory':False})
    no_weapon=any(q.get('if_no_weapon') for s in skills if s['status']=='EXECUTABLE' for q in s['executable_ir'].get('queries',[]))
    if no_weapon:
        for n in result.values():
            for r in n['requirements']:
                if r['role']=='EQUIPMENT_SYNERGY':r['conditions'].append('RECHECK_NO_WEAPON_SKILL_MODIFIERS')
    return result
