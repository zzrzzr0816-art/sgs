import unittest
from world_model import GameWorld, RuleError
from scripts.benchmark_world_models import clear, give
from test_standard_models import tid


class CardReplacementTests(unittest.TestCase):
    def world(self):
        w=GameWorld([tid('司马懿'),'神话/风/张角',tid('小乔'),tid('黄盖')],seed=17)
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY'); clear(w)
        return w

    def choices(self, first=False, second=False):
        return {'P1:standard.sima_yi.skill_2':[first],'P2:myth.张角.skill_2':[second]}

    def test_multiple_replacements_last_card_and_distinct_old_destinations(self):
        w=self.world(); first=give(w,'闪','P1'); second=give(w,'杀','P2',suit='spade')
        original=w.zones[('DRAW_PILE',None,None)][0]
        result=w.command('judge',player='P4',skill_choices=self.choices(
            {'activate':True,'cards':[first]},{'activate':True,'cards':[second]}))
        self.assertEqual(result['card'],second); self.assertEqual(result['suit'],'spade')
        self.assertEqual(w.locate(original)[0],'DISCARD_PILE')
        self.assertEqual(w.locate(first)[:2],('HAND','P2')); self.assertEqual(w.locate(second)[0],'DISCARD_PILE')
        replacements=[e for e in w.events if e.event_type=='CARD_REPLACEMENT']
        self.assertEqual([(e.payload['old_card'],e.payload['new_card']) for e in replacements],[(original,first),(first,second)])
        for e in replacements:
            self.assertEqual(e.payload['timings'],['BEFORE_CARD_REPLACEMENT','CARD_REPLACEMENT_APPLY','AFTER_CARD_REPLACEMENT'])
            self.assertTrue(e.payload['applied'])
        played=[e for e in w.events if e.event_type=='CARD_PLAY' and e.payload.get('context')=='judgment_replace']
        self.assertEqual(played[0].payload['card_view']['name'],'闪')
        self.assertTrue(all('CARD_PLAYING' in e.payload['timings'] and 'CARD_USING' not in e.payload['timings'] for e in played))
        public=w.observe('P4')['public_history']
        judgment=next(e for e in reversed(public) if e['event_type']=='JUDGMENT')
        self.assertEqual(judgment['data']['revealed_card']['uid'],original)
        self.assertEqual(judgment['data']['result']['card'],second)
        self.assertEqual(judgment['data']['replacement_events'],[e.event_id for e in replacements])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_judged_players_effective_attributes_not_replacers_printed_attributes(self):
        w=self.world(); black=give(w,'杀','P2',suit='spade')
        result=w.command('judge',player='P3',skill_choices=self.choices(False,{'activate':True,'cards':[black]}))
        self.assertEqual(result['suit'],'heart'); self.assertEqual(result['color'],'red')
        e=next(e for e in w.events if e.event_type=='CARD_REPLACEMENT')
        self.assertEqual(e.payload['after']['suit'],'heart')
        played=next(e for e in w.events if e.event_type=='CARD_PLAY')
        self.assertEqual(played.payload['card_view']['color'],'black')
        observed=next(e for e in reversed(w.observe('P1')['public_history']) if e['event_type']=='JUDGMENT')
        self.assertEqual(observed['data']['current_card_effective']['suit'],'heart')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_invalid_material_rolls_back(self):
        w=self.world(); red=give(w,'桃','P2'); before=w.digest()
        with self.assertRaises(RuleError):
            w.command('judge',player='P4',skill_choices=self.choices(False,{'activate':True,'cards':[red]}))
        self.assertEqual(w.digest(),before)
        self.assertFalse(any(e.event_type=='CARD_REPLACEMENT' for e in w.events))

    def test_before_replacement_can_prevent_without_spending_material(self):
        w=self.world(); black=give(w,'杀','P2',suit='spade'); original=w.zones[('DRAW_PILE',None,None)][0]
        def prevent(world,event): event.cancelled=True
        w.triggers.register('BEFORE_CARD_REPLACEMENT','test.prevent',prevent)
        result=w.command('judge',player='P4',skill_choices=self.choices(False,{'activate':True,'cards':[black]}))
        self.assertEqual(result['card'],original); self.assertEqual(w.locate(black)[:2],('HAND','P2'))
        self.assertFalse(any(e.event_type=='CARD_PLAY' for e in w.events))
        public=[e for e in w.observe('P1')['public_history'] if e['event_type']=='CARD_REPLACEMENT']
        self.assertNotIn('new_card',public[0]['data'])

