import copy
import unittest

from decision_engine.offline_play_cases import base, give, hp, select, pass_nullifications
from decision_engine.play_policy import choose_action, evaluate_play
from decision_engine.offline_guard import no_network
from world_model.card_models import registry


def pending(w):
    return bool(w._agent_pending or w.resolution_stack or w.pending_uses or w.pending_chains or w.pending_skills)


def settle(w, limit=100):
    for _ in range(limit):
        if w.match_state['ended'] or not pending(w):
            return
        for pid in w.players:
            actions = w.legal_actions(pid)
            if actions:
                action, _ = choose_action(w.observe(pid), actions)
                w.step(action)
                break
        else:
            raise AssertionError('no_resolution_action')
    raise AssertionError('resolution_bound')


class PlayEffectsTests(unittest.TestCase):
    def decision(self, w, actor='P1'):
        return choose_action(w.observe(actor), w.legal_actions(actor))

    def test_every_active_card_contract_has_a_conditional_account(self):
        covered = set()
        for name, rule in registry().items():
            if not any(a['event'] == 'PHASE_ACTIVE_WINDOW' for a in rule['activation']):
                continue
            with self.subTest(card=name):
                w = base(); hp(w, 'P1', 3)
                uid = give(w, name)
                give(w, '闪', 'P2')
                weapon = give(w, '丈八蛇矛' if name == '青龙偃月刀' else '青龙偃月刀', 'P2'); w.command('equip', player='P2', uid=weapon)
                actions = w.legal_actions('P1')
                packet = evaluate_play(w.observe('P1'), actions)
                rows = [r for a, r in zip(actions, packet['candidates']) if a['type'] == 'USE_CARD' and a['parameters']['uid'] == uid]
                self.assertTrue(rows, name)
                self.assertTrue(all(r['score'] is not None for r in rows), name)
                covered.add(name)
        self.assertEqual(len(covered), 41)  # Slash variants, tricks and 22 equipment; Dodge/Nullification are response-only.

    def test_steal_removes_blocking_armor_before_other_card(self):
        w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1)
        armor = give(w, '仁王盾', 'P2'); w.command('equip', player='P2', uid=armor)
        mount = give(w, '赤兔', 'P2'); w.command('equip', player='P2', uid=mount)
        slash = give(w, '杀', suit='spade'); trick = give(w, '顺手牵羊')
        w.step(select(w, kind='USE_CARD', uid=trick, targets=['P2'])); pass_nullifications(w)
        action, packet = self.decision(w)
        self.assertEqual(action['parameters']['uid'], armor)
        values = {a['parameters']['uid']: r['score'] for a, r in zip(w.legal_actions('P1'), packet['candidates'])}
        self.assertGreater(values[armor], values[mount])
        w.step(action); w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2'])); settle(w)
        self.assertTrue(w.match_state['ended']); self.assertEqual(w.match_state['winner'], 0)
        self.assertEqual(w.digest(), w.replay().digest())

    def test_remove_allied_delayed_control_and_not_enemy_delayed_control(self):
        w = base(); ally = give(w, '乐不思蜀', 'P4'); enemy = give(w, '乐不思蜀', 'P2')
        for uid, pid in ((ally, 'P4'), (enemy, 'P2')):
            w.command('move_cards', uids=[uid], zone='JUDGE', owner=pid)
        trick = give(w, '过河拆桥')
        action, _ = self.decision(w)
        self.assertEqual(action['parameters']['targets'], ['P4'])
        w.step(action); settle(w)
        self.assertEqual(w.locate(ally)[0], 'DISCARD_PILE')
        self.assertEqual(w.locate(enemy)[0], 'JUDGE')

    def test_strip_allied_lion_to_heal_but_avoid_healing_enemy(self):
        w = base(); hp(w, 'P4', 3); hp(w, 'P2', 3)
        allied = give(w, '白银狮子', 'P4')
        w.command('equip', player='P4', uid=allied)
        give(w, '过河拆桥')
        action, _ = self.decision(w)
        self.assertEqual(action['parameters']['targets'], ['P4'])
        w.step(action); settle(w)
        self.assertEqual(w.players['P4'].hp, 4)
        self.assertEqual(w.players['P2'].hp, 3)
        w = base(); hp(w, 'P2', 3)
        lion = give(w, '白银狮子', 'P2'); mount = give(w, '赤兔', 'P2')
        w.command('equip', player='P2', uid=lion); w.command('equip', player='P2', uid=mount)
        trick = give(w, '过河拆桥'); w.step(select(w, kind='USE_CARD', uid=trick, targets=['P2'])); pass_nullifications(w)
        action, _ = self.decision(w)
        self.assertEqual(action['parameters']['uid'], mount)

    def test_borrow_empty_hand_holder_cannot_hurt_ally_by_invented_slash(self):
        w = base(); weapon = give(w, '青龙偃月刀', 'P2'); w.command('equip', player='P2', uid=weapon)
        trick = give(w, '借刀杀人')
        actions = w.legal_actions('P1'); packet = evaluate_play(w.observe('P1'), actions)
        row = next(r for a, r in zip(actions, packet['candidates']) if a['type'] == 'USE_CARD' and a['parameters']['uid'] == trick and a['parameters']['targets'] == ['P2', 'P4'])
        self.assertGreater(row['score'], 0)
        w.step(select(w, kind='USE_CARD', uid=trick, targets=['P2', 'P4'])); settle(w)
        self.assertEqual(w.locate(weapon), ('HAND', 'P1', None))
        self.assertEqual(w.players['P4'].hp, 4)

    def test_fire_payment_uses_real_target_and_can_decline(self):
        for victim, pay in (('P2', True), ('P4', False)):
            with self.subTest(victim=victim):
                w = base(); fire = give(w, '火攻'); give(w, '闪', suit='heart'); give(w, '桃', victim, suit='heart')
                w.step(select(w, kind='USE_CARD', uid=fire, targets=[victim])); pass_nullifications(w)
                w.step(select(w, actor=victim, kind='REVEAL_CARD'))
                action, _ = self.decision(w)
                self.assertEqual(action['type'] == 'PAY_COST', pay)
                w.step(action); settle(w)
                self.assertEqual(w.players[victim].hp, 3 if pay else 4)

    def test_same_chain_not_counted_twice_for_sequential_targets(self):
        w = base(); weapon = give(w, '方天画戟'); w.command('equip', player='P1', uid=weapon)
        slash = give(w, '火杀')
        for pid in ('P2', 'P3'):
            w.command('set_chained', player=pid, value=True)
        actions = w.legal_actions('P1'); packet = evaluate_play(w.observe('P1'), actions)
        row = next(r for a, r in zip(actions, packet['candidates']) if a['type'] == 'USE_CARD' and a['parameters']['uid'] == slash and a['parameters']['targets'] == ['P2', 'P3'])
        damage = next(t['damage'] for t in row['terms'] if t['kind'] == 'SEQUENTIAL_SLASH_TEAM_NET')
        self.assertEqual(sum(v['amount'] for v in damage), 3)
        w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2', 'P3'])); settle(w)
        self.assertEqual(w.players['P2'].hp, 3); self.assertEqual(w.players['P3'].hp, 2)

    def test_jizhi_chain_is_from_ir_and_recast_settles_two_draws(self):
        w = base('黄月英'); card = give(w, '铁索连环')
        action, packet = self.decision(w)
        row = next(r for r in packet['candidates'] if r['action_id'] == action['action_id'])
        self.assertTrue(any(t['kind'] == 'SKILL_CHAIN_DRAW' for t in row['terms']))
        self.assertTrue(any(s['timing']['event'] == 'CARD_USING' for s in row['skill_chain']))
        w.step(action); settle(w)
        self.assertNotIn(card, w.cards_in('P1', '手牌'))
        self.assertEqual(len(w.cards_in('P1', '手牌')), 2)

    def test_last_hand_and_equipment_loss_chains_have_actual_draws(self):
        w = base('陆逊'); give(w, '铁索连环')
        action, _ = self.decision(w); w.step(action); settle(w)
        self.assertEqual(len(w.cards_in('P1', '手牌')), 2)
        w = base('孙尚香'); old = give(w, '诸葛连弩'); w.command('equip', player='P1', uid=old)
        replacement = give(w, '丈八蛇矛')
        action, packet = self.decision(w)
        equip_action = select(w, kind='USE_CARD', uid=replacement)
        equip_row = next(r for r in packet['candidates'] if r['action_id'] == equip_action['action_id'])
        chosen_row = next(r for r in packet['candidates'] if r['action_id'] == action['action_id'])
        self.assertGreater(equip_row['score'], 0)
        self.assertGreaterEqual(chosen_row['score'], equip_row['score'])
        w.step(equip_action); settle(w)
        self.assertEqual(len(w.cards_in('P1', '手牌')), 2)
        self.assertEqual(w.locate(old)[0], 'DISCARD_PILE')

    def test_rende_second_card_reward_respects_counter_and_no_free_slash(self):
        w = base('刘备'); hp(w, 'P1', 1)
        slash = give(w, '杀'); w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2'])); settle(w)
        first = give(w, '闪'); second = give(w, '闪')
        w.step(select(w, kind='ACTIVATE_SKILL', cards=[first], target='P4')); settle(w)
        action, packet = self.decision(w)
        self.assertEqual(action['type'], 'ACTIVATE_SKILL')
        self.assertEqual(action['parameters']['cards'], [second])
        row = next(r for r in packet['candidates'] if r['action_id'] == action['action_id'])
        rewards = [t for t in row['terms'] if t['kind'] == 'CONDITIONAL_VIRTUAL_REWARD']
        self.assertTrue(rewards); self.assertEqual(rewards[0]['choices'], [{'name': '桃', 'targets': ['P1']}])
        w.step(action)
        reward, _ = self.decision(w)
        self.assertEqual(reward['parameters']['answer']['name'], '桃')
        w.step(reward); settle(w)
        self.assertEqual(w.players['P1'].hp, 2)
        self.assertEqual(w.digest(), w.replay().digest())

    def test_damage_boost_pays_only_when_useful(self):
        for health, should_activate in ((1, False), (2, True)):
            with self.subTest(health=health):
                w = base('许褚'); hp(w, 'P2', health); slash = give(w, '杀'); give(w, '闪')
                w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
                w.step(select(w, actor='P2', kind='PASS'))
                self.assertEqual(w._agent_pending['stage'], 'DAMAGE_CAUSING')
                action, _ = self.decision(w)
                self.assertEqual(action['type'] == 'CHOOSE', should_activate)
                w.step(action); settle(w)
                self.assertFalse(w.players['P2'].alive)

    def test_redirection_compares_team_damage_and_cost(self):
        w = base(enemies=('大乔', '孙权')); armor = give(w, '青龙偃月刀', 'P2'); w.command('equip', player='P2', uid=armor)
        give(w, '闪', 'P2'); slash = give(w, '杀')
        w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
        self.assertEqual(w._agent_pending['owner'], 'P2')
        action, _ = self.decision(w, 'P2')
        self.assertEqual(action['parameters']['answer']['target'], 'P4')
        w.step(action); settle(w)
        self.assertEqual(w.players['P2'].hp, 3)  # Da Qiao's source max HP is 3, remains unharmed.
        self.assertEqual(w.players['P4'].hp, 3)

    def test_projection_never_claims_post_damage_draw_before_survival(self):
        w = base(enemies=('郭嘉', '孙权')); hp(w, 'P2', 1); slash = give(w, '杀')
        actions = w.legal_actions('P1'); packet = evaluate_play(w.observe('P1'), actions)
        row = next(r for a, r in zip(actions, packet['candidates']) if a['type'] == 'USE_CARD' and a['parameters']['uid'] == slash and a['parameters']['targets'] == ['P2'])
        self.assertFalse(any(t['kind'] == 'CONDITIONAL_TEAM_ALLOCATION' for t in row['terms']))
        self.assertIn('POST_DAMAGE_SKILLS_DEFERRED_UNTIL_RESCUE', row['unknowns'])

    def test_guidao_replacement_values_revealed_purpose_not_guessed_odds(self):
        w = base(enemies=('神话/风/张角', '孙权'))
        black = give(w, '杀', 'P2', suit='spade'); dodge = give(w, '闪', 'P2'); slash = give(w, '杀')
        w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
        red = next(c for c in w.zones[('DRAW_PILE', None, None)] if w.cards[c].printed_suit == 'heart')
        w.command('move_cards', uids=[red], zone='DRAW_PILE', top=True)
        w.step(select(w, actor='P2', kind='RESPOND', uid=dodge))
        w.step(select(w, actor='P2', kind='CHOOSE', answer={'activate': True, 'target': 'P1'}))
        self.assertEqual(w._agent_pending['stage'], 'JUDGMENT_REPLACE')
        action, packet = self.decision(w, 'P2')
        self.assertEqual(action['parameters']['answer']['cards'], [black])
        row = next(r for r in packet['candidates'] if r['action_id'] == action['action_id'])
        self.assertTrue(any(t['kind'] == 'JUDGMENT_REPLACEMENT_DELTA' for t in row['terms']))
        w.step(action); settle(w)
        self.assertEqual(w.players['P1'].hp, 2)
        self.assertIn(red, w.cards_in('P2', '手牌'))
        self.assertEqual(w.digest(), w.replay().digest())

    def test_conditional_thunder_counter_risk_keeps_all_candidates(self):
        w = base(enemies=('神话/风/张角', '孙权')); hp(w, 'P1', 1)
        give(w, '闪', 'P2'); give(w, '杀'); mount = give(w, '赤兔'); w.command('equip', player='P1', uid=mount)
        actions = w.legal_actions('P1'); choice, packet = self.decision(w)
        dangerous = next(r for a, r in zip(actions, packet['candidates']) if a['type'] == 'USE_CARD' and a['parameters']['targets'] == ['P2'])
        self.assertEqual(dangerous['risk_level'], 'HIGH_RISK')
        self.assertIsNone(next(t for t in dangerous['terms'] if t['kind'] == 'CONDITIONAL_COUNTER_RISK')['risks'][0]['probability'])
        self.assertEqual(len(actions), len(packet['candidates']))
        self.assertNotEqual(choice['parameters'].get('targets'), ['P2'])

    def test_liegong_suppresses_dodge_counter_without_removing_rules(self):
        w = base('黄忠', enemies=('神话/风/张角', '孙权')); hp(w, 'P1', 1)
        give(w, '闪', 'P2'); give(w, '杀'); give(w, '桃')
        actions = w.legal_actions('P1'); packet = evaluate_play(w.observe('P1'), actions)
        row = next(r for a, r in zip(actions, packet['candidates']) if a['type'] == 'USE_CARD' and a['parameters']['targets'] == ['P2'])
        self.assertNotEqual(row.get('risk_level'), 'HIGH_RISK')
        self.assertTrue(any(b.get('flags', {}).get('no_dodge') for b in row['branches']))

    def test_axe_can_pay_two_cards_for_a_runtime_verified_finish(self):
        w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1)
        weapon = give(w, '贯石斧'); w.command('equip', player='P1', uid=weapon)
        slash = give(w, '杀'); give(w, '闪'); give(w, '桃'); dodge = give(w, '闪', 'P2')
        w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
        w.step(select(w, actor='P2', kind='RESPOND', uid=dodge))
        self.assertEqual(w._agent_pending['kind'], 'discard_two_for_hit')
        action, _ = self.decision(w)
        self.assertEqual(action['type'], 'CHOOSE')
        self.assertEqual(len(action['parameters']['answer']['cards']), 2)
        w.step(action); settle(w)
        self.assertTrue(w.match_state['ended']); self.assertEqual(w.match_state['winner'], 0)

    def test_nullification_follows_current_target_and_chain_polarity(self):
        w = base(); hp(w, 'P1', 1); trick = give(w, '南蛮入侵', 'P2')
        # Switch to P2's legal play window using standard phases, then attack P1.
        w.command('end_phase'); w.command('end_turn'); w.command('start_turn', player='P2'); w.command('start_phase', phase='PLAY')
        counter = give(w, '无懈可击', 'P1'); enemy_counter = give(w, '无懈可击', 'P2')
        w.step(select(w, actor='P2', kind='USE_CARD', uid=trick, targets=[]))
        while not any(r.responder == 'P1' and r.result is None and w.pending_uses[r.source_event].get('target') == 'P1' for r in w.response_windows if r.source_event in w.pending_uses):
            for pid in w.players:
                passes = [a for a in w.legal_actions(pid) if a['type'] == 'PASS']
                if passes:
                    w.step(passes[0]); break
        action, packet = self.decision(w)
        self.assertEqual(action['type'], 'RESPOND'); self.assertEqual(action['parameters']['uid'], counter)
        w.step(action)
        enemy, _ = self.decision(w, 'P2')
        self.assertEqual(enemy['type'], 'RESPOND'); self.assertEqual(enemy['parameters']['uid'], enemy_counter)
        w.step(enemy)
        # The second counter restores damage to P1. With no additional counter,
        # the API still exposes the full canonical chain without hiding options.
        self.assertTrue(w.response_windows)

    def test_hp_payment_does_not_credit_draw_before_dying(self):
        w = base('黄盖'); hp(w, 'P1', 1)
        _, packet = self.decision(w)
        row = next(r for r in packet['candidates'] if r['type'] == 'ACTIVATE_SKILL')
        self.assertIn('DYING_BEFORE_FUTURE_SKILL_EFFECTS', row['unknowns'])
        self.assertFalse(any(t['kind'] == 'SKILL_DRAW' for t in row['terms']))

    def test_oracle_discovered_misses_are_fixed_in_actual_runtime(self):
        from decision_engine.offline_play_cases import cases
        from decision_engine.offline_play_oracle import verify_case
        wanted = {'crossbow_unlocks_finish_before_draw', 'counter_damage_self_rescue_saves_card'}
        for case in cases():
            if case['case_id'] not in wanted:
                continue
            with self.subTest(case=case['case_id']):
                report = verify_case(case, choose_action)
                self.assertTrue(report['complete'])
                self.assertFalse(report['missed_high_value'])
                self.assertTrue(report['replay_equal'])
                if case['case_id'] == 'crossbow_unlocks_finish_before_draw':
                    self.assertEqual(report['best_value'][0], 1)
                else:
                    self.assertEqual(report['selected_action']['parameters']['answer'], 'damage')

    def test_unprojected_skill_nodes_do_not_claim_full_chain_coverage(self):
        w = base(enemies=('大乔', '孙权')); give(w, '闪', 'P2'); give(w, '杀')
        packet = evaluate_play(w.observe('P1'), w.legal_actions('P1'))
        self.assertTrue(packet['complete_comparison'])
        self.assertFalse(packet['complete_skill_chain_projection'])
        self.assertTrue(any(r['unprojected_skill_nodes'] for r in packet['candidates']))

    def test_response_reads_public_wine_bonus_after_source_state_reset(self):
        w = base(); hp(w, 'P2', 2); wine = give(w, '酒'); slash = give(w, '杀'); give(w, '闪', 'P2')
        w.step(select(w, kind='USE_CARD', uid=wine, targets=['P1']))
        w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
        self.assertEqual(w.players['P1'].wine_bonus, 0)
        action, packet = self.decision(w, 'P2')
        row = next(r for r in packet['candidates'] if r['action_id'] == action['action_id'])
        self.assertEqual(action['type'], 'RESPOND')
        self.assertEqual(next(t['points'] for t in row['terms'] if t['kind'] == 'RESPONSE_PREVENT_DAMAGE'), 13)

    def test_network_guard_blocks_even_accidental_provider_transport(self):
        import socket
        with no_network() as audit:
            with self.assertRaisesRegex(RuntimeError, 'offline_network_forbidden'):
                socket.create_connection(('example.invalid', 443))
        self.assertEqual(audit['network_attempts_blocked'], 1)
        self.assertEqual(audit['successful_network_connections'], 0)

    def test_enabled_skills_only_and_projection_is_pure(self):
        w = base('黄月英'); give(w, '铁索连环')
        obs = w.observe('P1'); actions = w.legal_actions('P1'); before = copy.deepcopy(obs)
        evaluate_play(obs, actions); self.assertEqual(obs, before)
        obs['players']['P1']['disabled_skills'] = [s['skill_id'] for s in obs['players']['P1']['skills']]
        packet = evaluate_play(obs, actions)
        self.assertFalse(any(r['skill_chain'] for r in packet['candidates']))


if __name__ == '__main__':
    unittest.main()
