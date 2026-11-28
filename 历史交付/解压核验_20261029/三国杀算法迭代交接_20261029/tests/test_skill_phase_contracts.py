"""Focused executable lifecycle evidence; no claim of all-skill coverage."""
import unittest

from world_model import GameWorld, RuleError
from world_model.timing import PHASES


def game():
    world = GameWorld(['标/猛/黄盖'] * 4, card_rules=False)
    world.command('start_match')
    world.command('start_turn', player='P1')
    return world


class PhaseExecutionTests(unittest.TestCase):
    def test_all_standard_phase_events_execute_and_replay(self):
        w = game()
        for phase in PHASES:
            w.command('start_phase', phase=phase)
            if phase == 'DISCARD':
                hand = w.cards_in('P1', '手牌')
                excess = max(0, len(hand) - w.hand_limit('P1'))
                if excess:
                    w.command('move_cards', uids=hand[:excess], zone='DISCARD_PILE', reason='discard', actor='P1')
            w.command('end_phase')
        w.command('end_turn')
        nodes = {t for e in w.events for t in e.payload.get('timings', [])}
        for phase in PHASES:
            self.assertIn('PHASE_START_' + phase, nodes)
            self.assertIn('PHASE_END_' + phase, nodes)
        self.assertEqual(w.digest(), w.replay().digest())

    def test_phase_usage_key_changes_and_disabled_skill_is_not_legal(self):
        w = GameWorld(['标/主/孙权'] * 4, card_rules=False)
        w.command('start_match'); w.command('start_turn', player='P1')
        w.command('start_phase', phase='PLAY')
        skill = w.templates['标/主/孙权']['skills'][0]['skill_id']
        w.command('activate_skill', player='P1', skill=skill, cards=w.cards_in('P1', '手牌')[:1])
        key = ('P1', skill, 'phase', w.phase_state['number'])
        self.assertEqual(w.usage_counter[key], 1)
        before = w.digest()
        with self.assertRaises(RuleError):
            w.command('activate_skill', player='P1', skill=skill, cards=w.cards_in('P1', '手牌')[:1])
        self.assertEqual(before, w.digest())
        w.command('end_phase'); w.command('end_turn')
        w.command('start_turn', player='P1', extra=True); w.command('start_phase', phase='PLAY')
        w.command('activate_skill', player='P1', skill=skill, cards=w.cards_in('P1', '手牌')[:1])
        self.assertEqual(w.usage_counter[key], 1)
        self.assertEqual(w.usage_counter[('P1', skill, 'phase', w.phase_state['number'])], 1)
        w.command('end_phase'); w.command('end_turn')
        w.command('start_turn', player='P1', extra=True); w.command('start_phase', phase='PLAY')
        self.assertEqual(w.digest(), w.replay().digest())
        self.assertTrue(any(a.get('parameters', {}).get('skill') in (skill, '制衡')
                            for a in w.legal_actions('P1')))
        # Isolated in-memory disable probe; no replay claim after direct state setup.
        w.players['P1'].character.disabled_skills.append(skill)
        self.assertFalse(w.standard_runtime.enabled(w, 'P1', skill))
        self.assertFalse(any(a.get('parameters', {}).get('skill') in (skill, '制衡')
                             for a in w.legal_actions('P1')))

    def test_expiry_at_phase_and_turn_boundaries_is_executed(self):
        w = game(); w.command('start_phase', phase='PLAY')
        for expiry in ('PHASE_END', 'TURN_END', 'PERMANENT'):
            w.command('add_modifier', property='hand_limit', operation='ADD', value=1,
                      player='P1', expires=expiry)
        w.command('end_phase')
        self.assertEqual({m.expires for m in w.modifiers}, {'TURN_END', 'PERMANENT'})
        w.command('end_turn')
        self.assertEqual({m.expires for m in w.modifiers}, {'PERMANENT'})
        self.assertEqual(w.digest(), w.replay().digest())

    def test_skipped_phase_does_not_emit_normal_start_or_end(self):
        w = game(); w.command('skip_phase', player='P1', phase='JUDGE')
        w.command('start_phase', phase='PREPARE'); w.command('end_phase')
        w.command('start_phase', phase='JUDGE')
        self.assertIsNone(w.phase_state['phase'])
        event = w.events[-1]
        self.assertIn('PHASE_SKIPPED', event.payload['timings'])
        self.assertNotIn('PHASE_START_JUDGE', event.payload['timings'])
        self.assertNotIn('PHASE_END_JUDGE', event.payload['timings'])
        self.assertEqual(w.digest(), w.replay().digest())
