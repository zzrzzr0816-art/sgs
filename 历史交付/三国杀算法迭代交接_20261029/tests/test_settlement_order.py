import unittest
from test_card_rules import world, card, response


class SettlementOrderTests(unittest.TestCase):
    def trace(self,w,nodes):
        seen=[]
        for node in nodes:
            w.triggers.register(node,'test.'+node,lambda world,event:seen.append(event.stage))
        return seen

    def test_slash_target_nodes_and_use_end_before_discard(self):
        w=world();uid=card(w,'杀')
        nodes=['CARD_USE_DECLARE','CARD_USING','TARGET_SPECIFYING','BECOME_TARGET_CONFIRMING',
               'TARGET_CONFIRMED','BECOME_TARGET','AFTER_TARGET_SPECIFIED','AFTER_BECOME_TARGET']
        seen=self.trace(w,nodes)
        at_end=[]
        w.triggers.register('CARD_USE_END','test.material',lambda world,event:at_end.append(world.locate(uid)[0]) if event.card==uid else None)
        w.command('use_card',player='P1',uid=uid,targets=['P2'])
        self.assertEqual(seen,nodes)
        w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(at_end,['PROCESSING'])
        self.assertEqual(w.locate(uid)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_damage_after_waits_for_rescue(self):
        w=world();w.command('lose_hp',target='P2',amount=3)
        nodes=['DAMAGE_CAUSING','DAMAGE_RECEIVING','DAMAGE_APPLY','DYING_ENTER','DYING_STATE','DYING_EXIT','AFTER_DAMAGE_CAUSED','AFTER_DAMAGE']
        seen=self.trace(w,nodes)
        w.command('damage',source='P1',target='P2')
        self.assertEqual(seen,nodes[:5])
        damage=next(e for e in w.events if e.event_type=='DAMAGE')
        self.assertEqual(damage.status,'SUSPENDED')
        w.command('recover',target='P2');w.command('resolve_dying',player='P2')
        self.assertEqual(seen,nodes)
        self.assertEqual(damage.status,'RESOLVED')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_damage_after_waits_for_death(self):
        w=world();w.command('lose_hp',target='P2',amount=3)
        nodes=['DYING_ENTER','DEATH_END','AFTER_DAMAGE_CAUSED','AFTER_DAMAGE']
        seen=self.trace(w,nodes)
        w.command('damage',source='P1',target='P2')
        self.assertEqual(seen,['DYING_ENTER'])
        w.command('resolve_dying',player='P2',rescue_exhausted=True)
        self.assertEqual(seen,nodes)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_winning_slash_still_finishes_and_discards(self):
        w=world()
        w.command('lose_hp',target='P3',amount=4)
        w.command('resolve_dying',player='P3',rescue_exhausted=True)
        w.command('lose_hp',target='P2',amount=3)
        uid=card(w,'杀');use_id=w.command('use_card',player='P1',uid=uid,targets=['P2'])
        w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.locate(uid)[0],'PROCESSING')
        w.command('resolve_dying',player='P2',rescue_exhausted=True)
        self.assertTrue(w.match_state['ended'])
        self.assertFalse(w.pending_uses)
        self.assertEqual(w.locate(uid)[0],'DISCARD_PILE')
        use=next(e for e in w.events if e.event_id==use_id)
        self.assertIn('CARD_USE_END',use.payload['timings'])
        self.assertEqual(w.digest(),w.replay().digest())


if __name__=='__main__':unittest.main()
