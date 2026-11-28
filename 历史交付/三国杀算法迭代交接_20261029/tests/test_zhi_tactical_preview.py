import unittest
from copy import deepcopy
from decision_engine.zhi_tactical_preview import preview_actions, duel_preview


def state():
    return {'actor': 'P1', 'team': ['P1', 'P4'], 'phase': 'play', 'other_skills_disabled': True,
        'equipment_present': False, 'duel_legal_targets': ['P2'], 'tianqi_used': False,
        'used_names': ['杀'], 'recorded_names': ['桃'], 'players': {
            'P1': {'hp': 1, 'max_hp': 4, 'known_hand': ['决斗'], 'hand_count': 1},
            'P2': {'hp': 2, 'max_hp': 4, 'known_hand': ['杀'], 'hand_count': 1, 'damage_bonus': 1},
            'P3': {'hp': 4, 'max_hp': 4, 'known_hand': [], 'hand_count': 0},
            'P4': {'hp': 4, 'max_hp': 4, 'known_hand': [], 'hand_count': 0}}}


class TacticalPreviewTests(unittest.TestCase):
    def test_duel_response_victim_and_bonus_receiver(self):
        s = state()
        result = duel_preview(s, 'P2')['reasonable_reply']
        self.assertEqual((result['damage_target'], result['damage'], result['hp_after']), ('P1', 1, 0))
        self.assertTrue(result['death_without_rescue'])
        self.assertEqual(s['players']['P2']['known_hand'], ['杀'])

    def test_seal_no_refill_versus_unknown_refill(self):
        s = state()
        before = deepcopy(s)
        result = preview_actions(s, [{'candidate_id': 'x', 'type': 'tianqi', 'target': 'P2', 'refill': False},
                                     {'candidate_id': 'y', 'type': 'tianqi', 'target': 'P2', 'refill': True}])['candidate_outcomes']
        safe = result[0]['followup_duel']['reasonable_reply']
        self.assertEqual((safe['damage_target'], safe['damage']), ('P2', 2))
        self.assertTrue(safe['death_without_rescue'])
        self.assertEqual(result[1]['immediate']['drawn_unknown_cards'], 4)
        self.assertEqual(result[1]['followup_duel']['reasonable_reply'], 'UNKNOWN')
        self.assertEqual(s, before)

    def test_counterexample_public_flash_and_sha_conversion(self):
        s = state()
        s['players']['P2']['known_hand'] = ['闪']
        self.assertEqual(duel_preview(s, 'P2')['reasonable_reply']['damage_target'], 'P2')
        s['players']['P2']['known_hand'] = ['雷杀']
        self.assertEqual(duel_preview(s, 'P2')['reasonable_reply']['damage_target'], 'P1')

    def test_unequal_sha_counts_and_dying_not_always_death(self):
        s = state()
        s['players']['P1'].update(known_hand=['决斗', '杀'], hand_count=2)
        self.assertEqual(duel_preview(s, 'P2')['reasonable_reply']['damage_target'], 'P2')
        s['players']['P1'].update(known_hand=['决斗'], hand_count=1)
        s['players']['P4'].update(known_hand=['桃'], hand_count=1)
        self.assertFalse(duel_preview(s, 'P2')['reasonable_reply']['death_without_rescue'])

    def test_unknown_enemy_not_treated_as_no_sha(self):
        s = state()
        s['players']['P2'].update(known_hand=[], hand_count=1)
        self.assertEqual(duel_preview(s, 'P2')['reasonable_reply'], 'UNKNOWN')
        s['players']['P1']['sealed'] = ['桃']
        self.assertTrue(duel_preview(s, 'P2')['branches'][1]['rescue_uncertain'])

    def test_used_limit_and_seal_matching(self):
        s = state()
        s['used_names'] = ['桃']
        a = {'candidate_id': 'x', 'type': 'tianqi', 'target': 'P2', 'refill': True}
        with self.assertRaisesRegex(ValueError, 'condition_unmet'):
            preview_actions(s, [a])
        s['tianqi_used'] = True
        with self.assertRaisesRegex(ValueError, 'already_used'):
            preview_actions(s, [a])


if __name__ == '__main__':
    unittest.main()
