"""Executable programs compiled from the archived advanced-character sources."""

PROGRAMS={
 'ji.machao.qipao':{'stage':'TARGET_CONFIRMED','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.name'},['杀','火杀','雷杀']]}]},
  'effects':[{'op':'DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE','zones':['EQUIPMENT'],'disable_class':'NON_LOCKED','expires':'TURN_END'}]},
 'ji.machao.zhuixi':{'distance_rules':[{'target_no_mount':True,'value':1}],
  'stage':'PHASE_START_FINISH','optional':True,'choice_target':{'other':True},
  'when':{'op':'AND','args':[{'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
    {'op':'ALL_OTHER_LIVING_IN_ATTACK_RANGE','args':[]}]},
  'effects':[{'op':'USE_DECLARED_VIRTUAL_CARD','name':'杀','target':{'ref':'args.target'},
    'authorized_stage':'PHASE_START_FINISH','ignore_limit':False}]},
 'ji.guanyu.yihan':{'active':True,'limit':1,'limit_scope':'PHASE',
  'target':{'other':True,'requires_hand':True},
  'hand_offer':{'zones':['HAND'],'choice':['GIVE','SLASH'],'slash_ignore_limit':True},
  'effects':[{'op':'REVEAL_ONE_THEN_OFFER_OR_SLASH'}]},
 'ji.guanyu.wuwei':{'active':True,'target':{'other':False},
  'condition':{'op':'ROUND_SKILL_AVAILABLE','args':[]},
  'round_budget':{'base':1,'damage_dealt':True,'damage_received':True,'maximum':5},
  'escalating_discard':{'zones':['HAND','EQUIPMENT'],'base':1,'increment':1,'scope':'PHASE',
    'target_zones':['HAND','EQUIPMENT'],'damage':1,'nature':'THUNDER'},
  'effects':[{'op':'PAY_ESCALATING_DISCARD'},{'op':'DISCARD_TARGET_THEN_COMPARE_RANKS'}]},
 'ji.luxun.qianmou':{
  'listeners':[
   {'stage':'MATCH_START','optional':True,'when':True,
    'choice_cards':{'zones':['HAND'],'min':0,'max':2},
    'effects':[{'op':'DISCARD_SELECTED'},
       {'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值',
        'value':{'op':'MUL','args':[3,{'op':'SELECTED_COUNT','args':[]}]}}]},
   {'stage':'COUNTER_CHANGED','optional':False,
    'when':{'op':'AND','args':[
      {'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
      {'op':'EQ','args':[{'ref':'event.payload.counter'},'谋略值']},
      {'op':'NE','args':[{'ref':'event.payload.old'},{'ref':'event.payload.new'}]},
      {'op':'EQ','args':[{'op':'RESOURCE','args':[{'ref':'owner'},'谋略值']},
                        {'op':'HAND_COUNT','args':[{'ref':'owner'}]}]}]},
    'effects':[{'op':'DRAW','player':{'ref':'owner'},'count':2}]}]},
 'ji.luxun.weiwo':{
  'active':True,'target':{'other':False},
  'resource_modes':{'resource':'谋略值','minimum_x':1,'limit':1,'scope':'PHASE',
                    'modes':['DAMAGE','DISCARD'],'discard_zones':['HAND','EQUIPMENT']},
  'effects':[{'op':'RESOURCE_MODE_RESOLVE','damage':1,'nature':'NORMAL'},
             {'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值','value':2}]},
 'ji.xiaoqiao.tongxin':{
  'active':True,'limit':1,'limit_scope':'PHASE','target':{'other':True},
  'initial_state':{'rhythm':'PING'},'public_states':['rhythm'],
  'rhythm_transfer':{'state_key':'rhythm','states':['PING','ZE'],'zones':['HAND']},
  'effects':[{'op':'RHYTHM_TRANSFER'}],
  'listeners':[{'stage':'CARD_USING','optional':False,
    'when':{'op':'FIRST_USED_CATEGORY_IN_PLAY','args':[]},
    'effects':[{'op':'FLIP_RHYTHM_RESET_QUOTA','state_key':'rhythm','states':['PING','ZE']}]}]},
 'ji.xiaoqiao.shaoyan':{
  'stage':'AFTER_BECOME_TARGET','optional':True,'limit':1,'limit_scope':'TURN',
  'when':{'op':'AND','args':[
    {'op':'EQ','args':[{'ref':'event.target'},{'ref':'owner'}]},
    {'op':'NE','args':[{'ref':'event.source'},{'ref':'owner'}]},
    {'op':'GT','args':[{'op':'HAND_COUNT','args':[{'ref':'event.source'}]},
                      {'op':'HAND_COUNT','args':[{'ref':'owner'}]}]}]},
  'effects':[{'op':'DRAW','player':{'ref':'owner'},'count':1}]},
 'ji.zhangfei.hanxing':{
  'public_turn_marks':['next_damage_bonus'],
  'listeners':[
   {'stage':'CARD_USE_END','optional':False,
    'when':{'op':'FIRST_SELF_TARGET_USE_IN_TURN','args':[]},
    'effects':[{'op':'SET_MARK','scope':'TURN','mark':'next_damage_bonus','value':1}]},
   {'stage':'DAMAGE_CAUSING','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
                            {'op':'GT','args':[{'op':'MARK','args':[{'ref':'owner'},'next_damage_bonus']},0]}]},
    'effects':[{'op':'RESERVE_NEXT_DAMAGE_BONUS','mark':'next_damage_bonus'}]}]},
 'ji.zhangfei.hupo':{
  'active':True,'target':{'other':True,'requires_hand':True},
  'condition':{'op':'REVEAL_CONTROL_AVAILABLE','args':[]},
  'reveal_control':{'modes':['COMMON_NAME','OTHER_UNIQUE'],'limit':1,'scope':'PHASE'},
  'effects':[{'op':'REVEAL_HANDS_THEN_CONTROL','common_names_discard_all':True,
              'unique_name_discard_one':True}]},
 'ji.zhouyu.yingrui':{
  'listeners':[
   {'stage':'PHASE_END_DRAW','optional':False,
    'when':{'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
    'effects':[{'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值','value':4}]},
   {'stage':'DEATH_END','optional':False,
    'when':{'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
    'effects':[{'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值','value':4}]}]},
 'ji.zhouyu.fenli':{
  'active':True,'limit':1,'limit_scope':'PHASE','continue_after_owner_death':True,
  'condition':{'op':'GE','args':[{'op':'RESOURCE','args':[{'ref':'owner'},'谋略值']},2]},
  'target':{'min':1,'max':2,'adjacent_pair':True,'requires_cards':True},
  'costs':[{'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值','value':-2}],
  'effects':[{'op':'DISCARD_ONE_EACH','zones':['HAND','EQUIPMENT']},
             {'op':'OPTIONAL_SAME_COLOR_DAMAGE','resource':'谋略值','cost':2},
             {'op':'DAMAGE_SELECTED_AT','index':0,'amount':1,'nature':'FIRE'},
             {'op':'DAMAGE_SELECTED_AT','index':1,'amount':1,'nature':'FIRE'}]},
 'ji.lvbu.wushuang':{
  'queries':[{'property':'slash_response_count','value':2},
             {'property':'duel_response_count','value':2}]},
 'ji.lvbu.xiaohu':{
  'queries':[{'property':'slash_extra_target_count','operation':'ADD','value':1}],
  'active':True,'limit':1,'limit_scope':'PHASE',
  'cards':{'zones':['HAND'],'min':1,'max':1},
  'costs':[{'op':'DISCARD_SELECTED'}],
  'effects':[{'op':'FIND_GAIN','player':{'ref':'owner'},'zones':['DRAW_PILE'],
              'selector':{'names':['杀']},'count':1,'selection':'FIRST_IN_ZONE_ORDER'}]},
 'ji.sunshangxiang.xiaojie':{
  'active':True,'cards':{'scope':'SELF_HAND_OR_FIELD','zones':['HAND','EQUIPMENT','JUDGE'],'min':1,'max':1},
  'condition':{'op':'ROUND_SKILL_AVAILABLE','args':[]},
  'round_budget':{'base':1,'damage_dealt':True,'damage_received':True,'maximum':5},
  'field_virtual':{'outputs':['杀','酒'],'own_material_quota_exempt':True,
                   'disable_after_non_equipment':'TURN_END','target_damage_bonus':1},
  'effects':[{'op':'DISCARD_FIELD_FOR_VIRTUAL'},{'op':'AFTER_VIRTUAL_TARGET_BONUS'}]},
 'ji.sunshangxiang.jiaohao':{
  'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'requires_hand':True,'hand_delta_max':3},
  'effects':[{'op':'SIMULTANEOUS_REVEAL_UNTIL_CATEGORY_MATCH',
              'discard_unrevealed':True,'gain_categories_except':['基本牌']}]},
}

# Output names come from the same structured card registry as normal card use.
from .ji_draw_support import PROGRAMS as _draw_support_programs
PROGRAMS.update(_draw_support_programs)
from .ji_turn_growth import PROGRAMS as _turn_growth_programs
PROGRAMS.update(_turn_growth_programs)
from .ji_damage_guard import PROGRAMS as _damage_guard_programs
PROGRAMS.update(_damage_guard_programs)
from .ji_contest import PROGRAMS as _contest_programs
PROGRAMS.update(_contest_programs)
from .zhu_lu_mechanisms import PROGRAMS as _zhulu_programs
PROGRAMS.update(_zhulu_programs)
from .ji_talent_control import PROGRAMS as _talent_control_programs
PROGRAMS.update(_talent_control_programs)
from .ji_memory_support import PROGRAMS as _memory_support_programs
PROGRAMS.update(_memory_support_programs)
from .ji_martial_choices import PROGRAMS as _martial_choices_programs
PROGRAMS.update(_martial_choices_programs)
from .ji_zhaoyun import PROGRAMS as _zhaoyun_programs
PROGRAMS.update(_zhaoyun_programs)
from .card_models import registry as _card_registry
_basic_tricks=[n for n,r in _card_registry().items() if r['category']=='基本牌' or r['category']=='锦囊牌' and not r.get('delayed')]
PROGRAMS.update({
 'ji.guojia.suanlue':{'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,
   'outputs':_basic_tricks,'turn_limit':1,'use_only':True,
   'history':{'kind':'LAST_CARD','scope':'TURN','resource':'谋略值','cost':1}}},
 'ji.guojia.dingce':{'listeners':[
   {'stage':'MATCH_START','when':True,'optional':False,
    'effects':[{'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值','value':3}]},
   {'stage':'TURN_END','when':True,'optional':False,
    'effects':[{'op':'RESOURCE_ADD','player':{'ref':'owner'},'resource':'谋略值',
      'value':{'op':'USED_CATEGORY_COUNT','args':[]}}]}]},
 'ji.caiwenji.beijia':{'initial_state':{'rhythm':'PING'},'public_states':['rhythm'],
   'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'outputs':_basic_tricks,
    'turn_limit':1,'use_only':True,'history':{'kind':'RHYTHM_RANK','scope':'MATCH',
      'skill_id':'ji.蔡文姬.skill_1','state_key':'rhythm','states':['PING','ZE']}},
   'listeners':[{'stage':'CARD_USING','when':{'op':'EQUAL_PREVIOUS_USED_RANK_IN_PLAY','args':[]},'optional':False,
      'effects':[{'op':'FLIP_RHYTHM_RESET_QUOTA','state_key':'rhythm','states':['PING','ZE'],'quota_scope':'TURN'}]}]},
 'ji.caiwenji.sifu':{'active':True,'rank_gain':{'modes':['USED','UNUSED'],'limit':1,'scope':'PHASE'},
    'effects':[{'op':'RANDOM_GAIN_SELECTED_RANK'}]},

 # 一将/将1/张春华 绝情: 锁定技，你即将造成的伤害视为失去体力。
 'annual.zhangchunhua.jueqing':{'queries':[{'property':'damage_resolution','value':'LOSE_HP'}]},

 # 一将/将1/张春华 伤逝: 当你的手牌数小于X时，你可以将手牌摸至X张
 # （X为你已损失的体力值数）。原文未限定唯一时点，按手牌减少、失去体力、
 # 受到伤害、准备阶段开始四个节点检查；摸至X后条件即为假。
 'annual.zhangchunhua.shangshi':{'listeners':[
   {'stage':'AFTER_CARD_MOVE','optional':True,
    'when':{'op':'AND','args':[
      {'op':'GT','args':[{'op':'LOST_HAND_COUNT','args':[{'ref':'owner'}]},0]},
      {'op':'GT','args':[{'op':'LOST_HP','args':[{'ref':'owner'}]},
        {'op':'HAND_COUNT','args':[{'ref':'owner'}]}]}]},
    'effects':[{'op':'DRAW_TO','player':{'ref':'owner'},
      'limit':{'op':'LOST_HP','args':[{'ref':'owner'}]}}]},
   {'stage':'AFTER_LOSE_HP','optional':True,
    'when':{'op':'AND','args':[
      {'op':'EQ','args':[{'ref':'event.target'},{'ref':'owner'}]},
      {'op':'GT','args':[{'op':'LOST_HP','args':[{'ref':'owner'}]},
        {'op':'HAND_COUNT','args':[{'ref':'owner'}]}]}]},
    'effects':[{'op':'DRAW_TO','player':{'ref':'owner'},
      'limit':{'op':'LOST_HP','args':[{'ref':'owner'}]}}]},
   {'stage':'AFTER_DAMAGE','optional':True,
    'when':{'op':'AND','args':[
      {'op':'EQ','args':[{'ref':'event.target'},{'ref':'owner'}]},
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]},
      {'op':'GT','args':[{'op':'LOST_HP','args':[{'ref':'owner'}]},
        {'op':'HAND_COUNT','args':[{'ref':'owner'}]}]}]},
    'effects':[{'op':'DRAW_TO','player':{'ref':'owner'},
      'limit':{'op':'LOST_HP','args':[{'ref':'owner'}]}}]},
   {'stage':'PHASE_START_PREPARE','optional':True,
    'when':{'op':'AND','args':[
      {'op':'EQ','args':[{'ref':'event.source'},{'ref':'owner'}]},
      {'op':'GT','args':[{'op':'LOST_HP','args':[{'ref':'owner'}]},
        {'op':'HAND_COUNT','args':[{'ref':'owner'}]}]}]},
    'effects':[{'op':'DRAW_TO','player':{'ref':'owner'},
      'limit':{'op':'LOST_HP','args':[{'ref':'owner'}]}}]}]},
})
