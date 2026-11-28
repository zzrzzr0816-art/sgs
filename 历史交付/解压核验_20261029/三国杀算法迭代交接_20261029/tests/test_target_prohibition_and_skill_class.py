import copy
import unittest

from world_model import RuleError, UnsupportedRule
from world_model.agent_api import action, probe
from world_model.runtime_compiler import compile_character, skill_class_for
from decision_engine.fast_focus_search import FastFocusSearch
from test_agent_api import game, give
import test_runtime_compiler as compiler_tests


class TargetProhibitionTests(unittest.TestCase):
    def test_qianxun_excluded_from_world_and_strategy_and_rejected_atomically(self):
        w=game(['标/华/甄姬','标/谋/陆逊','标/虎/赵云','标/主/孙权'])
        uid=give(w,'顺手牵羊'); give(w,'闪','P2')
        args={'player':'P1','uid':uid,'targets':['P2']}
        before=w.digest()
        self.assertFalse(probe(w,'use_card',args))
        for actions in (w.legal_actions('P1'),FastFocusSearch().root_actions(w,'P1')):
            self.assertFalse(any(a['parameters']==args for a in actions))
        with self.assertRaises(RuleError): w.step(action(w,'P1','USE_CARD','use_card',args))
        with self.assertRaises(RuleError): w.command('use_card',**args)
        self.assertEqual(w.digest(),before)

    def test_legal_trick_to_other_target_still_opens_response(self):
        w=game(['标/华/甄姬','标/谋/陆逊','标/虎/赵云','标/主/孙权'])
        uid=give(w,'顺手牵羊'); give(w,'闪','P4')
        a=next(a for a in w.legal_actions('P1') if a['parameters'].get('uid')==uid and a['parameters'].get('targets')==['P4'])
        w.step(a)
        self.assertTrue(w.pending_uses)
        self.assertEqual(w.locate(uid)[0],'PROCESSING')

    def test_virtual_delayed_trick_also_respects_qianxun(self):
        w=game(['标/华/大乔','标/谋/陆逊','标/虎/赵云','标/主/孙权'])
        give(w,'闪',suit='diamond')
        for actions in (w.legal_actions('P1'),FastFocusSearch().root_actions(w,'P1')):
            self.assertFalse(any(a['type']=='USE_SKILL_CARD' and a['parameters'].get('targets')==['P2'] for a in actions))
            self.assertTrue(any(a['type']=='USE_SKILL_CARD' and a['parameters'].get('targets')==['P4'] for a in actions))


class SkillClassTests(unittest.TestCase):
    def test_locked_is_independent_from_passive_execution(self):
        source=compiler_tests.CompilerTests().source('标/谋/陆逊')
        runtime=compile_character(source)
        skill=next(s for s in runtime['skills'] if s['name']=='谦逊')
        self.assertEqual(skill['skill_class'],'LOCKED')
        self.assertEqual(skill['activation_type'],'PASSIVE_MODIFIER')
        w=game(['标/华/甄姬','标/谋/陆逊','标/虎/赵云','标/主/孙权'])
        observed=next(s for s in w.observe('P1')['players']['P2']['skills'] if s['name']=='谦逊')
        self.assertEqual(observed['skill_class'],'LOCKED')

    def test_normal_active_is_not_limited_by_phase_quota(self):
        skill=compile_character(compiler_tests.CompilerTests().source('标/主/孙权'))['skills'][0]
        self.assertEqual(skill['skill_class'],'NORMAL')
        self.assertEqual(skill['activation_type'],'ACTIVE')

    def test_limited_must_declare_match_once_and_agree_with_source(self):
        s={'skill_id':'test.limited','source_text':'限定技，出牌阶段，你可以……',
           'executable_ir':{'active':True,'limited':True,'limit':1,'limit_scope':'MATCH'}}
        self.assertEqual(skill_class_for(s),'LIMITED')
        for change in ({'limit':2},{'limit_scope':'PHASE'},{'limited':False}):
            bad=copy.deepcopy(s);bad['executable_ir'].update(change)
            with self.assertRaises(UnsupportedRule):skill_class_for(bad)
        bad=copy.deepcopy(s);bad['source_text']='出牌阶段，你可以……'
        with self.assertRaises(UnsupportedRule):skill_class_for(bad)

    def test_locked_optional_trigger_is_rejected(self):
        with self.assertRaises(UnsupportedRule):
            skill_class_for({'skill_id':'test.locked','source_text':'锁定技，受到伤害后……',
                             'executable_ir':{'listeners':[{'optional':True}]}})


if __name__=='__main__':unittest.main()
