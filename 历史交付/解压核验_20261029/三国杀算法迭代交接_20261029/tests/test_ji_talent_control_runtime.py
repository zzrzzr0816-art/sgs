from test_ji_damage_guard_runtime import no,give,settle
from world_model import GameWorld,RuleError
import pytest
DQ='极/才/极大乔';DC='极/才/极貂蝉';LB='极/武/极吕布';X='极/武/极许褚'
J='ji.大乔.skill_1';Z='ji.大乔.skill_2';S='ji.貂蝉.skill_1';W='ji.貂蝉.skill_2';N='ji.貂蝉.skill_3'
def game(ids=None):
 w=GameWorld(ids or [DQ,DC,X,LB],seed=40,card_rules=True);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 for p in w.players:w.command('move_cards',uids=w.cards_in(p,'手牌'),zone='DRAW_PILE',skill_choices=no(w))
 return w

def test_daqiao_copy_next_actual_rhythm_effect_and_flip_reset():
 w=game();w.command('lose_hp',target='P1',amount=1);w.command('lose_hp',target='P4',amount=2)
 w.command('activate_skill',player='P1',skill=J,target='P4',reward={'mode':'COPY_NEXT'},skill_choices=no(w))
 assert w.players['P1'].character.skill_state[Z]['rhythm']=='仄'
 w.command('activate_skill',player='P1',skill=Z,skill_choices=no(w))
 assert w.players['P1'].hp==3 and w.players['P4'].hp==3
 assert not w.players['P1'].character.skill_state[J].get('copies')
 with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=Z,skill_choices=no(w))
 assert w.digest()==w.replay().digest()

def test_daqiao_target_selects_real_red_hand_slash_then_cost_and_quota_reset():
 w=game();u=give(w,'杀','P4');w.command('move_cards',uids=[u],zone='DRAW_PILE',skill_choices=no(w))
 u=next(u for u,c in w.cards.items() if c.printed_name=='杀' and c.printed_suit=='heart' and w.locate(u)[0]=='DRAW_PILE')
 w.command('move_cards',uids=[u],zone='HAND',owner='P4',skill_choices=no(w));choices=no(w);choices['P4:'+J]=[{'card':u,'name':'杀','targets':['P3']}]
 hp=w.players['P1'].hp;eid=w.command('activate_skill',player='P1',skill=J,target='P4',reward={'mode':'USE_HAND'},skill_choices=choices)
 assert w.players['P1'].hp==hp and w.pending_skills
 settle(w);assert w.players['P1'].hp==hp-1 and ( 'P1',J,'phase',w.phase_state['number']) not in w.usage_counter
 assert w.players['P1'].character.skill_state[Z]['rhythm']=='仄'


def test_diaochan_free_first_wine_then_global_rhythm_flip_and_cost_escalation():
 w=game([DC,DQ,X,LB]);before=len(w.cards_in('P1','手牌'))
 w.command('activate_skill',player='P1',skill=W,cards=[],target='P4',skill_choices=no(w));settle(w)
 assert len(w.cards_in('P1','手牌'))==before+1 and w.players['P4'].wine_bonus==1
 assert w.players['P1'].character.skill_state[S]['rhythm']=='仄'
 with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=W,cards=[],target='P4',skill_choices=no(w))


def test_diaochan_level_target_owns_virtual_slash_and_extra_target_owner_chooses():
 w=game([DC,DQ,X,LB]);u=give(w,'闪','P4');choices=no(w)
 choices['P1:'+S]=[u,'P2'];choices['P4:'+S]=[{'card':None,'name':'杀','targets':['P1']}]
 w.command('activate_skill',player='P1',skill=S,target='P4',skill_choices=choices)
 child=next(e for e in w.events if e.event_type=='CARD_USE' and e.skill==S)
 assert child.source=='P4' and child.payload['targets']==['P1','P2'] and child.payload['usage_rule']['count_increment']==0
 settle(w)


def test_diaochan_oblique_invalidates_only_next_use_not_all_future_cards():
 w=game([DC,DQ,X,LB]);w.command('activate_skill',player='P1',skill=W,cards=[],target='P1',skill_choices=no(w))
 w.command('activate_skill',player='P1',skill=S,target='P1',skill_choices=no(w));u=give(w,'决斗');v=give(w,'决斗')
 eid=w.command('use_card',player='P1',uid=u,targets=['P2'],skill_choices=no(w));settle(w)
 assert next(e for e in w.events if e.event_id==eid).cancelled
 eid2=w.command('use_card',player='P1',uid=v,targets=['P2'],skill_choices=no(w));settle(w)
 assert not next(e for e in w.events if e.event_id==eid2).cancelled
 assert w.digest()==w.replay().digest()


def test_diaochan_lost_card_finish_draw_is_mandatory_and_once_per_phase():
 w=game([DC,DQ,X,LB]);u=give(w,'闪');w.command('move_cards',uids=[u],zone='DISCARD_PILE',reason='discard',skill_choices=no(w));before=len(w.cards_in('P1','手牌'))
 w.command('end_phase');w.command('start_phase',phase='FINISH',skill_choices=no(w))
 assert len(w.cards_in('P1','手牌'))==before+1
