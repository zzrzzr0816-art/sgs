"""Shared executable-facing contracts; no strategy or character-specific notes."""
import json
from functools import lru_cache
from pathlib import Path
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
RANGES = {'诸葛连弩':1,'雌雄双股剑':2,'青釭剑':2,'寒冰剑':2,'古锭刀':2,
          '青龙偃月刀':3,'丈八蛇矛':3,'贯石斧':3,'朱雀羽扇':4,'方天画戟':4,'麒麟弓':5}
EQUIPMENT_EFFECTS = {
 '诸葛连弩':('RULE_QUERY', 'SLASH_LIMIT_UNBOUNDED'),
 '雌雄双股剑':('TARGET_CONFIRMED','DIFFERENT_GENDER_TARGET_DISCARD_HAND_OR_SOURCE_DRAW'),
 '青釭剑':('RULE_QUERY','IGNORE_TARGET_ARMOR_FOR_SLASH'),
 '寒冰剑':('DAMAGE_MODIFY','OPTIONAL_PREVENT_SLASH_DAMAGE_DISCARD_UP_TO_TWO_HAND_EQUIPMENT'),
 '古锭刀':('DAMAGE_MODIFY','SLASH_DAMAGE_PLUS_ONE_IF_TARGET_HAND_EMPTY'),
 '青龙偃月刀':('SLASH_DODGED','OPTIONAL_FOLLOWUP_SLASH_SAME_TARGET_DISTANCE_UNLIMITED'),
 '丈八蛇矛':('RESPONSE_WINDOW_OPEN','TWO_HAND_CARDS_AS_SLASH'),
 '贯石斧':('SLASH_DODGED','OPTIONAL_DISCARD_TWO_HAND_EQUIPMENT_EXCLUDING_AXE_FORCE_HIT'),
 '朱雀羽扇':('CARD_USE_DECLARE','OPTIONAL_NORMAL_SLASH_AS_FIRE_SLASH'),
 '方天画戟':('TARGET_SELECT_BEGIN','LAST_HAND_SLASH_UP_TO_THREE_TARGETS'),
 '麒麟弓':('AFTER_DAMAGE','OPTIONAL_DISCARD_ONE_TARGET_MOUNT_AFTER_SLASH_DAMAGE'),
 '八卦阵':('RESPONSE_WINDOW_OPEN','OPTIONAL_JUDGE_RED_AS_DODGE_WITH_WINDOW_OPERATION'),
 '仁王盾':('TARGET_EFFECT_BEGIN','PREVENT_BLACK_SLASH_NOT_COLORLESS_SLASH'),
 '藤甲':('DAMAGE_MODIFY','PREVENT_NORMAL_SLASH_AND_TWO_ASSAULTS_FIRE_DAMAGE_PLUS_ONE'),
 '白银狮子':('DAMAGE_MODIFY','CAP_DAMAGE_AT_ONE'),
}

def make_rule(c):
    n,t=c['display_name'],c['card_type']
    r={'id':c['card_id'],'name':n,'category':t,
       'activation':[{'event':'PHASE_ACTIVE_WINDOW','phase':'PLAY'}],
       'cost':{'op':'MOVE_USE_MATERIALS','from':['HAND'],'to':'PROCESSING'},
       'target':{'roles':['EFFECT_TARGET'],'count':[1,1],'living':True},
       'usage_limit':None,'response':None,'effects':[],
       'executor':{'module':'world_model.core','operation':'use_card'},
       'lifecycle':'CARD_USE','virtual_template_id':c['card_id']+'.virtual'}
    if n in ('杀','火杀','雷杀'):
        r['target'].update(other=True,distance='ATTACK_RANGE')
        r['usage_limit']={'counter':'slash','scope':'PHASE','base':1,'modifiers':True}
        r['response']={'card_names':['闪'],'actor':'EFFECT_TARGET','operation':'use_card'}
        r['effects']=[{'op':'DAMAGE','if':'RESPONSE_FAILED','amount':1,'nature':{'杀':'NORMAL','火杀':'FIRE','雷杀':'THUNDER'}[n]}]
    elif n=='闪':
        r.update(activation=[{'event':'RESPONSE_WINDOW_OPEN','requested':'闪'}],target={'roles':[],'count':[0,0]},
                 executor={'module':'world_model.core','operation':'respond'},lifecycle='RESPONSE')
        r['effects']=[{'op':'SATISFY_RESPONSE','operation':'WINDOW_DEFINED_USE_OR_PLAY'}]
    elif n=='桃':
        r['activation'].append({'event':'DYING_RESPONSE','requested':'桃'})
        r['target'].update(active='SELF_WOUNDED',rescue='CURRENT_DYING_PLAYER')
        r['effects']=[{'op':'RECOVER','amount':1}]
    elif n=='酒':
        r['activation'].append({'event':'DYING_RESPONSE','requested':'酒'})
        r['target'].update(self_only=True)
        r['usage_limit']={'counter':'wine','scope':'TURN','base':1,'applies_to':'ACTIVE_ONLY'}
        r['effects']=[{'op':'WINE_NEXT_SLASH_BONUS','amount':1,'if':'ACTIVE_USE'}, {'op':'RECOVER','amount':1,'if':'SELF_DYING_RESCUE'}]
    elif n=='无懈可击':
        r.update(activation=[{'event':'RESPONSE_WINDOW_OPEN','requested':'无懈可击'}],
                 target={'roles':['PREVIOUS_TRICK_OR_NULLIFICATION_EFFECT'],'count':[0,0]},lifecycle='RESPONSE',
                 executor={'module':'world_model.core','operation':'respond'})
        r['effects']=[{'op':'NEGATE_PREVIOUS_EFFECT','scope':'CURRENT_TARGET','chainable':True,'response_order':'ACTION_ARRIVAL'}]
    elif t in ('武器','防具','坐骑（-1）','坐骑（+1）'):
        r['target']={'roles':['SELF_IMPLICIT'],'count':[0,0]}
        r['effects']=[{'op':'EQUIP','slot':{'武器':'weapon','防具':'armor','坐骑（-1）':'offensive_mount','坐骑（+1）':'defensive_mount'}[t], 'replace':'MOVE_OLD_EQUIPMENT_TO_DISCARD'}]
        if t=='武器': r['attack_range']=RANGES[n]
        if n in EQUIPMENT_EFFECTS:
            node,op=EQUIPMENT_EFFECTS[n];r['equipped_branches']=[{'timing':{'event':node},'op':op}]
            if n=='丈八蛇矛':r['equipped_branches'].append({'timing':{'event':'PHASE_ACTIVE_WINDOW','phase':'PLAY'},'op':'TWO_HAND_CARDS_AS_SLASH'})
            if n=='白银狮子':r['equipped_branches'].append({'timing':{'event':'AFTER_CARD_MOVE'},'condition':{'from_zone':'EQUIPMENT','card_name':n},'op':'RECOVER','amount':1})
        else:r['equipped_branches']=[{'timing':{'event':'RULE_QUERY'},'op':'DISTANCE_MODIFIER','direction':'OUTGOING' if t=='坐骑（-1）' else 'INCOMING','amount':-1 if t=='坐骑（-1）' else 1}]
    else:
        r['executor']={'module':'world_model.card_rules','operation':'begin_trick'}
        r['nullification']={'scope':'EACH_TARGET_SEPARATELY','chainable':True,'response_order':'ACTION_ARRIVAL'}
        if n in ('南蛮入侵','万箭齐发','桃园结义','五谷丰登'):
            r['target'].update(count='AUTO',population='ALL_LIVING' if n in ('桃园结义','五谷丰登') else 'OTHER_LIVING',order='CURRENT_SEAT_ORDER_FROM_SOURCE')
        if n in ('南蛮入侵','万箭齐发','决斗'):
            requested='闪' if n=='万箭齐发' else '杀'
            r['response']={'card_names':[requested],'actor':'EFFECT_TARGET','operation':'play_card','alternating':n=='决斗'}
            r['effects']=[{'op':'DAMAGE','if':'RESPONSE_FAILED','amount':1,'nature':'NORMAL','target':'FAILED_RESPONDER','source':'OTHER_DUEL_PARTICIPANT' if n=='决斗' else 'CARD_USER'}]
            if n=='决斗':r['target']['other']=True
        elif n in ('过河拆桥','顺手牵羊'):
            r['target'].update(other=True,requires_cards_in=['HAND','EQUIPMENT','JUDGE'])
            if n=='顺手牵羊':r['target']['distance']=1
            r['effects']=[{'op':'SELECT_CARD','actor':'CARD_USER','owner':'EFFECT_TARGET','zones':['HAND','EQUIPMENT','JUDGE'],'hidden_hand':'OPAQUE_REFERENCE'},
                          {'op':'CARD_MOVE','to':'DISCARD_PILE' if n=='过河拆桥' else 'CARD_USER_HAND','reason':'discard' if n=='过河拆桥' else 'obtain'}]
        elif n=='火攻':
            r['target'].update(requires_hand=True,allows_self=True)
            r['effects']=[{'op':'REVEAL_HAND_CARD','actor':'EFFECT_TARGET','count':1,'moves_card':False},
              {'op':'OPTIONAL_DISCARD','actor':'CARD_USER','zone':'HAND','count':1,'match':'REVEALED_EFFECTIVE_SUIT'},
              {'op':'DAMAGE','if':'COST_PAID','amount':1,'nature':'FIRE'}]
        elif n=='借刀杀人':
            r['target']={'roles':['WEAPON_HOLDER_AND_SLASH_USER','SLASH_VICTIM'],'count':[2,2],'distinct':True,'living':True,
                         'first':{'other':True,'requires_equipped_weapon':True},'second':{'distance_from_first':'FIRST_ATTACK_RANGE'}}
            r['response']={'card_names':['杀','火杀','雷杀'],'actor':'WEAPON_HOLDER_AND_SLASH_USER','operation':'use_card','target':'SLASH_VICTIM'}
            r['effects']=[{'op':'USE_SLASH','actor':'WEAPON_HOLDER_AND_SLASH_USER','target':'SLASH_VICTIM','if':'RESPONDED'},
                          {'op':'CARD_MOVE','card':'FIRST_TARGET_WEAPON','to':'CARD_USER_HAND','if':'NO_SLASH_USED'}]
        elif n=='无中生有':r['target']['self_only']=True;r['effects']=[{'op':'DRAW','count':2}]
        elif n=='桃园结义':r['effects']=[{'op':'RECOVER','amount':1}]
        elif n=='五谷丰登':r['effects']=[{'op':'REVEAL_DRAW_PILE','count':'ELIGIBLE_TARGET_COUNT','to':'PROCESSING'}, {'op':'SELECT_AND_OBTAIN','actor':'CURRENT_EFFECT_TARGET','count':1}, {'op':'DISCARD_REMAINING_POOL'}]
        elif n=='铁索连环':
            r['target'].update(count=[0,2],allows_self=True)
            r['effects']=[{'op':'TOGGLE_CHAIN'}, {'op':'RECAST_DRAW','count':1,'if':'NO_TARGET','nullifiable':False}]
        elif n in ('乐不思蜀','兵粮寸断','闪电'):
            r['target'].update(self_only=n=='闪电',other=n!='闪电',no_duplicate_name=True)
            if n=='兵粮寸断':r['target']['distance']=1
            condition={'乐不思蜀':{'suit_not':'heart'},'兵粮寸断':{'suit_not':'club'},'闪电':{'suit':'spade','rank_between':[2,9]}}[n]
            r['effects']=[{'op':'CARD_MOVE','to':'TARGET_JUDGE','requires_physical_carrier':True}]
            r['delayed']={'timing':{'event':'PHASE_START_JUDGE'},'judgment_purpose':n,'condition':condition,
                          'success':{'op':'DAMAGE','amount':3,'nature':'THUNDER','source':None} if n=='闪电' else {'op':'SKIP_PHASE','phase':'PLAY' if n=='乐不思蜀' else 'DRAW'},
                          'cleanup':'DISCARD' if n!='闪电' else 'DISCARD_ON_HIT_ELSE_PASS_NEXT_ELIGIBLE_SEAT'}
        else:raise ValueError('Missing rule contract: '+n)
    return r

def build_models(catalog):
    rules=[make_rule(c) for c in catalog['cards']]
    virtual=[]
    for r in rules:
        equip=r['category'] in ('武器','防具','坐骑（-1）','坐骑（+1）')
        virtual.append({'id':r['virtual_template_id'],'name':r['name'],'rule_ref':r['id'],'category':r['category'],
            'is_virtual':True,'source_skill':'REQUIRED_AT_INSTANTIATION','subcards':'DECLARED_PHYSICAL_MATERIALS',
            'attribute_policy':{'suit_policy':'NONE','rank_policy':'UNRESOLVED','color_policy':'DECLARED_BY_TRANSFORMATION'},
            'material_color_policy':'MATERIAL_COLOR_AGREEMENT','no_material_color':None,
            'usage_permission':'SOURCE_SKILL_AND_CURRENT_WINDOW_REQUIRED','normal_validation':True,
            'execution_support':'UNSUPPORTED_PERSISTENT_EQUIPMENT' if equip else 'REQUIRES_ONE_PHYSICAL_CARRIER' if 'delayed' in r else 'SHARED_RULE_EXECUTOR',
            'cost_cards_are_subcards':False})
    copies=[dict(c,rule_ref=c['card_id'],virtual_template_ref=c['card_id']+'.virtual') for c in catalog['copies']]
    return {'schema_version':'card-contract/2.0','rules':rules,'virtual_templates':virtual,'physical_instances':copies,
            'lifecycles':{'CARD_USE':['CARD_USE_DECLARE','CARD_USE_VALIDATE','TARGET_SELECT_BEGIN','TARGET_VALIDATE','CARD_USE_COST','CARD_USE_CONFIRMED','CARD_USING','TARGET_SELECTED','TARGET_SPECIFYING','TARGET_VALIDATE','BECOME_TARGET_CONFIRMING','TARGET_CONFIRMED','BECOME_TARGET','AFTER_TARGET_SPECIFIED','AFTER_BECOME_TARGET','CARD_RESOLVE_BEGIN','TARGET_EFFECT_BEGIN','TARGET_EFFECT_END','CARD_RESOLVE_END','CARD_USE_END'],
                          'CARD_USE_CLEANUP':{'after':'CARD_USE_END','move':'REMAINING_PROCESSING_MATERIALS_TO_DISCARD'},
                          'RESPONSE':['RESPONSE_WINDOW_OPEN','BEFORE_RESPONSE','AFTER_RESPONSE','RESPONSE_WINDOW_CLOSE']}}

@lru_cache(maxsize=1)
def model_bundle():
    return json.loads((ROOT/'模型/卡牌/运行时卡牌模型.json').read_text(encoding='utf-8'))

@lru_cache(maxsize=1)
def registry():
    data=model_bundle()
    return {r['name']:r for r in data['rules']}

def rule_for(name):
    return deepcopy(registry()[name])
