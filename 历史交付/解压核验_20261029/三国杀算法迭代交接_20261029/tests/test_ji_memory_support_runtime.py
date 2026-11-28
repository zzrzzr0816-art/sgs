import pytest
from world_model import GameWorld,RuleError
from test_ji_damage_guard_runtime import no,give,settle
ZJ='极/才/极甄姬';TS='极/武/极太史慈';LB='极/武/极吕布';CC='极/权/极曹操'
S='ji.甄姬.skill_1';F='ji.甄姬.skill_2';J='ji.太史慈.skill_1';B='ji.太史慈.skill_2'
def game(ids=None):
 w=GameWorld(ids or [ZJ,TS,LB,CC],seed=44,card_rules=True);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w));return w

def test_siyuan_only_records_damage_history_without_hp_or_damage_trigger():
 w=game();hp=w.players['P3'].hp;old=len(w.cards_in('P1','手牌'));choices=no(w);choices['P1:'+S]=[{'activate':True,'target':'P3'}]
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices)
 ghost=[e for e in w.events if e.event_type=='DAMAGE' and e.payload.get('history_only')][-1]
 assert ghost.source=='P2' and ghost.target=='P3' and w.players['P3'].hp==hp
 assert ghost.payload.get('timings',[])==[] and w.players['P1'].character.marks['洛神']==1
 assert len(w.cards_in('P1','手牌'))==old+1 and w.digest()==w.replay().digest()

def test_shenfu_counts_exact_one_damage_caps_at_six_then_red_gain_cleanup():
 w=game();w.players['P2'].hp=40;w.players['P2'].max_hp=40
 for _ in range(8):w.command('damage',source='P3',target='P2',amount=1,skill_choices=no(w))
 w.command('damage',source='P3',target='P2',amount=2,skill_choices=no(w));assert w.players['P1'].character.marks['洛神']==6
 top=w.zones[('DRAW_PILE',None,None)][:6];red=[u for u in top if w.effective(u,'color','P1')=='red'];choices=no(w);choices['P1:'+F]=['GAIN_RED']
 w.command('end_phase');w.command('start_phase',phase='FINISH',skill_choices=choices)
 assert w.players['P1'].character.marks['洛神']==0 and all(w.locate(u)[:2]==('HAND','P1') for u in red)
 assert all(w.locate(u)[0]=='DISCARD_PILE' for u in top if u not in red)

def test_shenfu_black_use_keeps_physical_uid_and_user_can_stop():
 w=game();u=give(w,'青釭剑');w.command('move_cards',uids=[u],zone='DRAW_PILE',top=True,skill_choices=no(w))
 w.command('damage',source='P2',target='P3',amount=1,skill_choices=no(w));choices=no(w);choices['P1:'+F]=['USE_BLACK',{'card':u,'name':'青釭剑','targets':[]}]
 w.command('end_phase');w.command('start_phase',phase='FINISH',skill_choices=choices)
 assert w.locate(u)[:2]==('EQUIPMENT','P1')
 use=next(e for e in w.events if e.event_type=='CARD_USE' and e.card==u);assert use.source=='P1' and use.payload['granted_by_skill']==F
 assert w.digest()==w.replay().digest()

def test_jiaofeng_optional_both_modes_real_wine_and_required_extra_duel_target():
 w=GameWorld([TS,ZJ,CC,LB],seed=45,card_rules=True);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1');choices=no(w);choices['P1:'+J]=[{'activate':True,'target':'P2','modes':['GAIN_WINE','EXTRA_TARGET']}]
 choices['P2:'+J]=[False]
 # P2 may decline the optional own Slash; it must not be decided by P1.
 w.command('start_phase',phase='PLAY',skill_choices=choices);assert w.players['P1'].wine_bonus==w.players['P2'].wine_bonus==1
 u=give(w,'决斗');eid=w.command('use_card',player='P1',uid=u,targets=['P3'],skill_choices=no(w));use=next(e for e in w.events if e.event_id==eid)
 assert use.payload['targets']==['P3','P2'];settle(w)


def test_jizhi_separate_next_draw_and_play_consumption_and_per_target_round():
 w=game([TS,ZJ,CC,LB]);u=give(w,'杀');eid=w.command('use_card',player='P1',uid=u,targets=['P2'],skill_choices=no(w))
 for _ in range(15):
  if w._agent_pending:break
  acts=[a for p in w.players for a in w.legal_actions(p)];w.step(next(a for a in acts if a['type']=='PASS'))
 assert w._agent_pending['skill']==B
 w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('answer')=={'activate':True,'target':'P4'}));settle(w)
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P4');old=len(w.cards_in('P4','手牌'))
 w.command('start_phase',phase='DRAW',skill_choices=no(w));assert len(w.cards_in('P4','手牌'))==old+4
 w.command('end_phase');w.command('start_phase',phase='PLAY',skill_choices=no(w));assert w._numeric_rule('slash_limit',1,'P4')==3
 assert not w.players['P1'].character.skill_state[B]['draw'].get('P4') and not w.players['P1'].character.skill_state[B]['play'].get('P4')


def test_death_inheritance_is_executable_on_new_owner_not_only_a_label():
 w=game([TS,ZJ,CC,LB]);w.command('lose_hp',target='P1',amount=w.players['P1'].hp,skill_choices=no(w))
 for _ in range(15):
  if w._agent_pending:break
  acts=[a for p in w.players for a in w.legal_actions(p)];w.step(next(a for a in acts if a['type']=='PASS'))
 assert w._agent_pending and w._agent_pending['skill']==B
 w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('answer')=={'activate':True,'target':'P4'}))
 assert not w.players['P1'].alive and B in w.players['P4'].character.acquired_skills and w.standard_runtime.enabled(w,'P4',B)
 assert any(s['skill_id']==B for s in w.observe('P2')['players']['P4']['skills'])
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P4');w.command('start_phase',phase='PLAY',skill_choices=no(w));u=give(w,'杀','P4')
 w.command('use_card',player='P4',uid=u,targets=['P3'],skill_choices=no(w))
 for _ in range(15):
  if w._agent_pending:break
  acts=[a for p in w.players for a in w.legal_actions(p)];w.step(next(a for a in acts if a['type']=='PASS'))
 assert w._agent_pending and w._agent_pending['owner']=='P4' and w._agent_pending['skill']==B
