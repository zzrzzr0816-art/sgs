from datetime import datetime,timedelta,timezone
import copy
import json
from pathlib import Path
import unittest

import cv2
import numpy as np

from 决策引擎.offline_play_cases import base,give,hp
from 决策引擎.realtime_search import RealtimeSearch
from 屏幕桥接.cards import read_hand
from 屏幕桥接.state_sync import ScreenStateSync

ROOT=Path(__file__).resolve().parents[1]


def frame():
    now=datetime.now(timezone.utc).isoformat()
    players={pid:{'hp':4,'max_hp':4,'alive':True,'general_id':'standard.zhang_fei',
                  'team':i%2,'equipment':[],'judge_zone':[]} for i,pid in enumerate(('P1','P2','P3','P4'))}
    return {'observed_at':now,'source_sha256':'fixture','players':players,'current_phase':'PLAY',
            'current_turn_player':'P1','hand_count':1,'hand':[{'name':'杀','suit':'spade','rank':7,
             'status':'RECOGNIZED','center':[30,720]}]}


class ScreenLiveTests(unittest.TestCase):
    def test_missing_visual_fields_cannot_inherit_unverified_legacy_defaults(self):
        sync=ScreenStateSync('fixture','P1');f=frame();f['players']['P2'].pop('equipment')
        report=sync.ingest(f)
        self.assertFalse(report['ready']);self.assertIn('P2.equipment',report['issues'])

    def test_current_frame_replaces_stale_known_hand(self):
        sync=ScreenStateSync('fixture','P1');sync.recorder.players['P1']['known_hand']=[{'name':'桃'}]
        result=sync.ingest(frame())
        self.assertTrue(result['ready'])
        self.assertEqual([c['name'] for c in result['observable_state']['players']['P1']['known_hand']],['杀'])
        self.assertEqual(result['observable_state']['players']['P1']['historical_known_cards'],[{'name':'桃'}])

    def test_unknown_card_blocks_complete_hand(self):
        sync=ScreenStateSync('fixture','P1');f=frame();f['hand'][0]['status']='UNKNOWN'
        result=sync.ingest(f)
        self.assertFalse(result['ready']);self.assertFalse(result['hand_complete'])

    def test_stale_or_future_frames_cannot_drive_actions(self):
        for delta in (-60,60):
            f=frame();f['observed_at']=(datetime.now(timezone.utc)+timedelta(seconds=delta)).isoformat()
            with self.assertRaises(ValueError):ScreenStateSync('fixture','P1').ingest(f)

    def test_legacy_hidden_information_check_is_reused(self):
        f=frame();f['ground_truth']={'opponents':[]}
        with self.assertRaises(ValueError):ScreenStateSync('fixture','P1').ingest(f)

    def test_calibration_sources_read_exact_faces_but_are_not_independent_accuracy(self):
        profile=ROOT/'屏幕桥接/profiles/wechat_431/profile.json'
        labels=json.loads((profile.parent/'card_labels.json').read_text(encoding='utf-8'))
        for source in labels['sources']:
            image=cv2.imdecode(np.frombuffer((ROOT/source['image']).read_bytes(),np.uint8),cv2.IMREAD_COLOR)
            rows=read_hand(image,profile)
            self.assertEqual([(r['name'],r['suit'],r['rank']) for r in rows],
                             [(r['name'],r['suit'],r['rank']) for r in source['cards']])

    def test_blank_hand_is_not_invented(self):
        rows=read_hand(np.full((788,431,3),160,np.uint8),ROOT/'屏幕桥接/profiles/wechat_431/profile.json')
        self.assertEqual(rows,[])

    def test_dimmed_live_hand_does_not_read_artwork_as_extra_cards(self):
        profile = ROOT/'屏幕桥接/profiles/wechat_431/profile.json'
        frames = ROOT/'对局记录/实机识屏_20261121_002928/frames'
        expected = [('桃', 'heart', 8), ('南蛮入侵', 'club', 7),
                    ('桃园结义', 'heart', 1), ('杀', 'diamond', 8)]
        for name in ('frame-010560.png', 'frame-010740.png'):
            with self.subTest(frame=name):
                image = cv2.imdecode(np.frombuffer((frames/name).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
                self.assertEqual([(r['name'], r['suit'], r['rank']) for r in read_hand(image, profile)],
                                 expected)

    def test_overlapping_live_hand_keeps_edges_missing_from_hough(self):
        profile = ROOT/'屏幕桥接/profiles/wechat_431/profile.json'
        frame = ROOT/'对局记录/人机稳定性_20261121_004354/frames/frame-000001.png'
        image = cv2.imdecode(np.frombuffer(frame.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        expected = [('决斗', 'club', 1), ('杀', 'heart', 11), ('五谷丰登', 'heart', 4),
                    ('闪', 'heart', 2), ('藤甲', 'spade', 2), ('铁索连环', 'club', 13)]
        self.assertEqual([(r['name'], r['suit'], r['rank']) for r in read_hand(image, profile)], expected)

    def test_realtime_policy_retains_all_roots_and_never_claims_global_optimum(self):
        w=base();give(w,'杀');give(w,'酒');before=w.digest()
        action,report=RealtimeSearch().choose(w,'P1')
        self.assertIn(action,w.legal_actions('P1'))
        self.assertEqual(report['assessed_candidates'],len(w.legal_actions('P1')))
        self.assertEqual(report['optimality'],'APPROXIMATE_NOT_GLOBAL_OPTIMUM')
        self.assertEqual(w.digest(),before)

    def test_realtime_terminal_finish_priority(self):
        w=base();hp(w,'P2',1);hp(w,'P3',0);slash=give(w,'杀');give(w,'无中生有')
        action,report=RealtimeSearch().choose(w,'P1')
        self.assertEqual(action['parameters']['uid'],slash)
        self.assertEqual(action['parameters']['targets'],['P2'])
