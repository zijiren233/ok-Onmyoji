"""滚动条滑块识别、列表回顶 helper 与「今日已打完」toast 兜底单测（2026-12）。

不启动窗口、不连接游戏：滑块判定用合成帧复现 239-258 批次实测几何
（式神录预设列表/御魂页面板/战斗准备面板的 strip/track 三态），
toast 用 14-47-49 实拍文案与槽位，断言：
- _scrollbar_thumb_ratio：滑块在轨道上/中/下的比例判定与阈值余量，无滑块 None；
- _swipe_list_to_top：滚动条验收模式、文本判据连续两轮无变化（防滑动未生效
  单轮误判到顶）、stop() 途中命中；
- auto_match toast 否决：命中专属措辞 → 快速失败置标记；未混入角标 Mixin 的
  任务（御魂等）自动跳过不误伤；
- 挑战次数口径：四任务描述锁定「超出上限游戏不允许进入，脚本会自动检测并停止」。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

OK_AVAILABLE = False
try:
    import ok
    OK_AVAILABLE = True
except ImportError:
    fallback = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                            "ok-Onmyoji", "data", "apps", "ok-Onmyoji", "working")
    if os.path.isdir(os.path.join(fallback, "ok")):
        sys.path.append(fallback)
    try:
        import ok  # noqa: F401
        OK_AVAILABLE = True
    except ImportError:
        pass

_requires_ok = unittest.skipUnless(OK_AVAILABLE, "需要 ok-script 框架（Windows 运行目录环境）")

if OK_AVAILABLE:
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.SekijiTask import SekijiTask
    from src.tasks.NianBeastTask import NianBeastTask

    from tests.test_team_entry_q1 import _make_task


def _frame_with_thumb(strip_x0, strip_x1, thumb_y0, thumb_y1):
    """合成帧：暗底面板 + strip 内亮滑块（thumb_y0-thumb_y1 归一化区间）。"""
    frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
    x0, x1 = int(strip_x0 * 1920), int(strip_x1 * 1920)
    y0, y1 = int(thumb_y0 * 1080), int(thumb_y1 * 1080)
    frame[y0:y1, x0:x1] = (200, 200, 200)
    return frame


@_requires_ok
class ScrollbarThumbRatioTest(unittest.TestCase):
    """滑块比例判定：合成帧复现三面板实测几何（审计量测 239-258 批次）。"""

    def _ratio(self, frame, geom):
        t = _make_task(GoldYoukaiTask)
        t.frame = frame
        return t._scrollbar_thumb_ratio(*geom)

    def test_shikigami_three_states(self):
        """式神录预设列表 strip(0.806,0.826) track(0.15,0.62)：上/中/下三态。"""
        geom = (0.806, 0.826, 0.15, 0.62)
        top = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.157, 0.191), geom)
        mid = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.474, 0.510), geom)
        bot = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.572, 0.595), geom)
        self.assertIsNotNone(top)
        self.assertLessEqual(top, 0.25)                 # at-top
        self.assertGreater(mid, 0.25)
        self.assertLess(mid, 0.80)                      # middle
        self.assertGreaterEqual(bot, 0.80)              # at-bottom

    def test_battle_prep_panel_three_states(self):
        """战斗准备面板 strip(0.534,0.560) track(0.36,0.85)（顶上静态挂饰在 track 外）。"""
        geom = (0.534, 0.560, 0.36, 0.85)
        top = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.370, 0.402), geom)
        bot = self._ratio(_frame_with_thumb(geom[0], geom[1], 0.807, 0.840), geom)
        self.assertLessEqual(top, 0.25)
        self.assertGreaterEqual(bot, 0.80)

    def test_no_thumb_returns_none(self):
        """轨道内无亮段 → None（fail-open，调用方退回文本判据）。"""
        geom = (0.806, 0.826, 0.15, 0.62)
        self.assertIsNone(self._ratio(np.full((1080, 1920, 3), 18, dtype=np.uint8), geom))

    def test_no_frame_returns_none(self):
        t = _make_task(GoldYoukaiTask)
        t.frame = None
        self.assertIsNone(t._scrollbar_thumb_ratio(0.806, 0.826, 0.15, 0.62))


@_requires_ok
class SwipeListToTopTest(unittest.TestCase):
    """回顶 helper：滚动条验收 / 文本判据 stale-2 / stop 途中命中。"""

    def _task(self):
        t = _make_task(GoldYoukaiTask)
        return t

    def test_scrollbar_mode_verified_top(self):
        """初始停在列表中部：第一步拖滑块到顶（0.6 慢拖）→ 复核 ≤0.25 → True。"""
        t = self._task()
        geom = (0.806, 0.826, 0.15, 0.62)
        states = iter([(0.474, 0.510), (0.157, 0.191)])
        t.frame = _frame_with_thumb(geom[0], geom[1], *next(states))
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(a[-1] if a else k.get('duration'))
            try:
                t.frame = _frame_with_thumb(geom[0], geom[1], *next(states))
            except StopIteration:
                pass

        t._swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, scrollbar=geom))
        self.assertEqual(len(gestures), 1)
        self.assertEqual(gestures[0], 0.6)   # 一步是拖动滑块（非逐屏滑动）

    def test_drag_fails_falls_back_to_swipes(self):
        """拖 2 次滑块仍不动（拖偏）：退回逐屏滑动，滑到顶后 True。"""
        t = self._task()
        geom = (0.806, 0.826, 0.15, 0.62)
        t.frame = _frame_with_thumb(geom[0], geom[1], 0.474, 0.510)   # 拖不动：帧恒中部
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(a[-1] if a else k.get('duration'))
            if len(gestures) > 2 and gestures[-1] == 0.4:
                # 逐屏滑动第三次生效：滑块到顶
                t.frame = _frame_with_thumb(geom[0], geom[1], 0.157, 0.191)

        t._swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, scrollbar=geom))
        self.assertEqual(gestures[:2], [0.6, 0.6])   # 先拖 2 次
        self.assertIn(0.4, gestures[2:])             # 之后退回逐屏滑动

    def test_text_mode_requires_two_stale_rounds(self):
        """文本判据：单轮无变化不算到顶（滑动未生效），连续两轮无变化才返回 True。"""
        t = self._task()
        pages = iter([('a',), ('a',), ('a',)])   # 三轮取文本：滑1→a、滑2→a（连续两轮无变化）
        t.page_texts = lambda: next(pages)
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, page_texts=t.page_texts,
                                             max_rounds=4))
        self.assertEqual(len(swipes), 2)         # 第二轮就判到顶（stale-2），不滑满预算

    def test_text_mode_single_stale_continues(self):
        """第一轮文本无变化但第二轮又变化（滑动迟滞生效）：不算到顶，继续滑。"""
        t = self._task()
        pages = iter([('a',), ('a',), ('b',), ('b',), ('b',)])
        t.page_texts = lambda: next(pages)
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, page_texts=t.page_texts,
                                             max_rounds=6))
        self.assertGreaterEqual(len(swipes), 3)  # 迟滞页被继续滑过，没有提前误判

    def test_stop_short_circuits(self):
        """stop() 命中（如途中扫到目标）→ 立即返回 True。"""
        t = self._task()
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        hits = iter([False, True])
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74,
                                             stop=lambda: next(hits), max_rounds=5))
        self.assertEqual(len(swipes), 2)


@_requires_ok
class AttemptsToastVetoTest(unittest.TestCase):
    """「今日已打完」toast 兜底（14-47-49 实拍）：auto_match 快速失败 + 御魂任务不误伤。"""

    def _gold_with_toast(self):
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.add_text(0.617, 0.869, '自动匹配')                       # 匹配按钮在位
        t.add_text(0.501, 0.331, '你还需要9小时12分钟才可以再次进入')  # 14-47-49 实拍
        return t

    def test_toast_veto_fast_fails_match(self):
        t = self._gold_with_toast()
        self.assertFalse(t.auto_match('金币妖怪', None, wait=30))
        self.assertTrue(t._attempts_exhausted)                     # 循环消费后按完成收工
        self.assertIn(('ocr', '自动匹配'), t.clicks)               # 已点过匹配才被 toast 拦下

    def test_no_toast_proceeds_to_banner_wait_fail(self):
        """无 toast（次数可用页面异常）→ 走既有横幅超时路径，不误否决。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t.BANNER_APPEAR_WAIT = 0.4   # 桩环境缩短横幅出现窗口（真实 time.time 忙等有界）
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.add_text(0.617, 0.869, '自动匹配')
        self.assertFalse(t.auto_match('金币妖怪', None, wait=0.3))
        self.assertFalse(getattr(t, '_attempts_exhausted', False))

    def test_soul_zones_without_mixin_unaffected(self):
        """御魂等未混入 YoukaiCardMixin 的任务：toast 检查自动跳过（getattr 守卫）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SoulZonesTask(stub, None)
        t.config = dict(t.default_config)
        self.assertIsNone(getattr(t, '_attempts_toast_veto', None))


@_requires_ok
class AttemptsWordingLockTest(unittest.TestCase):
    """挑战次数口径（用户实测定版）：超出上限=游戏不允许进入+脚本自动检测停止。"""

    def test_daily_cap_wording(self):
        for cls in (GoldYoukaiTask, ExperienceYoukaiTask, SekijiTask, NianBeastTask):
            t = _make_task(cls) if cls not in (SekijiTask, NianBeastTask) else None
            if t is None:
                stub = type('StubExecutor', (), {'scene': None})()
                t = cls(stub, None)
            desc = t.config_description['AttackNumber']
            self.assertIn('超出上限游戏不允许进入', desc, cls.__name__)
            self.assertIn('脚本会自动检测并停止', desc, cls.__name__)
            self.assertNotIn('超出无收益', desc, cls.__name__)


if __name__ == '__main__':
    unittest.main()
