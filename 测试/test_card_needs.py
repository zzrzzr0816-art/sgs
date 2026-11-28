import unittest
from 世界模型.card_needs import compile_needs,requirements
from 世界模型.standard_runtime import PROGRAMS

class CardNeedsTests(unittest.TestCase):
    def test_slash_and_red_material_and_equipment_are_distinct(self):
        p=requirements(PROGRAMS['咆哮'])['requirements']
        self.assertEqual(p[0]['selector']['names'],['杀','火杀','雷杀'])
        p=requirements(PROGRAMS['武圣'])['requirements']
        self.assertEqual(p[0]['selector']['color'],'red')
        self.assertEqual(p[1]['selector']['names'],['诸葛连弩'])
        self.assertFalse(p[1]['mandatory'])

    def test_leiji_guidao_spade_support_uses_final_judged_attributes(self):
        skills=[{'skill_id':n,'status':'EXECUTABLE','executable_ir':PROGRAMS[n]} for n in ['雷击','鬼道']]
        result=compile_needs(skills)
        self.assertTrue(any(r['selector'].get('names')==['闪'] for r in result['雷击']['requirements']))
        r=next(r for r in result['鬼道']['requirements'] if r['role']=='OWN_SKILL_JUDGMENT_SYNERGY')
        self.assertEqual(r['selector']['color'],'black')
        self.assertEqual(r['attribute_context'],'JUDGED_PLAYER_FINAL_ATTRIBUTES')
        self.assertIn('spade',str(r['desired_judgment_conditions']))

    def test_all_programs_have_explicit_dependency_contract_without_mutation(self):
        import copy
        before=copy.deepcopy(PROGRAMS)
        for p in PROGRAMS.values():self.assertIsInstance(requirements(p)['requirements'],list)
        self.assertEqual(before,PROGRAMS)

    def test_compiled_models_and_agent_view_include_all_dependencies(self):
        import json
        from pathlib import Path
        from 世界模型.runtime_compiler import load_character
        from 世界模型 import GameWorld
        from 决策引擎.world_agent import packet
        root=Path(__file__).resolve().parents[1]/'武将建模'
        index=json.loads((root/'运行角色索引.json').read_text(encoding='utf-8'))
        count=0
        for row in index['characters']:
            m=load_character(root,row['template_id']);expected=compile_needs(m['skills'])
            for s in m['skills']:
                count+=1;self.assertEqual(s['card_needs'],expected[s['skill_id']])
        self.assertEqual(count,sum(len(load_character(root,row['template_id'])['skills'])
            for row in index['characters']))
        w=GameWorld(['标/虎/张飞','神话/风/张角','标/虎/赵云','标/主/刘备'])
        w.command('start_match');obs=w.observe('P1');p=packet(obs,w.legal_actions('P1'))
        for tid,m in obs['character_models'].items():
            for a,b in zip(m['skills'],p['observation']['character_models'][tid]['skills']):self.assertEqual(a['card_needs'],b['card_needs'])
