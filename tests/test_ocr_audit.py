"""截图 OCR 审计工具的缓存与阈值校验。"""

import os
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from tools.ocr_audit import _load_image, run_check


class OcrAuditTest(unittest.TestCase):
    def test_threshold_zero_is_preserved(self):
        image = np.zeros((12, 12, 3), dtype=np.uint8)
        corners = [[0, 0], [11, 0], [11, 11], [0, 11]]

        class Engine:
            @staticmethod
            def ocr(_crop):
                return [[(corners, ('目标', 0.01))]]

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'frame.png'
            self.assertTrue(cv2.imwrite(str(path), image))
            result = run_check({'image': path, 'expect': '目标', 'threshold': 0}, Engine())

        self.assertEqual(result['threshold'], 0)
        self.assertEqual(result['verdict'], 'PASS')

    def test_image_cache_refreshes_when_file_changes(self):
        first = np.zeros((12, 12, 3), dtype=np.uint8)
        second = np.full((12, 12, 3), 255, dtype=np.uint8)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'frame.png'
            self.assertTrue(cv2.imwrite(str(path), first))
            loaded = _load_image(path).copy()
            old_mtime = path.stat().st_mtime_ns
            self.assertTrue(cv2.imwrite(str(path), second))
            os.utime(path, ns=(old_mtime, old_mtime + 1_000_000))
            refreshed = _load_image(path)

        np.testing.assert_array_equal(loaded, first)
        np.testing.assert_array_equal(refreshed, second)

    def test_threshold_outside_unit_interval_is_rejected(self):
        image = np.zeros((12, 12, 3), dtype=np.uint8)

        class Engine:
            @staticmethod
            def ocr(_crop):
                return [[]]

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'frame.png'
            self.assertTrue(cv2.imwrite(str(path), image))
            with self.assertRaisesRegex(ValueError, '0 到 1'):
                run_check({'image': path, 'expect': '目标', 'threshold': 1.1}, Engine())


if __name__ == '__main__':
    unittest.main()
