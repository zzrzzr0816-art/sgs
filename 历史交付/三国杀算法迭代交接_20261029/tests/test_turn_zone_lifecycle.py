import unittest
from world_model import GameWorld,RuleError

def game():
    w=GameWorld(['标/猛/黄盖']*4,strict=False)
    w.command('start_match')
    return w

def park(w,name,zone,owner=None,special=None):
    uid=next(uid for uid,c in w.cards.items() if c.printed_name==name and w.locate(uid)[0]=='DRAW_PILE')
    w.command('move_cards',uids=[uid],zone=zone,owner=owner,special=special)
    return uid

class TurnZoneTests(unittest.TestCase):
    def test_skill_ir_uses_common_skip_and_turn_over_events(self):
        w=game();w.command('start_turn',player='P1');w.command('start_phase',phase='PREPARE')
        w.standard_runtime.effects(w,[{'op':'SKIP_PHASE','player':'P1','phase':'JUDGE'},
                                     {'op':'TURN_OVER','player':'P2'}],{'world':w,'owner':'P1'},'fixture.lifecycle')
        self.assertIn('JUDGE',w.turn_state['skip_phases'])
        self.assertFalse(w.players['P2'].face_up)
        self.assertEqual([e.skill for e in w.events if e.event_type in ('PHASE_SKIP','TURN_OVER')],['fixture.lifecycle']*2)
    def test_unlimited_hand_until_discard_and_cannot_bypass_hand_limit(self):
        w=game();w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY')
        w.command('draw',player='P1',count=12)
        self.assertGreater(len(w.cards_in('P1','手牌')),w.hand_limit('P1'))
        w.command('end_phase');w.command('start_phase',phase='DISCARD')
        before=w.digest()
        with self.assertRaises(RuleError):w.command('end_phase')
        self.assertEqual(w.digest(),before)
        excess=len(w.cards_in('P1','手牌'))-w.hand_limit('P1')
        w.command('move_cards',uids=w.cards_in('P1','手牌')[:excess],zone='DISCARD_PILE',reason='discard',actor='P1')
        w.command('end_phase');self.assertEqual(w.digest(),w.replay().digest())

    def test_turn_cleanup_preserves_persistent_zones_and_death_discards_special(self):
        w=game()
        eq=park(w,'八卦阵','HAND','P1');w.command('equip',player='P1',uid=eq)
        delayed=park(w,'乐不思蜀','JUDGE','P1')
        special=park(w,'杀','SPECIAL_ZONE','P1','test_resource')
        removed=park(w,'闪','OUT_OF_GAME')
        a=park(w,'桃','PROCESSING');b=park(w,'酒','TABLE')
        hand=list(w.cards_in('P1','手牌'))
        w.command('start_turn',player='P1');w.command('end_turn')
        self.assertEqual(w.cards_in('P1','手牌'),hand)
        for uid,zone in [(eq,'EQUIPMENT'),(delayed,'JUDGE'),(special,'SPECIAL_ZONE'),(removed,'OUT_OF_GAME')]:
            self.assertEqual(w.locate(uid)[0],zone)
        self.assertEqual(w.locate(a)[0],'DISCARD_PILE');self.assertEqual(w.locate(b)[0],'DISCARD_PILE')
        w.command('lose_hp',target='P1',amount=4);w.command('resolve_dying',player='P1',rescue_exhausted=True)
        self.assertEqual(w.locate(special)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_skipped_judge_keeps_all_delayed_cards_and_next_judge_resolves_order(self):
        w=game();names=['兵粮寸断','乐不思蜀','闪电']
        cards=[park(w,n,'JUDGE','P1') for n in names]
        w.command('start_turn',player='P1');w.command('start_phase',phase='PREPARE')
        w.command('skip_phase',player='P1',phase='JUDGE',skill='test.skip_judge');w.command('end_phase')
        w.command('start_phase',phase='JUDGE')
        self.assertIsNone(w.phase_state['phase'])
        self.assertFalse(any(e.event_type=='JUDGMENT' for e in w.events))
        self.assertTrue(all(w.locate(c)[0]=='JUDGE' for c in cards))
        w.command('end_turn');w.command('start_turn',player='P1');w.command('start_phase',phase='JUDGE')
        # Control each judgment to avoid introducing rescue into this ordering test.
        for _ in range(3):
            top=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart' and w.locate(uid)[0]=='DRAW_PILE')
            w.command('move_cards',uids=[top],zone='DRAW_PILE',top=True)
            pending=next(p for p in w.pending_uses.values() if p.get('delayed'))
            for wid in list(pending['null_windows']):w.command('respond',window_id=wid)
        self.assertEqual([e.payload['name'] for e in w.events if e.event_type=='DELAYED_TRICK'],list(reversed(names)))
        self.assertEqual(sum(e.event_type=='JUDGMENT' for e in w.events),3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_face_down_turn_has_no_normal_phase_or_judgment_then_next_turn_recovers(self):
        w=game();d=park(w,'乐不思蜀','JUDGE','P1')
        w.command('turn_over',player='P1');w.command('start_turn',player='P1')
        self.assertTrue(w.players['P1'].face_up)
        self.assertTrue(w.turn_state['skipped'])
        self.assertEqual([a['type'] for a in w.legal_actions('P1')],['END_TURN'])
        before=w.digest()
        with self.assertRaises(RuleError):w.command('start_phase',phase='JUDGE')
        self.assertEqual(w.digest(),before)
        w.command('end_turn')
        self.assertEqual(w.locate(d)[0],'JUDGE')
        self.assertFalse(any(e.event_type=='JUDGMENT' for e in w.events))
        w.command('start_turn',player='P1');w.command('start_phase',phase='PREPARE')
        self.assertFalse(w.turn_state['skipped']);self.assertEqual(w.phase_state['phase'],'PREPARE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_pending_dying_blocks_turn_end_and_preserves_processing(self):
        w=game();w.command('start_turn',player='P1');c=park(w,'桃','PROCESSING')
        w.command('lose_hp',target='P2',amount=4)
        before=w.digest()
        with self.assertRaises(RuleError):w.command('end_turn')
        self.assertEqual(w.digest(),before);self.assertEqual(w.locate(c)[0],'PROCESSING')

    def test_agent_advances_every_phase_in_order_and_exposes_area_policy(self):
        w=game();w.command('start_turn',player='P1');seen=[]
        for phase in w.PHASES:
            actions=w.legal_actions('P1')
            advance=next(a for a in actions if a['operation']=='start_phase')
            self.assertEqual(advance['parameters']['phase'],phase)
            w.step(advance);seen.append(w.phase_state['phase'])
            while w.phase_state['phase']:
                actions=w.legal_actions('P1')
                end=next((a for a in actions if a['operation']=='end_phase'),None)
                w.step(end or next(a for a in actions if a['type']=='DISCARD'))
        self.assertEqual(seen,list(w.PHASES))
        self.assertEqual(w.observe('P1')['zone_policy']['SPECIAL_ZONE']['on_owner_death'],'DISCARD')
        self.assertEqual(w.digest(),w.replay().digest())
