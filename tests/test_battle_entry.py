"""战斗入口单测：change_auto 胜利探针 + 探索进战确认合并循环。

- change_auto 每轮先探 Battle_Success：检测窗内战斗已打完（横幅顶掉底栏）时
  跳过 OCR 立即收工，不再白烧 5s 超时窗（速通队实拍反馈）。
- _explore_battle_once 的补点/进战确认两循环合并为 entry_confirmed 两次调用
  （同一模板、互补条件），0.2s 一帧、点击停顿 0.4s。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest
from unittest import mock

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
    import src.tasks.ExplorationTask as exploration_module
    from src.tasks.BaseBattleTask import BaseBattleTask
    from src.tasks.ExplorationTask import ExplorationTask
    from tests.test_team_hub import FakePrimitives


class _Box:
    def __init__(self, name='Exploration_Battle', x=800, y=500, width=60, height=60):
        self.name = name
        self.x, self.y = x, y
        self.width, self.height = width, height


class _Clock:
    """脚本时钟：每次 time() 返回当前值并 +step，替代真实 2s 等待窗。
    一步=一轮扫描（未建模真实 OCR/取帧每轮 ~10-50ms 延迟，2s 窗约 8-10 次
    find，与桩的 9 次吻合）；窗界边界用例见
    test_vanish_on_last_window_scan_single_click。"""

    def __init__(self, step=0.2, start=1000.0):
        self.now = start
        self.step = step

    def time(self):
        t = self.now
        self.now += self.step
        return t


@_requires_ok
class ChangeAutoVictoryTest(unittest.TestCase):
    """胜利探针：横幅在场即跳过 OCR 立即收工；正常路径不受影响。"""

    def _task(self, features, texts):
        # 框架 Task.frame 只读 property：子类用普通类属性遮蔽（先例 test_stamina_gate）；
        # green_rects 同理补类属性供 GreenNum 钳制逻辑取长度
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None
            green_rects = []

        task = FakeBattle()
        task.config = {"Green Enable": 0}   # GreenNum=0，跳过绿标分支
        task.features = list(features)
        task.texts = list(texts)
        # FakePrimitives 无 click；框架真 click 处理不了 FakeBox，换记录器并转发 on_click
        def _click(*a, **k):
            task.clicks.append(('click', getattr(a[0], 'name', '')))
            if task.on_click:
                task.on_click('click', a[0])

        task.click = _click
        return task

    def test_victory_during_window_skips_detection(self):
        """检测窗内战斗已打完（横幅在场）：立即 True，零点击零 OCR 依赖。"""
        task = self._task(features=[(0.3, 0.3, 'Battle_Success')], texts=[])
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [])

    def test_auto_on_confirmed_without_click(self):
        """底栏读到「自动」：确认已自动，True，无点击。"""
        task = self._task(features=[], texts=[(0.5, 0.92, '自动')])
        self.assertTrue(task.change_auto())
        self.assertEqual(task.clicks, [])

    def test_manual_mode_clicks_toggle(self):
        """底栏读到「手动」：点击切换（真实框架会再轮询确认，桩内单轮即返回）。"""
        task = self._task(features=[], texts=[(0.05, 0.92, '手动')])
        task.change_auto()
        self.assertIn(('click', '手动'), task.clicks)

    def test_manual_then_auto_multi_round_confirms(self):
        """多轮重试链：第一轮见「手动」点击切换，第二轮复验见「自动」确认 True。"""
        task = self._task(features=[], texts=[(0.05, 0.92, '手动')])

        def fake_wait_until(condition, **kw):
            r = condition()          # 桩只跑两轮：首轮切手动，次轮复验
            return r if r else condition()

        task.wait_until = fake_wait_until

        def _on_click(kind, key):
            task.texts = [(0.5, 0.92, '自动')]   # 点击生效 → 底栏翻转

        task.on_click = _on_click
        self.assertTrue(task.change_auto())
        self.assertIn(('click', '手动'), task.clicks)


@_requires_ok
class ExploreEntryConfirmTest(unittest.TestCase):
    """进战确认合并循环：首点生效单确认 / 超时补点再确认 / 双窗超时走快速失败。"""

    def _run(self, present_until):
        """present_until=前 N 次 find_feature 返回按钮在场（1 次是选目标，其后是确认窗扫描）。"""
        # 框架只读属性遮蔽：frame + _attack_total_text（战斗小结日志 f-string 引用）
        class FakeExplore(FakePrimitives, ExplorationTask):
            frame = None
            _attack_total_text = 'x1'

        task = FakeExplore()
        task.count = 1                       # Alone_battle 圈进战前置位；首场才检测自动
        task.config = {"BattleTime": 300}    # Find_finish(self.BattleTime) 参数求值需要
        task.trigger_count = 0
        task.ff_calls = 0
        task.find_finish_calls = []
        task.change_auto_calls = []

        def fake_find_feature(name, box=None, threshold=0, **kw):
            task.ff_calls += 1
            return [_Box()] if task.ff_calls <= present_until else []

        task.find_feature = fake_find_feature
        task.click = lambda *a, **k: task.clicks.append(('box', getattr(a[0], 'name', a[0])))
        task.change_auto = lambda: task.change_auto_calls.append(1)
        task.Find_finish = lambda bt: task.find_finish_calls.append(bt) or 1
        task._explore_block_reason = lambda **k: None

        clock = _Clock()
        with mock.patch.object(exploration_module, 'time', clock):
            task._explore_battle_once(0.3)
        return task

    def test_first_click_confirmed(self):
        """首点即生效（按钮首帧消失）：单次点击，检测自动后进 Find_finish。"""
        task = self._run(present_until=1)
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 1)
        self.assertEqual(task.change_auto_calls, [1])   # count==1 首场检测自动
        self.assertEqual(len(task.find_finish_calls), 1)
        self.assertEqual(task.count, 2)
        self.assertEqual(task._entry_fail_streak, 0)

    def test_reclick_then_confirmed(self):
        """首点未生效 → 补点一次 → 补点生效进战：共 2 次点击，不进快速失败。"""
        task = self._run(present_until=10)
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 2)
        self.assertEqual(len(task.find_finish_calls), 1)
        self.assertEqual(task._entry_fail_streak, 0)

    def test_vanish_on_last_window_scan_single_click(self):
        """窗1 末次扫描（第 10 次 find）才消失：仍判首点生效，单次点击（窗界锁死）。"""
        task = self._run(present_until=9)
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 1)
        self.assertEqual(len(task.find_finish_calls), 1)

    def test_both_windows_timeout_fast_fail(self):
        """两窗都超时（始终在场）：3 次点击（首点+补点+失败链刷新点），计数入账。"""
        task = self._run(present_until=999)
        self.assertEqual(len([c for c in task.clicks if c[0] == 'box']), 3)
        self.assertEqual(task._entry_fail_streak, 1)
        self.assertEqual(task.find_finish_calls, [])
        self.assertEqual(task.count, 1)


if __name__ == '__main__':
    unittest.main()
