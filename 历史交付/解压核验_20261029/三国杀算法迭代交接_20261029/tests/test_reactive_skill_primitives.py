"""Executable Zhang Jiao regression through shared IR and agent windows."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from world_model import GameWorld,RuleError
from world_model.runtime_compiler import compile_character,load_character
from world_model.standard_runtime import PROGRAMS
from world_model.timing import contract_for
from scripts.benchmark_world_models import give,pick,clear,settle,hp

ROOT=Path(__file__).resolve().parents[1]


class ReactivePrimitiveTests(unittest.TestCase):
    def game(self):
        w=GameWorld(['标/虎/张飞','神话/风/张角','标/虎/赵云','标/虎/张飞'],seed=17)
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY'); clear(w)
        return w

    def trigger(self,w,volley=False,suit='spade',target='P1'):
        attack=give(w,'万箭齐发' if volley else '杀'); dodge=give(w,'闪','P2')
        w.step(pick(w,'P1','USE_CARD',uid=attack,targets=[] if volley else ['P2']))
        if volley:
            while any(x.get('stage')=='NULLIFICATION' for x in w.pending_uses.values()):
                for pid in w.players:
                    passes=[a for a in w.legal_actions(pid) if a['type']=='PASS']
                    if passes: w.step(passes[0]); break
        judge=next(u for u,c in w.cards.items() if c.printed_suit==suit and w.locate(u)[0]=='DRAW_PILE')
        w.command('move_cards',uids=[judge],zone='DRAW_PILE',top=True)
        w.step(pick(w,'P2','RESPOND',uid=dodge))
        self.assertEqual(w._agent_pending['skill'],'myth.张角.skill_1')
        self.assertEqual(w._agent_pending['stage'],'CARD_PLAYING' if volley else 'CARD_USING')
        w.step(pick(w,'P2','CHOOSE',answer={'activate':True,'target':target}))

    def test_used_dodge_counterattacks_with_two_thunder_damage(self):
        w=self.game(); self.trigger(w)
        self.assertEqual(w.players['P1'].hp,2); self.assertEqual(w.players['P2'].hp,3)
        damage=next(e for e in w.events if e.event_type=='DAMAGE' and e.skill=='myth.张角.skill_1')
        self.assertEqual(damage.payload['nature'],'THUNDER'); self.assertEqual(damage.payload['final_amount'],2)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_played_dodge_and_non_spade_do_not_deal_damage(self):
        w=self.game(); self.trigger(w,volley=True,suit='heart')
        self.assertEqual(w.players['P1'].hp,4); self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_counterattack_source_dying_is_resolved_before_next_action(self):
        w=self.game(); hp(w,'P1',1); self.trigger(w)
        self.assertEqual(w.players['P1'].hp,-1); self.assertTrue(w.resolution_stack)
        settle(w); self.assertFalse(w.players['P1'].alive)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_guidao_acquires_original_and_uses_black_equipment(self):
        w=self.game(); black=give(w,'仁王盾','P2'); w.command('equip',player='P2',uid=black)
        original=w.zones[('DRAW_PILE',None,None)][0]
        result=w.command('judge',player='P1',skill_choices={'P2:myth.张角.skill_2':[{'activate':True,'cards':[black]}]})
        self.assertEqual(result['card'],black); self.assertEqual(w.locate(original)[:2],('HAND','P2'))
        self.assertEqual(w.locate(black)[0],'DISCARD_PILE'); self.assertFalse(w.players['P2'].equipment_slots)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_guidao_rejects_red_card_and_transaction_rolls_back(self):
        w=self.game(); red=give(w,'桃','P2'); before=w.digest()
        with self.assertRaises(RuleError):
            w.command('judge',player='P1',skill_choices={'P2:myth.张角.skill_2':[{'activate':True,'cards':[red]}]})
        self.assertEqual(before,w.digest())

    def test_leiji_then_guidao_changes_red_judgment_to_spade(self):
        w=self.game(); black=give(w,'杀','P2',suit='spade')
        self.trigger(w,suit='heart')
        self.assertEqual(w._agent_pending['skill'],'myth.张角.skill_2')
        original=w.observe('P2')['current_event']['data']['card']['uid']
        w.step(pick(w,'P2','CHOOSE',answer={'activate':True,'cards':[black]}))
        self.assertEqual(w.players['P1'].hp,2); self.assertEqual(w.locate(original)[:2],('HAND','P2'))
        self.assertEqual(w.digest(),w.replay().digest())

    def bagua_response(self,w,suit='heart',volley=False):
        armor=give(w,'八卦阵','P2'); w.command('equip',player='P2',uid=armor)
        attack=give(w,'万箭齐发' if volley else '杀')
        w.step(pick(w,'P1','USE_CARD',uid=attack,targets=[] if volley else ['P2']))
        if volley:
            while any(p.get('stage')=='NULLIFICATION' for p in w.pending_uses.values()):
                for pid in w.players:
                    passes=[a for a in w.legal_actions(pid) if a['type']=='PASS']
                    if passes: w.step(passes[0]); break
        pile=w.zones[('DRAW_PILE',None,None)]
        first=next(u for u in pile if w.cards[u].printed_suit==suit)
        second=next(u for u in pile if u!=first and w.cards[u].printed_suit=='spade')
        w.command('move_cards',uids=[first,second],zone='DRAW_PILE',top=True)
        w.step(pick(w,'P2','USE_EQUIPMENT'))
        self.assertEqual(w._agent_pending['skill'],'myth.张角.skill_2')
        w.step(pick(w,'P2','PASS'))  # Keep the original Bagua judgment.
        return armor

    def test_bagua_virtual_dodge_triggers_leiji_without_hand_cards(self):
        for volley in (False,True):
            with self.subTest(volley=volley):
                w=self.game(); self.assertEqual(w.cards_in('P2','手牌'),[])
                self.bagua_response(w,volley=volley)
                self.assertEqual(w._agent_pending['skill'],'myth.张角.skill_1')
                self.assertEqual(w._agent_pending['stage'],'CARD_PLAYING' if volley else 'CARD_USING')
                w.step(pick(w,'P2','CHOOSE',answer={'activate':True,'target':'P1'}))
                w.step(pick(w,'P2','PASS'))  # Keep the spade Leiji judgment.
                self.assertEqual(w.players['P2'].hp,3); self.assertEqual(w.players['P1'].hp,2)
                response=next(e for e in w.events if e.event_type=='CARD_RESPONSE' and e.skill=='card.八卦阵') if not volley else next(e for e in w.events if e.event_type=='CARD_RESPONSE' and e.payload.get('card_view',{}).get('source_skill')=='card.八卦阵')
                self.assertTrue(response.payload['card_view']['is_virtual'])
                self.assertEqual(response.payload['subcards'],[])
                self.assertEqual(w.cards_in('P2','手牌'),[])
                self.assertEqual(w.digest(),w.replay().digest())

    def test_bagua_black_failure_does_not_create_dodge_or_leiji(self):
        w=self.game(); self.bagua_response(w,suit='club')
        self.assertIsNone(w._agent_pending)
        self.assertFalse(any(e.event_type=='CARD_RESPONSE' and e.payload.get('name')=='闪' for e in w.events))
        self.assertFalse(any(e.event_type=='DAMAGE' and e.skill=='myth.张角.skill_1' for e in w.events))
        w.step(pick(w,'P2','PASS')); self.assertEqual(w.players['P2'].hp,2)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_empty_hand_bagua_can_pay_itself_for_guidao_leiji(self):
        w=self.game(); armor=give(w,'八卦阵','P2',suit='spade')
        w.command('equip',player='P2',uid=armor)
        slash=give(w,'杀'); w.step(pick(w,'P1','USE_CARD',uid=slash,targets=['P2']))
        pile=w.zones[('DRAW_PILE',None,None)]
        red=[u for u in pile if w.cards[u].printed_suit=='heart'][:2]
        w.command('move_cards',uids=red,zone='DRAW_PILE',top=True)
        w.step(pick(w,'P2','USE_EQUIPMENT')); w.step(pick(w,'P2','PASS'))
        w.step(pick(w,'P2','CHOOSE',answer={'activate':True,'target':'P1'}))
        w.step(pick(w,'P2','CHOOSE',answer={'activate':True,'cards':[armor]}))
        self.assertEqual(w.players['P1'].hp,2); self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.locate(armor)[0],'DISCARD_PILE')
        self.assertEqual(w.locate(red[1])[:2],('HAND','P2'))
        self.assertFalse(w.players['P2'].equipment_slots)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qinggang_disables_bagua_and_equipment_leiji_branch(self):
        w=self.game(); armor=give(w,'八卦阵','P2'); w.command('equip',player='P2',uid=armor)
        weapon=give(w,'青釭剑'); w.command('equip',player='P1',uid=weapon)
        slash=give(w,'杀'); w.step(pick(w,'P1','USE_CARD',uid=slash,targets=['P2']))
        self.assertFalse(any(a['type']=='USE_EQUIPMENT' for a in w.legal_actions('P2')))
        w.step(pick(w,'P2','PASS')); self.assertEqual(w.players['P2'].hp,2)
        self.assertFalse(any(e.event_type=='DAMAGE' and e.skill=='myth.张角.skill_1' for e in w.events))
        self.assertEqual(w.digest(),w.replay().digest())


if __name__=='__main__': unittest.main()
