"""Real source grants, response restrictions and target-local protection."""
import pytest
from world_model import GameWorld,RuleError
from decision_engine.play_policy import choose_action
W='极/智/极王异';X='极/武/极许褚';ZG='极/智/极诸葛亮';LB='极/武/极吕布'
Z='ji.王异.skill_1';J='ji.王异.skill_2';H='ji.许褚.skill_1';V='ji.许褚.skill_2'


def no(w):return {p+':'+s:[False]*100 for p,s in w.standard_runtime.installed}
def game(ids=None):
 w=GameWorld(ids or [W,X,ZG,LB],seed=39,card_rules=True)
 w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w));return w

def give(w,name,p='P1'):
 u=next(u for u,c in w.cards.items() if c.printed_name==name and w.locate(u)[0]=='DRAW_PILE')
 w.command('move_cards',uids=[u],zone='HAND',owner=p,skill_choices=no(w));return u

def settle(w):
 for _ in range(150):
  if not(w._agent_pending or w.pending_uses or w.pending_draws or w.pending_skills or w.resolution_stack):return
  if w.match_state['ended']:return
  for p in w.players:
   acts=w.legal_actions(p)
   if acts:
    a=next((a for a in acts if a['type']=='PASS'),acts[0]);w.step(a);break
  else:raise AssertionError('pending without action')
 raise AssertionError('not settled')


def test_grant_equipment_cost_per_target_and_use_not_play_bonus():
 w=game();u=give(w,'青釭剑');hand=len(w.cards_in('P1','手牌'))
 w.command('activate_skill',player='P1',skill=Z,cards=[u],target='P1',reward={'mode':'USE'},skill_choices=no(w))
 assert w.locate(u)[0]=='DISCARD_PILE' and len(w.cards_in('P1','手牌'))==hand
 slash=give(w,'杀');before=len(w.cards_in('P1','手牌'))
 w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices=no(w));settle(w)
 assert len(w.cards_in('P1','手牌'))==before+1
 with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=Z,cards=[],target='P1',reward={'mode':'PLAY'},skill_choices=no(w))
 assert w.digest()==w.replay().digest()


def test_grant_rejects_nonequipment_and_hp_cost_computes_x_after_cost():
 w=game();u=give(w,'桃')
 with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=Z,cards=[u],target='P4',reward={'mode':'USE'},skill_choices=no(w))
 w.command('activate_skill',player='P1',skill=Z,cards=[],target='P4',reward={'mode':'PLAY'},skill_choices=no(w))
 assert w.players['P1'].hp==w.players['P1'].max_hp-1
 buff=w.players['P1'].character.skill_state[Z]['grants']['P4'];assert buff==[{'mode':'PLAY','remaining':1}]


def test_xuchu_equipment_slash_adds_exactly_this_material_not_future_slash():
 w=game([X,W,ZG,LB]);gear=give(w,'青釭剑');ordinary=give(w,'杀')
 with pytest.raises(RuleError):w.command('use_skill_card',player='P1',skill=H,cards=[ordinary],targets=['P2'],skill_choices=no(w))
 w.command('use_skill_card',player='P1',skill=H,cards=[gear],targets=['P2'],skill_choices=no(w));settle(w)
 damage=[e for e in w.events if e.event_type=='DAMAGE' and e.source=='P1'][-1]
 assert damage.payload['final_amount']==2
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 w.command('use_card',player='P1',uid=ordinary,targets=['P4'],skill_choices=no(w));settle(w)
 assert [e for e in w.events if e.event_type=='DAMAGE' and e.source=='P1'][-1].payload['final_amount']==1


def test_xuchu_duel_opponent_cannot_play_slash_or_converted_slash():
 w=game([X,W,ZG,LB]);u=give(w,'决斗');slash=give(w,'杀','P2')
 w.command('use_card',player='P1',uid=u,targets=['P2'],skill_choices=no(w))
 for _ in range(20):
  windows=[r for r in w.response_windows if r.result is None and r.requested_response=='杀']
  if windows:break
  for p in w.players:
   acts=w.legal_actions(p)
   if acts:w.step(next(a for a in acts if a['type']=='PASS'));break
 window=windows[0]
 assert not any(a['parameters'].get('uid')==slash for a in w.legal_actions('P2'))
 with pytest.raises(RuleError):w.command('respond',window_id=window.window_id,uid=slash,skill_choices=no(w))
 settle(w);assert w.locate(slash)[:2]==('HAND','P2')


def test_jianchou_real_damage_queues_victim_duel_only_after_original_use_end():
 w=game();slash=give(w,'杀');choices=no(w);choices['P1:'+J]=[True]
 eid=w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices=choices)
 # No choice is accepted until actual Slash damage, during its response pass.
 for _ in range(20):
  if w._agent_pending:break
  acts=[a for p in w.players for a in w.legal_actions(p)]
  w.step(next(a for a in acts if a['type']=='PASS'))
 assert w._agent_pending['skill']==J
 w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('answer')=={'activate':True}))
 child=next(e for e in w.events if e.event_type=='CARD_USE' and e.skill==J)
 parent=next(e for e in w.events if e.event_id==eid)
 assert child.source=='P2' and child.payload['targets']==['P1'] and 'CARD_USE_END' in parent.payload['timings']
 settle(w)
 assert w.digest()==w.replay().digest()


def test_wuwei_nullifies_only_protected_target_and_retaliates_after_use():
 w=game([X,W,ZG,LB]);w.command('end_phase')
 choices=no(w);choices['P1:'+V]=[{'activate':True,'target':'P2'}]
 w.command('start_phase',phase='FINISH',skill_choices=choices);w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P3');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 w.players['P1'].hp=5;w.players['P1'].max_hp=5
 u=give(w,'南蛮入侵','P3');before={p:v.hp for p,v in w.players.items()}
 w.command('use_card',player='P3',uid=u,targets=[],skill_choices=no(w));settle(w)
 assert w.players['P2'].hp==before['P2'] and w.players['P4'].hp<before['P4']
 retaliations=[e for e in w.events if e.event_type=='CARD_USE' and e.skill==V]
 assert len(retaliations)==1 and retaliations[0].source=='P3' and retaliations[0].payload['targets']==['P1']
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P1',skill_choices=no(w))
 assert 'protected' not in w.players['P1'].character.skill_state[V]


def test_dead_turn_owner_closes_turn_instead_of_starting_another_phase():
 w=game([W,X,ZG,LB]);w.command('end_phase');w.command('lose_hp',target='P1',amount=w.players['P1'].hp,skill_choices=no(w));settle(w)
 assert not w.players['P1'].alive and not w.match_state['ended']
 acts=w.legal_actions('P2');assert any(a['operation']=='end_turn' for a in acts)
 w.step(next(a for a in acts if a['operation']=='end_turn'))
 assert w.turn_state['actor'] is None


def test_list_argument_in_unprojected_ir_is_unknown_not_a_player_key():
 from decision_engine.play_projection import SkillProjection,UNKNOWN
 from decision_engine.play_policy import WEIGHTS
 w=game();projection=SkillProjection(w.observe('P1'),'P1',WEIGHTS)
 assert projection.value({'op':'GUARD_REAL_CARD_DAMAGE','args':[['杀','决斗']]},{}) is UNKNOWN
