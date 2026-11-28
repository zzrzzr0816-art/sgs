"""Executable programs for the 限定/SP package."""
OWNER = {'ref': 'owner'}

PROGRAMS = {
 # 限定/SP/SP关羽 怒斩: 锁定技，锦囊牌转化的杀不计入次数；
 # 装备牌转化的杀造成伤害时伤害+1。
 'limited.sp_guanyu.nuzhan': {
  'queries': [
   {'property': 'slash_limit_unlimited_categories', 'value': ['锦囊牌']},
   {'property': 'slash_material_damage_bonus', 'value': [['装备牌', 1]]}]},

 # 限定/SP/SP太史慈 击虚: 出牌阶段限一次，令体力值不大于你的其他角色猜测
 # 你手牌区是否有杀；猜错者被你弃一张牌并视为被使用一张杀，然后你摸X张牌；
 # 若无人猜错，你结束此阶段。
 'limited.sp_taishici.jixu': {
  'active': True, 'limit': 1, 'limit_scope': 'PHASE',
  'effects': [{'op': 'JIXU'}],
  'listeners': [
   {'stage': 'CARD_USE_END', 'optional': False,
    'when': {'op': 'EQ', 'args': [
     {'ref': 'event.payload.card_view.source_skill'}, {'ref': 'skill_id'}]},
    'effects': [{'op': 'JIXU_FLUSH'}]}]},

 # 限定/SP/SP姜维 困奋: 结束阶段，你可以失去1点体力，然后摸两张牌。
 'limited.sp_jiangwei.kunfen': {
  'stage': 'PHASE_START_FINISH', 'optional': True,
  'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
  'effects': [{'op': 'KUNFEN'}]},
 # 逢亮: 觉醒技，进入濒死状态时减1点体力上限、体力回复至3点并获得挑衅。
 'limited.sp_jiangwei.fengliang': {
  'stage': 'DYING_ENTER', 'optional': False, 'limit': 1, 'limit_scope': 'MATCH',
  'when': {'op': 'AND', 'args': [
   {'op': 'EQ', 'args': [{'ref': 'event.target'}, {'ref': 'owner'}]},
   {'op': 'LIVING', 'args': [{'ref': 'owner'}]}]},
  'effects': [{'op': 'FENGLIANG', 'skill': 'limited.SP姜维.skill_3'}]},
 # 挑衅: 出牌阶段限一次，除非目标对拥有者使用杀，否则拥有者弃其一张牌。
 'limited.sp_jiangwei.taoxin': {
  'active': True, 'limit': 1, 'limit_scope': 'PHASE',
  'target': {'other': True},
  'effects': [{'op': 'TAOXIN'}]},

 # 限定/SP/SP孙尚香 良助: 角色于其出牌阶段回复体力后，摸一张或令其摸两张。
 'limited.sp_sunshangxiang.liangzhu': {
  'stage': 'AFTER_RECOVER', 'optional': True,
  'when': {'op': 'AND', 'args': [
   {'op': 'GT', 'args': [{'ref': 'event.payload.actual_amount'}, 0]},
   {'op': 'LIVING', 'args': [{'ref': 'event.target'}]},
   {'op': 'EQ', 'args': [{'ref': 'world.turn_state.actor'}, {'ref': 'event.target'}]},
   {'op': 'EQ', 'args': [{'ref': 'world.phase_state.phase'}, 'PLAY']}]},
  'effects': [{'op': 'LIANGZHU'}]},
 # 返乡: 觉醒技，准备阶段，若存在已受伤且经良助摸牌的角色，加1点体力上限、
 # 回复1点体力，失去良助并获得枭姬。
 'limited.sp_sunshangxiang.fanxiang': {
  'stage': 'PHASE_START_PREPARE', 'optional': False, 'limit': 1, 'limit_scope': 'MATCH',
  'when': {'op': 'AND', 'args': [
   {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
   {'op': 'LIANGZHU_WOUNDED_TARGET', 'args': [{'ref': 'owner'}]}]},
  'effects': [{'op': 'FANXIANG', 'skill': 'limited.SP孙尚香.skill_3',
               'lose': 'limited.SP孙尚香.skill_1'}]},

 # 限定/SP/SP庞德 决死: 弃一张杀并选择一名其他角色，其弃一张牌；
 # 若不是杀，拥有者获得之并视为对其使用决斗。
 'limited.sp_pangde.juesi': {
  'active': True,
  'cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 1, 'max': 1,
            'names': ['杀', '火杀', '雷杀']},
  'costs': [{'op': 'DISCARD_SELECTED'}],
  'target': {'other': True},
  'effects': [{'op': 'JUESI'}]},
 'limited.sp_pangde.mashu': {
  'queries': [{'property': 'distance', 'operation': 'ADD', 'value': -1}]},

 # 限定/SP/SP徐庶 诛害: 其他角色结束阶段，若其此回合造成过伤害，
 # 你可以弃一张牌，视为对其使用无距离限制的杀。
 'limited.sp_xushu.zhuhai': {
  'stage': 'PHASE_START_FINISH', 'optional': True,
  'when': {'op': 'AND', 'args': [
   {'op': 'NE', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
   {'op': 'LIVING', 'args': [{'ref': 'event.source'}]},
   {'op': 'DAMAGE_DEALT_THIS_TURN', 'args': [{'ref': 'event.source'}]},
   {'op': 'GE', 'args': [{'op': 'OWN_CARD_COUNT', 'args': [{'ref': 'owner'}]}, 1]}]},
  'effects': [{'op': 'ZHUHAI'}]},
 # 荐言: 出牌阶段限一次，选择一种类型或颜色，随机亮出牌堆一张，令一名男性获得之。
 'limited.sp_xushu.jianyan': {
  'active': True, 'limit': 1, 'limit_scope': 'PHASE',
  'effects': [{'op': 'JIANYAN'}]},

 # 限定/SP/SP曹仁 伪溃: 出牌阶段限一次，失去1点体力并观看一名其他角色手牌；
 # 有闪则视为对其使用不计次数的杀且本回合距离为1，否则弃其一张手牌。
 'limited.sp_caoren.weikui': {
  'active': True, 'limit': 1, 'limit_scope': 'PHASE',
  'target': {'other': True},
  'effects': [{'op': 'WEIKUI'}]},
 # 励战: 结束阶段结束时，你可以令任意名已受伤的角色摸一张牌。
 'limited.sp_caoren.lizhan': {
  'stage': 'PHASE_END_FINISH', 'optional': True,
  'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
  'effects': [{'op': 'LIZHAN'}]},

 # 限定/SP/SP蔡文姬 陈情: 每轮限一次，角色进入濒死状态时，令另一名角色摸四弃四，
 # 花色各不相同则视为该角色对濒死角色使用桃。
 'limited.sp_caiwenji.chenqing': {
  'stage': 'DYING_ENTER', 'optional': True, 'limit': 1, 'limit_scope': 'ROUND',
  'when': {'op': 'LIVING', 'args': [{'ref': 'event.target'}]},
  'effects': [{'op': 'CHENQING'}]},
 # 默识: 结束阶段，视为使用出牌阶段内使用过的第一张基本牌或普通锦囊牌；
 # 若如此做，可以再视为使用第二张。
 'limited.sp_caiwenji.moshi': {
  'stage': 'PHASE_START_FINISH', 'optional': True,
  'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
  'effects': [{'op': 'MOSHI_START'}],
  'listeners': [
   {'stage': 'CARD_USE_DECLARE', 'optional': False,
    'when': {'op': 'AND', 'args': [
     {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
     {'op': 'EQ', 'args': [{'ref': 'world.turn_state.actor'}, {'ref': 'owner'}]},
     {'op': 'EQ', 'args': [{'ref': 'world.phase_state.phase'}, 'PLAY']}]},
    'effects': [{'op': 'MOSHI_RECORD'}]},
   {'stage': 'CARD_USE_END', 'optional': False,
    'when': {'op': 'EQ', 'args': [
     {'ref': 'event.payload.card_view.source_skill'}, {'ref': 'skill_id'}]},
    'effects': [{'op': 'MOSHI_FLUSH'}]}]},

 # 限定/SP/SP赵云 冲阵: 发动龙胆使用或打出一张手牌时，获得对方一张手牌。
 'limited.sp_zhaoyun.chongzhen': {
  'listeners': [
   {'stage': stage, 'optional': True,
    'when': {'op': 'AND', 'args': [
     {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
     {'op': 'EQ', 'args': [{'ref': 'event.skill'}, 'limited.SP赵云.skill_1']},
     {'op': 'EQ', 'args': [{'op': 'LEN', 'args': [
      {'ref': 'event.payload.subcards'}]}, 1]}]},
    'effects': [{'op': 'CHONGZHEN'}]}
   for stage in ('CARD_USING', 'CARD_PLAYING')]},

 # 限定/SP/SP马超 追击: 计算与体力值不大于你的角色距离为1；
 # 体力值大于等于你的角色无法响应你的杀。
 'limited.sp_machao.zhuiji': {
  'distance_rules': [{'value': 1, 'when': {'op': 'GE', 'args': [
   {'op': 'HP', 'args': [{'ref': 'owner'}]},
   {'op': 'HP', 'args': [{'ref': 'target'}]}]}}],
  'blocked_opponent_responses': {
   'use_names': ['杀', '火杀', '雷杀'], 'operation': 'ANY',
   'names': ['闪', '杀', '火杀', '雷杀'], 'responder_hp_at_least_owner': True}},
 # 誓仇: 杀可额外指定X个目标（X为已损失体力且至少1）；
 # 每回合限一次，杀结算结束后未造成伤害则获得此杀。
 'limited.sp_machao.shichou': {
  'queries': [{'property': 'slash_extra_target_count', 'value': {'op': 'MAX', 'args': [
   {'op': 'LOST_HP', 'args': [{'ref': 'owner'}]}, 1]}}],
  'listeners': [
   {'stage': 'CARD_USE_END', 'optional': True, 'limit': 1, 'limit_scope': 'TURN',
    'when': {'op': 'AND', 'args': [
     {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
     {'op': 'IN', 'args': [{'ref': 'event.payload.card_view.name'},
                           ['杀', '火杀', '雷杀']]}]},
    'effects': [{'op': 'SHICHOU_RETURN'}]}]},

 # 限定/SP/SP黄月英 机巧: 出牌阶段开始时，弃任意张装备牌，亮出牌堆顶两倍数量的牌，
 # 获得其中非装备牌。
 'limited.sp_huangyueying.jiqiao': {
  'stage': 'PHASE_START_PLAY', 'optional': True,
  'when': {'op': 'EQ', 'args': [{'ref': 'event.source'}, {'ref': 'owner'}]},
  'choice_cards': {'zones': ['HAND', 'EQUIPMENT'], 'min': 0, 'max': 'AVAILABLE',
                   'categories': ['装备牌']},
  'effects': [{'op': 'JIQIAO'}]},
 # 玲珑: 无防具视为装备八卦阵；无坐骑则手牌上限+2；无装备牌则杀与普通锦囊不能被响应。
 'limited.sp_huangyueying.linglong': {
  'queries': [
   {'property': 'virtual_armor', 'value': '八卦阵',
    'when': {'op': 'NO_EQUIPMENT_SLOT', 'args': [{'ref': 'owner'}, 'armor']}},
   {'property': 'hand_limit', 'operation': 'ADD', 'value': 2,
    'when': {'op': 'AND', 'args': [
     {'op': 'NO_EQUIPMENT_SLOT', 'args': [{'ref': 'owner'}, 'offensive_mount']},
     {'op': 'NO_EQUIPMENT_SLOT', 'args': [{'ref': 'owner'}, 'defensive_mount']}]}}],
  'blocked_opponent_responses': {
   'use_names': ['杀', '火杀', '雷杀', '决斗', '万箭齐发', '南蛮入侵', '桃园结义',
                 '五谷丰登', '无中生有', '过河拆桥', '顺手牵羊', '火攻', '借刀杀人',
                 '铁索连环'],
   'operation': 'ANY', 'names': ['闪', '杀', '火杀', '雷杀', '无懈可击'],
   'owner_when': {'op': 'EQ', 'args': [
    {'op': 'EQUIPMENT_COUNT', 'args': [{'ref': 'owner'}]}, 0]}}},
}
