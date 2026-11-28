import unittest
from copy import deepcopy
from decision_engine.equipment import EQUIPMENT,WEAPONS,slot
from decision_engine.resolution import ResolutionSimulator
from test_skills_resolution import simulation
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def card(uid,name,suit='spade'):return {'uid':uid,'name':name,'suit':suit,'rank':7}

class EquipmentTests(unittest.TestCase):
    def sim(self,weapon=None,armor=None):
        s=simulation().state
        for p in s['players'].values():p['gender']='male'
        s['hands']['P1']=[card('slash','杀')]
        if weapon:s['players']['P1']['equipment']=[card('w',weapon)]
        if armor:s['players']['P2']['equipment']=[card('armor',armor)]
        return ResolutionSimulator(s)
    def pick(self,s,actor='P1',kind=None,name=None,target=None,equipment=None):
        return next(a for a in s.legal_actions(actor) if (not kind or a['type']==kind) and
            (not name or a.get('effective_card_name')==name) and
            (not target or a['targets']==[target]) and
            (not equipment or a.get('source_equipment')==equipment))
    def attack(self,s,name='杀',target='P2'):
        s.apply(self.pick(s,name=name,target=target))
    def decline(self,s):
        actor=s.state['response_window']['actor']
        s.apply(self.pick(s,actor,kind='decline_response'))
    def test_all_golden_equipment_can_be_equipped(self):
        self.assertEqual(len(EQUIPMENT),22);self.assertEqual(len(WEAPONS),11)
        for name in EQUIPMENT:
            s=self.sim();s.state['hands']['P1']=[card('equip',name)];s._counts()
            s.apply(self.pick(s,name=name))
            self.assertEqual(s.state['players']['P1']['equipment'][0]['name'],name)
            self.assertFalse(s.state['processing'])
    def test_weapon_replacement_and_silver_lion_loss(self):
        s=self.sim(armor='白银狮子')
        s.state['players']['P2']['hp']=2
        s.state['hands']['P2']=[card('new','藤甲')]
        s.begin_play_phase('P2','newphase');s.apply(self.pick(s,'P2',name='藤甲'))
        self.assertEqual(s.state['players']['P2']['hp'],3)
        self.assertEqual([c['name'] for c in s.state['players']['P2']['equipment']],['藤甲'])
        self.assertTrue(any(c['uid']=='armor' for c in s.state['discard']))
    def test_weapon_range_and_horses(self):
        s=self.sim('丈八蛇矛')
        self.assertTrue(any(a.get('targets')==['P3'] for a in s.legal_actions('P1')))
        s=self.sim();s.state['players']['P2']['equipment']=[card('h','绝影')]
        self.assertFalse(any(a.get('effective_card_name')=='杀' and a['targets']==['P2'] for a in s.legal_actions('P1')))
        s.state['players']['P1']['equipment']=[card('oh','赤兔')]
        self.assertTrue(any(a.get('effective_card_name')=='杀' and a['targets']==['P2'] for a in s.legal_actions('P1')))
    def test_crossbow_quota(self):
        s=self.sim('诸葛连弩');s.state['slash_used']=4
        self.assertTrue(any(a.get('effective_card_name')=='杀' for a in s.legal_actions('P1')))
    def test_fan_converts_zhang_fei_virtual_slash(self):
        s=simulation('zhang_fei').state
        s['players']['P1']['equipment']=[card('fan','朱雀羽扇')]
        s['hands']['P1']=[card('a','闪'),card('b','酒')]
        sim=ResolutionSimulator(s)
        choices=[a for a in sim.legal_actions('P1') if a.get('source_skill')=='standard.zhang_fei.skill_2']
        self.assertTrue(any(a.get('effective_card_name')=='火杀' and a.get('conversion_equipment')=='朱雀羽扇' for a in choices))
        self.assertTrue(any(a.get('effective_card_name')=='杀' for a in choices))
    def test_spear_two_cards_not_equipment(self):
        s=self.sim('丈八蛇矛');s.state['hands']['P1']=[card('a','闪'),card('b','酒')];s._counts()
        a=self.pick(s,equipment='丈八蛇矛',target='P3');s.apply(a)
        self.assertEqual(len(s.state['processing']),2)
        self.assertFalse(s.state['hands']['P1']);self.assertEqual(s.state['players']['P1']['equipment'][0]['uid'],'w')
    def test_fangtian_extra_targets(self):
        s=self.sim('方天画戟')
        a=next(a for a in s.legal_actions('P1') if len(a['targets'])==3)
        s.apply(a)
        for _ in range(3):self.decline(s)
        for pid in ('P2','P3','P4'):self.assertEqual(s.state['players'][pid]['hp'],2)
    def test_fan_optional_fire_conversion(self):
        s=self.sim('朱雀羽扇','藤甲')
        self.assertTrue(any(a.get('effective_card_name')=='杀' for a in s.legal_actions('P1')))
        self.attack(s,name='火杀');self.decline(s)
        self.assertEqual(s.state['players']['P2']['hp'],1)
    def test_vine_normal_slash_invalid(self):
        s=self.sim(armor='藤甲');self.attack(s)
        self.assertEqual(s.status,'ready');self.assertEqual(s.state['players']['P2']['hp'],3)
        self.assertEqual(s.state['slash_used'],1)
    def test_renwang_black_slash_invalid_red_slash_works(self):
        s=self.sim(armor='仁王盾');self.attack(s);self.assertEqual(s.state['players']['P2']['hp'],3)
        s=self.sim(armor='仁王盾');s.state['hands']['P1'][0]['suit']='heart'
        self.attack(s);self.decline(s);self.assertEqual(s.state['players']['P2']['hp'],2)
    def test_qinggang_ignores_armor_for_this_slash(self):
        for armor in ('仁王盾','藤甲','白银狮子'):
            s=self.sim('青釭剑',armor);self.attack(s);self.decline(s)
            self.assertEqual(s.state['players']['P2']['hp'],2)
            self.assertEqual(s.state['players']['P2']['equipment'][0]['name'],armor)
    def test_silver_lion_caps_wine_damage(self):
        s=self.sim(armor='白银狮子');s.state['drunk']['P1']=1
        self.attack(s);self.decline(s);self.assertEqual(s.state['players']['P2']['hp'],2)
    def test_guding_empty_hand_damage(self):
        s=self.sim('古锭刀');self.attack(s);self.decline(s)
        self.assertEqual(s.state['players']['P2']['hp'],1)
    def test_bagua_red_dodges_black_reopens_once(self):
        for suit in ('heart','spade'):
            s=self.sim(armor='八卦阵');s.state['deck'][0]=card('judge','桃',suit)
            self.attack(s);s.apply(self.pick(s,'P2',kind='activate_equipment',equipment='八卦阵'))
            if suit=='heart':self.assertEqual(s.status,'ready');self.assertEqual(s.state['players']['P2']['hp'],3)
            else:
                self.assertEqual(s.status,'await_response')
                self.assertFalse(any(a['type']=='activate_equipment' for a in s.legal_actions('P2')))
                self.decline(s);self.assertEqual(s.state['players']['P2']['hp'],2)
    def test_qinggang_disables_bagua(self):
        s=self.sim('青釭剑','八卦阵');self.attack(s)
        self.assertFalse(any(a['type']=='activate_equipment' for a in s.legal_actions('P2')))
    def test_green_dragon_followup_ignores_quota(self):
        s=self.sim('青龙偃月刀');s.state['hands']['P1'].append(card('follow','杀'))
        s.state['hands']['P2']=[card('j','闪','heart')];s._counts()
        self.attack(s);s.apply(self.pick(s,'P2',name='闪'))
        self.assertEqual(s.state['response_window']['equipment_choice'],'followup')
        s.apply(self.pick(s,name='杀',equipment='青龙偃月刀'));self.decline(s)
        self.assertEqual(s.state['slash_used'],2);self.assertEqual(s.state['players']['P2']['hp'],2)
    def test_axe_cost_and_forced_effect(self):
        s=self.sim('贯石斧');s.state['hands']['P1'] += [card('a','桃'),card('b','酒')]
        s.state['hands']['P2']=[card('j','闪')];s._counts()
        self.attack(s);s.apply(self.pick(s,'P2',name='闪'))
        s.apply(self.pick(s,kind='activate_equipment',equipment='贯石斧'))
        self.assertEqual(s.state['players']['P2']['hp'],2)
        self.assertEqual([c['name'] for c in s.state['players']['P1']['equipment']],['贯石斧'])
    def test_ice_prevents_damage_and_never_names_hidden_hand_uid(self):
        s=self.sim('寒冰剑');s.state['hands']['P2']=[card('hidden1','酒'),card('hidden2','桃')];s._counts()
        self.attack(s);self.decline(s)
        s.apply(self.pick(s,kind='activate_equipment',equipment='寒冰剑'))
        for _ in range(2):
            options=s.legal_actions('P1')
            self.assertFalse(any('hidden' in str(a) and not a.get('random_hidden_hand') for a in options))
            s.apply(self.pick(s,kind='choose_cards',equipment='寒冰剑'))
        self.assertEqual(s.state['players']['P2']['hp'],3);self.assertFalse(s.state['hands']['P2'])
    def test_qilin_removes_horse_after_hit(self):
        s=self.sim('麒麟弓');s.state['players']['P2']['equipment']=[card('horse','赤兔')]
        self.attack(s);self.decline(s)
        s.apply(self.pick(s,kind='activate_equipment',equipment='麒麟弓'))
        self.assertFalse(s.state['players']['P2']['equipment'])
    def test_double_sword_opponent_chooses_draw_or_discard(self):
        s=self.sim('雌雄双股剑');s.state['players']['P2']['gender']='female'
        s.state['hands']['P2']=[card('own','桃')];s._counts()
        self.attack(s);s.apply(self.pick(s,kind='activate_equipment',equipment='雌雄双股剑'))
        s.apply(self.pick(s,'P2',kind='choose_cards',equipment='雌雄双股剑'))
        self.assertFalse(s.state['hands']['P2']);self.decline(s)
        self.assertEqual(s.state['players']['P2']['hp'],2)
    def test_sunquan_can_discard_equipment(self):
        s=simulation('sun_quan').state;s['players']['P1']['equipment']=[card('lion','白银狮子')];s['players']['P1']['hp']=2
        sim=ResolutionSimulator(s)
        a=next(a for a in sim.legal_actions('P1') if a.get('source_skill')=='standard.sun_quan.skill_1' and a.get('subcards')==['lion'])
        sim.apply(a);self.assertEqual(sim.state['players']['P1']['hp'],3)
        self.assertFalse(sim.state['players']['P1']['equipment'])
    def test_staged_zhiheng_for_large_hand(self):
        s=simulation('sun_quan').state;s['hands']['P1']=[card(f'h{i}','闪') for i in range(8)]
        sim=ResolutionSimulator(s)
        sim.apply(next(a for a in sim.legal_actions('P1') if a.get('choices',{}).get('select_costs')))
        sim.apply(next(a for a in sim.legal_actions('P1') if a.get('selected_uid')=='h0'))
        sim.apply(next(a for a in sim.legal_actions('P1') if a.get('option')=='confirm'))
        self.assertEqual(sim.state['skill_counters']['zhiheng'],1);self.assertEqual(len(sim.state['hands']['P1']),8)

if __name__=='__main__':unittest.main()
