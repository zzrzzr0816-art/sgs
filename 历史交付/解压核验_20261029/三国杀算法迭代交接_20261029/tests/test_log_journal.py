from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from screen_bridge.journal import Journal, ViewportTracker, SLOTS
from screen_bridge.log_events import parse_observed, join_wrapped


def rows(*lines):return [{'text':line,'segments':[]} for line in lines]


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.journal=Journal(self.directory.name)
        self.journal.set_roster({'TOP':{'general_name':'吕布'},'LEFT':{'general_name':'陆逊'},
                                 'RIGHT':{'general_name':'赵云'},'SELF':{'general_name':'张飞'}})
        self.evidence={'frame_id':'frame1','screenshot':'/frames/test.png','captured_at':'2026-10-15T12:00:00+00:00'}

    def test_snapshot_is_historical_four_players_and_unknown_defaults_stay_unknown(self):
        self.journal.ingest(rows('吕布受到1点伤害，体力值为3'),self.evidence)
        first=deepcopy(self.journal.get('R0000001'))
        self.journal.ingest(rows('吕布受到1点伤害，体力值为3','吕布受到1点伤害，体力值为2'),self.evidence)
        self.assertEqual(self.journal.get('R0000001'),first)
        self.assertEqual(first['state_after']['players']['TOP']['hp'],3)
        latest=self.journal.get('R0000002')['state_after']['players']
        self.assertEqual(latest['TOP']['hp'],2)
        self.assertEqual(set(latest),set(SLOTS))
        self.assertIsNone(latest['LEFT']['alive']);self.assertIsNone(latest['LEFT']['equipment'])
        first['state_after']['players']['TOP']['hp']=99
        self.assertEqual(self.journal.get('R0000001')['state_after']['players']['TOP']['hp'],3)

    def test_frame_state_never_backfills_multiple_historical_events(self):
        self.journal.ingest(rows('吕布受到1点伤害，体力值为3','吕布受到1点伤害，体力值为2'),
                            self.evidence,{'players':{'TOP':{'hp':1}}})
        record=self.journal.get('R0000001')
        self.assertEqual(record['state_after']['players']['TOP']['hp'],3)
        self.assertEqual(record['screen_observation']['players']['TOP']['hp'],1)
        self.assertIn('NOT_EQUAL_EVENT_TIME',record['snapshot_alignment'])

    def test_unbound_actor_does_not_create_a_fifth_player(self):
        self.journal.ingest(rows('孙权受到1点伤害，体力值为3'),self.evidence)
        r=self.journal.get('R0000001')
        self.assertEqual(len(r['state_after']['players']),4)
        self.assertIn('UNBOUND_ACTOR:孙权',r['issues'])

    def test_unknown_event_invalidates_earlier_dynamic_facts(self):
        self.journal.ingest(rows('吕布受到1点伤害，体力值为3','未识别的后续技能效果'),self.evidence)
        state=self.journal.get('R0000002')['state_after']['players']['TOP']
        self.assertIsNone(state['hp']);self.assertEqual(state['general_name'],'吕布')

    def test_same_actions_at_distinct_positions_are_retained(self):
        self.journal.ingest(rows('张飞发动“咆哮”','张飞发动“咆哮”'),self.evidence)
        self.assertEqual(len(self.journal.records),2)
        self.journal.ingest(rows('张飞发动“咆哮”','张飞发动“咆哮”'),self.evidence)
        self.assertEqual(len(self.journal.records),2)

    def test_discontinuity_invalidates_stale_hp(self):
        self.journal.ingest(rows('吕布受到1点伤害，体力值为3'),self.evidence)
        self.journal.ingest(rows('张飞发动“咆哮”'),self.evidence)
        record=self.journal.get('R0000002')
        self.assertIsNone(record['state_after']['players']['TOP']['hp'])
        self.assertIn('LOG_OVERLAP_LOST',record['issues'])

    def test_review_does_not_rewrite_observation_and_accuracy_only_counts_reviewed(self):
        self.journal.ingest(rows('张飞发动“咆哮”','吕布受到1点伤害，体力值为3','不认识的文字'),self.evidence)
        original=self.journal.path.read_bytes()
        self.assertIsNone(self.journal.metrics()['reviewed_exact_accuracy'])
        self.journal.review('R0000001','CORRECT');self.journal.review('R0000002','INCORRECT','正确原文')
        self.journal.review('R0000003','UNSURE')
        self.assertEqual(self.journal.metrics()['reviewed_exact_accuracy'],.5)
        self.assertEqual(self.journal.path.read_bytes(),original)
        restored=Journal(self.directory.name)
        self.assertEqual(restored.metrics()['reviewed_exact_accuracy'],.5)

    def test_roster_changes_do_not_rewrite_history(self):
        self.journal.ingest(rows('吕布受到1点伤害，体力值为3'),self.evidence)
        self.journal.set_roster({'TOP':{'general_name':'孙权'}})
        self.assertEqual(self.journal.get('R0000001')['state_after']['players']['TOP']['general_name'],'吕布')

    def test_invalid_roster_is_transactional(self):
        before=deepcopy(self.journal.roster)
        with self.assertRaises(ValueError):self.journal.set_roster({'TOP':{'general_name':'孙权'},'SELF':{'general_name':'孙权'}})
        self.assertEqual(self.journal.roster,before)

    def test_card_conversion_keeps_both_material_faces(self):
        text='张飞对陆逊使用【杀-转化】，（来源：【闪♦6】、【麒麟弓♥5】）'
        event=parse_observed(text)
        self.assertEqual(event.type,'USE_CARD');self.assertTrue(event.payload['card']['virtual'])
        self.assertEqual([c['name'] for c in event.payload['materials']],['闪','麒麟弓'])
        self.assertEqual(event.payload['materials'][1]['rank'],'5')
        self.assertEqual(event.payload['materials'][1]['face_status'],'MATCHES_CONFIGURED_POOL')
        self.assertNotIn('uid',event.payload['materials'][1])

    def test_death_does_not_keep_a_historical_revealed_card_as_current_hand(self):
        self.journal.ingest(rows('陆逊展示手牌【闪♦6】','陆逊阵亡'),self.evidence)
        state=self.journal.get('R0000002')['state_after']['players']['LEFT']
        self.assertFalse(state['alive']);self.assertEqual(state['known_hand'],[])

    def test_uncertain_card_face_is_not_confirmed_by_a_successful_sentence_parse(self):
        self.journal.ingest(rows('张飞从摸牌堆获得【闪·2】'),self.evidence)
        player=self.journal.get('R0000001')['state_after']['players']['SELF']
        self.assertEqual(player['known_hand'],[])

    def test_wrapped_materials_are_joined_but_new_action_is_not(self):
        result=join_wrapped([{'text':'张飞对陆逊使用【杀-转化】，（来源：'},
                            {'text':'【闪♦6】、【麒麟弓♥5】）'},{'text':'陆逊发动“连营”'}])
        self.assertEqual(len(result),2)
        malformed=join_wrapped([{'text':'张飞从摸牌堆获得【闪'}, {'text':'陆逊发动“连营”'}])
        self.assertEqual(len(malformed),2)

    def test_count_draw_and_multiple_revealed_cards_reuse_legacy_builder(self):
        self.assertEqual(parse_observed('吕布从摸牌堆获得2张牌').payload['count'],2)
        self.journal.ingest(rows('张飞从摸牌堆获得【麒麟弓♥5】、【闪♦6】'),self.evidence)
        player=self.journal.get('R0000001')['state_after']['players']['SELF']
        self.assertEqual(len(player['known_hand']),2)
        self.assertIsNone(player['hand_count'])

    def test_sibling_material_references_do_not_leak_across_records(self):
        line='张飞对陆逊使用【杀-转化】，（来源：【闪♦6】、【麒麟弓♥5】）'
        self.journal.ingest(rows(line,'陆逊发动“连营”'),self.evidence)
        self.assertFalse(self.journal.get('R0000002')['automatic_play_enabled'])
        self.assertEqual(self.journal.get('R0000001')['model_api_calls'],0)


if __name__=='__main__':unittest.main()
