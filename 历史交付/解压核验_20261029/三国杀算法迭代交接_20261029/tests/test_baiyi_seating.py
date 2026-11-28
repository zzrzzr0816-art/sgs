import unittest
from world_model import GameWorld
from world_model.core import RuleError

class BaiyiSeatingTests(unittest.TestCase):
    def world(self,wounded=True):
        w=GameWorld(['万象/兑/司马师','标/虎/张飞','标/虎/赵云','标/主/刘备'],strict=False,card_rules=False)
        w.command('enable_standard_rules',player='P1',skills=['败移'])
        w.command('start_match')
        w.command('start_turn',player='P1')
        w.command('start_phase',phase='PLAY')
        if wounded: w.command('lose_hp',target='P1',amount=1)
        return w

    def test_swap_identity_distance_turn_and_replay(self):
        w=self.world(); before={pid:(p.team,p.hp,p.max_hp,p.character.template_id) for pid,p in w.players.items()}
        skill=next(s for s in w.templates['万象/兑/司马师']['skills'] if s['name']=='败移')
        self.assertEqual(skill['skill_class'],'LIMITED')
        self.assertEqual(skill['activation_type'],'LIMITED')
        old_distance=w.distance('P1','P2'); old_zones={k:list(v) for k,v in w.zones.items()}
        actions=[a for a in w.legal_actions('P1') if a['type']=='ACTIVATE_SKILL']
        self.assertEqual(len(actions),3)
        action=next(a for a in actions if a['parameters']['target']==['P2','P3'])
        w.step(action)
        self.assertEqual(w.seat_order,['P1','P3','P2','P4'])
        self.assertEqual(w.zones,old_zones)
        self.assertEqual(next(e for e in w.events if e.event_type=='SEAT_SWAP').skill,'myriad.司马师.skill_2')
        self.assertEqual(w.next_player('P1'),'P3')
        self.assertNotEqual(w.distance('P1','P2'),old_distance)
        self.assertEqual(before,{pid:(p.team,p.hp,p.max_hp,p.character.template_id) for pid,p in w.players.items()})
        obs=w.observe('P2'); self.assertEqual(obs['identity']['seat'],3)
        self.assertEqual(obs['identity']['teammates'],['P3'])
        self.assertEqual(obs['identity']['enemies'],['P1','P4'])
        self.assertEqual(obs['seat_layout'][1]['relation'],'TEAMMATE')
        self.assertTrue(any(e.stage=='SEAT_CHANGED' for e in w.events))
        self.assertEqual(w.digest(),w.replay().digest())
        with self.assertRaises(RuleError): w.step(action)
        w.command('end_phase'); w.command('end_turn')
        w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        self.assertFalse(any(a['type']=='ACTIVATE_SKILL' for a in w.legal_actions('P1')))
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='败移',target=['P2','P4'])

    def test_condition_and_target_validation(self):
        w=self.world(False)
        self.assertFalse(any(a['type']=='ACTIVATE_SKILL' for a in w.legal_actions('P1')))
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='败移',target=['P2','P3'])
        w.command('lose_hp',target='P1',amount=1)
        for targets in (['P1','P2'],['P2','P2'],['P2']):
            with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='败移',target=targets)
        self.assertEqual(w.seat_order,['P1','P2','P3','P4'])

    def test_cross_team_swap_preserves_team(self):
        w=self.world(); w.command('activate_skill',player='P1',skill='败移',target=['P2','P4'])
        obs=w.observe('P1')
        self.assertEqual(obs['identity']['teammates'],['P4'])
        self.assertEqual(obs['seat_layout'][1]['player_id'],'P4')
        self.assertEqual(obs['seat_layout'][1]['relation'],'TEAMMATE')
        self.assertEqual(w.next_player('P1'),'P4')
        self.assertEqual(w.digest(),w.replay().digest())


    def test_dead_target_and_skip(self):
        w=self.world()
        w.players['P2'].alive=False
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='败移',target=['P2','P3'])
        w.command('activate_skill',player='P1',skill='败移',target=['P3','P4'])
        self.assertEqual(w.next_player('P1'),'P4')
