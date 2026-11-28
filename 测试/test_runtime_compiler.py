import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from 世界模型 import GameWorld,UnsupportedRule
from 世界模型.runtime_compiler import compile_all,compile_character,load_character,digest

ROOT=Path(__file__).resolve().parents[1]
MODELS=ROOT/'武将建模'
IDS=['标/主/刘备','标/主/孙权','标/虎/张飞','标/谋/周瑜']


class CompilerTests(unittest.TestCase):
    def source(self,tid):
        return json.loads((MODELS/(tid+'.source.json')).read_text(encoding='utf8'))

    def test_all_26_programs_and_stats_preserved_exactly(self):
        index=json.loads((MODELS/'运行角色索引.json').read_text(encoding='utf8'))
        standard=[r for r in index['characters'] if r['template_id'].startswith('标/')]
        self.assertEqual(len(standard),26)
        skill_count=0
        for row in standard:
            source=self.source(row['template_id']); runtime=load_character(MODELS,row['template_id'])
            self.assertEqual(runtime,compile_character(source))
            for old,new in zip(source['skills'],runtime['skills']):
                self.assertEqual(old['executable_ir'],new['executable_ir'])
                self.assertEqual(old['skill_id'],new['skill_id'])
                skill_count+=1
            self.assertEqual(runtime['base_state']['faction'],source['base_state']['faction'])
        self.assertEqual(skill_count,41)  # 标 package only; other packages count separately.

    def test_normal_match_never_reads_authoring_or_audit_files(self):
        original=Path.read_text
        def guarded(path,*args,**kwargs):
            if path.name.endswith('.source.json') or path.name in ('角色索引.json','standard_source_bindings.json','角色编译记录.json'):
                raise AssertionError(f'Unexpected authoring read: {path}')
            return original(path,*args,**kwargs)
        with patch.object(Path,'read_text',guarded):
            w=GameWorld(IDS)
            w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
            w.command('replace_character_identity',player='P1',template_id='标/虎/赵云')
            self.assertEqual(w.digest(),w.replay().digest())
        self.assertTrue(all('source' not in t and 'hp_source' not in t for t in w.templates.values()))

    def test_authoring_and_runtime_produce_same_rende_and_replay(self):
        worlds=[GameWorld(IDS,seed=7,authoring=mode,strict=False,card_rules=False) for mode in [False,True]]
        for w in worlds:
            w.command('enable_standard_rules',player='P1')
            w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
            cards=w.cards_in('P1','手牌')[:2]
            w.command('activate_skill',player='P1',skill='仁德',cards=cards,target='P2',reward={'name':'酒','targets':['P1']})
            self.assertEqual(w.digest(),w.replay().digest())
        self.assertEqual(worlds[0].digest(),worlds[1].digest())

    def test_tampered_hp_or_program_rejected_without_reading_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            shutil.copy(MODELS/'运行角色索引.json',root/'运行角色索引.json')
            destination=root/'标/主/刘备.json'; destination.parent.mkdir(parents=True)
            for field in ['hp','program']:
                runtime=json.loads((MODELS/'标/主/刘备.json').read_text(encoding='utf8'))
                if field=='hp': runtime['base_state']['max_hp']=99
                else: runtime['skills'][0]['executable_ir']={}
                destination.write_text(json.dumps(runtime),encoding='utf8')
                with self.assertRaises(UnsupportedRule): load_character(root,'标/主/刘备')

    def test_source_edit_requires_review_and_cannot_silently_change_program(self):
        for field in ['source_text','executable_ir']:
            source=self.source('标/主/刘备')
            source['skills'][0][field]='changed' if field=='source_text' else {}
            with self.assertRaises(UnsupportedRule): compile_character(source)

    def test_compile_is_repeatable_and_preserves_user_overrides(self):
        before=(MODELS/'标/主/刘备.source.json').read_bytes()
        runtime_before=(MODELS/'标/主/刘备.json').read_bytes()
        compile_all(MODELS)
        self.assertEqual(before,(MODELS/'标/主/刘备.source.json').read_bytes())
        self.assertEqual(runtime_before,(MODELS/'标/主/刘备.json').read_bytes())
        self.assertIn('user_override',self.source('标/主/刘备')['skills'][0]['rule_model'])

    def test_uncompiled_characters_still_fail_closed(self):
        with self.assertRaises(UnsupportedRule): GameWorld(['一将/将1/凌统']*4)
        kernel=GameWorld(['一将/将1/凌统']*4,strict=False)
        self.assertEqual(kernel.match_state['coverage'],'KERNEL_ONLY')
        self.assertTrue(all(s['status']=='UNCOMPILED' for s in kernel.templates['一将/将1/凌统']['skills']))

    def test_replay_rejects_a_new_valid_compiled_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); destination=root/'标/主/刘备.json'; destination.parent.mkdir(parents=True)
            shutil.copy(MODELS/'标/主/刘备.json',destination)
            shutil.copy(MODELS/'运行角色索引.json',root/'运行角色索引.json')
            w=GameWorld(['标/主/刘备']*4,model_root=root,strict=False,card_rules=False)
            w.command('start_match')
            runtime=json.loads(destination.read_text(encoding='utf8')); runtime['base_state']['max_hp']=5
            destination.write_text(json.dumps(runtime),encoding='utf8')
            index=json.loads((root/'运行角色索引.json').read_text(encoding='utf8'))
            next(row for row in index['characters'] if row['template_id']=='标/主/刘备')['sha256']=digest(runtime)
            (root/'运行角色索引.json').write_text(json.dumps(index),encoding='utf8')
            self.assertEqual(load_character(root,'标/主/刘备')['base_state']['max_hp'],5)
            with self.assertRaises(UnsupportedRule): w.replay()


if __name__=='__main__': unittest.main()
