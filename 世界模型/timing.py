"""Closed registry for world events, windows and rule queries."""
PHASES=('PREPARE','JUDGE','DRAW','PLAY','DISCARD','FINISH')
EVENTS=set('''MATCH_START MATCH_END TURN_START TURN_END PHASE_START PHASE_END
BEFORE_CARD_MOVE AFTER_CARD_MOVE CARD_MOVE_APPLY BEFORE_DAMAGE DAMAGE_CREATED DAMAGE_MODIFY DAMAGE_CONFIRM DAMAGE_APPLY AFTER_DAMAGE
RECOVER_CREATED BEFORE_RECOVER RECOVER_MODIFY RECOVER_APPLY AFTER_RECOVER BEFORE_LOSE_HP AFTER_LOSE_HP BEFORE_HP_CHANGE HP_CHANGE
DEATH_BEGIN DEATH_CONFIRM DEATH_EFFECT DEATH_END DEATH_CARD_DISPOSITION DYING_CHECK DYING_ENTER ASK_PEACH DYING_RESOLVE
CARD_USE_DECLARE CARD_USE_VALIDATE CARD_USE_COST CARD_USE_CONFIRMED CARD_USING CARD_RESOLVE_BEGIN CARD_RESOLVE_END CARD_USE_END
TARGET_SELECT_BEGIN TARGET_SELECTED TARGET_VALIDATE TARGET_CONFIRMED BECOME_TARGET TARGET_EFFECT_BEGIN TARGET_EFFECT_END TARGET_PROHIBITED
RESPONSE_WINDOW_OPEN RESPONSE_WINDOW_CLOSE PLAY_DECLARE CARD_PLAYING PLAY_FINISHED
JUDGMENT_BEGIN JUDGMENT_REVEAL JUDGMENT_REPLACE JUDGMENT_RESULT JUDGMENT_END
DRAW_MODIFY DRAW_END BEFORE_EQUIP AFTER_EQUIP BEFORE_CHAIN_CHANGE CHAIN_CHANGE_APPLY
CARD_EFFECT_PREVENTED CARD_RECAST CARD_REVEALED CARD_SELECT_REQUIRED CHARACTER_CHANGED CHARACTER_IDENTITY_REPLACED
DAMAGE_TRANSFERRED DELAYED_TRICK_BEGIN DELAYED_TRICK_END MAX_HP_CHANGED MODIFIER_ADDED PHASE_SKIPPED PHASE_SKIP_REQUESTED
PINDIAN_SELECTED PINDIAN_REVEAL PINDIAN_MODIFY PINDIAN_RESULT PINDIAN_END PRIVATE_VIEW SEAT_CHANGED SHUFFLE_END SKILL_ACTIVATE SKILL_END
SLASH_DODGED TRICK_EFFECT_NULLIFIED WINE_STATE_CHANGED COUNTER_CHANGED CHOICE_WINDOW_OPEN CHOICE_WINDOW_CLOSE BEFORE_DRAW BEFORE_RESPONSE AFTER_RESPONSE DYING_EXIT'''.split())
EVENTS.update('PHASE_START_'+p for p in PHASES)
EVENTS.update('PHASE_END_'+p for p in PHASES)
EVENTS.add('SKILL_ACQUIRED')
EVENTS.update(('BEFORE_CARD_REPLACEMENT','CARD_REPLACEMENT_APPLY','AFTER_CARD_REPLACEMENT'))
EVENTS.update(('BEFORE_TURN_OVER','AFTER_TURN_OVER','TURN_SKIPPED','TURN_TRANSIENT_CLEANUP'))
EVENTS.update(('TARGET_SPECIFYING','BECOME_TARGET_CONFIRMING','AFTER_TARGET_SPECIFIED','AFTER_BECOME_TARGET',
               'DAMAGE_CAUSING','DAMAGE_RECEIVING','AFTER_DAMAGE_CAUSED','DYING_STATE'))
WINDOWS={'PHASE_ACTIVE_WINDOW','DYING_RESPONSE'}
QUERIES={'RULE_QUERY','CARD_PROPERTY_QUERY'}
ALIASES={p:'PHASE_START_'+p for p in PHASES}
ALIASES.update({'CARD_MOVE_BEFORE':'BEFORE_CARD_MOVE','CARD_MOVE_AFTER':'AFTER_CARD_MOVE'})
ACTIVATION_TYPES={'ACTIVE','TRIGGERED_OPTIONAL','TRIGGERED_MANDATORY','LOCKED','TRANSFORMATION','PASSIVE_MODIFIER','AWAKEN','LIMITED','LORD','SPECIAL'}

def canonical_timing(node):
    from .core import UnsupportedRule
    node=ALIASES.get(node,node)
    if node not in EVENTS|WINDOWS|QUERIES: raise UnsupportedRule(f'Unknown world timing: {node}')
    return node

def validate_contract(skill):
    from .core import UnsupportedRule
    if skill.get('activation_type') not in ACTIVATION_TYPES: raise UnsupportedRule('Skill requires standard activation_type')
    entries=skill.get('timing')
    if isinstance(entries,dict): entries=[entries]
    if not isinstance(entries,list) or not entries: raise UnsupportedRule('Skill requires structured timing')
    for entry in entries:
        if not isinstance(entry,dict) or 'event' not in entry: raise UnsupportedRule('Timing must reference event/window ID')
        if canonical_timing(entry['event'])!=entry['event']: raise UnsupportedRule('Compiled timing must use canonical ID')
        if 'phase' in entry and entry['phase'] not in PHASES: raise UnsupportedRule('Unknown timing phase')
        if entry['event']=='PHASE_ACTIVE_WINDOW' and entry.get('phase')!='PLAY': raise UnsupportedRule('Only PLAY active window implemented')
    return entries

CONVERSION_PLAY_OUTPUTS=('杀','火杀','雷杀','酒','乐不思蜀','过河拆桥')

def conversion_active_names(rule):
    """Outputs a conversion may declare during the owner's unblocked PLAY phase.

    Defaults stay byte-identical for already compiled packages. A skill whose
    source text explicitly allows another play-phase output (for example
    "将一张红色手牌当【火攻】使用") declares ``active_outputs`` in its own IR
    instead of widening the shared default.
    """
    if 'active_outputs' in rule:
        unknown=[n for n in rule['active_outputs'] if n not in rule['outputs']]
        if unknown: raise ValueError('Conversion active output is not a declared output')
        return list(rule['active_outputs'])
    if rule.get('history'):
        return [n for n in rule['outputs'] if n not in ('闪','无懈可击')]
    return [n for n in rule['outputs'] if n in CONVERSION_PLAY_OUTPUTS]

def contract_for(program):
    if program.get('active'):
        activation='LIMITED' if program.get('limited') else 'ACTIVE'; timing=[{'event':'PHASE_ACTIVE_WINDOW','phase':'PLAY'}]
    elif 'conversion' in program:
        activation='TRANSFORMATION'; rule=program['conversion']; timing=[]
        if conversion_active_names(rule): timing.append({'event':'PHASE_ACTIVE_WINDOW','phase':'PLAY'})
        if not rule.get('active_phase'):
            responses=[n for n in rule['outputs'] if n in ('杀','闪','无懈可击')]
            if rule.get('use_only'):responses=[n for n in rule['outputs'] if n in ('闪','无懈可击')]
            if responses: timing.append({'event':'RESPONSE_WINDOW_OPEN','responses':responses})
            if '桃' in rule['outputs']: timing.append({'event':'DYING_RESPONSE','responses':['桃','酒'] if rule.get('history') else ['桃']})
        # One skill may both transform cards and trigger at a timing point.
        if 'stage' in program: timing.append({'event':canonical_timing(program['stage'])})
    elif 'stage' in program:
        activation='TRIGGERED_OPTIONAL' if program.get('optional') else 'TRIGGERED_MANDATORY'
        timing=[{'event':canonical_timing(program['stage'])}]
    elif program.get('listeners') and any(h.get('optional') for h in program['listeners']):
        activation='TRIGGERED_OPTIONAL'; timing=[]
    else: activation='LOCKED' if program.get('card_properties') else 'PASSIVE_MODIFIER'; timing=[]
    if program.get('granted_use',{}).get('self_rescue'):timing.append({'event':'DYING_RESPONSE','responses':[program['granted_use']['name']]})
    if program.get('blocked_opponent_responses'):timing.append({'event':'RULE_QUERY','property':'response_permission'})
    if program.get('self_response_blocked'):timing.append({'event':'RULE_QUERY','property':'response_permission'})
    if program.get('queries'): timing.append({'event':'RULE_QUERY'})
    if program.get('distance_rules'):timing.append({'event':'RULE_QUERY'})
    if program.get('card_properties'): timing.append({'event':'CARD_PROPERTY_QUERY'})
    for listener in program.get('listeners',[]): timing.append({'event':canonical_timing(listener['stage'])})
    return {'activation_type':activation,'timing':timing,
        'optional':activation in ('ACTIVE','LIMITED','TRANSFORMATION','TRIGGERED_OPTIONAL'),'priority':0}
