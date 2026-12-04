"""select_hard_mode 困难选中态判定与防吞点击单测。

色占比判定（选中 ≈0.32 / 未选中 =0.000，203/204 双态实拍 ×三档分辨率）：
已选中跳过点击省一步；点击生效复验通过；点击被吞补点一次；补点仍不生效
按 False 结束（堵「静默打普通 28」缺口）。需 ok-script 框架环境运行：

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
    from src.tasks.ExplorationTask import ExplorationTask
    from tests.test_team_hub import FakePrimitives


@_requires_ok
class SelectHardModeTest(unittest.TestCase):
    """已选中跳过 / 点击生效 / 被吞补点 / 找不到页签 四分支。"""

    def _task(self, selected_after_click, with_tab=True):
        # 框架 Task.frame 只读 property：子类用普通类属性遮蔽（先例 test_stamina_gate）
        class FakeExplore(FakePrimitives, ExplorationTask):
            frame = None

        task = FakeExplore()
        task.hard_selected = False
        task.texts = [(0.07, 0.38, '困难')] if with_tab else []
        # 色占比桩：选中 0.32（实拍量级）/ 未选中 0.0
        task.calculate_color_percentage = lambda color, box: 0.32 if task.hard_selected else 0.0

        def _on_click(kind, key):
            if selected_after_click:
                task.hard_selected = True

        task.on_click = _on_click
        return task

    def test_already_selected_skips_click(self):
        """困难已选中：直接 True，零点击（省一步）。"""
        task = self._task(selected_after_click=False)
        task.hard_selected = True
        self.assertTrue(task.select_hard_mode())
        self.assertEqual([c for c in task.clicks if c[0] == 'ocr'], [])

    def test_click_lands_verifies_true(self):
        """未选中 → 点击生效 → 复验通过，单次点击不补点。"""
        task = self._task(selected_after_click=True)
        self.assertTrue(task.select_hard_mode())
        self.assertEqual(len([c for c in task.clicks if c[0] == 'ocr']), 1)

    def test_swallowed_click_reclicks_then_fails(self):
        """点击被吞（选中态不出现）→ 补点一次 → 仍不生效按 False 结束。"""
        task = self._task(selected_after_click=False)
        self.assertFalse(task.select_hard_mode())
        self.assertEqual(len([c for c in task.clicks if c[0] == 'ocr']), 2)

    def test_missing_tab_fails_without_click(self):
        """左栏读不到「困难」页签：False，零点击。"""
        task = self._task(selected_after_click=False, with_tab=False)
        self.assertFalse(task.select_hard_mode())
        self.assertEqual(task.clicks, [])


if __name__ == '__main__':
    unittest.main()
