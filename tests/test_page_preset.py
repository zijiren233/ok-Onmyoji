"""页面级「队伍预设」面板换队收编契约：几何常量声明齐全、无任务覆写共享入口。

框架缺失时整模块跳过（与 test_smoke 同门径）。
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

OK_AVAILABLE = False
try:
    import ok  # noqa: F401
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


@_requires_ok
class PagePresetContractTest(unittest.TestCase):
    """switch_team_by_page_preset 收编进 BaseBattleTask：面板换队任务只声明
    _PRESET_* 几何常量（box 归一化合法），共享入口不得被覆写。"""

    def test_base_declares_shared_entry(self):
        from src.tasks.BaseBattleTask import BaseBattleTask
        self.assertIn("switch_team_by_page_preset", BaseBattleTask.__dict__,
                      "共享入口应在 BaseBattleTask 声明")
        self.assertIn("switch_team_by_page_panel", BaseBattleTask.__dict__)

    def test_preset_tasks_declare_geometry_and_never_override(self):
        from src import globals as g

        seen = []
        for name, cls in g.TASK_MAP.items():
            if getattr(cls, "_PRESET_ENTRY_BOX", None) is None:
                continue
            if cls in seen:
                continue
            seen.append(cls)
            with self.subTest(task=name):
                # 共享入口不得被任务覆写（几何差异全部走类常量表达）
                self.assertNotIn("switch_team_by_page_preset", cls.__dict__,
                                 f"{name} 覆写了共享入口，几何应改用 _PRESET_* 常量表达")
                # 面板四要素几何齐全且归一化合法
                for attr in ("_PRESET_ENTRY_BOX", "_PRESET_GROUP_BOX",
                             "_PRESET_NAME_BOX", "_PRESET_GO_BOX"):
                    box = getattr(cls, attr)
                    x0, y0, x1, y1 = box
                    self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1,
                                    (name, attr, box))


if __name__ == "__main__":
    unittest.main()
