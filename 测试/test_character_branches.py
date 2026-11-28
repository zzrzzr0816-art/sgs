import copy
import json
from pathlib import Path
import unittest
from 世界模型 import GameWorld, UnsupportedRule
from 世界模型.runtime_compiler import compile_character, load_character
from 世界模型.skill_branches import branches_for, resolve, resolution_links, RESOLUTION_FLOWS
from 世界模型.timing import canonical_timing

ROOT=Path(__file__).resolve().parents[1]/'武将建模'


class CharacterBranchTests(unittest.TestCase):
    def test_all_executable_skills_have_exact_branches_and_no_unbound_conditions(self):
        index=json.loads((ROOT/'运行角色索引.json').read_text(encoding='utf8'))
        skills=branches=noted=0
        for row in index['characters']:
            template=load_character(ROOT,row['template_id']); w=GameWorld([row['template_id']]*4)
            for s in template['skills']:
                skills+=1; branches+=len(s['event_branches'])
                self.assertEqual(s['event_branches'],branches_for(s['executable_ir']))
                if 'rule_notes' in s:
                    noted+=1
                    self.assertIsInstance(s['rule_notes'],list)
                    self.assertTrue(s['rule_notes'])
                    self.assertTrue(all(isinstance(n,str) and n for n in s['rule_notes']))
                for b in s['event_branches']:
                    canonical_timing(b['timing']['event']); ir=resolve(s['executable_ir'],b['ir_path'])
                    for path in b.get('bindings',{}).values(): resolve(s['executable_ir'],path)
                    if b['activation_type'] in ('TRIGGERED_OPTIONAL','TRIGGERED_MANDATORY'):
                        self.assertEqual(ir['stage'],b['timing']['event'])
                        self.assertEqual(bool(ir.get('optional')),b['optional'])
                        if s.get('granted_only'):
                            # Granted skills only register once their owner gains
                            # them, so no setup-time handler exists yet.
                            self.assertNotIn(('P1',s['skill_id']),w.standard_runtime.installed)
                            continue
                        for pid in w.players:
                            self.assertTrue(any(sid==s['skill_id'] and owner==pid for _,sid,_,owner in w.triggers.handlers[b['timing']['event']]))
                self.assertEqual(s['resolution_links'],resolution_links(s['executable_ir']))
                for link in s['resolution_links']:
                    self.assertIsInstance(resolve(s['executable_ir'],link['ir_path']),dict)
                    for node in RESOLUTION_FLOWS[link['flow']]['nodes']: canonical_timing(node)
        # Counts follow the installed index instead of a frozen package total.
        self.assertGreater(skills,0); self.assertGreater(noted,0)
        self.assertEqual(skills,sum(len(load_character(ROOT,row['template_id'])['skills']) for row in index['characters']))

    def test_rende_active_and_mandatory_internal_branches_are_distinct(self):
        s=load_character(ROOT,'标/主/刘备')['skills'][0]
        self.assertEqual([(b['activation_type'],b['timing']['event'],b['optional']) for b in s['event_branches']],
            [('ACTIVE','PHASE_ACTIVE_WINDOW',True),('TRIGGERED_MANDATORY','AFTER_CARD_MOVE',False),('TRIGGERED_MANDATORY','COUNTER_CHANGED',False)])
        self.assertEqual(s['resolution_links'][0]['flow'],'VIRTUAL_CARD_CHOICE')

    def test_missing_wrong_node_binding_optional_and_continuation_rejected(self):
        original=json.loads((ROOT/'标/主/刘备.source.json').read_text(encoding='utf8'))
        for kind in ('missing','node','path','optional','continuation'):
            source=copy.deepcopy(original); s=source['skills'][0]
            if kind=='missing': s.pop('event_branches')
            elif kind=='node':s['event_branches'][1]['timing']['event']='BEFORE_DAMAGE'
            elif kind=='path':s['event_branches'][1]['ir_path']=['listeners',1]
            elif kind=='optional':s['event_branches'][1]['optional']=True
            else:s['resolution_links']=[]
            with self.subTest(kind=kind),self.assertRaises(UnsupportedRule):compile_character(source)

    def test_conversion_windows_and_material_policy_are_explicit(self):
        index=json.loads((ROOT/'运行角色索引.json').read_text(encoding='utf8'))
        checked=0
        for row in index['characters']:
            for s in load_character(ROOT,row['template_id'])['skills']:
                rule=s['executable_ir'].get('conversion')
                if not rule:continue
                checked+=1
                self.assertEqual(set(rule['attribute_policy']),{'suit_policy','rank_policy','color_policy'})
                transformation=[b for b in s['event_branches'] if b['activation_type']=='TRANSFORMATION']
                # A skill may combine a conversion with separate triggered
                # listeners; every conversion branch must still be exact.
                self.assertTrue(transformation)
                for b in transformation:
                    self.assertEqual(b['ir_path'],['conversion'])
                    self.assertTrue(set(b['outputs'])<=set(rule['outputs']))
                    if rule.get('active_phase'):self.assertEqual(b['timing']['event'],'PHASE_ACTIVE_WINDOW')
        self.assertGreater(checked,0)

    def test_partial_character_not_promoted(self):
        model=load_character(ROOT,'万象/兑/司马师',strict=False)
        self.assertEqual(model['execution_status'],'UNCOMPILED')
        self.assertEqual(model['skills'][0]['status'],'UNCOMPILED')
        b=model['skills'][1]['event_branches'][0]
        self.assertEqual(b['activation_type'],'LIMITED')
        self.assertEqual(b['usage_limit'],{'count':1,'scope':'MATCH'})
        self.assertNotIn('event_branches',model['skills'][0])

    def test_mixed_passive_and_triggered_properties_are_separate(self):
        index=json.loads((ROOT/'运行角色索引.json').read_text(encoding='utf8'))
        skill=next(s for row in index['characters'] for s in load_character(ROOT,row['template_id'])['skills'] if s['name']=='烈弓')
        self.assertEqual([b['activation_type'] for b in skill['event_branches']],['TRIGGERED_MANDATORY','PASSIVE_MODIFIER'])
        self.assertEqual(skill['event_branches'][1]['timing'],{'event':'RULE_QUERY','property':'slash_distance_unlimited'})
