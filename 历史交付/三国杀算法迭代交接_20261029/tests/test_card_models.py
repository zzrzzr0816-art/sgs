import json
import unittest
from collections import Counter
from world_model.card_models import ROOT,build_models,rule_for,registry
from world_model.timing import canonical_timing
from world_model import GameWorld,UnsupportedRule

class CardModelTests(unittest.TestCase):
    def test_source_exactly_preserved_and_all_contracts_complete(self):
        source=json.loads((ROOT/'cards/golden_2v2.json').read_text(encoding='utf-8'))
        data=build_models(source)
        saved=json.loads((ROOT/'模型/卡牌/运行时卡牌模型.json').read_text(encoding='utf-8'))
        self.assertEqual(data,saved)
        self.assertEqual(len(data['physical_instances']),160)
        self.assertEqual(len(data['rules']),43)
        self.assertEqual(len(data['virtual_templates']),43)
        self.assertEqual(len({x['catalog_copy_id'] for x in data['physical_instances']}),160)
        self.assertEqual(Counter(x['printed_suit'] for x in data['physical_instances']),dict.fromkeys(['heart','spade','club','diamond'],40))
        refs={r['id'] for r in data['rules']}
        for before,after in zip(source['copies'],data['physical_instances']):
            self.assertEqual(before,{k:after[k] for k in before})
            self.assertIn(after['rule_ref'],refs)
        for r in data['rules']:
            self.assertTrue(r['effects'])
            for a in r['activation']+[b['timing'] for b in r.get('equipped_branches',[])]+([r['delayed']['timing']] if 'delayed' in r else []):
                self.assertEqual(canonical_timing(a['event']),a['event'])

    def test_every_name_constructs_virtual_with_same_rule_and_category(self):
        w=GameWorld(['标/猛/黄盖']*4,strict=False)
        for name,rule in registry().items():
            v=w.virtual_card(name,[])
            self.assertEqual(v['category'],rule['category'])
            self.assertEqual(v['rule_ref'],rule['id'])
            self.assertIsNone(v['suit']);self.assertIsNone(v['rank']);self.assertIsNone(v['color'])
        with self.assertRaises(UnsupportedRule):w.virtual_card('不存在的牌',[])

    def test_response_payment_and_target_roles(self):
        self.assertEqual(rule_for('南蛮入侵')['response']['card_names'],['杀'])
        self.assertEqual(rule_for('借刀杀人')['response']['actor'],'WEAPON_HOLDER_AND_SLASH_USER')
        fire=rule_for('火攻')['effects']
        self.assertFalse(fire[0]['moves_card'])
        self.assertEqual(fire[1]['actor'],'CARD_USER')
        self.assertEqual(fire[1]['match'],'REVEALED_EFFECTIVE_SUIT')
        self.assertEqual(rule_for('过河拆桥')['effects'][0]['zones'],['HAND','EQUIPMENT','JUDGE'])

    def test_constructing_virtual_does_not_grant_equip_or_use_permission(self):
        w=GameWorld(['标/猛/黄盖']*4,strict=False)
        w.command('start_match');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY')
        before=w.digest()
        with self.assertRaises(UnsupportedRule):
            w.command('use_card',player='P1',uid=w.virtual_card('八卦阵',[]),targets=[])
        self.assertEqual(w.digest(),before)
