"""Explicit card-area vocabulary; selection effects and costs stay separate."""
TERMS={
    '手牌':('HAND',),
    '装备区的牌':('EQUIPMENT',),
    '判定区的牌':('JUDGE',),
    '场上的牌':('EQUIPMENT','JUDGE'),
    '手牌和装备区的牌':('HAND','EQUIPMENT'),
    '区域内的牌':('HAND','EQUIPMENT','JUDGE'),
    '武将牌上的牌':('SPECIAL_ZONE',),
}
CARD_EFFECT_SCOPES={
    '过河拆桥':('HAND','EQUIPMENT','JUDGE'),
    '顺手牵羊':('HAND','EQUIPMENT','JUDGE'),
}
DEFAULT_OWN_COST_ZONES=('HAND','EQUIPMENT')
XIAOJIE_COST_SCOPES=[{'owner':'SELF','zones':['HAND']},
    {'owner':'ANY_PLAYER','zones':['EQUIPMENT','JUDGE']}]
