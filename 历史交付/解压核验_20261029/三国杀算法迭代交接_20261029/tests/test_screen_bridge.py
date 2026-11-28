import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

from screen_bridge.recognition import recognize


class ScreenRecognitionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        rng = np.random.default_rng(17)
        self.template = rng.integers(0, 256, (12, 24), dtype=np.uint8)
        self.save('button.png', self.template)
        self.profile = {'reference_size': [120, 100], 'templates': [
            {'id': 'button', 'label_zh': '确定', 'role': 'button', 'file': 'button.png',
             'search_rect': [0, 0, 120, 100], 'threshold': .95, 'minimum_margin': .03}],
            'stages': [{'id': 'TEST', 'label_zh': '测试界面', 'requires': ['button']}]}

    def save(self, name, pixels):
        path = self.root / name
        path.write_bytes(cv2.imencode('.png', pixels)[1].tobytes())
        return path

    def observe(self, pixels):
        path = self.save('截图.png', pixels)
        profile = self.root / 'profile.json'
        profile.write_text(json.dumps(self.profile), encoding='utf-8')
        return recognize(path, profile)

    def test_moved_button_coordinates_are_observed_not_hardcoded(self):
        image = np.full((100, 120), 30, dtype=np.uint8)
        image[60:72, 70:94] = self.template
        report = self.observe(image)
        self.assertEqual(report['stage'], 'TEST')
        self.assertEqual(report['controls'][0]['center'], [82, 66])
        self.assertFalse(report['click_executed'])
        self.assertFalse(report['strategy_ready'])

    def test_blank_frame_returns_no_controls(self):
        report = self.observe(np.full((100, 120), 30, dtype=np.uint8))
        self.assertEqual(report['stage'], 'UNKNOWN')
        self.assertEqual(report['controls'], [])

    def test_wrong_window_shape_is_rejected(self):
        self.assertEqual(self.observe(np.zeros((200, 120), np.uint8))['stage'], 'UNKNOWN')

    def test_two_equal_matches_are_rejected(self):
        image = np.full((100, 120), 30, dtype=np.uint8)
        image[10:22, 10:34] = self.template
        image[60:72, 70:94] = self.template
        self.assertEqual(self.observe(image)['stage'], 'UNKNOWN')

    def test_incomplete_stage_is_not_accepted(self):
        self.profile['stages'][0]['requires'].append('missing_control')
        image = np.full((100, 120), 30, dtype=np.uint8)
        image[60:72, 70:94] = self.template
        self.assertEqual(self.observe(image)['stage'], 'UNKNOWN')

    def test_two_stage_matches_are_not_arbitrarily_selected(self):
        self.profile['stages'].append(dict(self.profile['stages'][0], id='OTHER'))
        image = np.full((100, 120), 30, dtype=np.uint8)
        image[60:72, 70:94] = self.template
        self.assertEqual(self.observe(image)['stage'], 'UNKNOWN')
