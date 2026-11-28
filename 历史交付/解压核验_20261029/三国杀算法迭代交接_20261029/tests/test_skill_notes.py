import copy
import json
from pathlib import Path
import unittest
from world_model import UnsupportedRule
from world_model.standard_runtime import PROGRAMS
from world_model.runtime_compiler import compile_character, load_character, digest
from world_model.action_context import action_facts
import test_reactive_skill_primitives as reactive
from scripts.benchmark_world_models import pick

ROOT = Path(__file__).resolve().parents[1]/'模型'


class SkillNotesTests(unittest.TestCase):
    def test_every_note_bound_to_current_program_and_compiled_template(self):
        index=json.loads((ROOT/'运行角色索引.json').read_text(encoding='utf8'))
        for row in index['characters']:
            model=load_character(ROOT,row['template_id'])
            for skill in model['skills']:
                source=json.loads((ROOT/(row['template_id']+'.source.json')).read_text(encoding='utf8'))
                original=next(s for s in source['skills'] if s['skill_id']==skill['skill_id'])
                self.assertEqual(skill.get('rule_notes',[]),original.get('rule_notes',[]))

    def test_program_change_requires_notes_review(self):
        source=json.loads((ROOT/'神话/风/张角.source.json').read_text(encoding='utf8'))
        source['skills'][0]['executable_ir']['listeners'][0]['effects']=[]
        with self.assertRaises(UnsupportedRule): compile_character(source,review=False)

    def test_contradictory_source_notes_rejected(self):
        source=json.loads((ROOT/'神话/风/张角.source.json').read_text(encoding='utf8'))
        source['skills'][0]['rule_notes']=['雷击须弃两张牌且必定命中']
        for review in (True,False):
            with self.assertRaises(UnsupportedRule): compile_character(source,review=review)

    def test_notes_only_in_character_model_not_world_action(self):
        helper=reactive.ReactivePrimitiveTests(); w=helper.game(); helper.bagua_response(w)
        action=pick(w,'P2','CHOOSE',answer={'activate':True,'target':'P1'})
        facts=action_facts(w.observe('P2'),action)
        self.assertNotIn('rule_notes',facts)
        self.assertFalse(facts['requires_card_selection'])
        model=load_character(ROOT,'神话/风/张角')
        self.assertTrue(any('八卦阵' in n for n in model['skills'][0]['rule_notes']))
