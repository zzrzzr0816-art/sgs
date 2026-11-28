"""Generic branch contracts. Conditions/effects remain at their single IR location."""
from copy import deepcopy
from .timing import canonical_timing

# Shared primitive continuations; these are not character-specific trigger handlers.
RESOLUTION_FLOWS={
    'DRAW_REVEAL_TRANSFER':{'nodes':['BEFORE_DRAW','DRAW_MODIFY','DRAW_END','CARD_REVEALED','AFTER_CARD_MOVE'],
        'continuation':'TRANSACTION_RETRY_WITH_RECORDED_CHOICES',
        'choice_kind':['reveal_with_drawn','choose_revealed_card'],
        'required_material':'ACTUAL_NEW_DRAW_UID','usage':'ONCE_ON_COMMITTED_ACTIVATION'},
    'JUDGMENT_BRANCH':{'nodes':['JUDGMENT_BEGIN','JUDGMENT_REVEAL','JUDGMENT_REPLACE','JUDGMENT_RESULT','JUDGMENT_END'],
                       'continuation':'AFTER_CHILD_RETURN','reads':'FINAL_JUDGMENT_ATTRIBUTES'},
    'JUDGMENT_REPEAT':{'nodes':['JUDGMENT_BEGIN','JUDGMENT_REVEAL','JUDGMENT_REPLACE','JUDGMENT_RESULT','JUDGMENT_END'],
                       'continuation':'AFTER_CHILD_RETURN','choice_kind':'continue_judgment'},
    'CARD_REPLACEMENT':{'nodes':['BEFORE_CARD_REPLACEMENT','PLAY_DECLARE','CARD_PLAYING','PLAY_FINISHED','CARD_REPLACEMENT_APPLY','AFTER_CARD_REPLACEMENT'],
                        'material_operation':'PLAY_CARD','destination':'IR_DEFINED'},
    'VIRTUAL_CARD_CHOICE':{'nodes':['CHOICE_WINDOW_OPEN','CARD_USE_DECLARE','CARD_USE_VALIDATE','CHOICE_WINDOW_CLOSE'],
                          'card_use_nodes_conditional':True,'validation':'NORMAL_CARD_USE'},
    'POST_DAMAGE_DRAW':{'nodes':['DYING_CHECK','DYING_RESOLVE','DYING_EXIT'],
                        'rescue_nodes_conditional':True,'continuation':'AFTER_DYING_RESOLUTION_OR_NO_DYING',
                        'requires':'RECIPIENT_ALIVE','reads':'FINAL_LOST_HP'},
    'SLASH_FOLLOWUP':{'nodes':['SLASH_DODGED','CARD_USE_END'],
                     'continuation':'FOLLOWUP_ACTION_AFTER_CARD_USE_END','target':'ORIGINAL_TARGET',
                     'usage':'NORMAL_SLASH_QUOTA_BYPASS'},
}
OP_FLOWS={'JUDGE_BRANCH':'JUDGMENT_BRANCH','JUDGE_WHILE':'JUDGMENT_REPEAT',
          'DRAW_REVEAL_TRANSFER':'DRAW_REVEAL_TRANSFER',
          'REPLACE_JUDGMENT_WITH_PLAYED_HAND':'CARD_REPLACEMENT','REPLACE_JUDGMENT_WITH_PLAYED_CARD':'CARD_REPLACEMENT',
          'OPEN_VIRTUAL_CARD_CHOICE':'VIRTUAL_CARD_CHOICE','POST_DAMAGE_LOST_HP_DRAW':'POST_DAMAGE_DRAW'}
RESOLUTION_FLOWS.update({
 'FIELD_COST_VIRTUAL':{'nodes':['AFTER_CARD_MOVE','CARD_USE_DECLARE','CARD_USE_VALIDATE','CARD_USE_END','SKILL_END'],
   'continuation':'AFTER_CHILD_RETURN','usage':'IR_ROUND_DAMAGE_BUDGET_AND_MATERIAL_OWNER_PERMISSION'},
 'COMMITTED_REVEAL_LOOP':{'nodes':['CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','CARD_REVEALED','AFTER_CARD_MOVE'],
   'continuation':'TRANSACTION_RETRY_WITH_RECORDED_CHOICES','choice_kind':['commit_reveal_card'],
   'visibility':'BOTH_COMMIT_BEFORE_EITHER_REVEAL'}})
OP_FLOWS.update(DISCARD_FIELD_FOR_VIRTUAL='FIELD_COST_VIRTUAL',
               SIMULTANEOUS_REVEAL_UNTIL_CATEGORY_MATCH='COMMITTED_REVEAL_LOOP')
RESOLUTION_FLOWS.update({
 'REVEALED_HAND_CONTROL':{'nodes':['CARD_REVEALED','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE'],
   'continuation':'TRANSACTION_RETRY_WITH_RECORDED_CHOICES','choice_kind':'revealed_hand_control',
   'usage':'ONCE_PER_DECLARED_MODE_PER_PHASE','visibility':'BOTH_HANDS_REVEALED_BEFORE_MODE_SELECTION'},
 'ONE_CARD_EACH_THEN_OPTIONAL_DAMAGE':{'nodes':['CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','BEFORE_DAMAGE','DYING_CHECK','SKILL_END'],
   'continuation':'AFTER_EACH_DAMAGE_CHILD_RETURN','choice_kind':['select_skill_card','optional_resource_damage'],
   'source_death_continuation':'IR_DEFINED',
   'requires':'TWO_ACTUAL_DISCARDS_SAME_EFFECTIVE_COLOR_AND_REMAINING_RESOURCE'},
 'CONSUMABLE_DAMAGE_BONUS':{'nodes':['DAMAGE_CAUSING','DAMAGE_CONFIRM','AFTER_DAMAGE_CAUSED'],
   'continuation':'RESERVE_ON_CAUSING_REFUND_IF_PREVENTED','expiry':'TURN_END'}})
OP_FLOWS.update(REVEAL_HANDS_THEN_CONTROL='REVEALED_HAND_CONTROL',
               DISCARD_ONE_EACH='ONE_CARD_EACH_THEN_OPTIONAL_DAMAGE',
               RESERVE_NEXT_DAMAGE_BONUS='CONSUMABLE_DAMAGE_BONUS')
RESOLUTION_FLOWS.update({
 'RESOURCE_THRESHOLD_MODES':{'nodes':['CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','BEFORE_DAMAGE','DYING_CHECK','COUNTER_CHANGED'],
   'continuation':'AFTER_DAMAGE_CHILD_RETURN_BEFORE_RESOURCE_GAIN','usage':'INDEPENDENT_PHASE_MODE_QUOTAS',
   'choice_kind':'select_skill_card','visibility':'EACH_PLAYER_SELECTS_OWN_DISCARD'},
 'RHYTHM_TRANSFER':{'nodes':['CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','DRAW_END','BEFORE_DAMAGE'],
   'continuation':'COMPARE_COUNTS_AFTER_ACTUAL_TRANSFER','choice_kind':'transfer_hand_card',
   'visibility':'DONOR_SELECTS_OWN_HAND_CARD'},
 'RHYTHM_RESET':{'nodes':['CARD_USING','COUNTER_CHANGED'],'usage':'RESET_ACTIVE_PHASE_QUOTA_ON_FIRST_NEW_USED_CATEGORY',
   'state_scope':'MATCH','initial_state':'IR_DEFINED'}})
OP_FLOWS.update(RESOURCE_MODE_RESOLVE='RESOURCE_THRESHOLD_MODES',RHYTHM_TRANSFER='RHYTHM_TRANSFER',FLIP_RHYTHM_RESET_QUOTA='RHYTHM_RESET')
RESOLUTION_FLOWS.update({
 'HAND_OFFER_SLASH':{'nodes':['CARD_REVEALED','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','CARD_USE_DECLARE','CARD_USE_END'],
  'choice_kind':['select_skill_card','give_revealed_or_slash'],'continuation':'AFTER_FORCED_SLASH_CHILD_RETURN',
  'visibility':'ACTOR_SELECTS_OPAQUE_OPPONENT_HAND_THEN_PUBLIC_REVEAL','usage':'PHASE_ONCE_NORMAL_DISTANCE_SLASH_QUOTA_EXEMPT'},
 'ESCALATING_DISCARD':{'nodes':['AFTER_CARD_MOVE','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','BEFORE_DAMAGE','DYING_CHECK'],
  'choice_kind':'select_skill_card','continuation':'AFTER_TARGET_DISCARDS_BEFORE_RANK_COMPARISON',
  'usage':'PHASE_COST_PLUS_ONE_AND_ROUND_DAMAGE_BUDGET','rank_comparison':'ACTUAL_DISCARDED_EFFECTIVE_RANKS'}})
OP_FLOWS.update(REVEAL_ONE_THEN_OFFER_OR_SLASH='HAND_OFFER_SLASH',PAY_ESCALATING_DISCARD='ESCALATING_DISCARD',DISCARD_TARGET_THEN_COMPARE_RANKS='ESCALATING_DISCARD')
RESOLUTION_FLOWS['TARGET_RESPONSE_SUPPRESSION']={'nodes':['TARGET_CONFIRMED','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','MODIFIER_ADDED','CARD_USE_END'],
 'choice_kind':'equipment_or_disable','continuation':'CURRENT_TARGET_BEFORE_RESPONSE','duration':'TURN_END_NON_LOCKED_SKILLS_ONLY',
 'visibility':'TARGET_SELECTS_DISCARD_ALL_EQUIPMENT_OR_SUPPRESSION'}
OP_FLOWS.update(DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE='TARGET_RESPONSE_SUPPRESSION',USE_DECLARED_VIRTUAL_CARD='VIRTUAL_CARD_CHOICE')

# Explicit continuations for source-bound extension primitives. Node lists are
# possible canonical timings; choice branches need not emit every listed node.
RESOLUTION_FLOWS.update({
 'DECK_EDGE_DRAW':{'nodes':['BEFORE_DRAW','DRAW_MODIFY','AFTER_CARD_MOVE','DYING_ENTER','DYING_EXIT','DRAW_END'],'continuation':'PERSIST_REMAINING_DRAW_UIDS_AFTER_CHILD_RESOLUTION','edge':'IR_TOP_OR_BOTTOM'},
 'NEW_DRAW_TRANSFER':{'nodes':['DRAW_END','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE'],'continuation':'TRANSACTION_RETRY_WITH_RECORDED_CHOICES','requires':'ACTUAL_NEW_DRAWN_UIDS_ONLY'},
 'PRIVATE_DECK_ORDER':{'nodes':['PRIVATE_VIEW','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE'],'continuation':'PARTITION_EXACT_VIEWED_UIDS_TOP_BOTTOM','visibility':'CHOICE_OWNER_ONLY'},
 'REQUESTED_CARD_USE':{'nodes':['CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','CARD_USE_DECLARE','CARD_USE_END','SKILL_END'],'continuation':'AFTER_AUTHORIZED_CHILD_CARD_RETURN','legality':'NORMAL_RULES_WITH_ONLY_DECLARED_IR_EXEMPTIONS'},
 'REVEALED_COLOR_GAIN':{'nodes':['CARD_REVEALED','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE'],'continuation':'GAIN_THEN_CLEANUP_AFTER_CHILD_RETURN','cleanup_after_owner_death':'IR_DEFINED'},
 'COMMITTED_CONTEST':{'nodes':['CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','PINDIAN_SELECTED','PINDIAN_REVEAL','PINDIAN_MODIFY','PINDIAN_RESULT','PINDIAN_END'],'continuation':'ALL_PRIVATE_SUBMISSIONS_BEFORE_PUBLIC_REVEAL','winner':'UNIQUE_MAX_OR_NONE'},
 'SEATED_EFFECT_LOOP':{'nodes':['AFTER_CARD_MOVE','DYING_ENTER','DYING_EXIT','SKILL_END'],'continuation':'PERSIST_CURSOR_AND_CHILD_DEPENDENCIES','order':'IR_SEAT_ORDER'},
 'AFTER_CARD_END_RETALIATION':{'nodes':['AFTER_DAMAGE','CARD_USE_END','CARD_USE_DECLARE','CARD_USE_END','SKILL_END'],'continuation':'AFTER_ORIGINAL_USE_END_THEN_EACH_RETALIATION_CHILD'},
 'HISTORY_ONLY_DAMAGE':{'nodes':[],'continuation':'HISTORY_FACT_ONLY','hp_change':False,'damage_triggers':False},
 'REVEALED_PHYSICAL_USE':{'nodes':['CARD_REVEALED','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','CARD_USE_DECLARE','CARD_USE_END'],'continuation':'EACH_REQUESTED_PHYSICAL_CARD_COMPLETES_BEFORE_NEXT_CHOICE','stop':'OWNER_CHOICE_OR_NO_LEGAL_REVEALED_CARD'},
 'EXECUTABLE_SKILL_INHERITANCE':{'nodes':['DEATH_EFFECT','SKILL_ACQUIRED'],'continuation':'SOURCE_BOUND_PROGRAM_INSTALLED_FOR_NEW_OWNER'},
 'MARTIAL_TARGET_BRANCH':{'nodes':['CARD_REVEALED','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','MODIFIER_ADDED'],'continuation':'ACTOR_SELECTS_CARD_THEN_OTHER_PLAYER_SELECTS_BRANCH','quota':'SHARED_ACTUAL_DAMAGE_EARNED_ROUND_BUDGET'},
 'CONVERSION_MISS_RETALIATION':{'nodes':['CARD_USE_END','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','DAMAGE_CREATED','DRAW_END'],'continuation':'TARGET_BRANCH_CHILD_BEFORE_NEXT_SLASH_MARK'},
 'DYING_ORDER_EXTRA_TURN':{'nodes':['DYING_ENTER','CHOICE_WINDOW_OPEN','CHOICE_WINDOW_CLOSE','AFTER_CARD_MOVE','AFTER_RECOVER','TURN_END','TURN_START'],'continuation':'RECOVER_THEN_TRUE_CAUSE_GAIN_THEN_QUEUED_EXTRA_TURN','normal_round_increment':False}})
OP_FLOWS.update(SUPPORT_DRAW_EDGE='DECK_EDGE_DRAW',SUPPORT_GIVE_NEW_DRAWN='NEW_DRAW_TRANSFER',SUPPORT_REORDER_TOP='PRIVATE_DECK_ORDER',
 SUPPORT_COMMAND_CARD='REQUESTED_CARD_USE',GROWTH_USE_VIRTUAL='REQUESTED_CARD_USE',GROWTH_REVEAL_TOP='REVEALED_COLOR_GAIN',
 GUARD_FLUSH_RETALIATION='AFTER_CARD_END_RETALIATION',CONTEST_RESOLVE='COMMITTED_CONTEST',CONTEST_RANDOM_LOOT='SEATED_EFFECT_LOOP',
 CONTEST_WINNER_USE='REQUESTED_CARD_USE',CONTEST_DEATH_LOSERS_LOSE_HP='SEATED_EFFECT_LOOP',CONTEST_PUNISH_UNDODGED='SEATED_EFFECT_LOOP',
 TALENT_COMMAND_OR_COPY='REQUESTED_CARD_USE',TALENT_SLASH_OR_INVALIDATE='REQUESTED_CARD_USE',TALENT_TARGET_WINE='REQUESTED_CARD_USE',
 MEMORY_RECORD_HISTORY_DAMAGE='HISTORY_ONLY_DAMAGE',MEMORY_NEXT_BLACK_USE='REVEALED_PHYSICAL_USE',MEMORY_PASS_SKILL='EXECUTABLE_SKILL_INHERITANCE',
 MEMORY_BOTH_TARGET_SLASH='REQUESTED_CARD_USE',MARTIAL_SELECT_REVEALED='MARTIAL_TARGET_BRANCH',MARTIAL_MISS_RESPONSE='CONVERSION_MISS_RETALIATION',
 ZHAO_HAND_TO_TOP='DYING_ORDER_EXTRA_TURN',ZHAO_QUEUE_EXTRA_TURN='DYING_ORDER_EXTRA_TURN',
 ZHULU_CONTEST='COMMITTED_CONTEST',ZHULU_PUNISH_NONWINNERS='SEATED_EFFECT_LOOP',
 LUHENG_VIRTUAL_SLASH='REQUESTED_CARD_USE',
 GAIN_ONE_FROM_EACH_OTHER='SEATED_ONE_CARD_GAIN')

RESOLUTION_FLOWS['SEATED_ONE_CARD_GAIN']={
 'nodes':['AFTER_DAMAGE','AFTER_CARD_MOVE','SKILL_END'],
 'continuation':'PERSIST_CURSOR_AND_CHILD_DEPENDENCIES','choice_kind':'select_cards',
 'visibility':'HIDDEN_HAND_REFS_OPAQUE','order':'WORLD_SEAT_ORDER',
 'usage':'ONCE_PER_ELIGIBLE_OTHER_PLAYER_WITH_NONEMPTY_DECLARED_ZONES'}


def resolution_links(program):
    links=[]
    def walk(value,path):
        if isinstance(value,dict):
            if value.get('op') in OP_FLOWS: links.append({'ir_path':path,'flow':OP_FLOWS[value['op']]})
            if value.get('property')=='slash_followup_on_dodge': links.append({'ir_path':path,'flow':'SLASH_FOLLOWUP'})
            for key,item in value.items(): walk(item,path+[key])
        elif isinstance(value,list):
            for i,item in enumerate(value): walk(item,path+[i])
    walk(program,[])
    return links


def resolve(program, path):
    node=program
    for key in path: node=node[key]
    return node


def branches_for(program):
    branches=[]
    def add(kind,node,path,optional=False,**details):
        branches.append({'branch_id':f'B{len(branches):02d}','activation_type':kind,
                         'timing':deepcopy(node),'ir_path':path,'optional':optional,**details})
    if program.get('active'):
        add('LIMITED' if program.get('limited') else 'ACTIVE',
            {'event':'PHASE_ACTIVE_WINDOW','phase':'PLAY'},[],True,
            guards=['OWNER_ALIVE','OWNER_TURN','UNBLOCKED_PLAY_WINDOW']+(['SELECTED_TARGETS_LIVING'] if 'target' in program else []),
            bindings={key:[key] for key in ('condition','cards','costs','target','requires_hand','effects') if key in program},
            usage_limit={'count':program.get('limit'),'scope':program.get('limit_scope','PHASE') if program.get('limit') else None})
    if 'conversion' in program:
        rule=program['conversion']
        from .timing import conversion_active_names
        active=conversion_active_names(rule)
        if active:
            add('TRANSFORMATION',{'event':'PHASE_ACTIVE_WINDOW','phase':'PLAY'},['conversion'],True,
                outputs=active,guards=['OWNER_TURN','UNBLOCKED_PLAY_WINDOW','NORMAL_CARD_USE_VALIDATION'])
        if not rule.get('active_phase'):
            responses=[n for n in rule['outputs'] if n in ('杀','闪','无懈可击')]
            if rule.get('use_only'):responses=[n for n in rule['outputs'] if n in ('闪','无懈可击')]
            if responses:
                add('TRANSFORMATION',{'event':'RESPONSE_WINDOW_OPEN','responses':responses},['conversion'],True,
                    outputs=responses,guards=['IS_WINDOW_RESPONDER','REQUESTED_RESPONSE_MATCHES'])
            if '桃' in rule['outputs']:
                rescue=['桃','酒'] if rule.get('history') else ['桃']
                add('TRANSFORMATION',{'event':'DYING_RESPONSE','responses':rescue},['conversion'],True,
                    outputs=rescue,guards=['ACTIVE_DYING_STACK','NORMAL_RESCUE_VALIDATION'])
    hooks=([([],program)] if 'stage' in program else [])+[
        (['listeners',i],h) for i,h in enumerate(program.get('listeners',[]))]
    for path,hook in hooks:
        add('TRIGGERED_OPTIONAL' if hook.get('optional') else 'TRIGGERED_MANDATORY',
            {'event':canonical_timing(hook['stage'])},path,bool(hook.get('optional')),
            bindings={key:path+[key] for key in ('when','choice_player','choice_cards','choice_target','repeat','effects') if key in hook})
        if hook.get('limit'):
            branches[-1]['usage_limit']={'count':hook['limit'],'scope':hook.get('limit_scope','TURN'),'increment':'ON_ACCEPTED_ACTIVATION'}
    if program.get('granted_use',{}).get('self_rescue'):
        add('SPECIAL',{'event':'DYING_RESPONSE','responses':[program['granted_use']['name']]},['granted_use'],True,
            guards=['SELF_DYING_ONLY','SHARED_TURN_QUOTA','AFTER_RESCUE_PENALTY_CONTINUATION'])
    if program.get('blocked_opponent_responses'):
        add('PASSIVE_MODIFIER',{'event':'RULE_QUERY','property':'response_permission'},['blocked_opponent_responses'])
    for i,query in enumerate(program.get('queries',[])):
        add('PASSIVE_MODIFIER',{'event':'RULE_QUERY','property':query['property']},['queries',i])
    for i,query in enumerate(program.get('distance_rules',[])):
        add('PASSIVE_MODIFIER',{'event':'RULE_QUERY','property':'distance'},['distance_rules',i])
    for i,modifier in enumerate(program.get('card_properties',[])):
        add('LOCKED',{'event':'CARD_PROPERTY_QUERY','property':modifier['property']},['card_properties',i])
    return branches


def validate_branches(skill):
    from .core import UnsupportedRule
    if not isinstance(skill.get('executable_ir'),dict):
        raise UnsupportedRule('Executable skill requires structured IR: '+skill['skill_id'])
    expected=branches_for(skill['executable_ir'])
    if not expected or skill.get('event_branches')!=expected:
        raise UnsupportedRule('Skill branches must match precise IR nodes: '+skill['skill_id'])
    if skill.get('resolution_links')!=resolution_links(skill['executable_ir']):
        raise UnsupportedRule('Skill continuations must match reviewed IR: '+skill['skill_id'])
    return expected
