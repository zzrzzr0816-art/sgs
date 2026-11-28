"""Executable programs for the 神话再临 packages.

Each program is the single structured rule body for one reviewed skill. Rule
parameters live here; the shared interpreter stays in ``standard_runtime`` and
generic helpers stay in ``general_mechanisms``.
"""

OWNER={'ref':'owner'}
SOURCE={'ref':'event.source'}
TARGET={'ref':'event.target'}
ARG_TARGET={'ref':'args.target'}
ONE_DRAW={'op':'DRAW','player':OWNER,'count':1}

PROGRAMS={
 # 神话/风/魏延 狂骨: 锁定技，对距离1以内角色造成1点伤害后，回复1点体力并摸1张牌。
 'myth.weiyan.kuanggu':{
  'stage':'AFTER_DAMAGE','optional':False,
  'when':{'op':'AND','args':[
    {'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'DISTANCE_LE','args':[OWNER,TARGET,1]},
    {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
  'repeat':{'ref':'event.payload.final_amount'},
  'effects':[{'op':'RECOVER','target':OWNER,'amount':1},
             {'op':'DRAW','player':OWNER,'count':1}]},

 # 神话/风/曹仁 据守: 结束阶段，若你于出牌阶段未造成过伤害，你可以摸三张牌。
 'myth.caoren.jushou':{
  'stage':'PHASE_START_FINISH','optional':True,
  'when':{'op':'AND','args':[
    {'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'EQ','args':[{'op':'PHASE_DAMAGE_DEALT','args':[OWNER,'PLAY']},0]}]},
  'effects':[{'op':'DRAW','player':OWNER,'count':3}]},

 # 神话/火/庞德 猛进: 当你使用【杀】指定目标后，你可以弃置目标角色1张牌。
 'myth.pangde.mengjin':{
  'stage':'TARGET_CONFIRMED','optional':True,
  'when':{'op':'AND','args':[
    {'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.name'},['杀','火杀','雷杀']]},
    {'op':'GT','args':[{'op':'OWN_CARD_COUNT','args':[TARGET]},0]}]},
  'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1,'owner':TARGET},
  'effects':[{'op':'DISCARD_SELECTED'}]},

 # 神话/火/卧龙诸葛 八阵: 锁定技，当你没装备防具时，始终视为你装备着【八卦阵】。
 'myth.wolong.bazhen':{
  'queries':[{'property':'virtual_armor','value':'八卦阵',
    'when':{'op':'NO_EQUIPMENT_SLOT','args':[OWNER,'armor']}}]},

 # 神话/火/卧龙诸葛 火计: 你可以将一张红色手牌当【火攻】使用。
 'myth.wolong.huaji':{
  'conversion':{'zones':['HAND'],'count':1,'color':'red','outputs':['火攻'],
    'active_outputs':['火攻'],'category':'锦囊牌'}},

 # 神话/神/神关羽 武神: 红色牌当杀使用或打出；方块杀无距离限制，红桃杀无次数限制。
 'myth.shenguanyu.wushen':{
  'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'color':'red','outputs':['杀'],'active_outputs':['杀']},
  'queries':[{'property':'slash_distance_unlimited_suits','value':['diamond']},
             {'property':'slash_limit_unlimited_suits','value':['heart']}]},

 # 神话/火/卧龙诸葛 看破: 你可以将一张黑色手牌当作【无懈可击】使用。
 'myth.wolong.kanpo':{
  'conversion':{'zones':['HAND'],'count':1,'color':'black','outputs':['无懈可击'],
    'use_only':True,'category':'锦囊牌'}},

 # 神话/火/袁绍 乱击: 你可以将两张花色相同的手牌当【万箭齐发】使用。
 'myth.yuanshao.luanji':{
  'conversion':{'zones':['HAND'],'count':2,'suit_match':True,
    'outputs':['万箭齐发'],'active_outputs':['万箭齐发'],'category':'锦囊牌'}},

 # 神话/风/夏侯渊 神速: 选择跳过判定与摸牌阶段，或跳过出牌阶段，
 # 每选择一项便视为使用一张无视距离和防具的【杀】。
 'myth.xiahouyuan.shensu':{
  'listeners':[
   {'stage':'PHASE_START_JUDGE','optional':True,
    'when':{'op':'EQ','args':[SOURCE,OWNER]},
    'choice_target':{'living':True,'other':True},
    'effects':[
      {'op':'USE_DECLARED_VIRTUAL_CARD','name':'杀','target':ARG_TARGET,
       'authorized_stage':'PHASE_START_JUDGE','ignore_limit':False,
       'ignore_distance':True,'ignore_armor':True},
      {'op':'SKIP_CURRENT_PHASE','player':OWNER},
      {'op':'SKIP_PHASE','player':OWNER,'phase':'DRAW'}]},
   {'stage':'PHASE_START_PLAY','optional':True,
    'when':{'op':'EQ','args':[SOURCE,OWNER]},
    'choice_target':{'living':True,'other':True},
    'effects':[
      {'op':'USE_DECLARED_VIRTUAL_CARD','name':'杀','target':ARG_TARGET,
       'authorized_stage':'PHASE_START_PLAY','ignore_limit':False,
       'ignore_distance':True,'ignore_armor':True},
      {'op':'SKIP_CURRENT_PHASE','player':OWNER}]}]},

 # 神话/山/孙策 激昂: 使用【决斗】或红色【杀】指定目标后，或成为其目标后，摸一张牌。
 'myth.sunce.jiang':{
  'listeners':[
   {'stage':'TARGET_CONFIRMED','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'RED_SLASH_OR_DUEL'}]},
    'effects':[ONE_DRAW]},
   {'stage':'AFTER_BECOME_TARGET','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'RED_SLASH_OR_DUEL'}]},
    'effects':[ONE_DRAW]}]},

 # 神话/山/孙策 魂姿: 觉醒技，准备阶段体力为1时减1点体力上限并获得英姿、英魂。
 'myth.sunce.hunzi':{
  'stage':'PHASE_START_PREPARE','optional':False,'limit':1,'limit_scope':'MATCH',
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'EQ','args':[{'op':'HP','args':[OWNER]},1]}]},
  'effects':[{'op':'AWAKEN_GRANT','max_hp':-1,
    'skills':['myth.孙策.skill_3','myth.孙策.skill_4']}]},

 # 神话/山/孙策 英魂: 准备阶段若已受伤，令一名其他角色摸X弃1或摸1弃X。
 'myth.sunce.yinghun':{
  'stage':'PHASE_START_PREPARE','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'GT','args':[{'op':'LOST_HP','args':[OWNER]},0]}]},
  'choice_target':{'living':True,'other':True},
  'effects':[{'op':'YINGHUN_RESOLVE','target':ARG_TARGET,
    'lost_hp':{'op':'LOST_HP','args':[OWNER]}}]},

 # 神话/山/刘禅 享乐: 锁定技，成为【杀】的目标后，除非使用者弃一张基本牌，否则此【杀】对你无效。
 'myth.liushan.xiangle':{
  'stage':'AFTER_BECOME_TARGET','optional':False,
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.name'},['杀','火杀','雷杀']]}]},
  'effects':[{'op':'XIANGLE_DEMAND'}]},

 # 神话/山/刘禅 放权: 跳过出牌阶段，本回合结束后可弃一张手牌令一名其他角色获得额外回合。
 'myth.liushan.fangquan':{
  'active':True,
  'effects':[{'op':'FANGQUAN_SKIP'}],
  'listeners':[{'stage':'TURN_END','optional':True,
    'when':{'op':'FANGQUAN_ARMED'},
    'choice_cards':{'zones':['HAND'],'min':1,'max':1},
    'choice_target':{'living':True,'other':True},
    'effects':[{'op':'DISCARD_SELECTED'},{'op':'FANGQUAN_GRANT','target':ARG_TARGET}]}]},

 # 神话/山/张昭张纮 直谏: 出牌阶段将一张手牌装备置入一名其他角色装备区，然后摸两张牌。
 'myth.zhangzhao.zhijian':{
  'active':True,
  'cards':{'zones':['HAND'],'min':1,'max':1,
    'categories':['武器','防具','坐骑（-1）','坐骑（+1）']},
  'target':{'other':True},
  'effects':[{'op':'ZHIJIAN_PLACE','target':ARG_TARGET},
             {'op':'DRAW','player':OWNER,'count':2}]},

 # 神话/山/张昭张纮 固政: 其他角色弃牌阶段结束时，令其获得一张弃置的手牌，你获得其余弃置的牌。
 'myth.zhangzhao.guzheng':{
  'stage':'PHASE_END_DISCARD','optional':True,
  'when':{'op':'AND','args':[{'op':'NE','args':[SOURCE,OWNER]},
    {'op':'GT','args':[{'op':'COUNT','args':[
      {'op':'DISCARD_PHASE_CARDS','args':[SOURCE,None]}]},0]}]},
  'effects':[{'op':'GUZHENG_RETURN'}]},

 # 神话/山/蔡文姬 悲歌: 每回合限一次，角色受【杀】伤害后可弃一张手牌，
 # 红色令其摸两张牌，黑色视为你对其使用一张【杀】。
 'myth.caiwenji.beige':{
  'listeners':[
   {'stage':'AFTER_DAMAGE','optional':True,'limit':1,'limit_scope':'TURN',
    'when':{'op':'AND','args':[
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]},
      {'op':'IN','args':[{'op':'DAMAGE_CARD_NAME'},['杀','火杀','雷杀']]}]},
    'choice_cards':{'zones':['HAND'],'min':1,'max':1},
    'effects':[{'op':'BEIGE_RESOLVE'}]},
   {'stage':'CARD_USE_END','optional':False,
    'when':{'op':'BEIGE_QUEUED'},
    'effects':[{'op':'BEIGE_FLUSH'}]}]},

 # 神话/山/蔡文姬 断肠: 锁定技，死亡时令杀死你的角色本局不能使用【桃】。
 'myth.caiwenji.duanchang':{
  'stage':'DEATH_EFFECT','optional':False,'persistent_rule':True,
  'when':{'op':'EQ','args':[TARGET,OWNER]},
  'effects':[{'op':'DUANCHANG_PROHIBIT','names':['桃'],'operations':['USE','PLAY']}]},

 # 神话/火/太史慈 天义: 出牌阶段限一次，与一名角色拼点；
 # 赢则本阶段可多用一张【杀】、无距离限制且可多选一个目标，没赢则本回合不能使用【杀】。
 'myth.taishici.tianyi':{
  'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'count':1,'requires_hand':True},
  'contest':{'participants':'OWNER_AND_TARGETS','target_max':1},
  'queries':[
   {'property':'slash_limit','operation':'ADD','value':1,
    'when':{'op':'TIANYI_WON'}},
   {'property':'slash_distance_unlimited','value':True,
    'when':{'op':'TIANYI_WON'}},
   {'property':'slash_extra_target_count','operation':'ADD','value':1,
    'when':{'op':'TIANYI_WON'}}],
  'effects':[{'op':'CONTEST_RESOLVE'},{'op':'TIANYI_RESULT'}]},

 # 神话/火/荀彧 驱虎: 出牌阶段限一次，与一名体力值大于你的角色拼点；
 # 赢则其对你指定的一名其攻击范围内角色造成1点伤害，没赢则其对你造成1点伤害。
 'myth.xunyu.quhu':{
  'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'count':1,'requires_hand':True},
  'contest':{'participants':'OWNER_AND_TARGETS','target_max':1,'target_hp_greater':True},
  'effects':[{'op':'CONTEST_RESOLVE'},{'op':'QUHU_RESULT'}]},

 # 神话/火/荀彧 节命: 受到伤害后，令一名角色将手牌摸至其体力上限张（最多五张）。
 'myth.xunyu.jieming':{
  'stage':'AFTER_DAMAGE','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
  'choice_target':{'living':True},
  'effects':[{'op':'JIEMING_DRAW_TO','target':ARG_TARGET,'maximum':5}]},

 # 神话/火/庞统 连环: 梅花手牌当【铁索连环】使用或重铸；摸牌阶段额外摸X张（X为连环角色数，至多3）。
 'myth.pangtong.lianhuan':{
  'conversion':{'zones':['HAND'],'count':1,'suit':'club','outputs':['铁索连环'],
    'active_outputs':['铁索连环'],'category':'锦囊牌'},
  'listeners':[{'stage':'DRAW_MODIFY','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'EQ','args':[{'ref':'event.payload.reason'},'phase_draw']}]},
    'effects':[{'op':'EVENT_ADD','field':'count',
      'value':{'op':'CAPPED_CHAINED_COUNT','args':[3]}}]}]},

 # 神话/火/庞统 涅槃: 每局限一次，濒死时可弃置区域里的所有牌，摸三张并将体力回复至3点；
 # 此后其造成的伤害均视为火焰伤害。
 'myth.pangtong.niepan':{
  'stage':'DYING_ENTER','optional':True,'limit':1,'limit_scope':'MATCH',
  'when':{'op':'EQ','args':[TARGET,OWNER]},
  'effects':[{'op':'NIRVANA_RESOLVE','draw':3,'recover_to':3}],
  'listeners':[{'stage':'DAMAGE_CREATED','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'NIRVANA_FIRED'}]},
    'effects':[{'op':'EVENT_SET','field':'nature','value':'FIRE'}]}]},

 # 神话/火/颜良文丑 双雄: 摸牌阶段改为展示牌堆顶两张牌并获得其中一张；
 # 此回合可将与该牌颜色不同的手牌当【决斗】使用。
 'myth.yanliangwenchou.shuangxiong':{
  'stage':'PHASE_START_DRAW','optional':True,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'SHUANGXIONG_REPLACE','reveal':2}],
  'conversion':{'zones':['HAND'],'count':1,'outputs':['决斗'],
    'active_outputs':['决斗'],'category':'锦囊牌','active_phase':True},
  'dynamic_conversion':{'kind':'DIFFERENT_COLOR_FROM_RECORDED'}},

 # 神话/林/孟获 祸首: 【南蛮入侵】对你无效；其他角色受到【南蛮入侵】伤害时，
 # 你可以弃置1张手牌，令此伤害+1。
 'myth.mengzhuo.huoshou':{
  'queries':[{'property':'card_effect_immune','value':['南蛮入侵']}],
  'listeners':[{'stage':'DAMAGE_MODIFY','optional':True,
   'when':{'op':'AND','args':[
     {'op':'EQ','args':[{'ref':'event.payload.card_view.name'},'南蛮入侵']},
     {'op':'NE','args':[TARGET,OWNER]},
     {'op':'GT','args':[{'op':'HAND_COUNT','args':[OWNER]},0]}]},
   'choice_cards':{'zones':['HAND'],'min':1,'max':1},
   'effects':[{'op':'DISCARD_SELECTED'},{'op':'NANMAN_DAMAGE_BOOST'}]}]},

 # 神话/阴/严颜 拒战: 成为其他角色使用杀的目标后各摸一张，其本回合不能再对你使用牌；
 # 你使用杀指定目标后获得其一张牌，然后你本回合不能再对其使用牌。
 'myth.yanyan.juzhan':{
  'listeners':[{'stage':'TARGET_CONFIRMED','optional':True,
   'when':{'op':'USED_CARD_IS_SLASH'},'effects':[{'op':'JUZHAN_CONFIRM'}]}],
  'queries':[{'property':'use_against_prohibited','value':{'op':'JUZHAN_TARGETS'}}]},

 # 神话/林/孟获 再起: 摸牌阶段，若已发动次数小于7，可改为亮出牌堆顶x+1张，
 # 获得其中一种颜色的所有牌（x为已发动次数）。
 'myth.mengzhuo.zaiqi':{
  'stage':'PHASE_START_DRAW','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'ZAIQI_AVAILABLE'}]},
  'effects':[{'op':'ZAIQI_REVEAL'}]},

 # 神话/林/贾诩 完杀: 锁定技，你的回合内，不处于濒死状态的其他角色不能使用【桃】；
 # 出牌阶段开始时令一名体力大于1的角色失去1点体力，阶段结束时其回复1点体力。
 'myth.jiaxu.wansha':{
  'queries':[{'property':'turn_card_use_prohibited','value':{'op':'WANSHA_PROHIBITION'}}],
  'stage':'PHASE_START_PLAY','optional':False,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'WANSHA_LOSE_HP'}],
  'listeners':[{'stage':'PHASE_END_PLAY','optional':False,
   'when':{'op':'EQ','args':[SOURCE,OWNER]},
   'effects':[{'op':'WANSHA_RECOVER'}]}]},

 # 神话/林/贾诩 乱武: 限定技，出牌阶段获得1张【杀】，令所有角色依次选择：
 # 对除你以外距离最小的另一名角色使用一张【杀】，或失去1点体力。
 'myth.jiaxu.luanwu':{
  'active':True,'limited':True,'limit':1,'limit_scope':'MATCH',
  'effects':[{'op':'FIND_GAIN','zones':['DRAW_PILE'],'selection':'FIRST_IN_ZONE_ORDER',
    'selector':{'names':['杀']},'count':1,'player':OWNER},
   {'op':'LUANWU_RESOLVE'}],
  'listeners':[{'stage':'CARD_USE_END','optional':False,
   'when':{'op':'LUANWU_PENDING'},
   'effects':[{'op':'LUANWU_RESOLVE'}]}]},

 # 神话/林/贾诩 帷幕: 锁定技，你不能被选择为黑色锦囊牌的目标。
 'myth.jiaxu.weimu':{
  'kernel_constraints':{'black_trick_target_prohibited':True},
  'queries':[{'property':'black_trick_target_prohibited','value':True}]},

 # 神话/林/鲁肃 好施: 摸牌阶段可多摸两张，然后若手牌数大于5，
 # 将一半（向下取整）交给手牌最少的一名其他角色。
 'myth.lusu.haoshi':{
  'stage':'PHASE_START_DRAW','optional':True,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'HAOSHI_GIVE'}]},

 # 神话/林/鲁肃 缔盟: 出牌阶段限一次，交换两名其他角色的手牌，
 # 并弃置等于其手牌数差值的牌。
 'myth.lusu.dimeng':{
  'active':True,'limit':1,
  'condition':{'op':'DIMENG_LEGAL'},
  'target':{'count':2,'other':True},
  'effects':[{'op':'DIMENG_SWAP'}]},

 # 神话/神/神曹操 归心: 受到1点伤害后，可以获得每名其他角色区域里的一张牌；
 # 若以此法获得的牌数大于3，翻面。
 'myth.shencaocao.guixin':{
  'stage':'AFTER_DAMAGE','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
  'effects':[{'op':'GAIN_ONE_FROM_EACH_OTHER','zones':['HAND','EQUIPMENT','JUDGE']},
   {'op':'IF','condition':{'op':'GT','args':[{'ref':'args.gained_from_each'},3]},
    'then':[{'op':'TURN_OVER','player':OWNER}]}]},

 # 神话/神/神曹操 飞影: 锁定技，其他角色计算与你的距离+1。
 'myth.shencaocao.feiyin':{'distance_rules':[{'incoming':True,'value':1}]},

 # 神话/雷/陈到 往烈: 出牌阶段，你使用的第一张牌无距离限制。
 # 当你于出牌阶段使用一张牌时，你可令此牌不能被响应，然后本回合你不能再使用牌。
 'myth.陈到.skill_1':{
  'listeners':[
   {'stage':'CARD_USE_CONFIRMED','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'EQ','args':[{'ref':'world.phase_state.phase'},'PLAY']},
      {'op':'EQ','args':[{'ref':'event.event_type'},'CARD_USE']}]},
    'effects':[{'op':'WANGLIE_COUNT'}]},
   {'stage':'CARD_USE_CONFIRMED','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'EQ','args':[{'ref':'world.phase_state.phase'},'PLAY']},
      {'op':'EQ','args':[{'ref':'event.event_type'},'CARD_USE']}]},
    'effects':[{'op':'WANGLIE_SEAL'}]}],
  'queries':[
   {'property':'slash_distance_unlimited','when':{'op':'FIRST_CARD_OF_PLAY'},'value':True},
   {'property':'trick_distance_unlimited','when':{'op':'FIRST_CARD_OF_PLAY'},'value':True}]},

 # 神话/神/神吕布 狂暴: 锁定技，游戏开始时获得2枚“暴怒”；造成或受到1点伤害后获得1枚。
 'myth.shenlvbu.baonu':{
  'listeners':[
   {'stage':'MATCH_START','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'BAONU_START','resource':'暴怒','value':2}]},
   {'stage':'AFTER_DAMAGE','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'LIVING','args':[OWNER]},
      {'op':'OR','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'EQ','args':[TARGET,OWNER]}]},
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
    'effects':[{'op':'BAONU_GAIN','resource':'暴怒'}]}]},

 # 神话/神/神吕布 无谋: 锁定技，使用普通锦囊牌时，弃1枚“暴怒”或失去1点体力。
 'myth.shenlvbu.wumou':{
  'stage':'CARD_USING','optional':False,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'EQ','args':[{'ref':'event.payload.card_view.category'},'锦囊牌']},
    {'op':'NOT_IN','args':[{'ref':'event.payload.card_view.name'},
      ['乐不思蜀','兵粮寸断','闪电']]}]},
  'effects':[{'op':'WUMOU','resource':'暴怒'}]},

 # 神话/神/神吕布 无双: 锁定技，杀需两张闪；决斗每次需打出两张杀。
 'myth.shenlvbu.wushuang':{
  'queries':[{'property':'slash_response_count','value':2},
             {'property':'duel_response_count','value':2}]},

 # 神话/神/神吕布 神愤: 出牌阶段限一次，弃6枚“暴怒”，对所有其他角色各造成1点伤害，
 # 这些角色依次弃置装备区所有牌，再依次弃置四张手牌，最后你翻面。
 'myth.shenlvbu.shenfen':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'condition':{'op':'GE','args':[{'op':'RESOURCE','args':[OWNER,'暴怒']},6]},
  'effects':[{'op':'SHENFEN','resource':'暴怒','cost':6,'hand_discard':4}]},

 # 神话/神/神吕蒙 涉猎: 摸牌阶段，可改为亮出牌堆顶五张牌，获得其中每种花色各一张。
 'myth.shenlvmeng.shelie':{
  'stage':'PHASE_START_DRAW','optional':True,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'SHELIE','count':5}]},

 # 神话/神/神吕蒙 攻心: 出牌阶段限一次，观看一名其他角色手牌，
 # 可展示其中一张红色牌，然后获得之或置于牌堆顶。
 'myth.shenlvmeng.gongxin':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'target':{'other':True,'requires_hand':True},
  'effects':[{'op':'GONGXIN'}]},

 # 神话/神/神周瑜 琴音: 弃牌阶段弃置至少两张牌，则本阶段结束时，
 # 可令所有角色回复或失去1点体力。
 'myth.shenzhouyu.qinyin':{
  'stage':'PHASE_END_DISCARD','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'GT','args':[{'op':'COUNT','args':[
      {'op':'DISCARD_PHASE_CARDS','args':[OWNER,None]}]},1]}]},
  'effects':[{'op':'QINYIN'}]},

 # 神话/神/神周瑜 业炎: 限定技，出牌阶段，可分配3点火焰伤害；
 # 若对一名角色分配超过1点，须先弃置四张花色各不相同的手牌并失去3点体力。
 'myth.shenzhouyu.yeyan':{
  'active':True,'limited':True,'limit':1,'limit_scope':'MATCH',
  'effects':[{'op':'YEYAN','suits':4,'hp':3}]},

 # 神话/神/神太史慈 笃烈: 锁定技，成为体力值大于你的角色使用杀的目标时判定，红桃则取消之。
 'myth.shentaishici.dulie':{
  'stage':'AFTER_BECOME_TARGET','optional':False,
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.name'},['杀','火杀','雷杀']]},
    {'op':'LIVING','args':[SOURCE]},
    {'op':'GT','args':[{'op':'HP','args':[SOURCE]},{'op':'HP','args':[OWNER]}]}]},
  'effects':[{'op':'JUDGE_BRANCH','branches':[
    {'condition':{'op':'EQ','args':[{'ref':'judgment.suit'},'heart']},
     'effects':[{'op':'TARGET_FLAG','field':'effect_nullified','value':True}]}]}]},

 # 神话/神/神太史慈 破围: 使命技。围标记逐回合下移；有围角色受伤后弃标记；
 # 有围角色回合开始时二选一；使命成功获得“神著”，失败则回复至1点并清空围标记与装备。
 'myth.shentaishici.powwei':{
  'listeners':[
   {'stage':'MATCH_START','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'POWEI_START','resource':'围'}]},
   {'stage':'TURN_START','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'POWEI_MOVE','resource':'围',
      'reward_skills':['myth.神太史慈.skill_3']}]},
   {'stage':'AFTER_DAMAGE','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'LIVING','args':[OWNER]},
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]},
      {'op':'GT','args':[{'op':'MARK_COUNT','args':[TARGET,'围']},0]}]},
    'effects':[{'op':'POWEI_REMOVE','resource':'围'}]},
   {'stage':'DYING_ENTER','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'LIVING','args':[OWNER]}]},
    'effects':[{'op':'POWEI_FAIL','resource':'围'}]}]},

 # 神话/神/神太史慈 神著: 锁定技，使用非转化非虚拟杀结算结束后二选一。
 'myth.shentaishici.shenzhu':{
  'stage':'CARD_USE_END','optional':False,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.name'},['杀','火杀','雷杀']]},
    {'op':'EQ','args':[{'ref':'event.payload.card_view.is_virtual'},None]}]},
  'effects':[{'op':'SHENZHU'}]},

 # 神话/神/神孙策 英霸: 出牌阶段限一次，令一名体力上限大于1的其他角色减1点体力上限
 # 并获得“平定”，然后你减1点体力上限；你对有“平定”的角色使用牌无距离限制。
 'myth.shensunce.yingba':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'target':{'other':True},
  'effects':[{'op':'YINGBA','resource':'平定'}],
  'queries':[
   {'property':'slash_distance_unlimited_against',
    'value':{'op':'MARKED_LIVING','args':['平定']}},
   {'property':'trick_distance_unlimited_against',
    'value':{'op':'MARKED_LIVING','args':['平定']}}]},

 # 神话/神/神孙策 覆海: 锁定技，有“平定”的角色不能响应你对其使用的牌；
 # 你指定有“平定”的角色为目标时摸一张牌（每回合至多两张）；
 # 有“平定”的角色死亡时，你增加X点体力上限并摸X张牌。
 'myth.shensunce.fuhai':{
  'blocked_opponent_responses':{'responder_resource':'平定',
    'names':['闪','杀','无懈可击'],'operation':'ANY'},
  'listeners':[
   {'stage':'TARGET_CONFIRMED','optional':False,'limit':2,'limit_scope':'TURN',
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'GT','args':[{'op':'MARK_COUNT','args':[TARGET,'平定']},0]}]},
    'effects':[ONE_DRAW]},
   {'stage':'DEATH_EFFECT','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'LIVING','args':[OWNER]},
      {'op':'GT','args':[{'op':'MARK_COUNT','args':[TARGET,'平定']},0]}]},
    'effects':[{'op':'FUHAI_DEATH','resource':'平定'}]}]},

 # 神话/神/神孙策 冯河: 锁定技，手牌上限等于已损失体力值；
 # 受到其他角色造成的伤害时，若你有手牌且体力上限大于1，
 # 防止此伤害，减1点体力上限并交给一名其他角色一张手牌，然后令伤害来源获得“平定”。
 'myth.shensunce.fenghe':{
  'queries':[{'property':'hand_limit','value':{'op':'LOST_HP','args':[OWNER]}}],
  'listeners':[
   {'stage':'DAMAGE_RECEIVING','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'NE','args':[SOURCE,OWNER]},{'op':'LIVING','args':[SOURCE]},
      {'op':'GT','args':[{'op':'HAND_COUNT','args':[OWNER]},0]},
      {'op':'GT','args':[{'op':'MAX_HP','args':[OWNER]},1]}]},
    'effects':[{'op':'FENGHE','resource':'平定',
      'yingba_skill':'myth.神孙策.skill_1'}]}]},

 # 神话/神/神诸葛亮 七星: 濒死时可判定，点数大于7则回复1点体力（每轮限一次）。
 'myth.shenzhugeliang.qixing':{
  'stage':'DYING_ENTER','optional':True,'limit':1,'limit_scope':'ROUND',
  'when':{'op':'EQ','args':[TARGET,OWNER]},
  'effects':[{'op':'JUDGE_BRANCH','branches':[
    {'condition':{'op':'GT','args':[{'ref':'judgment.rank'},7]},
     'effects':[{'op':'RECOVER','target':OWNER,'amount':1}]}]}]},

 # 神话/神/神诸葛亮 祭风: 出牌阶段限一次，弃一张手牌，随机获得牌堆一张锦囊牌。
 'myth.shenzhugeliang.jifeng':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'cards':{'zones':['HAND'],'min':1,'max':1},
  'effects':[{'op':'JIFENG'}]},

 # 神话/神/神诸葛亮 天罚: 出牌阶段每使用两张锦囊牌获得1枚“罚”；
 # 回合结束后，可对至多X名其他角色各造成1点伤害。
 'myth.shenzhugeliang.tianfa':{
  'listeners':[
   {'stage':'CARD_USING','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'EQ','args':[{'ref':'event.payload.card_view.category'},'锦囊牌']},
      {'op':'EQ','args':[{'ref':'world.phase_state.phase'},'PLAY']},
      {'op':'NOT_IN','args':[{'ref':'event.payload.card_view.name'},
        ['乐不思蜀','兵粮寸断','闪电']]}]},
    'effects':[{'op':'TIANFA_COUNT','resource':'罚','per_mark':2}]},
   {'stage':'TURN_END','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'GT','args':[{'op':'MARK_COUNT','args':[OWNER,'罚']},0]}]},
    'effects':[{'op':'TIANFA','resource':'罚'}]}]},

 # 神话/神/神赵云 绝境: 锁定技，手牌上限+2；进入或脱离濒死状态时摸一张牌。
 'myth.shenzhaoyun.juejing':{
  'queries':[{'property':'hand_limit','operation':'ADD','value':2}],
  'listeners':[
   {'stage':'DYING_ENTER','optional':False,'persistent_rule':True,
    'when':{'op':'EQ','args':[TARGET,OWNER]},
    'effects':[{'op':'JUEJING_DRAW','count':1}]},
   {'stage':'DYING_EXIT','optional':False,'persistent_rule':True,
    'when':{'op':'EQ','args':[TARGET,OWNER]},
    'effects':[{'op':'JUEJING_DRAW','count':1}]}]},

 # 神话/神/神赵云 龙魂: 至多两张同花色牌按花色转化；两张红色则回复/伤害+1，
 # 两张黑色则弃置当前回合角色一张牌。
 'myth.shenzhaoyun.longhun':{
  'conversion':{'zones':['HAND'],'count':2,'min_count':1,'suit_match':True,
    'suit_map':{'heart':'桃','diamond':'火杀','club':'闪','spade':'无懈可击'},
    'outputs':['桃','火杀','闪','无懈可击'],'active_outputs':['桃','火杀'],
    'category_from_card':True,
    'attribute_policy':{'suit_policy':'NONE','rank_policy':'UNRESOLVED',
      'color_policy':'MATERIAL_COLOR_AGREEMENT'},
    'count_bonus_by_color':{'red':{'heal_bonus':1,'damage_bonus':1}}},
  'listeners':[{'stage':'CARD_USE_END','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'EQ','args':[{'ref':'event.payload.card_view.source_skill'},
        {'ref':'skill_id'}]},
      {'op':'EQ','args':[{'ref':'event.payload.card_view.color'},'black']},
      {'op':'EQ','args':[{'op':'COUNT','args':[
        {'ref':'event.payload.card_view.subcards'}]},2]}]},
    'effects':[{'op':'LONGHUN_BLACK_DISCARD',
      'zones':['HAND','EQUIPMENT','JUDGE']}]}]},

 # 神话/神/神陆逊 军略: 锁定技，造成或受到1点伤害后获得1枚“军略”。
 'myth.shenluxun.junlue':{
  'listeners':[{'stage':'AFTER_DAMAGE','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'LIVING','args':[OWNER]},
      {'op':'OR','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'EQ','args':[TARGET,OWNER]}]},
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
    'effects':[{'op':'JUNLUE_GAIN','resource':'军略'}]}]},

 # 神话/神/神陆逊 摧克: 出牌阶段开始时按“军略”奇偶执行一项；
 # 若“军略”不少于初始人数，可移去全部标记并对所有其他角色各造成1点伤害。
 'myth.shenluxun.cuike':{
  'stage':'PHASE_START_PLAY','optional':True,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'CUIKE','resource':'军略',
    'zones':['HAND','EQUIPMENT','JUDGE']}]},

 # 神话/神/神陆逊 绽火: 限定技，移去全部“军略”，令至多等量的连环角色弃置所有装备，
 # 然后对其中一名角色造成1点火焰伤害。
 'myth.shenluxun.zhanhuo':{
  'active':True,'limited':True,'limit':1,'limit_scope':'MATCH',
  'condition':{'op':'AND','args':[
    {'op':'GE','args':[{'op':'MARK_COUNT','args':[OWNER,'军略']},1]},
    {'op':'GT','args':[{'op':'CHAINED_COUNT'},0]}]},
  'effects':[{'op':'ZHANHUO','resource':'军略'}]},

 # 神话/神/神刘备 龙怒: 锁定技，出牌阶段开始时二选一；
 # 本回合红/黑色手牌分别视为火杀（无距离限制）/雷杀（无次数限制）。
 'myth.shenliubei.longnu':{
  'conversion':{'zones':['HAND'],'count':1,
    'color_outputs':{'red':'火杀','black':'雷杀'},
    'outputs':['火杀','雷杀'],'active_outputs':['火杀','雷杀'],
    'category':'基本牌',
    'attribute_policy':{'suit_policy':'INHERIT_SINGLE','rank_policy':'UNRESOLVED',
      'color_policy':'MATERIAL_COLOR_AGREEMENT'},
    'conversion_enabled_when':{'op':'LONGNU_ACTIVE'}},
  'queries':[
   {'property':'slash_distance_unlimited','value':True,
    'when':{'op':'LONGNU_MODE_ONE'}},
   {'property':'slash_limit','operation':'SET','value':None,
    'when':{'op':'LONGNU_MODE_TWO'}}],
  'stage':'PHASE_START_PLAY','optional':False,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'LONGNU'}]},

 # 神话/神/神刘备 结营: 锁定技，你始终连环；受到属性伤害摸一张牌；
 # 连环角色手牌上限+2；结束阶段令一名其他角色进入连环状态。
 'myth.shenliubei.jieying':{
  'listeners':[
   {'stage':'MATCH_START','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'FORCE_CHAIN'},
      {'op':'JIEYING_REFRESH','value':2}]},
   {'stage':'CHAIN_CHANGE_APPLY','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'EQ','args':[{'ref':'event.payload.value'},False]},
      {'op':'LIVING','args':[OWNER]}]},
    'effects':[{'op':'FORCE_CHAIN'}]},
   {'stage':'AFTER_DAMAGE','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'LIVING','args':[OWNER]},
      {'op':'IN','args':[{'ref':'event.payload.nature'},['FIRE','THUNDER']]},
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
    'effects':[ONE_DRAW]},
   {'stage':'TURN_START','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'JIEYING_REFRESH','value':2}]},
   {'stage':'PHASE_START_FINISH','optional':False,
    'when':{'op':'EQ','args':[SOURCE,OWNER]},
    'effects':[{'op':'JIEYING_CHAIN'}]}]},

 # 神话/阴/孙亮 溃诛: 弃牌阶段结束时，令至多X名角色各摸一张牌，
 # 或对体力值之和不超过X的任意名角色各造成1点伤害（X为此阶段弃置的牌数）。
 'myth.sunliang.kuizhu':{
  'stage':'PHASE_END_DISCARD','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'GT','args':[{'op':'COUNT','args':[
      {'op':'DISCARD_PHASE_CARDS','args':[OWNER,None]}]},0]}]},
  'effects':[{'op':'KUIZHU'}]},

 # 神话/阴/孙亮 掣政: 锁定技，出牌阶段内攻击范围不含你的其他角色不能成为你的牌的目标；
 # 出牌阶段结束时摸等量的牌，并弃置其中一名角色一张牌。
 'myth.sunliang.chizheng':{
  'queries':[{'property':'use_against_prohibited',
    'value':{'op':'CHIZHENG_PROHIBITED','args':[OWNER]}}],
  'listeners':[{'stage':'PHASE_END_PLAY','optional':False,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'GT','args':[{'op':'COUNT','args':[
        {'op':'CHIZHENG_PROHIBITED','args':[OWNER]}]},0]}]},
    'effects':[{'op':'CHIZHENG_END'}]}]},

 # 神话/阴/王基 奇制: 回合内使用基本牌或锦囊牌指定目标后，
 # 可弃置不是此牌目标的一名角色一张牌，然后其摸一张牌。
 'myth.wangji.qizhi':{
  'stage':'TARGET_CONFIRMED','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'EQ','args':[{'ref':'world.turn_state.actor'},OWNER]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.category'},
      ['基本牌','锦囊牌']]}]},
  'effects':[{'op':'QIZHI'}]},

 # 神话/阴/王基 进趋: 结束阶段，可摸两张牌，然后将手牌弃置至X张
 # （X为本回合发动“奇制”的次数）。
 'myth.wangji.jinqu':{
  'stage':'PHASE_START_FINISH','optional':True,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'JINQU','draw':2}]},

 # 神话/阴/王平 飞军: 出牌阶段限一次，弃置一张牌，令一名其他角色交给你一张牌，
 # 或令一名其他角色弃置装备区里的一张牌。
 'myth.wangping.feijun':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1},
  'effects':[{'op':'FEIJUN'}]},

 # 神话/阴/王平 兵略: 锁定技，发动“飞军”执行效果后摸一张牌；
 # 若目标与之前指定的目标均不相同，改为摸两张。
 'myth.wangping.binglue':{
  'stage':'SKILL_END','optional':False,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'EQ','args':[{'ref':'event.payload.skill_id'},'myth.王平.skill_1']}]},
  'effects':[{'op':'BINGLUE'}]},

 # 神话/阴/蒯越蒯良 存降: 成为其他角色使用牌的目标后，可令手牌最少的一名角色摸一张牌。
 'myth.kuaiyue.cundiang':{
  'stage':'AFTER_BECOME_TARGET','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'NE','args':[SOURCE,OWNER]}]},
  'effects':[{'op':'CUNDIANG'}]},

 # 神话/阴/蒯越蒯良 审时: 出牌阶段限一次，交给一名其他角色一张牌并对其造成1点伤害；
 # 若其因此死亡，可令一名角色将手牌摸至四张。其他角色对你造成伤害后，
 # 可交给其一张牌，当前回合结束后若其未失去此牌，你将手牌摸至四张。
 'myth.kuaiyue.shenshi':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1},
  'target':{'other':True},
  'effects':[{'op':'SHENSHI_GIVE'}],
  'listeners':[
   {'stage':'AFTER_DAMAGE','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
      {'op':'NE','args':[SOURCE,OWNER]},{'op':'LIVING','args':[SOURCE]},
      {'op':'GT','args':[{'ref':'event.payload.final_amount'},0]}]},
    'effects':[{'op':'SHENSHI_WATCH'}]},
   {'stage':'TURN_END','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'SHENSHI_TURN_END'}]}]},

 # 神话/阴/许攸 成略: 转换技，出牌阶段限一次；阳摸1弃2、阴摸2弃1，
 # 本阶段使用与弃置牌同花色的牌无距离与次数限制。
 'myth.xuyou.chenglue':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'effects':[{'op':'CHENGLUE'}],
  'queries':[
   {'property':'slash_distance_unlimited_suits','value':{'op':'CHENGLUE_SUITS'}},
   {'property':'slash_limit_unlimited_suits','value':{'op':'CHENGLUE_SUITS'}}]},

 # 神话/阴/许攸 恃才: 使用一张牌结算结束后，若此牌类型与本回合已用牌均不同，
 # 可将此牌置于牌堆顶并摸一张牌。
 'myth.xuyou.shicai':{
  'stage':'CARD_USE_END','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'SHICAI_NEW'},{'op':'LIVING','args':[OWNER]},
    {'op':'EQ','args':[{'ref':'event.payload.card_view.is_virtual'},None]}]},
  'effects':[{'op':'SHICAI'}]},

 # 神话/阴/许攸 寸目: 锁定技，你摸牌时改为从牌堆底摸牌。
 'myth.xuyou.cunmu':{'queries':[{'property':'draw_edge','value':'BOTTOM'}]},

 # 神话/阴/陆绩 怀橘: 锁定技，游戏开始时获得3个“橘”；
 # 有“橘”的角色受到伤害时你防止此伤害并移去一个“橘”；
 # 有“橘”的角色摸牌阶段额外摸一张牌。
 'myth.luji.huaiju':{
  'listeners':[
   {'stage':'MATCH_START','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'HUAJU_START','resource':'橘','value':3}]},
   {'stage':'DAMAGE_RECEIVING','optional':False,'persistent_rule':True,
    'when':{'op':'GT','args':[{'op':'MARK_COUNT','args':[TARGET,'橘']},0]},
    'effects':[{'op':'HUAJU_PREVENT','resource':'橘'}]},
   {'stage':'DRAW_MODIFY','optional':False,'persistent_rule':True,
    'when':{'op':'AND','args':[
      {'op':'GT','args':[{'op':'MARK_COUNT','args':[TARGET,'橘']},0]},
      {'op':'EQ','args':[{'ref':'event.payload.reason'},'phase_draw']}]},
    'effects':[{'op':'HUAJU_DRAW_BONUS','resource':'橘'}]}]},

 # 神话/阴/陆绩 遗礼: 出牌阶段开始时，若拥有“怀橘”，可失去1点体力或移去一个“橘”，
 # 然后令一名其他角色获得一个“橘”。
 'myth.luji.yili':{
  'stage':'PHASE_START_PLAY','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'HAS_SKILL_NAMED','args':[OWNER,'myth.陆绩.skill_1']}]},
  'effects':[{'op':'YILI','resource':'橘'}]},

 # 神话/阴/陆绩 整论: 若没有“橘”且拥有“怀橘”，可跳过摸牌阶段并获得一个“橘”。
 'myth.luji.zhenglun':{
  'stage':'PHASE_START_DRAW','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
    {'op':'EQ','args':[{'op':'MARK_COUNT','args':[OWNER,'橘']},0]},
    {'op':'HAS_SKILL_NAMED','args':[OWNER,'myth.陆绩.skill_1']}]},
  'effects':[{'op':'ZHENGLUN','resource':'橘'}]},

 # 神话/雷/周妃 良姻: 有牌被置于武将牌上时，可令手牌数大于你的一名角色摸一张牌；
 # 任意角色获得一名角色武将牌上的牌时，可令手牌数小于你的一名角色弃置一张牌。
 'myth.zhoufei.liangyin':{
  'listeners':[
   {'stage':'AFTER_CARD_MOVE','optional':True,
    'when':{'op':'LIANGYIN_PLACED'},
    'effects':[{'op':'LIANGYIN_DRAW'}]},
   {'stage':'AFTER_CARD_MOVE','optional':True,
    'when':{'op':'LIANGYIN_GAINED'},
    'effects':[{'op':'LIANGYIN_DISCARD'}]}]},

 # 神话/雷/周妃 箜声: 准备阶段可将任意张牌置于武将牌上；
 # 结束阶段你使用其中的装备牌，并获得剩余的牌。
 'myth.zhoufei.kongsheng':{
  'listeners':[
   {'stage':'PHASE_START_PREPARE','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},
      {'op':'GT','args':[{'op':'COUNT','args':[
        {'op':'OWN_CARD_COUNT','args':[OWNER]}]},0]}]},
    'effects':[{'op':'KONGSHENG_SET'}]},
   {'stage':'PHASE_START_FINISH','optional':False,
    'when':{'op':'EQ','args':[SOURCE,OWNER]},
    'effects':[{'op':'KONGSHENG_RETURN'}]}]},

 # 神话/雷/张绣 雄乱: 限定技，出牌阶段废除判定区与装备区，指定一名其他角色；
 # 直到回合结束你对其使用牌无距离与次数限制，其不能使用和打出手牌。
 'myth.zhangxiu.xiongluan':{
  'active':True,'limited':True,'limit':1,'limit_scope':'MATCH',
  'target':{'other':True},
  'effects':[{'op':'XIONGLUAN'}],
  'queries':[
   {'property':'slash_distance_unlimited_against',
    'value':{'op':'XIONGLUAN_TARGET','args':[OWNER]},'when':{'op':'XIONGLUAN_ACTIVE'}},
   {'property':'trick_distance_unlimited_against',
    'value':{'op':'XIONGLUAN_TARGET','args':[OWNER]},'when':{'op':'XIONGLUAN_ACTIVE'}},
   {'property':'slash_limit','operation':'SET','value':None,
    'when':{'op':'XIONGLUAN_ACTIVE'}}]},

 # 神话/雷/张绣 从谏: 成为目标数大于1的锦囊牌的目标时，可交给一名其他目标角色一张牌，
 # 然后摸一张牌；若给出装备牌则改为摸两张。
 'myth.zhangxiu.congjian':{
  'stage':'AFTER_BECOME_TARGET','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'EQ','args':[{'ref':'event.payload.card_view.category'},'锦囊牌']},
    {'op':'GT','args':[{'op':'COUNT','args':[{'op':'USE_TARGETS'}]},1]},
    {'op':'LIVING','args':[OWNER]},
    {'op':'GT','args':[{'op':'HAND_COUNT','args':[OWNER]},0]}]},
  'effects':[{'op':'CONGJIAN'}]},

 # 神话/雷/诸葛瞻 罪论: 结束阶段观看牌堆顶三张，每满足一项保留一张，
 # 其余以任意顺序放回；若均不满足，你与一名其他角色各失去1点体力。
 'myth.zhugeliangzhan.zuilun':{
  'stage':'PHASE_START_FINISH','optional':True,
  'when':{'op':'EQ','args':[SOURCE,OWNER]},
  'effects':[{'op':'ZUILUN','count':3}]},

 # 神话/雷/诸葛瞻 父荫: 锁定技，每回合首次成为杀或决斗的目标后，
 # 若手牌数不大于使用者，则此牌对你无效。
 'myth.zhugeliangzhan.fuyin':{
  'stage':'AFTER_BECOME_TARGET','optional':False,'limit':1,'limit_scope':'TURN',
  'when':{'op':'AND','args':[{'op':'EQ','args':[TARGET,OWNER]},
    {'op':'IN','args':[{'ref':'event.payload.card_view.name'},['杀','火杀','雷杀','决斗']]},
    {'op':'LIVING','args':[SOURCE]},
    {'op':'GE','args':[{'op':'HAND_COUNT','args':[SOURCE]},
      {'op':'HAND_COUNT','args':[OWNER]}]}]},
  'effects':[{'op':'TARGET_FLAG','field':'effect_nullified','value':True}]},

 # 神话/雷/郝昭 镇骨: 结束阶段选择一名其他角色，你的回合结束后和其下个回合结束后，
 # 其将手牌数摸至或弃至与你相同（最多摸至五张）。
 'myth.haozhao.zhengu':{
  'listeners':[
   {'stage':'PHASE_START_FINISH','optional':True,
    'when':{'op':'EQ','args':[SOURCE,OWNER]},
    'choice_target':{'living':True,'other':True},
    'effects':[{'op':'ZHENGU_ARM','target':ARG_TARGET}]},
   {'stage':'TURN_END','optional':False,'persistent_rule':True,
    'when':{'op':'LIVING','args':[OWNER]},
    'effects':[{'op':'ZHENGU_TICK'}]}]},

 # 神话/雷/陆抗 谦节: 锁定技，你不能进入连环状态，
 # 且不能成为延时锦囊牌或其他角色拼点的目标。
 'myth.lukang.qianjie':{
  'queries':[{'property':'delayed_trick_target_prohibited','value':True},
             {'property':'contest_target_prohibited','value':True}],
  'listeners':[{'stage':'BEFORE_CHAIN_CHANGE','optional':False,'persistent_rule':True,
    'when':{'op':'EQ','args':[TARGET,OWNER]},
    'effects':[{'op':'QIANJIE_CANCEL'}]}]},

 # 神话/雷/陆抗 决堰: 出牌阶段限一次，废除一种装备栏并执行对应效果。
 'myth.lukang.jueyan':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'effects':[{'op':'JUEYAN','slash_bonus':3,'draw':3,'hand_limit':3,
    'lianying_skill':'standard.lu_xun.skill_2'}],
  'queries':[
   {'property':'slash_distance_unlimited','value':True,
    'when':{'op':'JUEYAN_MOUNT'}},
   {'property':'trick_distance_unlimited','value':True,
    'when':{'op':'JUEYAN_MOUNT'}}]},

 # 神话/雷/陆抗 怀柔: 出牌阶段，你可以重铸装备牌。
 'myth.lukang.huairou':{
  'active':True,
  'cards':{'zones':['HAND','EQUIPMENT'],
    'categories':['武器','防具','坐骑（-1）','坐骑（+1）'],'min':1,'max':1},
  'effects':[{'op':'HUAIRUO'}]},
}
