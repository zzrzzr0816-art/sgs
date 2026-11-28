import unittest
from world_model import GameWorld
from scripts.benchmark_world_models import give,clear,hp,pick
from decision_engine.aggressive_resource_search import AggressiveResourceSearch

def game(ally,seed=17):
    w=GameWorld(['标/虎/张飞','标/猛/黄盖','标/猛/黄盖',ally],seed=seed)
    w.command('start_match');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY');clear(w)
    return w

def drive_resolution(w,algo):
    decisions=[]
    for _ in range(40):
        if not algo.pending(w):return decisions
        pid,actions=algo.available(w)
        if not actions:raise AssertionError('Resolution has no legal continuation')
        action=actions[0] if len(actions)==1 else algo.choose(w,pid)[0]
        decisions.append(action);w.step(action)
    raise AssertionError('Resolution exceeded bound')

class TeamChainTests(unittest.TestCase):
    def test_ally_slash_dodge_leiji_guidao_elimination(self):
        for seed in (17,19,23):
            with self.subTest(seed=seed):
                w=game('神话/风/张角',seed)
                give(w,'杀');give(w,'闪','P4');give(w,'杀','P4',suit='spade')
                hp(w,'P2',2);hp(w,'P3',2)
                algo=AggressiveResourceSearch(samples=3,extra_actions=0,max_nodes=240,beam=3)
                action,report=algo.choose(w,'P1')
                self.assertEqual(action['parameters'].get('targets'),['P4'])
                self.assertTrue(any(r['action']['parameters'].get('targets')==['P2'] for r in report['rankings']))
                w.step(action);drive_resolution(w,algo)
                self.assertEqual(w.players['P4'].hp,3)
                self.assertTrue(any(not w.players[p].alive for p in ('P2','P3')))
                self.assertTrue(any(e.event_type=='DAMAGE' and e.skill=='myth.张角.skill_1' for e in w.events))
                self.assertEqual(w.digest(),w.replay().digest())

    def test_ordinary_ally_damage_not_rewarded(self):
        w=game('标/虎/张飞');give(w,'杀')
        algo=AggressiveResourceSearch(samples=2,extra_actions=0,max_nodes=160)
        action,report=algo.choose(w,'P1')
        ally=next(r for r in report['rankings'] if r['action']['parameters'].get('targets')==['P4'])
        self.assertLess(ally['score'],report['rankings'][0]['score'])
        self.assertNotEqual(action['parameters'].get('targets'),['P4'])

    def test_bagua_supplies_dodge_for_ally_leiji(self):
        w=game('神话/风/张角');give(w,'杀');give(w,'杀','P4',suit='spade')
        armor=give(w,'八卦阵','P4');w.command('equip',player='P4',uid=armor)
        hp(w,'P2',2);hp(w,'P3',2)
        algo=AggressiveResourceSearch(samples=4,extra_actions=0,max_nodes=320,beam=3)
        action,report=algo.choose(w,'P1')
        self.assertEqual(action['parameters'].get('targets'),['P4'])
        # World top card is controlled only for executing this success branch;
        # decision sampling above has no access to its actual order.
        red=next(u for u,c in w.cards.items() if c.printed_suit=='heart' and w.locate(u)[0]=='DRAW_PILE')
        w.command('move_cards',uids=[red],zone='DRAW_PILE',top=True)
        action=pick(w,'P1','USE_CARD',uid=action['parameters']['uid'],targets=['P4'])
        w.step(action);drive_resolution(w,algo)
        self.assertEqual(w.players['P4'].hp,3)
        self.assertTrue(any(e.event_type=='DAMAGE' and e.skill=='myth.张角.skill_1' for e in w.events))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_fatal_yiji_ally_attack_rejected(self):
        w=game('标/谋/郭嘉');give(w,'杀');hp(w,'P4',1)
        algo=AggressiveResourceSearch(samples=2,extra_actions=0,max_nodes=160)
        action,report=algo.choose(w,'P1')
        self.assertNotEqual(action['parameters'].get('targets'),['P4'])
        ally=next(r for r in report['rankings'] if r['action']['parameters'].get('targets')==['P4'])
        self.assertLess(ally['score'],report['rankings'][0]['score'])

    def test_guojia_damage_yiji_allocation_stays_in_team(self):
        w=game('标/谋/郭嘉');slash=give(w,'杀')
        w.step(pick(w,'P1','USE_CARD',uid=slash,targets=['P4']))
        algo=AggressiveResourceSearch(samples=2,extra_actions=0,max_nodes=240,beam=3)
        choices=drive_resolution(w,algo)
        self.assertTrue(any(a['type']=='PASS' for a in choices))
        self.assertTrue(any(a['parameters'].get('answer')=={'activate':True} for a in choices))
        allocation=next(a['parameters']['answer'] for a in choices if isinstance(a['parameters'].get('answer'),list))
        self.assertTrue(all(pid in ('P1','P4') for pid in allocation))
        self.assertEqual(len(w.cards_in('P1','手牌'))+len(w.cards_in('P4','手牌')),2)
        self.assertEqual(w.players['P4'].hp,2)
        self.assertEqual(w.digest(),w.replay().digest())

if __name__=='__main__':unittest.main()
