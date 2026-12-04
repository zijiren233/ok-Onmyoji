"""加成开关轮询复核单测：开/关点击后 0.3s 采样色牌确认，消除双击翻转窗口。

回归背景：旧实现固定睡眠后单次复测，关闭动画 >0.5s 时过早判失败并立即重试
点击，把刚关掉的加成又打开。新实现轮询确认，重试点击只发生在完整轮询窗
仍无目标色之后。需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest
from types import SimpleNamespace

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
    from src.tasks.BaseBattleTask import BaseBattleTask
    from tests.test_team_hub import FakePrimitives


class BuffRecheckTest(unittest.TestCase):
    """开（黄牌轮询）/关（红牌轮询）/关闭总失败三场景。"""

    def _task(self, is_on, yellow_returns, red_returns):
        class FakeBuff(FakePrimitives, BaseBattleTask):
            frame = None
            green_rects = []

        task = FakeBuff()
        task.close_panel_calls = []
        task._open_buff_panel = lambda selected: [SimpleNamespace(name='经验增加50')]
        task._close_buff_panel = lambda selected: task.close_panel_calls.append(1) or True
        task._buff_state = lambda match: (is_on, 0.3, 0.0, 0.28, 0.32)
        task.yellow_q = list(yellow_returns)   # 开启路径逐次采样
        task.red_q = list(red_returns)

        def fake_calc(color, box):
            if color['r'] == (195, 255):
                return task.yellow_q.pop(0) if task.yellow_q else 0.0
            return task.red_q.pop(0) if task.red_q else 0.0

        task.calculate_color_percentage = fake_calc
        task.click_relative = lambda *a, **k: task.clicks.append(('knob', a[0]))
        return task

    def test_open_poll_confirms_on_late_activation(self):
        """开启：激活慢（前两采样未黄、第三次黄）→ 轮询接住，单次点击即成。"""
        task = self._task(is_on=False,
                          yellow_returns=[0.0, 0.0, 0.3],
                          red_returns=[0.4, 0.4, 0.1])
        self.assertTrue(task.open_buff(['经验增加50']))
        self.assertEqual(len([c for c in task.clicks if c[0] == 'knob']), 1)
        self.assertTrue(task._buffs_may_be_on)

    def test_close_poll_avoids_double_toggle(self):
        """关闭慢动画回归：前两采样未恢复红、第三次恢复 → 只点一次旋钮，
        不再出现旧实现的过早重试双击翻转。"""
        task = self._task(is_on=True,
                          yellow_returns=[],
                          red_returns=[0.0, 0.0, 0.3])
        self.assertTrue(task.open_buff(['经验增加50'], close=True))
        self.assertEqual(len([c for c in task.clicks if c[0] == 'knob']), 1)
        self.assertEqual(task.close_panel_calls, [1])

    def test_close_total_failure_is_honest(self):
        """两轮点击后红牌始终不恢复：snapshot 留证 + 返回 False（不假成功）。"""
        task = self._task(is_on=True,
                          yellow_returns=[],
                          red_returns=[0.0] * 12)
        self.assertFalse(task.open_buff(['经验增加50'], close=True))
        self.assertEqual(len([c for c in task.clicks if c[0] == 'knob']), 2)
        self.assertIn('加成关闭复核失败', task.snapshots)


if __name__ == '__main__':
    unittest.main()
