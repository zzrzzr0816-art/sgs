import copy
import json
import unittest
from pathlib import Path
from 世界模型 import GameWorld,RuleError,UnsupportedRule
from 世界模型.runtime_compiler import compile_character
from 世界模型.timing import canonical_timing,validate_contract
from test_card_rules import world,card,response

ROOT=Path(__file__).resolve().parents[1]


class TimingUsageTests(unittest.TestCase):
    def test_generic_plugin_requires_matching_typed_timing(self):
        from 世界模型.skill_program import SkillProgram
        base={'status':'REVIEWED','source_sha256':'fixture','skill_id':'fixture',
              'stage':'DAMAGE_MODIFY','effects':[]}
        with self.assertRaises(UnsupportedRule): SkillProgram(base)
        typed=dict(base,activation_type='TRIGGERED_MANDATORY',timing=[{'event':'AFTER_DAMAGE'}])
        with self.assertRaises(UnsupportedRule): SkillProgram(typed)
        typed['timing']=[{'event':'DAMAGE_MODIFY'}]
        SkillProgram(typed)

    def test_all_runtime_skills_have_valid_activation_and_precise_timing(self):
        index=json.loads((ROOT/'武将建模/运行角色索引.json').read_text(encoding='utf8'))
        count=0
        for row in index['characters']:
            model=json.loads((ROOT/'武将建模'/row['path']).read_text(encoding='utf8'))
            for skill in model['skills']:
                validate_contract(skill); count+=1
                self.assertTrue(all(t['event'] not in ('PLAY','PREPARE') for t in skill['timing']))
        # Count is derived from the installed index: no hardcoded package total
        # can drift silently as more characters become executable.
        self.assertGreater(count,0)
        self.assertEqual(count,sum(len(json.loads((ROOT/'武将建模'/row['path']).read_text(encoding='utf8'))['skills']) for row in index['characters']))

    def test_missing_free_text_or_wrong_registry_timing_blocks_compilation(self):
        original=json.loads((ROOT/'武将建模/标/主/刘备.source.json').read_text(encoding='utf8'))
        for mode in ['missing_type','missing_timing','text','unknown','wrong_known_node']:
            source=copy.deepcopy(original); skill=source['skills'][0]
            if mode=='missing_type': skill.pop('activation_type')
            elif mode=='missing_timing': skill.pop('timing')
            elif mode=='text': skill['timing']='出牌阶段'
            elif mode=='unknown': skill['timing']=[{'event':'WHEN_LIU_BEI_GIVES'}]
            else: skill['timing']=[{'event':'AFTER_DAMAGE'}]
            with self.subTest(mode=mode),self.assertRaises(UnsupportedRule): compile_character(source)

    def test_unregistered_world_nodes_and_hooks_are_rejected(self):
        w=world()
        with self.assertRaises(UnsupportedRule): w.triggers.register('WHEN_LOSE_EQUIPMENT','bad',lambda w,e:None)
        self.assertEqual(canonical_timing('CARD_MOVE_AFTER'),'AFTER_CARD_MOVE')

    def test_rende_counter_and_choice_are_children_of_real_move(self):
        w=world(); w.command('replace_character_identity',player='P1',template_id='标/主/刘备')
        w.command('enable_standard_rules',player='P1'); cards=[card(w,'桃'),card(w,'闪')]
        skill=w.command('activate_skill',player='P1',skill='仁德',cards=[cards[0]],target='P2')
        w.command('activate_skill',player='P1',skill='仁德',cards=[cards[1]],target='P2',reward={'name':'酒','targets':['P1']})
        counters=[e for e in w.events if e.event_type=='COUNTER' and e.payload.get('counter')=='cards_given']
        self.assertEqual([(e.payload['old'],e.payload['new']) for e in counters],[(0,1),(1,2)])
        for event in counters:
            parent=next(e for e in w.events if e.event_id==event.parent_event)
            self.assertEqual(parent.event_type,'CARD_MOVE'); self.assertEqual(parent.skill,event.skill)
        choices=[e for e in w.events if e.event_type=='CHOICE_WINDOW']
        self.assertEqual(len(choices),1); self.assertEqual(choices[0].parent_event,counters[-1].event_id)
        third=card(w,'桃'); w.command('activate_skill',player='P1',skill='仁德',cards=[third],target='P2')
        self.assertEqual(len([e for e in w.events if e.event_type=='CHOICE_WINDOW']),1)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_same_general_instances_do_not_share_rende_triggers(self):
        w=GameWorld(['标/主/刘备']*4,card_rules=False)
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        cards=w.cards_in('P1','手牌')[:2]
        w.command('activate_skill',player='P1',skill='仁德',cards=cards,target='P2',reward={'name':'酒','targets':['P1']})
        choices=[e for e in w.events if e.event_type=='CHOICE_WINDOW']
        self.assertEqual([e.source for e in choices],['P1'])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_additive_slash_allowances_stack(self):
        w=world()
        for delta in [1,2]: w.command('add_modifier',property='slash_limit',operation='ADD',value=delta,player='P1',expires='PHASE_END')
        self.assertEqual(w._numeric_rule('slash_limit',1,'P1'),4)
        for _ in range(4):
            uid=card(w,'杀'); w.command('use_card',player='P1',uid=uid,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
            if w.resolution_stack:
                peach=card(w,'桃','P3'); w.command('rescue',actor='P3',target='P2',uid=peach)
                w.command('resume_use',use_id=next(iter(w.pending_uses)))
        uid=card(w,'杀'); before=w.digest()
        with self.assertRaises(RuleError): w.command('use_card',player='P1',uid=uid,targets=['P2'])
        self.assertEqual(before,w.digest())

    def test_noncounting_slash_does_not_consume_ordinary_slash(self):
        w=world()
        def zero(world,event):
            if event.payload.get('name')=='杀': event.payload['usage_rule']['count_increment']=0
        w.triggers.register('CARD_USE_VALIDATE','test.no_count',zero)
        uid=card(w,'杀'); first=w.command('use_card',player='P1',uid=uid,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.usage_counter[('P1','slash','phase',w.phase_state['number'])],0)
        self.assertEqual(next(e for e in w.events if e.event_id==first).payload['usage_rule']['count_increment'],0)
        w.triggers.handlers['CARD_USE_VALIDATE']=[]
        uid=card(w,'杀'); w.command('use_card',player='P1',uid=uid,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.usage_counter[('P1','slash','phase',w.phase_state['number'])],1)

    def test_ignore_limit_still_counts_and_is_not_noncounting(self):
        w=world()
        def unlimited(world,event):
            if event.payload.get('name')=='杀': event.payload['usage_rule']['ignore_limit']=True
        w.triggers.register('CARD_USE_VALIDATE','test.ignore_limit',unlimited)
        for _ in range(2):
            uid=card(w,'杀'); w.command('use_card',player='P1',uid=uid,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.usage_counter[('P1','slash','phase',w.phase_state['number'])],2)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_response_slash_does_not_count_as_active_use(self):
        w=world(); trick=card(w,'南蛮入侵'); uid=card(w,'杀','P2')
        from test_card_rules import passes
        w.command('use_card',player='P1',uid=trick,targets=[]); passes(w)
        w.command('respond',window_id=response(w,'P2'),uid=uid)
        self.assertNotIn(('P2','slash','phase',w.phase_state['number']),w.usage_counter)

    def test_noncounting_and_ignore_limit_can_be_combined_after_quota_used(self):
        w=world(); uid=card(w,'杀'); w.command('use_card',player='P1',uid=uid,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        def exempt(world,event):
            if event.payload.get('name')=='杀': event.payload['usage_rule'].update(ignore_limit=True,count_increment=0)
        w.triggers.register('CARD_USE_VALIDATE','test.exempt',exempt)
        uid=card(w,'杀'); w.command('use_card',player='P1',uid=uid,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.usage_counter[('P1','slash','phase',w.phase_state['number'])],1)

    def test_cancel_before_cost_does_not_increment_slash(self):
        w=world()
        def cancel(world,event): event.cancelled=True
        w.triggers.register('CARD_USE_VALIDATE','test.cancel',cancel)
        uid=card(w,'杀'); w.command('use_card',player='P1',uid=uid,targets=['P2'])
        self.assertEqual(w.locate(uid),('HAND','P1',None))
        self.assertNotIn(('P1','slash','phase',w.phase_state['number']),w.usage_counter)


if __name__=='__main__': unittest.main()
