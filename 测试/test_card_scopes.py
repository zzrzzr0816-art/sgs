import json
import unittest
from pathlib import Path
from 世界模型 import RuleError,UnsupportedRule
from 世界模型.card_scope import XIAOJIE_COST_SCOPES
from test_card_rules import world,card,equipment,passes


class ScopeTests(unittest.TestCase):
    def test_dismantle_each_legal_area_and_reject_special(self):
        for zone in ['HAND','EQUIPMENT','JUDGE','SPECIAL_ZONE']:
            with self.subTest(zone=zone):
                w=world(); trick=card(w,'过河拆桥'); target=card(w,'桃','P2'); filler=card(w,'杀','P2')
                w.command('move_cards',uids=[target],zone=zone,owner='P2',special='pile' if zone=='SPECIAL_ZONE' else None)
                eid=w.command('use_card',player='P1',uid=trick,targets=['P2']); passes(w)
                if zone=='SPECIAL_ZONE':
                    before=w.digest()
                    with self.assertRaises(RuleError): w.command('select_effect_card',player='P1',use_id=eid,uid=target)
                    self.assertEqual(before,w.digest()); self.assertEqual(w.locate(target)[0],'SPECIAL_ZONE')
                else:
                    w.command('select_effect_card',player='P1',use_id=eid,uid=target)
                    self.assertEqual(w.locate(target)[0],'DISCARD_PILE')

    def test_field_cards_are_only_equipment_and_judge(self):
        w=world(); hand=card(w,'桃','P2'); equip=equipment(w,'青釭剑','P2'); judge=card(w,'乐不思蜀','P2')
        w.command('move_cards',uids=[judge],zone='JUDGE',owner='P2')
        special=card(w,'杀','P2'); w.command('move_cards',uids=[special],zone='SPECIAL_ZONE',owner='P2',special='pile')
        self.assertEqual(set(w.cards_in('P2','场上的牌')),{equip,judge})
        self.assertEqual(set(w.cards_in('P2','区域内的牌')),{hand,equip,judge})
        self.assertEqual(set(w.cards_in('P2','手牌和装备区的牌')),{hand,equip})

    def test_xiaojie_cost_own_hand_or_any_field_never_enemy_hand(self):
        w=world(); own=card(w,'桃'); enemy=card(w,'桃','P2'); equip=equipment(w,'青釭剑','P3'); judge=card(w,'乐不思蜀','P4')
        w.command('move_cards',uids=[judge],zone='JUDGE',owner='P4')
        special=card(w,'杀'); w.command('move_cards',uids=[special],zone='SPECIAL_ZONE',owner='P1',special='pile')
        self.assertEqual(set(w.scoped_cards('P1',XIAOJIE_COST_SCOPES)),{own,equip,judge})
        self.assertNotIn(enemy,w.scoped_cards('P1',XIAOJIE_COST_SCOPES))

    def test_ambiguous_word_and_public_zone_are_rejected(self):
        w=world()
        for term in ['牌','你的牌']:
            with self.assertRaises(UnsupportedRule): w.cards_in('P1',term)
        with self.assertRaises(RuleError): w.cards_in_zones('P1',['DRAW_PILE'])

    def test_generated_scope_stays_in_authoring_archive_only(self):
        root=Path(__file__).resolve().parents[1]/'武将建模'
        source=json.loads((root/'极/武/极孙尚香.source.json').read_text(encoding='utf8'))
        skill=next(s for s in source['skills'] if s['name']=='枭捷')
        self.assertEqual(skill['card_scope_model']['cost_choice']['candidate_scopes'],XIAOJIE_COST_SCOPES)
        # Scope help is an authoring aid: the compiled runtime skill must not
        # carry it, and only reviewed executable IR may drive the engine.
        runtime=json.loads((root/'极/武/极孙尚香.json').read_text(encoding='utf8'))
        compiled=next(s for s in runtime['skills'] if s['name']=='枭捷')
        self.assertNotIn('card_scope_model',compiled)
        self.assertEqual(compiled['status'],'EXECUTABLE')
        cards=json.loads((root/'世界/卡牌模型.json').read_text(encoding='utf8'))
        dismantle=next(c for c in cards['definitions'] if c['display_name']=='过河拆桥')
        self.assertEqual(dismantle['effect_card_scope']['zones'],['HAND','EQUIPMENT','JUDGE'])


if __name__=='__main__': unittest.main()
