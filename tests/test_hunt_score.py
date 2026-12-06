import unittest
from importlib.util import find_spec

from tests._support import requires_ok
from tests.test_abyss_shadows import _ASSET_LIB, _ocr_replay_task, _set_vision_frame


@requires_ok
@unittest.skipUnless(_ASSET_LIB.is_dir() and find_spec('onnxocr'), '需要本地截图和应用 OCR')
class HuntScoreFrameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task = _ocr_replay_task()

    def test_battle_scores_and_other_screens(self):
        from src.tasks.hunt_score import read_hunt_score

        # 76 的零分旁有技能层数；275、276 的同款成绩栏分别覆盖正分和退战弹窗遮罩。
        frames = {'76': 0, '274': 0, '275': 3_083_419, '276': 40_127_132,
                  '73': None, '74': None, '75': None, '77': None, '78': None,
                  '211': None, '294': None, '295': None}
        for width in (1280, 1600, 1920, 2560):
            for frame, expected in frames.items():
                with self.subTest(width=width, frame=frame):
                    _set_vision_frame(self.task, frame, (width, width * 9 // 16))
                    self.assertEqual(read_hunt_score(self.task), expected)

    def test_obscured_digits_and_skill_counts_do_not_trigger_retreat(self):
        from src.tasks.hunt_score import read_hunt_score

        for number in ('76', '275'):
            with self.subTest(frame=number):
                _set_vision_frame(self.task, number)
                frame = self.task.executor.frame
                h, w = frame.shape[:2]
                # 遮住中间一位，保留标题、两侧的其他数位和技能图标。
                frame[round(h * 0.156):round(h * 0.217), round(w * 0.152):round(w * 0.173)] = 0
                self.assertIsNone(read_hunt_score(self.task))
