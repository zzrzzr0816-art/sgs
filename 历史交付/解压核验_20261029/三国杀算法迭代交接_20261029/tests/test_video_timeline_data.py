"""Data-contract tests for the local video timeline builder.

The tests drive ``build_video_timeline`` with a stub ``frame`` callable so the
contract is checked without decoding video. The real artifact produced by
``scripts/build_video_timeline.py`` is verified separately and is reported as
counts only, never as accuracy.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_video_timeline import (  # noqa: E402
    SOURCE_KIND, build_samples, build_timeline, sample_times, verify_timeline,
)

TIMELINE_PATH = ROOT / '模拟日志' / '录像时间线' / 'V01.json'


class FakeTrial:
    """Stub matching the used slice of Trial: videos plus frame(video_id, s)."""

    def __init__(self, times_to_fail=(), strict=False):
        self.videos = [dict(id='V01', name='stub-recording.mp4', width=432, height=960),
                       dict(id='V02', name='other.mp4', width=432, height=960)]
        self.times_to_fail = set(times_to_fail)
        self.strict = strict
        self.calls = []

    def frame(self, video_id, seconds):
        self.calls.append((video_id, seconds))
        if seconds in self.times_to_fail:
            raise ValueError('当前帧解码失败，请换一个时间点')
        return dict(frame_key='k%d' % int(seconds), video_id=video_id,
                    requested_seconds=seconds, actual_seconds=seconds,
                    image_url='/frame?id=k%d' % int(seconds),
                    observations=[
                        dict(name=None, suit='club', rank=2, status='UNKNOWN',
                             bbox=[164, 832, 186, 921]),
                        dict(name='杀', suit='club', rank=6, status='CANDIDATE',
                             bbox=[10, 832, 32, 921]),
                    ],
                    players=[dict(id='P%d' % i, label=label, general_id='', hp=None,
                                  max_hp=None, hand_count=None, team=None,
                                  in_range=False, equipment=[])
                             for i, label in enumerate(('自己', '上方', '左侧', '右侧'), 1)],
                    warnings=['自动读取只是候选；请对照当前截图逐项核对。'])


class SampleTimesTests(unittest.TestCase):
    def test_grid_is_inclusive_and_two_second_spaced(self):
        times = sample_times(40.0, 110.0, 2.0)
        self.assertEqual(len(times), 36)
        self.assertEqual(times[0], 40.0)
        self.assertEqual(times[-1], 110.0)
        self.assertEqual(times[:3], [40.0, 42.0, 44.0])
        self.assertEqual([b - a for a, b in zip(times, times[1:])], [2.0] * 35)


class BuildSamplesTests(unittest.TestCase):
    def test_one_frame_call_per_time_point(self):
        trial = FakeTrial()
        times = sample_times(40.0, 110.0, 2.0)
        samples, failures = build_samples(times, lambda s: trial.frame('V01', s))
        self.assertEqual(trial.calls, [('V01', value) for value in times])
        self.assertEqual(len(samples), 36)
        self.assertEqual(failures, [])

    def test_failing_sample_is_recorded_once_and_not_replaced(self):
        trial = FakeTrial(times_to_fail=(42.0,))
        samples, failures = build_samples([40.0, 42.0, 44.0],
                                          lambda s: trial.frame('V01', s))
        self.assertEqual(len(samples), 2)
        self.assertEqual([row['time_seconds'] for row in samples], [40.0, 44.0])
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]['time_seconds'], 42.0)
        self.assertEqual(failures[0]['error'], 'ValueError')
        self.assertEqual([s for _, s in trial.calls], [40.0, 42.0, 44.0])


class TimelineContractTests(unittest.TestCase):
    def payload(self, times_to_fail=()):
        return build_timeline(FakeTrial(times_to_fail), 'V01', 40.0, 110.0, 2.0)

    def test_required_identifiers(self):
        payload = self.payload()
        self.assertEqual(payload['schema'], 'video-timeline/1')
        self.assertEqual(payload['video_id'], 'V01')
        self.assertEqual(payload['start_seconds'], 40.0)
        self.assertEqual(payload['end_seconds'], 110.0)
        self.assertEqual(payload['source_kind'], SOURCE_KIND)
        self.assertEqual(payload['source_kind'], 'REAL_VIDEO_UNREVIEWED')
        self.assertEqual(payload['source_video'], 'stub-recording.mp4')
        self.assertEqual([row['time_seconds'] for row in payload['samples']],
                         sample_times(40.0, 110.0, 2.0))

    def test_sample_fields_are_present(self):
        sample = self.payload()['samples'][0]
        for key in ('time_seconds', 'frame_key', 'image_url', 'observations', 'players'):
            self.assertIn(key, sample)
        self.assertEqual(sample['image_url'], '/frame?id=k40')
        self.assertEqual(sample['observations'][1]['status'], 'CANDIDATE')

    def test_candidates_are_not_promoted_to_facts(self):
        payload = self.payload()
        candidates = sum(1 for sample in payload['samples']
                         for row in sample['observations'] if row['status'] == 'CANDIDATE')
        self.assertEqual(candidates, 36)
        self.assertEqual(payload['summary']['observation_candidates'], 36)
        for sample in payload['samples']:
            self.assertIsNone(sample['observations'][0]['name'])
            self.assertEqual(sample['observations'][0]['status'], 'UNKNOWN')

    def test_unknown_seats_are_preserved(self):
        payload = self.payload()
        for sample in payload['samples']:
            self.assertEqual(len(sample['players']), 4)
            self.assertEqual([seat['id'] for seat in sample['players']],
                             ['P1', 'P2', 'P3', 'P4'])
            for seat in sample['players']:
                self.assertEqual(seat['identity_status'], 'UNKNOWN')
                self.assertEqual(seat['general_id'], '')
                self.assertIsNone(seat['hp'])
        self.assertEqual(payload['summary']['players_unknown'], 144)

    def test_no_hp_action_or_phase_fields_are_invented(self):
        forbidden = ('action', 'phase', 'plays', 'events', 'skill', 'damage')
        for sample in self.payload()['samples']:
            for key in forbidden:
                self.assertNotIn(key, sample)

    def test_failures_are_reported_not_hidden(self):
        payload = self.payload(times_to_fail=(42.0, 100.0))
        self.assertEqual(len(payload['samples']), 34)
        self.assertEqual(payload['expected_samples'], 36)
        self.assertEqual(payload['summary']['failures'], 2)
        self.assertEqual(payload['summary']['failed_times'], [42.0, 100.0])

    def test_model_api_calls_stay_zero(self):
        self.assertEqual(self.payload()['model_api_calls'], 0)


class VerifyTimelineTests(unittest.TestCase):
    def test_image_reference_must_resolve_inside_trial_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / '模拟日志' / '录像试用'
            output.mkdir(parents=True)
            payload = build_timeline(FakeTrial(), 'V01', 40.0, 44.0, 2.0)
            for sample in payload['samples']:
                (output / (sample['frame_key'] + '.jpg')).write_bytes(b'x')
            report = verify_timeline(payload, root=root)
            self.assertTrue(report['ok'], report['problems'])
            (output / 'k42.jpg').unlink()
            report = verify_timeline(payload, root=root)
            self.assertFalse(report['ok'])
            self.assertIn('missing image for 42.0', report['problems'])

    def test_unordered_or_duplicated_times_are_rejected(self):
        payload = build_timeline(FakeTrial(), 'V01', 40.0, 44.0, 2.0)
        payload['samples'][0], payload['samples'][1] = payload['samples'][1], payload['samples'][0]
        report = verify_timeline(payload, root=ROOT)
        self.assertFalse(report['ok'])
        self.assertIn('time_seconds not ascending', report['problems'])


class RealArtifactTests(unittest.TestCase):
    """Verifies the produced artifact as data. Counts only, never accuracy."""

    def setUp(self):
        if not TIMELINE_PATH.is_file():
            self.skipTest('timeline artifact not built yet: %s' % TIMELINE_PATH)
        self.payload = json.loads(TIMELINE_PATH.read_text(encoding='utf-8'))

    def test_artifact_matches_contract(self):
        payload = self.payload
        self.assertEqual(payload['schema'], 'video-timeline/1')
        self.assertEqual(payload['video_id'], 'V01')
        self.assertEqual((payload['start_seconds'], payload['end_seconds']), (40.0, 110.0))
        self.assertEqual([row['time_seconds'] for row in payload['samples']],
                         sample_times(40.0, 110.0, 2.0))

    def test_artifact_images_exist_and_seats_stay_unknown(self):
        payload = self.payload
        for sample in payload['samples']:
            key = sample['image_url'].split('=', 1)[1]
            self.assertTrue((ROOT / '模拟日志' / '录像试用' / (key + '.jpg')).is_file())
            self.assertEqual(len(sample['players']), 4)
            self.assertTrue(all(seat['identity_status'] == 'UNKNOWN'
                                for seat in sample['players']))

    def test_artifact_reports_its_own_failures(self):
        summary = self.payload['summary']
        self.assertEqual(summary['samples'] + summary['failures'], 36)
        self.assertEqual(len(self.payload['failures']), summary['failures'])


if __name__ == '__main__':
    unittest.main()
