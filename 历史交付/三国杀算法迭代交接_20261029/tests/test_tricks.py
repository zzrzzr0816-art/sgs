import json
import unittest
from copy import deepcopy
from decision_engine.resolution import ResolutionSimulator
from decision_engine.model_policy import visible_information
from decision_engine.tricks import TRICKS
from test_skills_resolution import simulation

def card(uid,name,suit='heart',rank=7):return {'uid':uid,'name':name,'suit':suit,'rank':rank}

class TrickTests(unittest.TestCase):
    def sim(self,name='无中生有',general=None):
        state=simulation(general).state
        state['hands']={pid:[] for pid in state['players']}
        state['hands']['P1']=[card('trick',name)]
        state['deck']=[card(f'd{i}','杀','club' if i%2 else 'heart',i%13+1) for i in range(40)]
        for i,p in enumerate(state['players'].values(),1):p.update(initial_position=i,gender='male',hp=4,max_hp=4)
        return ResolutionSimulator(state)
    def pick(self,s,actor='P1',name=None,kind=None,target=None,**fields):
        return next(a for a in s.legal_actions(actor) if (not name or a.get('effective_card_name')==name)
            and (not kind or a['type']==kind) and (not target or a['targets']==[target])
            and all(a.get(k)==v for k,v in fields.items()))
    def use(self,s,name=None,target=None):s.apply(self.pick(s,name=name or s.state['hands']['P1'][0]['name'],target=target))
    def pass_window(self,s):
        w=s.state['response_window'];s.apply(self.pick(s,w['actor'],kind='decline_response'))
    def check_cards(self,s):
        ids=[c['uid'] for z in ('deck','discard','processing','harvest_pool') for c in s.state.get(z,[])]
        ids += [c['uid'] for hand in s.state['hands'].values() for c in hand]
        ids += [c['uid'] for p in s.state['players'].values() for z in ('equipment','judgment') for c in p[z]]
        self.assertEqual(len(ids),len(set(ids)))
    def test_golden_pool_has_fifteen_tricks(self):self.assertEqual(len(TRICKS),15)
    def test_ex_nihilo_then_zhiheng_fresh_draw_choices(self):
        s=self.sim(general='sun_quan');self.use(s)
        self.assertEqual([c['uid'] for c in s.state['hands']['P1']],['d0','d1'])
        self.assertEqual(s.state['skill_counters']['zhiheng'],0)
        choice=self.pick(s,kind='activate_skill',subcards=['d0','d1'])
        s.apply(choice)
        self.assertEqual([c['uid'] for c in s.state['hands']['P1']],['d2','d3'])
        self.check_cards(s)
    def test_counterspell_cancels_draw(self):
        s=self.sim();s.state['hands']['P2']=[card('null','无懈可击')];s._counts();self.use(s)
        s.apply(self.pick(s,'P2',name='无懈可击'))
        self.assertEqual(len(s.state['hands']['P1']),0)
        self.assertTrue(any(e['timing_id']=='trick_cancelled' for e in s.events));self.check_cards(s)
    def test_counter_counter_restores_draw(self):
        s=self.sim();s.state['hands']['P2']=[card('n2','无懈可击')];s.state['hands']['P4']=[card('n4','无懈可击')];s._counts();self.use(s)
        s.apply(self.pick(s,'P2',name='无懈可击'));s.apply(self.pick(s,'P4',name='无懈可击'))
        self.assertEqual(len(s.state['hands']['P1']),2);self.check_cards(s)
    def test_recast_cannot_be_counterspelled(self):
        s=self.sim('铁索连环');s.state['hands']['P2']=[card('n','无懈可击')];s._counts()
        s.apply(self.pick(s,kind='recast_card'))
        self.assertFalse(s.state['response_window']['active']);self.assertEqual(len(s.state['hands']['P1']),1)
    def test_chain_effect_counterspell_is_per_target(self):
        s=self.sim('铁索连环');s.state['hands']['P2']=[card('n','无懈可击')];s._counts()
        s.apply(self.pick(s,targets=['P2','P3']));s.apply(self.pick(s,'P2',name='无懈可击'))
        self.assertFalse(s.state['players']['P2']['chained']);self.assertTrue(s.state['players']['P3']['chained'])
    def test_dismantle_enemy_hidden_card_has_no_uid(self):
        s=self.sim('过河拆桥');s.state['hands']['P2']=[card('secret','桃')];s._counts();self.use(s,target='P2')
        choices=s.legal_actions('P1');self.assertNotIn('secret',json.dumps(choices))
        self.assertNotIn('secret',json.dumps(visible_information(s.state,'P1')))
        s.apply(self.pick(s,zone='hand'));self.assertFalse(s.state['hands']['P2']);self.check_cards(s)
    def test_dismantle_delayed_card(self):
        s=self.sim('过河拆桥');s.state['players']['P2']['judgment']=[card('le','乐不思蜀')]
        self.use(s,target='P2');s.apply(self.pick(s,zone='judgment'))
        self.assertFalse(s.state['players']['P2']['judgment']);self.check_cards(s)
    def test_snatch_lion_heals_previous_owner(self):
        s=self.sim('顺手牵羊');s.state['players']['P2'].update(hp=2,equipment=[card('lion','白银狮子')])
        self.use(s,target='P2');s.apply(self.pick(s,zone='equipment'))
        self.assertEqual(s.state['players']['P2']['hp'],3)
        self.assertEqual(s.state['hands']['P1'][0]['uid'],'lion');self.check_cards(s)
    def test_snatch_obeys_horse_distance(self):
        s=self.sim('顺手牵羊');s.state['hands']['P2']=[card('secret','桃')]
        s.state['players']['P2']['equipment']=[card('horse','绝影')];s._counts()
        self.assertFalse(any(a.get('targets')==['P2'] for a in s.legal_actions('P1')))
    def test_duel_alternates_and_damages_first_decliner(self):
        s=self.sim('决斗');s.state['hands']['P2']=[card('reply','雷杀')];s._counts();self.use(s,target='P2')
        s.apply(self.pick(s,'P2',name='雷杀'));self.assertEqual(s.state['response_window']['actor'],'P1')
        self.pass_window(s);self.assertEqual(s.state['players']['P1']['hp'],3)
        damage=next(e for e in s.events if e['timing_id']=='damage_after');self.assertEqual(damage['source'],'P2')
        self.assertEqual(s.state['slash_used'],0);self.check_cards(s)
    def test_spear_can_respond_to_duel(self):
        s=self.sim('决斗');s.state['players']['P2']['equipment']=[card('spear','丈八蛇矛')]
        s.state['hands']['P2']=[card('a','闪'),card('b','酒')];s._counts();self.use(s,target='P2')
        s.apply(self.pick(s,'P2',virtual=True));self.pass_window(s)
        self.assertEqual(s.state['players']['P1']['hp'],3);self.check_cards(s)
    def test_savage_and_arrows_apply_in_seat_order(self):
        for name,reply in [('南蛮入侵','杀'),('万箭齐发','闪')]:
            with self.subTest(name=name):
                s=self.sim(name);s.state['hands']['P2']=[card('response',reply)];s._counts();self.use(s)
                s.apply(self.pick(s,'P2',name=reply));self.pass_window(s);self.pass_window(s)
                self.assertEqual([s.state['players'][p]['hp'] for p in s.state['players']],[4,4,3,3]);self.check_cards(s)
    def test_vine_blocks_both_area_tricks(self):
        for name in ('南蛮入侵','万箭齐发'):
            s=self.sim(name);s.state['players']['P2']['equipment']=[card('vine','藤甲')];self.use(s)
            self.assertEqual(s.state['response_window']['actor'],'P3');self.assertEqual(s.state['players']['P2']['hp'],4)
    def test_arrows_bagua_does_not_trigger_huangzhong_liegong(self):
        s=self.sim('万箭齐发',general='huang_zhong');s.state['players']['P2']['equipment']=[card('armor','八卦阵')];self.use(s)
        s.apply(self.pick(s,'P2',kind='activate_equipment'))
        self.assertEqual(s.state['response_window']['actor'],'P3');self.assertEqual(s.state['players']['P2']['hp'],4)
    def test_arrows_black_bagua_reopens_physical_response_once(self):
        s=self.sim('万箭齐发');s.state['deck'][0]['suit']='spade'
        s.state['players']['P2']['equipment']=[card('armor','八卦阵')];self.use(s)
        s.apply(self.pick(s,'P2',kind='activate_equipment'))
        self.assertEqual(s.state['response_window']['actor'],'P2')
        self.assertFalse(any(a['type']=='activate_equipment' for a in s.legal_actions('P2')))
        self.pass_window(s);self.assertEqual(s.state['players']['P2']['hp'],3)
    def test_fire_attack_target_shows_then_source_pays_matching_suit(self):
        s=self.sim('火攻');s.state['hands']['P1'].append(card('pay','闪','club'))
        s.state['hands']['P2']=[card('show','杀','club')];s.state['players']['P2']['equipment']=[card('vine','藤甲')];s._counts()
        self.use(s,target='P2');s.apply(self.pick(s,'P2',selected_uid='show'))
        self.assertEqual(s.state['response_window']['revealed_card']['uid'],'show')
        s.apply(self.pick(s,subcards=['pay']));self.assertEqual(s.state['players']['P2']['hp'],2)
        self.assertEqual(s.state['hands']['P2'][0]['uid'],'show');self.check_cards(s)
    def test_fire_attack_can_decline_and_self_target_requires_remaining_hand(self):
        s=self.sim('火攻');self.assertFalse(any(a['targets']==['P1'] for a in s.legal_actions('P1')))
        s.state['hands']['P2']=[card('show','杀','club')];s._counts();self.use(s,target='P2')
        s.apply(self.pick(s,'P2',selected_uid='show'));s.apply(self.pick(s,kind='decline_skill'))
        self.assertEqual(s.state['players']['P2']['hp'],4)
    def test_peach_garden_heals_both_teams(self):
        s=self.sim('桃园结义')
        for p in s.state['players'].values():p['hp']=2
        self.use(s);self.assertEqual([p['hp'] for p in s.state['players'].values()],[3]*4)
    def test_harvest_pool_is_public_and_each_target_chooses(self):
        s=self.sim('五谷丰登');self.use(s)
        self.assertEqual(len(visible_information(s.state,'P1')['harvest_pool']),4)
        for pid in ['P1','P2','P3','P4']:
            self.assertEqual(s.state['response_window']['actor'],pid);s.apply(s.legal_actions(pid)[0])
        self.assertEqual([len(h) for h in s.state['hands'].values()],[1]*4)
        self.assertNotIn('harvest_pool',s.state);self.check_cards(s)
    def test_nullified_harvest_leaves_unused_card_to_discard(self):
        s=self.sim('五谷丰登');s.state['hands']['P2']=[card('null','无懈可击')];s._counts();self.use(s)
        s.apply(self.pick(s,'P2',name='无懈可击'))
        for pid in ['P2','P3','P4']:s.apply(s.legal_actions(pid)[0])
        self.assertFalse(s.state['hands']['P1']);self.assertTrue(any(c['uid']=='d3' for c in s.state['discard']));self.check_cards(s)
    def test_collateral_decline_transfers_weapon(self):
        s=self.sim('借刀杀人');s.state['players']['P2']['equipment']=[card('weapon','青釭剑')]
        s.apply(self.pick(s,targets=['P2','P3']));self.pass_window(s)
        self.assertFalse(s.state['players']['P2']['equipment']);self.assertEqual(s.state['hands']['P1'][0]['uid'],'weapon');self.check_cards(s)
    def test_collateral_uses_slash_and_does_not_spend_current_players_quota(self):
        s=self.sim('借刀杀人');s.state['players']['P2']['equipment']=[card('weapon','青釭剑')]
        s.state['hands']['P2']=[card('kill','杀')];s._counts();s.apply(self.pick(s,targets=['P2','P3']))
        s.apply(self.pick(s,'P2',name='杀'));self.pass_window(s)
        self.assertEqual(s.state['players']['P3']['hp'],3);self.assertEqual(s.state['slash_used'],0)
        self.assertTrue(s.state['players']['P2']['equipment']);self.check_cards(s)
    def test_delayed_placement_no_duplicate_and_last_placed_judges_first(self):
        s=self.sim('乐不思蜀');s.state['hands']['P1'].append(card('second','兵粮寸断'));s._counts()
        self.use(s,name='乐不思蜀',target='P2');self.use(s,name='兵粮寸断',target='P2')
        s.state['deck'][0]['suit']='heart';s.state['deck'][1]['suit']='spade'
        s.begin_turn('P2','next')
        self.assertEqual(s.state['current_phase'],'discard');self.assertEqual(s.status,'phase_finished')
        self.assertFalse(s.state['hands']['P2']);self.assertFalse(s.state['players']['P2']['judgment'])
        s.finish_turn([]);self.check_cards(s)
        self.assertEqual([e['card_name'] for e in s.events if e['timing_id']=='judge_finished'],['兵粮寸断','乐不思蜀'])
    def test_indulgence_heart_allows_play_and_draw(self):
        s=self.sim('乐不思蜀');self.use(s,target='P2');s.begin_turn('P2','next')
        self.assertEqual(s.state['current_phase'],'play');self.assertEqual(len(s.state['hands']['P2']),2)
    def test_delayed_nullification_prevents_judgment_and_skip(self):
        s=self.sim('乐不思蜀');self.use(s,target='P2')
        s.state['hands']['P2']=[card('null','无懈可击')];s._counts();s.state['deck'][0]['suit']='spade';s.begin_turn('P2','next')
        s.apply(self.pick(s,'P2',name='无懈可击'))
        self.assertEqual(s.state['current_phase'],'play');self.assertEqual(len(s.state['hands']['P2']),2)
        self.assertFalse(any(e['timing_id']=='judge_finished' for e in s.events));self.check_cards(s)
    def test_lightning_misses_moves_to_next_available_player(self):
        s=self.sim('闪电');self.use(s);s.begin_turn('P1','next')
        self.assertFalse(s.state['players']['P1']['judgment'])
        self.assertEqual(s.state['players']['P2']['judgment'][0]['name'],'闪电');self.check_cards(s)
    def test_lightning_three_thunder_has_no_source_and_lion_caps(self):
        for armor,hp in [(None,1),('白银狮子',3)]:
            s=self.sim('闪电');self.use(s);s.state['deck'][0]=card('d0','杀','spade',2)
            if armor:s.state['players']['P1']['equipment']=[card('lion',armor)]
            s.begin_turn('P1','next');self.assertEqual(s.state['players']['P1']['hp'],hp)
            damage=next(e for e in s.events if e['timing_id']=='damage_after');self.assertIsNone(damage['source']);self.check_cards(s)
    def test_delayed_removal_on_death_preserves_entities(self):
        s=self.sim();s.state['players']['P2']['judgment']=[card('le','乐不思蜀')]
        s.inject_effect('damage','P2',4,'P1')
        while s.state['response_window']['active']:self.pass_window(s)
        self.assertFalse(s.state['players']['P2']['judgment']);self.assertTrue(any(c['uid']=='le' for c in s.state['discard']));self.check_cards(s)
    def test_pending_draw_resumes_into_play_phase(self):
        s=self.sim();s.state['deck']=[];s.begin_turn('P2','next')
        self.assertEqual(s.status,'await_draw');s.provide_draw_cards([card('new1','杀'),card('new2','闪')])
        self.assertEqual(s.state['current_phase'],'play');self.assertEqual(len(s.state['hands']['P2']),2)
    def test_pending_delayed_judgment_resumes_before_normal_draw(self):
        s=self.sim('乐不思蜀');self.use(s,target='P2');s.state['deck']=[];s.begin_turn('P2','next')
        s.provide_draw_cards([card('judge','杀','heart')]);self.assertEqual(s.status,'await_draw')
        s.provide_draw_cards([card('new1','杀'),card('new2','闪')])
        self.assertEqual(s.state['current_phase'],'play');self.assertFalse(s.state['players']['P2']['judgment'])
    def test_supply_shortage_club_keeps_normal_draw(self):
        s=self.sim('兵粮寸断');self.use(s,target='P2');s.state['deck'][0]['suit']='club';s.begin_turn('P2','next')
        self.assertEqual(len(s.state['hands']['P2']),2);self.assertEqual(s.state['current_phase'],'play')
    def test_duplicate_delayed_trick_is_not_legal(self):
        s=self.sim('乐不思蜀');s.state['players']['P2']['judgment']=[card('existing','乐不思蜀')]
        self.assertFalse(any(a.get('effective_card_name')=='乐不思蜀' and a['targets']==['P2'] for a in s.legal_actions('P1')))
    def test_lightning_counterspell_moves_without_judging(self):
        s=self.sim('闪电');self.use(s);s.state['hands']['P2']=[card('null','无懈可击')];s._counts();s.begin_turn('P1','next')
        s.apply(self.pick(s,'P2',name='无懈可击'))
        self.assertEqual(s.state['players']['P2']['judgment'][0]['name'],'闪电')
        self.assertFalse(any(e['timing_id']=='judge_finished' for e in s.events));self.check_cards(s)
    def test_fire_attack_damage_transfers_through_chain(self):
        s=self.sim('火攻');s.state['hands']['P1'].append(card('pay','酒','club'))
        s.state['hands']['P2']=[card('show','杀','club')]
        s.state['players']['P2']['chained']=True;s.state['players']['P3']['chained']=True;s._counts()
        self.use(s,target='P2');s.apply(self.pick(s,'P2',selected_uid='show'));s.apply(self.pick(s,subcards=['pay']))
        self.assertEqual([s.state['players'][p]['hp'] for p in ('P2','P3')],[3,3]);self.check_cards(s)
    def test_area_terminal_stops_remaining_targets(self):
        s=self.sim('南蛮入侵');s.state['players']['P2']['hp']=1;s.state['players']['P3']['hp']=1;self.use(s)
        while s.state['response_window']['active']:self.pass_window(s)
        self.assertEqual(s.status,'game_over');self.assertEqual(s.events[-1]['timing_id'],'game_over')
        self.assertEqual(s.state['players']['P4']['hp'],4);self.check_cards(s)
    def test_skipped_play_still_has_llm_discard_phase(self):
        from unittest.mock import patch
        from test_match_demo import MatchDemoTests
        from decision_engine.match_demo import initial_state,run_match
        state=initial_state(20261005)
        le=next(c for c in state['deck'] if c['name']=='乐不思蜀');state['deck'].remove(le)
        state['players']['P1']['judgment']=[le]
        judge=next(c for c in state['deck'] if c['suit']=='spade');state['deck'].remove(judge);state['deck'].insert(0,judge)
        with patch('decision_engine.match_demo.initial_state',return_value=state):
            report,_=run_match(max_turns=1,policy=MatchDemoTests().model_policy())
        self.assertEqual(len(report['final_state']['hands']['P1']),4)
        self.assertTrue(any(a['action'].get('context',{}).get('operation')=='discard_card' and a['decision']['source']=='llm' for a in report['actions']))
        self.assertEqual(report['final_state']['current_phase'],'finish')

if __name__=='__main__':unittest.main()
