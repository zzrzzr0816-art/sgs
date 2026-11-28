import unittest
from test_card_rules import world,card,equipment,passes
from world_model import RuleError


class FireRescueTests(unittest.TestCase):
    def test_rescue_cannot_reopen_paid_fire_attack(self):
        w=world();w.command('lose_hp',target='P2',amount=2)
        equipment(w,'藤甲','P2')
        uid=card(w,'火攻');shown=card(w,'闪','P2','diamond')
        cost=card(w,'闪','P1','diamond');spare=card(w,'闪','P1','diamond')
        use=w.command('use_card',player='P1',uid=uid,targets=['P2']);passes(w)
        w.command('choose_fire_attack',player='P2',use_id=use,uid=shown)
        w.command('choose_fire_attack',player='P1',use_id=use,uid=cost)
        self.assertEqual(w.players['P2'].hp,0)
        w.command('recover',target='P2');w.command('resolve_dying',player='P2')
        options=w.legal_actions('P1')
        self.assertFalse(any(a['type']=='PAY_COST' for a in options))
        with self.assertRaises(RuleError):
            w.command('choose_fire_attack',player='P1',use_id=use,uid=spare)
        w.command('resume_use',use_id=use)
        hits=[e for e in w.events if e.event_type=='DAMAGE' and e.payload.get('card_use')==use]
        self.assertEqual(len(hits),1)
        self.assertEqual(w.locate(spare)[0],'HAND')
        self.assertEqual(w.digest(),w.replay().digest())
