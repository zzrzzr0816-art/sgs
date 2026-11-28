from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import cv2
import numpy as np

from screen_bridge.log_collector import LogCollector


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.image=self.root/'source.png'
        self.image.write_bytes(cv2.imencode('.png',np.zeros((300,200,3),np.uint8))[1].tobytes())
        self.collector=LogCollector(self.root/'session',live=False)

    def test_without_region_captures_evidence_but_never_ocr_random_game_text(self):
        with patch('screen_bridge.log_collector.recognize_regions') as ocr:
            result=self.collector.process_image(self.image)
        ocr.assert_not_called();self.assertEqual(result['issues'],['LOG_REGION_NOT_SET'])
        self.assertEqual(self.collector.journal.metrics()['records'],0)
        self.assertTrue(self.collector.state()['status']['read_only'])

    def test_real_ocr_contract_persists_rows_and_source_frames(self):
        self.collector.configure({'log_rect':[10,10,190,200],'roster':{'TOP':{'general_name':'吕布'}}})
        response={'game_log':{'text':'吕布受到1点伤害，体力值为3','lines':[{'text':'吕布受到1点伤害，体力值为3','words':[]}],
                              'engine':'WINDOWS_LOCAL_OCR','model_api_calls':0}}
        with patch('screen_bridge.log_collector.recognize_regions',return_value=response) as ocr:
            self.collector.process_image(self.image);self.collector.process_image(self.image)
        self.assertEqual(ocr.call_count,1);self.assertEqual(len(self.collector.journal.records),1)
        record=self.collector.journal.get('R0000001')
        self.assertEqual(record['state_after']['players']['TOP']['hp'],3)
        self.assertTrue((self.collector.assets/record['evidence']['screenshot'].split('/')[-1]).exists())
        self.assertFalse(record['automatic_play_enabled'])

    def test_geometry_change_does_not_reuse_old_rectangle(self):
        self.collector.process_image(self.image)
        self.collector.configure({'log_rect':[10,10,190,200]})
        larger=self.root/'larger.png'
        larger.write_bytes(cv2.imencode('.png',np.zeros((600,400,3),np.uint8))[1].tobytes())
        with self.assertRaisesRegex(ValueError,'窗口尺寸变化'):self.collector.process_image(larger)

    def test_region_outside_image_is_rejected_without_ocr(self):
        self.collector.configure({'log_rect':[10,10,400,600]})
        with patch('screen_bridge.log_collector.recognize_regions') as ocr:
            with self.assertRaisesRegex(ValueError,'超出画面'):self.collector.process_image(self.image)
        ocr.assert_not_called()
