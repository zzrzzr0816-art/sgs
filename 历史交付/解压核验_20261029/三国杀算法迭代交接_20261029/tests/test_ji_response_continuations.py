"""A real response cannot finish before its gain-triggered child dying/draw."""
from world_model import GameWorld
from test_ji_damage_guard_runtime import no,give,settle
HE='极/权/极何太后';WY='极/智/极王异';LS='极/智/极鲁肃';XC='极/武/极许褚'
Z='ji.王异.skill_1';Q='ji.何太后.skill_2'

def test_playing_slash_draws_pause_response_until_strong_guess_dying_resolves():
 w=GameWorld([HE,WY,LS,XC],seed=60,card_rules=True);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P2');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 w.command('activate_skill',player='P2',skill=Z,cards=[],target='P3',reward={'mode':'PLAY'},skill_choices=no(w));w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 w.command('move_cards',uids=w.cards_in('P3','手牌'),zone='DRAW_PILE',skill_choices=no(w))
 slash=next(u for u,c in w.cards.items() if c.printed_name=='杀' and c.printed_suit=='heart' and w.locate(u)[0]=='DRAW_PILE')
 w.command('move_cards',uids=[slash],zone='HAND',owner='P3',skill_choices=no(w));peach=give(w,'桃','P3')
 u=next(u for u,c in w.cards.items() if c.printed_suit=='heart' and w.locate(u)[0]=='DRAW_PILE');w.command('move_cards',uids=[u],zone='DRAW_PILE',top=True,skill_choices=no(w))
 w.command('lose_hp',target='P3',amount=w.players['P3'].hp-1,skill_choices=no(w));duel=give(w,'决斗')
 eid=w.command('use_card',player='P1',uid=duel,targets=['P3'],skill_choices=no(w))
 for _ in range(12):
  requests=[r for r in w.response_windows if r.result is None and r.requested_response=='杀']
  if requests:break
  acts=[a for p in w.players for a in w.legal_actions(p)];w.step(next(a for a in acts if a['type']=='PASS'))
 choices=no(w);choices['P1:'+Q]=[True,'heart'];w.command('respond',window_id=requests[0].window_id,uid=slash,skill_choices=choices)
 response=next(e for e in w.events if e.event_type=='CARD_RESPONSE' and e.card==slash)
 assert w.resolution_stack and w.pending_draws and 'PLAY_FINISHED' not in response.payload['timings']
 assert w.pending_uses[eid]['continuation']=='RESPONSE' and w.locate(slash)[0]=='PROCESSING'
 w.command('rescue',actor='P3',target='P3',uid=peach,skill_choices=no(w))
 assert not w.resolution_stack
 w.command('resume_draw',event_id=next(iter(w.pending_draws)),skill_choices=no(w))
 assert 'PLAY_FINISHED' not in response.payload['timings']
 w.command('resume_use',use_id=eid,skill_choices=no(w))
 assert 'PLAY_FINISHED' in response.payload['timings'] and w.locate(slash)[0]=='DISCARD_PILE'
 settle(w);assert w.digest()==w.replay().digest()
