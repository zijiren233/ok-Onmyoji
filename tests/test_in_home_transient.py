"""In_Home 瞬帧防护单测：连接后首帧灯笼假命中/庭院特征缺失不再误走阴阳寮 reset。

复现 01:24:08 实拍（困28 首启：底栏图标可见、灯笼偏位假命中+静态装饰未过阈 →
被当成视角偏位白绕一趟阴阳寮），断言：隔拍复测恢复正常位即按常规分支判主页、
不点阴阳寮；连续两帧仍偏位才走 reset；常规路径零复测开销。需 ok-script 框架
环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest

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
    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_team_hub import _make_fake


class _Box:
    """_find_home_features 命中框桩：分类器只读 name/x/y/width/height。"""

    def __init__(self, name, x, y, width=80, height=80, confidence=0.9):
        self.name = name
        self.x, self.y = x, y
        self.width, self.height = width, height
        self.confidence = confidence


class _Frame:
    shape = (1080, 1920, 3)


@_requires_ok
class InHomeTransientTest(unittest.TestCase):
    """底栏可见但庭院特征异常时的隔拍复测：瞬帧不绕阴阳寮，真偏位保留 reset。"""

    def _task(self, probe_frames):
        task = _make_fake(HomeNavMixin)
        task.frame = _Frame()
        task.texts = []
        # 底栏图标（B('bottom') 桩返回全帧 (0,0,1,1)，任意位置可命中）
        task.features = [(0.5, 0.9, 'Home_Store')]
        task.probes = [list(p) for p in probe_frames]   # 元组 → _Box 按需转
        task.probe_calls = 0
        task.reset_calls = []

        def _find_home_features():
            idx = min(task.probe_calls, len(task.probes) - 1)
            task.probe_calls += 1
            return [_Box(*b) for b in task.probes[idx]]

        task._find_home_features = _find_home_features
        task.reset = lambda: (task.reset_calls.append(1), True)[1]
        return task

    def test_transient_first_frame_skips_lodge_reset(self):
        """首帧灯笼偏位假命中 → 复测见静态装饰 → 直接判主页，不点阴阳寮。"""
        lantern_off = ('Fox_Home_Explore', 100, 100)   # 中心 (0.073, 0.130) 在标准位外
        deco = ('Fox_Home_Feature', 1100, 400)
        task = self._task([[lantern_off], [deco]])
        self.assertTrue(task.In_Home())
        self.assertEqual(task.reset_calls, [])
        self.assertEqual(task.probe_calls, 2)          # 触发过一次隔拍复测
        self.assertEqual(task.home_ui, 2)

    def test_persistent_off_position_still_resets(self):
        """连续两帧灯笼都在标准位外 = 真偏位，仍走 reset 恢复。"""
        lantern_off = ('Fox_Home_Explore', 100, 100)
        task = self._task([[lantern_off], [lantern_off]])
        self.assertTrue(task.In_Home())
        self.assertEqual(len(task.reset_calls), 1)

    def test_normal_path_no_extra_probe(self):
        """常规路径（静态装饰首帧即命中）：单帧判主页，零复测开销。"""
        task = self._task([[('Fox_Home_Feature', 1100, 400)]])
        self.assertTrue(task.In_Home())
        self.assertEqual(task.probe_calls, 1)
        self.assertEqual(task.reset_calls, [])
        self.assertEqual(task.home_ui, 2)

    def test_classic_town_with_dock_is_home(self):
        """经典庭院特征 + 底栏：常规主页判定，不触发复测。"""
        task = self._task([[('Home_Town', 600, 300)]])
        self.assertTrue(task.In_Home())
        self.assertEqual(task.home_ui, 1)
        self.assertEqual(task.probe_calls, 1)
        self.assertEqual(task.reset_calls, [])

    def test_no_features_with_dock_falls_to_reset(self):
        """两帧庭院特征全缺失 + 底栏在：复测仍无 → 落 elif home 分支走 reset。"""
        task = self._task([[]])
        self.assertTrue(task.In_Home())
        self.assertEqual(len(task.reset_calls), 1)
        self.assertEqual(task.probe_calls, 2)


if __name__ == '__main__':
    unittest.main()
