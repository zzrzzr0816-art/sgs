import json
import unittest
from copy import deepcopy
from decision_engine.world_agent import packet
from decision_engine.context_projection import expand_rule_facts
from world_model.action_context import action_facts
from world_model.card_models import registry
from world_model.skill_branches import resolve
from scripts.benchmark_world_models import fixtures,base,give
import test_reactive_skill_primitives as reactive

class ProjectionTests(unittest.TestCase):
    def test_judgment_purpose_is_distinct_from_revealed_card_name(self):
        helper=reactive.ReactivePrimitiveTests();w=helper.game();give(w,'杀','P2',suit='spade')
        helper.trigger(w,suit='heart')
        obs=w.observe('P2');event=obs['current_event']
        self.assertEqual(event['event_type'],'JUDGMENT')
        self.assertEqual(event['skill'],'myth.张角.skill_1')
        self.assertEqual(event['data_context']['purpose']['source_player'],'P2')
        self.assertEqual(event['data_context']['purpose']['kind'],'SKILL')
        self.assertTrue(event['parent_event'])
        self.assertTrue(event['data_context']['purpose']['conditions'])
        p=packet(obs,w.legal_actions('P2'))
        self.assertEqual(p['observation']['current_event'],event)

    def test_bagua_judgment_exposes_color_condition_without_private_hand(self):
        helper=reactive.ReactivePrimitiveTests();w=helper.game();helper.bagua_response(w)
        # Interactive retry has suspended the enclosing response transaction;
        # inspect the observable frame rather than rolled-back committed events.
        event=next(e for e in w.observe('P2')['public_history'] if e['event_type']=='JUDGMENT')
        self.assertEqual(event['data_context']['purpose']['name'],'八卦阵')
        self.assertEqual(event['data_context']['purpose']['condition'],{'color':'red'})
    def test_every_candidate_fact_roundtrips_without_losing_actions_or_ir(self):
        for case,w,actor,_,_,_ in fixtures():
            obs=w.observe(actor);saved=deepcopy(obs);actions=w.legal_actions(actor);p=packet(obs,actions)
            self.assertEqual(obs,saved)
            self.assertEqual(len(p['legal_candidates']),len(actions))
            for a,c in zip(actions,p['legal_candidates']):
                self.assertEqual(c['parameters'],a['parameters'])
                self.assertEqual(c['operation'],a['operation'])
                self.assertEqual(expand_rule_facts(p,c),action_facts(obs,a),case)
            for tid,m in obs['character_models'].items():
                for source,projected in zip(m['skills'],p['observation']['character_models'][tid]['skills']):
                    for key in ('executable_ir','event_branches','resolution_links','rule_notes'):
                        self.assertEqual(projected.get(key),source.get(key))
                    for branch in projected.get('event_branches',[]):resolve(projected['executable_ir'],branch['ir_path'])

    def test_all_card_rules_preserved_except_nonsemantic_file_routing(self):
        w=base();p=packet(w.observe('P1'),w.legal_actions('P1'))
        for row in p['card_rules']:
            expected={k:v for k,v in registry()[row['name']].items() if k not in ('executor','virtual_template_id')}
            self.assertEqual(row['contract'],expected)
        self.assertEqual(len(p['card_rules']),43)
        self.assertIn('DAMAGE',p['world_flows'])
        self.assertEqual(p['card_lifecycles']['CARD_USE'][-1],'CARD_USE_END')
        self.assertEqual(p['virtual_card_policy']['rank'],'UNRESOLVED_UNLESS_SOURCE_OVERRIDES')

    def test_private_cards_never_enter_tables_and_public_printed_attributes_survive(self):
        w=base();hidden=give(w,'桃','P2');visible=give(w,'杀','P1')
        obs=w.observe('P1');p=packet(obs,w.legal_actions('P1'))
        self.assertNotIn(hidden,json.dumps(p,ensure_ascii=False))
        entry=p['fact_tables']['cards'][visible]
        original=next(c for c in obs['players']['P1']['hand'] if c['uid']==visible)
        self.assertEqual(entry['printed'],{k:v for k,v in original.items() if k!='effective'})
        self.assertEqual(entry['card'],original['effective'])
