import copy
import json
import unittest
from pathlib import Path
from 世界模型 import GameWorld,RuleError,UnsupportedRule
from 世界模型.agent_api import fork
from test_standard_models import tid


def drive(w,name,extra=None,**kw):
    """执行命令：可选触发一律放弃；强制选择用第一个合法候选补齐。"""
    from 世界模型.standard_runtime import SkillChoiceRequired
    extra=dict(extra or {})
    for _ in range(40):
        choices={p+':'+sid:[False]*100 for p,sid in w.standard_runtime.installed}
        for key,answers in extra.items(): choices[key]=list(answers)
        try:
            return w.command(name,skill_choices=choices,**kw)
        except SkillChoiceRequired as need:
            key=need.owner+':'+need.skill
            pool=need.request.get('candidates') or need.request.get('options') or []
            if not pool: raise
            extra[key]=list(extra.get(key,[]))+[pool[0]]
    raise AssertionError('decision loop')


def game(ids=None,phase='PLAY'):
    w=GameWorld(ids or ['标/主/刘备','标/虎/张飞','标/虎/赵云','标/主/孙权'],seed=17)
    drive(w,'start_match'); drive(w,'start_turn',player='P1')
    if phase: drive(w,'start_phase',phase=phase)
    for pid in w.players:
        choices={p+':'+sid:[False]*100 for p,sid in w.standard_runtime.installed}
        w.command('move_cards',uids=list(w.cards_in(pid,'手牌')),zone='DRAW_PILE',skill_choices=choices)
    return w


def give(w,name,pid='P1',suit=None):
    uid=next(uid for uid,c in w.cards.items() if c.printed_name==name and w.locate(uid)[0]=='DRAW_PILE' and (suit is None or c.printed_suit==suit))
    choices={p+':'+sid:[False]*100 for p,sid in w.standard_runtime.installed}
    w.command('move_cards',uids=[uid],zone='HAND',owner=pid,skill_choices=choices)
    return uid


def choose(w,pid,kind=None,**params):
    return next(a for a in w.legal_actions(pid) if (kind is None or a['type']==kind) and all(a['parameters'].get(k)==v for k,v in params.items()))


def null_passes(w):
    for _ in range(40):
        if w._agent_pending: return
        if not any(p.get('stage')=='NULLIFICATION' for p in w.pending_uses.values()): return
        for pid in w.players:
            actions=[a for a in w.legal_actions(pid) if a['type']=='PASS']
            if actions: w.step(actions[0]); break
    raise AssertionError('Nullification did not finish')


class AgentApiTests(unittest.TestCase):
    def test_observe_hides_enemy_cards_deck_order_seed_and_response_candidates(self):
        w=game(); own=give(w,'杀'); hidden=[give(w,'桃','P2'),give(w,'闪','P3')]
        before=w.digest(); obs=w.observe('P1'); raw=json.dumps(obs)
        self.assertIn(own,raw)
        for uid in hidden+w.zones[('DRAW_PILE',None,None)][:3]: self.assertNotIn(uid,raw)
        self.assertNotIn('rng',obs); self.assertNotIn('seed',obs)
        self.assertEqual(len(obs['character_models']),4)
        self.assertEqual(obs['players']['P2']['hand_count'],1)
        self.assertNotIn('hand',obs['players']['P2'])
        w.legal_actions('P1'); self.assertEqual(before,w.digest())

    def test_teammate_visibility_is_explicit_and_can_be_disabled(self):
        w=game(); uid=give(w,'桃','P4')
        self.assertIn('hand',w.observe('P1')['players']['P4'])
        w.PROFILE=dict(w.PROFILE,teammate_hand_visibility=False)
        self.assertNotIn(uid,json.dumps(w.observe('P1')))

    def test_all_listed_actions_execute_and_stale_forged_actions_rejected(self):
        w=game(); give(w,'杀'); give(w,'桃'); give(w,'酒')
        actions=w.legal_actions('P1'); self.assertTrue(actions)
        for a in actions: fork(w).step(a)
        stale=actions[-1]; w.step(actions[0]); before=w.digest()
        with self.assertRaises(RuleError): w.step(stale)
        self.assertEqual(before,w.digest())
        forged=dict(stale,operation='damage',parameters={'target':'P2','amount':99})
        with self.assertRaises(RuleError): w.step(forged)

    def test_rende_window_filters_full_hp_peach_and_uses_slash(self):
        w=game(); cards=[give(w,'桃'),give(w,'闪')]
        w.step(choose(w,'P1','ACTIVATE_SKILL',cards=cards,target='P2'))
        self.assertEqual(w._agent_pending['kind'],'virtual_basic_card')
        actions=w.legal_actions('P1')
        names={a['parameters']['answer'].get('name') for a in actions if isinstance(a['parameters']['answer'],dict)}
        self.assertNotIn('桃',names); self.assertIn('杀',names); self.assertNotIn('闪',names)
        self.assertFalse(w.legal_actions('P2'))
        selected=next(a for a in actions if a['parameters']['answer']=={'name':'杀','targets':['P2']})
        w.step(selected); w.step(choose(w,'P2','PASS'))
        self.assertEqual(w.players['P2'].hp,3)
        w.step(choose(w,'P1','CONTINUE'))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_rende_used_slash_excludes_all_slash_rewards(self):
        w=game(); slash=give(w,'杀'); give(w,'桃'); give(w,'闪')
        w.step(choose(w,'P1','USE_CARD',uid=slash,targets=['P2'])); w.step(choose(w,'P2','PASS'))
        cards=w.cards_in('P1','手牌'); w.step(choose(w,'P1','ACTIVATE_SKILL',cards=cards,target='P2'))
        answers=[a['parameters']['answer'] for a in w.legal_actions('P1')]
        self.assertFalse(any(isinstance(a,dict) and a['name'] in ('杀','火杀','雷杀') for a in answers))
        w.step(choose(w,'P1','PASS')); self.assertEqual(w.digest(),w.replay().digest())

    def test_optional_trigger_accept_decline_and_replay_pending_choice(self):
        w=game([tid('黄月英'),'标/虎/张飞','标/虎/赵云','标/主/孙权'])
        uid=give(w,'无中生有'); w.step(choose(w,'P1','USE_CARD',uid=uid,targets=['P1']))
        self.assertEqual(w._agent_pending['owner'],'P1')
        self.assertEqual(w.digest(),w.replay().digest())
        w.step(choose(w,'P1','CHOOSE',answer={'activate':True}))
        null_passes(w)
        self.assertEqual(len(w.cards_in('P1','手牌')),3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_hidden_hand_selection_uses_opaque_slots(self):
        w=game(); uid=give(w,'过河拆桥'); enemy=give(w,'桃','P2')
        w.step(choose(w,'P1','USE_CARD',uid=uid,targets=['P2'])); null_passes(w)
        actions=w.legal_actions('P1')
        self.assertNotIn(enemy,json.dumps(actions))
        selected=choose(w,'P1','SELECT_CARD',uid={'hidden_hand':{'owner':'P2','index':0}})
        w.step(selected); self.assertEqual(w.locate(enemy)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_hidden_card_identity_change_does_not_change_observation_or_action_list(self):
        w=game(); give(w,'杀'); one=give(w,'桃','P2'); two=give(w,'闪','P2')
        other=fork(w); other.zones[('HAND','P2',None)].reverse()
        self.assertEqual(w.observe('P1'),other.observe('P1'))
        self.assertEqual(w.legal_actions('P1'),other.legal_actions('P1'))
        replacement=next(uid for uid in other.zones[('DRAW_PILE',None,None)] if other.cards[uid].printed_name=='酒')
        other.zones[('HAND','P2',None)].remove(one)
        other.zones[('DRAW_PILE',None,None)].remove(replacement)
        other.zones[('HAND','P2',None)].append(replacement)
        other.zones[('DRAW_PILE',None,None)].append(one)
        self.assertEqual(w.observe('P1'),other.observe('P1'))
        self.assertEqual(w.legal_actions('P1'),other.legal_actions('P1'))

    def test_longdan_response_action_and_virtual_policies(self):
        w=game(['标/虎/张飞','标/虎/赵云','标/主/刘备','标/主/孙权'])
        slash=give(w,'杀'); material=give(w,'杀','P2')
        w.step(choose(w,'P1','USE_CARD',uid=slash,targets=['P2']))
        a=choose(w,'P2','USE_SKILL_CARD',cards=[material]); w.step(a)
        response=next(e for e in reversed(w.events) if e.event_type=='CARD_RESPONSE')
        view=response.payload['card_view']
        self.assertEqual(view['suit_policy'],'NONE'); self.assertEqual(view['rank_policy'],'UNRESOLVED')
        self.assertEqual(view['color_policy'],'MATERIAL_COLOR_AGREEMENT')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_zhiheng_actions_all_card_subsets_and_once_limit(self):
        w=game(['标/主/孙权','标/虎/张飞','标/虎/赵云','标/主/刘备'])
        cards=[give(w,'杀'),give(w,'桃')]
        actions=[a for a in w.legal_actions('P1') if a['type']=='ACTIVATE_SKILL']
        self.assertEqual({tuple(a['parameters']['cards']) for a in actions},{(cards[0],),(cards[1],),tuple(cards)})
        w.step(actions[-1]); self.assertFalse(any(a['type']=='ACTIVATE_SKILL' for a in w.legal_actions('P1')))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_dying_rescue_pass_and_no_dead_player_actions(self):
        w=game(); w.command('lose_hp',target='P2',amount=4)
        for pid in ['P1','P2','P3','P4']: w.step(choose(w,pid,'PASS'))
        self.assertFalse(w.players['P2'].alive); self.assertEqual(w.legal_actions('P2'),[])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_turn_draw_discard_and_end_play_are_actions(self):
        w=game(phase=None)
        for _ in range(7): w.step(w.legal_actions('P1')[0])
        self.assertEqual(w.phase_state['phase'],'PLAY')
        w.step(choose(w,'P1','END_PLAY_PHASE'))
        w.step(choose(w,'P1','ADVANCE_PHASE'))
        self.assertEqual(w.phase_state['phase'],'DISCARD')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_fire_attack_reveal_and_same_suit_cost(self):
        w=game(); fire=give(w,'火攻'); cost=give(w,'桃',suit='heart'); reveal=give(w,'闪','P2',suit='heart')
        w.step(choose(w,'P1','USE_CARD',uid=fire,targets=['P2'])); null_passes(w)
        w.step(choose(w,'P2','REVEAL_CARD',uid=reveal))
        self.assertIn(reveal,json.dumps(w.observe('P1')))
        w.step(choose(w,'P1','PAY_COST',uid=cost)); self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_private_yiji_cards_only_visible_to_decision_owner(self):
        w=game(['标/虎/张飞','标/谋/郭嘉','标/虎/赵云','标/主/孙权']); slash=give(w,'杀')
        w.step(choose(w,'P1','USE_CARD',uid=slash,targets=['P2'])); w.step(choose(w,'P2','PASS'))
        w.step(choose(w,'P2','CHOOSE',answer={'activate':True}))
        view=w.observe('P2')['private_view']; hidden=[c['uid'] for c in view]
        for uid in hidden:
            self.assertNotIn(uid,json.dumps(w.observe('P1')))
            self.assertNotIn(uid,json.dumps(w.legal_actions('P1')))
        self.assertEqual(len(w.legal_actions('P2')),16)
        w.step(choose(w,'P2','CHOOSE',answer=['P2','P2']))
        self.assertEqual(len(w.cards_in('P2','手牌')),2)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_unknown_virtual_policy_and_multi_material_single_inheritance_rejected(self):
        w=game(); cards=[give(w,'杀'),give(w,'闪')]
        with self.assertRaises(UnsupportedRule):
            w.transformed_card('P1','杀',cards,{'suit_policy':'INHERIT_SINGLE','rank_policy':'UNRESOLVED','color_policy':'NONE'})
        with self.assertRaises(UnsupportedRule):
            w.transformed_card('P1','杀',cards,{'suit_policy':'TEXT','rank_policy':'UNRESOLVED','color_policy':'NONE'})

    def test_virtual_attribute_policy_can_inherit_single_explicitly_without_deriving_color(self):
        w=game(); uid=give(w,'桃',suit='heart')
        card=w.transformed_card('P1','杀',[uid],{'suit_policy':'INHERIT_SINGLE','rank_policy':'INHERIT_SINGLE','color_policy':'NONE'})
        self.assertEqual(card['suit'],'heart'); self.assertEqual(card['rank'],w.cards[uid].printed_rank)
        self.assertIsNone(card['color'])

    def test_iron_chain_all_ordered_target_combinations_and_recast(self):
        w=game(); uid=give(w,'铁索连环')
        actions=[a for a in w.legal_actions('P1') if a['type']=='USE_CARD']
        self.assertEqual(len(actions),17)
        for a in actions: fork(w).step(a)
        w.step(choose(w,'P1','USE_CARD',uid=uid,targets=[]))
        self.assertEqual(len(w.cards_in('P1','手牌')),1)

    def test_nullification_counter_chain_is_available_to_any_current_responder(self):
        w=game(); uid=give(w,'无中生有'); first=give(w,'无懈可击','P4'); second=give(w,'无懈可击','P2')
        w.step(choose(w,'P1','USE_CARD',uid=uid,targets=['P1']))
        w.step(choose(w,'P4','RESPOND',uid=first)); w.step(choose(w,'P2','RESPOND',uid=second))
        null_passes(w); self.assertEqual(len(w.cards_in('P1','手牌')),2)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_ice_sword_optional_selection_never_exposes_hidden_cards(self):
        w=game(); weapon=give(w,'寒冰剑'); w.command('equip',player='P1',uid=weapon)
        slash=give(w,'杀'); cards=[give(w,'桃','P2'),give(w,'杀','P2')]
        w.step(choose(w,'P1','USE_CARD',uid=slash,targets=['P2'])); w.step(choose(w,'P2','PASS'))
        self.assertEqual(w._agent_pending['skill'],'card.寒冰剑')
        actions=w.legal_actions('P1')
        for uid in cards: self.assertNotIn(uid,json.dumps(actions))
        selected=next(a for a in actions if a['type']=='CHOOSE'); w.step(selected)
        self.assertEqual(w.players['P2'].hp,4)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_ghost_judgment_replacement_and_prepare_trigger_have_action_choices(self):
        w=game([tid('司马懿'),'标/虎/张飞','标/虎/赵云','标/主/孙权'],phase=None)
        give(w,'杀'); delayed=give(w,'乐不思蜀'); w.command('move_cards',uids=[delayed],zone='JUDGE',owner='P1')
        w.step(choose(w,'P1','ADVANCE_PHASE')); w.step(choose(w,'P1','ADVANCE_PHASE'))
        w.step(choose(w,'P1','ADVANCE_PHASE'))  # JUDGE opens nullification.
        null_passes(w)
        self.assertEqual(w._agent_pending['kind'],'activate_or_pass')
        self.assertTrue(any(a['type']=='CHOOSE' for a in w.legal_actions('P1')))
        w.step(choose(w,'P1','PASS')); self.assertEqual(w.digest(),w.replay().digest())

    def test_all_26_generals_have_executable_initial_action_surfaces(self):
        root=Path(__file__).resolve().parents[1]
        index=json.loads((root/'武将建模/运行角色索引.json').read_text(encoding='utf8'))
        for row in index['characters']:
            with self.subTest(template=row['template_id']):
                w=game([row['template_id'],'标/虎/张飞','标/虎/赵云','标/主/孙权'])
                give(w,'杀'); give(w,'桃'); give(w,'闪')
                actions=w.legal_actions('P1')
                self.assertTrue(any(a['type']=='END_PLAY_PHASE' for a in actions))
                for a in actions: fork(w).step(a)

    def test_duplicate_general_trigger_choices_use_actual_skill_owner(self):
        w=game([tid('司马懿'),tid('司马懿'),'标/虎/赵云','标/主/孙权'],phase=None)
        first=give(w,'杀','P1'); second=give(w,'桃','P2')
        delayed=give(w,'乐不思蜀'); w.command('move_cards',uids=[delayed],zone='JUDGE',owner='P1')
        for _ in range(3): w.step(choose(w,'P1','ADVANCE_PHASE'))
        null_passes(w); w.step(choose(w,'P1','PASS'))
        self.assertEqual(w._agent_pending['owner'],'P2')
        answers=[a['parameters']['answer'] for a in w.legal_actions('P2') if a['type']=='CHOOSE']
        self.assertEqual(answers,[{'activate':True,'cards':[second]}])
        w.step(choose(w,'P2','CHOOSE',answer=answers[0]))
        self.assertEqual(w.digest(),w.replay().digest())


if __name__=='__main__': unittest.main()
