import unittest

from decision_engine.deadline import WindowDeadline, DeadlineExpired
from screen_bridge.pipeline_contracts import Frame


class DeadlineTests(unittest.TestCase):
    def test_evidence_anchor_and_execution_reserve_boundaries(self):
        frame = Frame(session_id='s', frame_id='f', source='TEST', layout_version='l',
                      image_ref='test', width=10, height=10, capture_monotonic_ns=100)
        d = WindowDeadline.from_frame(frame, budget_ns=1000, execution_reserve_ns=200)
        self.assertEqual((d.first_seen_ns, d.planning_deadline_ns, d.deadline_ns), (100, 900, 1100))
        self.assertEqual(d.remaining_ns(899), 1)
        with self.assertRaises(DeadlineExpired):
            d.check(900)
        d.check(1099, planning=False)
        with self.assertRaises(DeadlineExpired):
            d.check(1100, planning=False)

    def test_video_pts_cannot_start_execution_deadline(self):
        f = Frame(session_id='s', frame_id='f', source='VIDEO', layout_version='l',
                  image_ref='test', width=10, height=10, pts_ns=100)
        with self.assertRaisesRegex(ValueError, 'VIDEO_PTS'):
            WindowDeadline.from_frame(f, execution_reserve_ns=200)

    def test_invalid_duration_reserve_and_clock(self):
        for end, reserve in ((0, 1), (10_000_000_001, 1), (100, 0), (100, 100), (100, -1)):
            with self.subTest(end=end, reserve=reserve), self.assertRaises(ValueError):
                WindowDeadline(first_seen_ns=0, deadline_ns=end, execution_reserve_ns=reserve)
        d = WindowDeadline(first_seen_ns=100, deadline_ns=200, execution_reserve_ns=10)
        for value in (99, 100.1, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                d.check(value)
