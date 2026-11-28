import unittest
from copy import deepcopy
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.model_policy import visible_information
from decision_engine.liucheng_resolution import GID

def scenario(marks=0):
    s=initial_state(20261005)
    s['players']['P1'].update(general_id=GID,marks={'椎':marks},gender='female')
    s['hands']={p:[] for p in s['players']}
    s['hands']['P1']=[{'uid':'kill','name':'杀','suit':'heart','rank':7},
                     {'uid':'chain','name':'铁索连环','suit':'club','rank':10},
                     {'uid':'draw','name':'无中生有','suit':'heart','rank':9}]
    s['deck']=[{'uid':'deck-'+str(i),'name':'闪','suit':'diamond','rank':2} for i in range(20)]
    s['my_hand']=[];s['alcohol_used']=0
    return s

def pick(sim,actor='P1',name=None,targets=None,kind='use_card'):
    return next(a for a in sim.legal_actions(actor) if a['type']==kind and
                (name is None or a.get('effective_card_name')==name) and
                (targets is None or a['targets']==targets))

def pass_windows(sim):
    for _ in range(30):
        w=sim.state['response_window']
        if not w['active']:return
        actor=w['actor'];actions=sim.legal_actions(actor)
        sim.apply(next(a for a in actions if a['type'] in {'decline_response','decline_skill'}))
    raise AssertionError('Unexpected nonterminating windows')

class LiuChengTests(unittest.TestCase):
    def test_mark_required_no_silent_zero_and_boolean_rejected(self):
        for value in (None,-1,True):
            s=scenario();s['players']['P1']['marks']={'椎':value}
            with self.assertRaises(ValueError):ResolutionSimulator(s)
    def test_slash_gets_mark_even_if_dodged(self):
        s=scenario();s['hands']['P2']=[{'uid':'dodge','name':'闪'}];sim=ResolutionSimulator(s)
        sim.apply(pick(sim,name='杀',targets=['P2']))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
        sim.apply(pick(sim,'P2','闪'))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
        self.assertEqual(sim.state['players']['P2']['hp'],4)
    def test_two_targets_gain_two_and_spend_only_two_before_optional_followup(self):
        sim=ResolutionSimulator(scenario(1));sim.apply(pick(sim,name='铁索连环',targets=['P2','P3']))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
        changes=[e for e in sim.events if e['timing_id']=='mark_changed']
        self.assertEqual([e['after'] for e in changes],[2,3,1])
        self.assertEqual(sim.state['response_window']['followup_card'],'杀')
        self.assertEqual(len(sim.state['hands']['P1']),3)
    def test_recast_and_delayed_tricks_do_not_gain_or_spend(self):
        sim=ResolutionSimulator(scenario(2));sim.apply(pick(sim,name='铁索连环',kind='recast_card'))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],2)
        self.assertFalse(sim.state['response_window']['active'])
        s=scenario(2);s['hands']['P1']=[{'uid':'delay','name':'乐不思蜀'}];sim=ResolutionSimulator(s)
        sim.apply(pick(sim,name='乐不思蜀',targets=['P2']))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],2)
    def test_extra_slash_ignores_quota_but_not_distance_and_no_physical_cost(self):
        s=scenario(1);s['slash_used']=1;sim=ResolutionSimulator(s)
        sim.apply(pick(sim,name='无中生有',targets=['P1']))
        actions=sim.legal_actions('P1')
        self.assertEqual({tuple(a['targets']) for a in actions if a['type']=='use_card'},{('P2',),('P4',)})
        before=len(sim.state['hands']['P1']);sim.apply(pick(sim,name='杀',targets=['P2']))
        self.assertEqual(len(sim.state['hands']['P1']),before)
        self.assertEqual(sim.state['slash_used'],2)
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
    def test_ordinary_trick_nullified_still_triggers_at_finish(self):
        s=scenario(1);s['hands']['P2']=[{'uid':'null','name':'无懈可击'}];sim=ResolutionSimulator(s)
        sim.apply(pick(sim,name='无中生有',targets=['P1']))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],2)
        sim.apply(pick(sim,'P2','无懈可击'))
        self.assertEqual(len(sim.state['hands']['P1']),3) # No two-card draw; mandatory skill draw one.
        self.assertEqual(sim.state['response_window']['followup_card'],'杀')
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],0)
    def test_marks_persist_across_new_play_phases(self):
        sim=ResolutionSimulator(scenario(1));sim.apply(pick(sim,kind='end_play_phase'))
        sim.begin_play_phase('P1','next-phase')
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
    def test_followup_can_be_declined_after_draw_without_refunding_marks(self):
        sim=ResolutionSimulator(scenario(1));sim.apply(pick(sim,name='无中生有',targets=['P1']))
        before=len(sim.state['hands']['P1']);sim.apply(pick(sim,kind='decline_skill'))
        self.assertEqual(len(sim.state['hands']['P1']),before)
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],0)
    def test_virtual_card_chain_and_entity_conservation(self):
        s=scenario(1);s['players']['P2']['equipment']=[{'uid':'horse','name':'绝影'}]
        s['players']['P1']['equipment']=[{'uid':'weapon','name':'青釭剑'}]
        sim=ResolutionSimulator(s);sim.apply(pick(sim,name='杀',targets=['P2']));pass_windows(sim)
        # Above declines the optional free dismantlement. Re-run to exercise the chain.
        sim=ResolutionSimulator(s);sim.apply(pick(sim,name='杀',targets=['P2']))
        sim.apply(pick(sim,'P2',kind='decline_response'))
        sim.apply(pick(sim,name='过河拆桥',targets=['P2']))
        sim.apply(next(a for a in sim.legal_actions('P1') if a.get('selected_uid')=='horse'))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
        sim.apply(pick(sim,name='铁索连环',targets=['P1']))
        sim.apply(pick(sim,name='杀',targets=['P2']));sim.apply(pick(sim,'P2',kind='decline_response'))
        self.assertEqual(sim.state['players']['P2']['hp'],2)
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],1)
        ids=[c['uid'] for z in ('deck','discard','processing') for c in sim.state[z]]
        ids += [c['uid'] for h in sim.state['hands'].values() for c in h]
        ids += [c['uid'] for p in sim.state['players'].values() for z in ('equipment','judgment') for c in p[z]]
        self.assertEqual(len(ids),25);self.assertEqual(len(set(ids)),25)
    def test_public_marks_and_window_exposed_without_private_frame(self):
        sim=ResolutionSimulator(scenario(1));sim.apply(pick(sim,name='无中生有',targets=['P1']))
        view=visible_information(sim.state,'P1')
        self.assertEqual(view['players']['P1']['marks'],{'椎':0})
        self.assertEqual(view['response_window']['followup_card'],'杀')
        self.assertNotIn('frame',view['response_window']);self.assertNotIn('deck',view)
    def test_terminal_victory_stops_posthumous_skill_draw(self):
        s=scenario(1);s['players']['P2']['hp']=1
        s['players']['P3'].update(alive=False,hp=0)
        sim=ResolutionSimulator(s);sim.apply(pick(sim,name='杀',targets=['P2']));pass_windows(sim)
        self.assertFalse(sim.state['players']['P2']['alive'])
        self.assertEqual(sim.events[-1]['timing_id'],'game_over')
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],2)
        self.assertEqual(len(sim.state['deck']),20)
    def test_armor_prevents_damage_without_preventing_marks(self):
        s=scenario(1);s['players']['P2']['equipment']=[{'uid':'armor','name':'藤甲'}]
        sim=ResolutionSimulator(s);sim.apply(pick(sim,name='杀',targets=['P2']))
        self.assertEqual(sim.state['players']['P2']['hp'],4)
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],0)
        self.assertEqual(sim.state['response_window']['followup_card'],'过河拆桥')
    def test_large_mark_balance_spends_only_once_per_finished_card(self):
        sim=ResolutionSimulator(scenario(4));sim.apply(pick(sim,name='铁索连环',targets=['P2','P3']))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],4)
        self.assertEqual(len([e for e in sim.events if e['timing_id']=='skill_triggered']),1)
    def test_missing_skill_draw_resumes_without_paying_marks_twice(self):
        s=scenario(1);s['deck']=[];sim=ResolutionSimulator(s)
        sim.apply(pick(sim,name='铁索连环',targets=['P2']))
        self.assertEqual(sim.status,'await_draw')
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],0)
        sim.provide_draw_cards([{'uid':'provided-draw','name':'闪','suit':'heart','rank':2}])
        self.assertEqual(sim.state['response_window']['followup_card'],'杀')
        self.assertEqual(len([e for e in sim.events if e['timing_id']=='skill_triggered']),1)
    def test_using_nullification_can_spend_existing_marks_but_gains_no_target_mark(self):
        s=scenario(2);s['hands']['P1']=[{'uid':'null','name':'无懈可击'}]
        s['hands']['P2']=[{'uid':'trick','name':'无中生有'}];s['current_player']='P2'
        sim=ResolutionSimulator(s);sim.apply(pick(sim,'P2','无中生有',['P2']))
        sim.apply(pick(sim,'P1','无懈可击'))
        self.assertEqual(sim.state['players']['P1']['marks']['椎'],0)
        self.assertEqual(sim.state['response_window']['followup_card'],'杀')
        sim.apply(pick(sim,'P1','杀',['P2']))
        self.assertEqual(sim.state['slash_used'],0) # Off-turn slash must not consume P2's play-phase quota.

if __name__=='__main__':unittest.main()

