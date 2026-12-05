"""滚动条滑块识别、列表回顶 helper 与「今日已打完」toast 兜底单测（2026-12）。

不启动窗口、不连接游戏：滑块判定用合成帧复现 239-258 批次实测几何
（式神录预设列表/御魂页面板/战斗准备面板的 strip/track 三态），
toast 用 14-47-49 实拍文案与槽位，断言：
- _scrollbar_thumb_ratio：滑块在轨道上/中/下的比例判定与阈值余量，无滑块 None；
- _detect_scrollbar_thumb：两帧差分自适应定位滑块（无标定几何通用），
  御魂页布局下滑块条当选、行尾图标列/行块淘汰；
- _swipe_list_to_top 三层 fallback：标定滚动条拖滑块一步回顶 → 自适应定位
  （list_box）拖滑块到列表顶 → 文本判据连续两轮无变化（防滑动未生效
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


LIST_BOX = (0.40, 0.20, 0.70, 0.85)      # 行区：右缘 0.70（滑块带 = 0.705~0.855）
THUMB_STRIP = (0.714, 0.734)             # 御魂页面板实测滑块条（243-245 批次）
ICON_COL = (0.74, 0.79)                  # 行尾图标列（多段亮块，应在检测中被淘汰）


def _panel_frame(thumb_y0, thumb_y1, rows_shift=0.0):
    """合成「列表面板」两帧之一：暗底 + 行区内移动行块（亮度 120）+ 行尾三图标
    （0.03 高亮块 ×3，随 rows_shift 平移）+ 滑块条内亮滑块。行块/图标只画在
    list_box 内，滑块条在右缘带内——复现御魂页 243-245 实拍布局。"""
    frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
    rx0, rx1 = int(LIST_BOX[0] * 1920), int(0.68 * 1920)
    for i in range(4):   # 四行行块（高 0.12×1080=130px > 段高上限，且不在带内）
        ry = int((0.22 + i * 0.15 + rows_shift) * 1080)
        frame[ry:ry + int(0.12 * 1080), rx0:rx1] = (120, 120, 120)
    ix0, ix1 = int(ICON_COL[0] * 1920), int(ICON_COL[1] * 1920)
    for i in range(3):   # 三个行尾图标（0.03 高，带间隔 → 窗口内多段，淘汰）
        iy = int((0.26 + i * 0.17 + rows_shift) * 1080)
        frame[iy:iy + int(0.03 * 1080), ix0:ix1] = (200, 200, 200)
    tx0, tx1 = int(THUMB_STRIP[0] * 1920), int(THUMB_STRIP[1] * 1920)
    ty0, ty1 = int(thumb_y0 * 1080), int(thumb_y1 * 1080)
    frame[ty0:ty1, tx0:tx1] = (200, 200, 200)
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
class ScanRoundsConfigTest(unittest.TestCase):
    """全局「翻页上限」配置（2026-12 用户定版默认 15）：_scan_rounds 读取与钳位、
    helper 默认预算跟随配置（文本恒变化时不触 stale，翻满配置轮数）。"""

    def test_scan_rounds_read_and_clamp(self):
        t = _make_task(GoldYoukaiTask)
        self.assertEqual(t._scan_rounds(), 15)      # default_config 注入默认 15
        t.config["翻页上限"] = 7
        self.assertEqual(t._scan_rounds(), 7)
        t.config["翻页上限"] = 99
        self.assertEqual(t._scan_rounds(), 30)      # 钳上限
        t.config["翻页上限"] = 0
        self.assertEqual(t._scan_rounds(), 5)       # 钳下限
        t.config["翻页上限"] = "abc"
        self.assertEqual(t._scan_rounds(), 15)      # 非法回落

    def test_helper_default_follows_config(self):
        """未传 max_rounds 时预算读全局配置：文本每轮都变化（不触 stale）→
        翻满配置轮数后 False。"""
        t = _make_task(GoldYoukaiTask)
        t.config["翻页上限"] = 7
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        counter = iter(range(20))

        def pages():
            return ('p%d', next(counter))   # 每轮都变化

        self.assertFalse(t._swipe_list_to_top(0.59, 0.30, 0.74, page_texts=pages))
        self.assertEqual(len(swipes), 7)            # 翻满全局配置的 7 轮


@_requires_ok
class AutoScrollbarDetectTest(unittest.TestCase):
    """自适应滑块定位（2026-12 用户定版「其余列表通用滑块方式，不每页要截图」）：
    两帧差分在列表右缘带内找「双帧唯一紧凑亮段」的细条，行尾图标列/行块淘汰。"""

    def _detect(self, prev, cur, list_box=LIST_BOX):
        t = _make_task(GoldYoukaiTask)
        t.frame = cur
        return t._detect_scrollbar_thumb(list_box, prev)

    def test_soul_zone_geometry_finds_thumb(self):
        """御魂页实测布局（滑块 0.714-0.734，行尾图标列 0.74-0.79 干扰）：
        滑块中位 → 顶部，定位返回滑块条与滑动后滑块中心。"""
        prev = _panel_frame(0.30, 0.33, rows_shift=0.0)
        cur = _panel_frame(0.22, 0.25, rows_shift=0.04)
        hit = self._detect(prev, cur)
        self.assertIsNotNone(hit)
        sx0, sx1, cy = hit
        # 带左扩（跨骑）后窗口量化漂移 ~0.014：容差 0.02 仍覆盖真实窄滑块
        self.assertAlmostEqual((sx0 + sx1) / 2, sum(THUMB_STRIP) / 2, delta=0.02)
        self.assertAlmostEqual(cy, 0.235, delta=0.02)

    def test_row_icons_not_mistaken_for_thumb(self):
        """行尾图标列（三段亮块）双帧都多段 → 不得当选；选中的必须是滑块条。"""
        prev = _panel_frame(0.30, 0.33)
        cur = _panel_frame(0.44, 0.47, rows_shift=0.02)
        hit = self._detect(prev, cur)
        self.assertIsNotNone(hit)
        self.assertLess(hit[1], ICON_COL[0])   # strip 右缘在图标列左缘之前

    def test_no_thumb_band_returns_none(self):
        """带内只有移动行块（无滑块条）→ None（fail-open，调用方退回文本判据）。"""
        prev = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        cur = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        cur[int(0.3 * 1080):int(0.5 * 1080), int(0.72 * 1920):int(0.80 * 1920)] = 120
        self.assertIsNone(self._detect(prev, cur))

    def test_bad_frame_returns_none(self):
        """帧缺失/形状不一致 → None。"""
        cur = _panel_frame(0.22, 0.25)
        self.assertIsNone(self._detect(None, cur))
        t = _make_task(GoldYoukaiTask)
        t.frame = cur
        self.assertIsNone(t._detect_scrollbar_thumb(LIST_BOX, cur[:-1]))


@_requires_ok
class SwipeListToTopAutoModeTest(unittest.TestCase):
    """回顶三层 fallback：自适应定位拖滑块一步回顶；定位失败退文本 stale-2。"""

    def test_auto_drag_to_top_verified(self):
        """无标定几何：探测滑（0.4）→ 差分定位滑块 → 拖动（0.6）→ 滑块贴列表顶
        （中心 ≤ 列表顶+0.06）→ True。全程两手势，无逐屏滑动。"""
        t = _make_task(GoldYoukaiTask)
        states = iter([(0.30, 0.33, 0.0), (0.50, 0.53, 0.04), (0.22, 0.25, 0.0)])
        t.frame = _panel_frame(*next(states))
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(a[-1] if a else k.get('duration'))
            try:
                thumb = next(states)
                t.frame = _panel_frame(thumb[0], thumb[1], thumb[2])
            except StopIteration:
                pass

        t._swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX))
        self.assertEqual(gestures, [0.4, 0.6])   # 探测滑 1 次 + 拖滑块 1 次即到顶

    def test_auto_detect_fail_falls_back_to_text(self):
        """带内无滑块可定位 → 退回文本判据：auto 探测滑 1 次 + 循环 2 轮 stale-2。"""
        t = _make_task(GoldYoukaiTask)
        flat = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        t.frame = flat
        t.page_texts = lambda: ('a',)
        swipes = []
        t._swipe = lambda *a, **k: swipes.append(1)
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX,
                                             page_texts=t.page_texts, max_rounds=4))
        self.assertEqual(len(swipes), 3)   # 1 探测滑 + 2 轮文本兜底

    def test_drag_missed_thumb_falls_back_after_two_drags(self):
        """定位到滑块但拖不动（拖后帧不变）：拖 2 次（0.6）后退回文本 stale-2
        （循环 2 轮各 1 次滑动）。"""
        t = _make_task(GoldYoukaiTask)
        t.frame = _panel_frame(0.30, 0.33)   # 初始滑块中上
        t.page_texts = lambda: ('a',)
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(a[-1] if a else k.get('duration'))
            if len(gestures) == 1:
                # 探测滑生效：滑块滑到中低位（两帧差分有位移）；之后拖不动（帧不再变）
                t.frame = _panel_frame(0.50, 0.53, rows_shift=0.04)

        t._swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.55, 0.30, 0.74, list_box=LIST_BOX,
                                             page_texts=t.page_texts, max_rounds=4))
        self.assertEqual(gestures, [0.4, 0.6, 0.6, 0.4, 0.4])   # 探测 + 2 拖 + 2 兜底

    def test_static_decoration_not_detected(self):
        """静态装饰亮段（两帧零位移）不得当选——页面B/C/地域鬼王右缘带伪命中教训。"""
        t = _make_task(GoldYoukaiTask)
        f = _panel_frame(0.30, 0.33)          # 前后同帧：滑块也没动
        t.frame = f
        self.assertIsNone(t._detect_scrollbar_thumb(LIST_BOX, f))

    def test_riding_band_finds_hex_thumb(self):
        """跨骑带：六边形滑块紧贴/跨骑行区右缘（地域鬼王页 0.883-0.897 vs 右缘
        0.90，247-255 实拍）——带左扩 0.05 后命中；行区文字列（全高超限段）淘汰。"""
        t = _make_task(GoldYoukaiTask)
        box = (0.55, 0.22, 0.90, 0.84)        # 地域鬼王行区右缘 0.90

        def riding_frame(ty0, ty1):
            f = np.full((1080, 1920, 3), 30, dtype=np.uint8)
            f[int(0.24 * 1080):int(0.80 * 1080), int(0.55 * 1920):int(0.88 * 1920)] = 70
            f[int(ty0 * 1080):int(ty1 * 1080), int(0.883 * 1920):int(0.897 * 1920)] = 200
            return f

        t.frame = riding_frame(0.30, 0.33)
        hit = t._detect_scrollbar_thumb(box, riding_frame(0.50, 0.53))
        self.assertIsNotNone(hit)
        self.assertAlmostEqual((hit[0] + hit[1]) / 2, 0.890, delta=0.015)

    def test_edge_screen_narrow_window_finds_thumb(self):
        """贴屏窄窗：分组列滑块 0.982-0.995（list_box 右缘 0.98 贴屏）——0.01 窗
        让窄滑块占满窗口（p75 落到亮列），带内收 (右缘-0.05, 右缘+0.02)。"""
        t = _make_task(GoldYoukaiTask)
        box = (0.85, 0.10, 0.98, 0.90)

        def group_col_frame(ty0, ty1):
            # 分组列场景：滑块窄条 0.982-0.995 + 槽底微亮，行区文字在 0.86-0.93
            f = np.full((1080, 1920, 3), 30, dtype=np.uint8)
            f[int(0.15 * 1080):int(0.85 * 1080), int(0.86 * 1920):int(0.93 * 1920)] = 60
            f[int(ty0 * 1080):int(ty1 * 1080), int(0.982 * 1920):int(0.995 * 1920)] = 200
            return f

        t.frame = group_col_frame(0.55, 0.58)
        hit = t._detect_scrollbar_thumb(box, group_col_frame(0.30, 0.33))
        self.assertIsNotNone(hit)
        self.assertGreater((hit[0] + hit[1]) / 2, 0.975)

    def test_box_object_normalized_not_crash(self):
        """误传 ok Box 对象（绝对像素、无下标）→ 防御归一化为 tuple，不崩任务
        （审计 4a：self.B() 返回值传入 list_box 曾 TypeError）。"""
        t = _make_task(GoldYoukaiTask)

        class FakeBox(object):
            x = int(0.43 * 1920)
            y = int(0.16 * 1080)
            width = int(0.26 * 1920)
            height = int(0.74 * 1080)

        prev = _panel_frame(0.30, 0.33)
        t.frame = _panel_frame(0.50, 0.53, rows_shift=0.04)
        hit = t._detect_scrollbar_thumb(FakeBox(), prev)   # 不抛 TypeError
        self.assertIsNotNone(hit)
        self.assertAlmostEqual((hit[0] + hit[1]) / 2, sum(THUMB_STRIP) / 2, delta=0.02)

    def test_explicit_scrollbar_suppresses_auto(self):
        """scrollbar+list_box 双参且标定可读 → 自适应层不跑（无 0.4 探测滑）。"""
        t = _make_task(GoldYoukaiTask)
        geom = (0.806, 0.826, 0.15, 0.62)
        t.frame = _frame_with_thumb(geom[0], geom[1], 0.474, 0.510)
        gestures = []

        def on_swipe(*a, **k):
            gestures.append(a[-1] if a else k.get('duration'))
            t.frame = _frame_with_thumb(geom[0], geom[1], 0.157, 0.191)   # 拖后到顶

        t._swipe = on_swipe
        self.assertTrue(t._swipe_list_to_top(0.59, 0.30, 0.74, scrollbar=geom,
                                             list_box=(0.43, 0.16, 0.69, 0.90)))
        self.assertEqual(gestures, [0.6])   # 只拖标定滑块，无自适应探测滑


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
