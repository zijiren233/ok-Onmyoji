"""冒烟测试：验证注册表、基类拆分、验证包、流程图 DSL 与旧配置迁移的一致性。

不启动窗口、不截图、不连接游戏；需在 Windows 且已安装 ok-script 框架的环境运行
（框架缺失时自动跳过全部用例，不报收集错误）：

    python -m unittest discover tests

ok-script 框架不随仓库分发（运行目录才有），测试会尝试从默认安装位置引入。
"""
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 探测 ok 框架是否可用：不可用时整模块跳过，而不是抛未捕获 ImportError
# 导致 unittest 收集阶段直接失败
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

if OK_AVAILABLE:
    from src.config import config  # noqa: E402
else:
    config = None  # 框架缺失时 src.config（依赖 ok）也无法导入，占位避免收集期报错

_requires_ok = unittest.skipUnless(OK_AVAILABLE, "需要 ok-script 框架（Windows 运行目录环境）")


def _stub_executor():
    return type("StubExecutor", (), {"scene": None})()


@_requires_ok
class RegistrationTest(unittest.TestCase):
    """注册表中的每个条目都必须指向真实存在的模块与类，且均可构造。"""

    def test_onetime_tasks_resolvable_and_constructible(self):
        stub = _stub_executor()
        for module_name, class_name in config["onetime_tasks"]:
            with self.subTest(task=class_name):
                module = __import__(module_name, fromlist=[class_name])
                cls = getattr(module, class_name)
                inst = cls(stub, None)
                self.assertIsNotNone(inst)

    def test_trigger_tasks_resolvable_and_constructible(self):
        stub = _stub_executor()
        for module_name, class_name in config["trigger_tasks"]:
            with self.subTest(task=class_name):
                module = __import__(module_name, fromlist=[class_name])
                cls = getattr(module, class_name)
                inst = cls(stub, None)
                self.assertIsNotNone(inst)

    def test_custom_tabs_resolvable(self):
        for module_name, class_name in config["custom_tabs"]:
            with self.subTest(tab=class_name):
                module = __import__(module_name, fromlist=[class_name])
                self.assertTrue(hasattr(module, class_name),
                                f"{module_name} 中找不到类 {class_name}")

    def test_task_map_names_match_instances(self):
        from src.globals import ALL_TASK_NAMES, TASK_MAP

        stub = _stub_executor()
        for name in ALL_TASK_NAMES:
            with self.subTest(task=name):
                inst = TASK_MAP[name](stub, None)
                self.assertEqual(inst.name, name)


@_requires_ok
class ArchitectureTest(unittest.TestCase):
    """核心拆分后的继承结构与公共基类契约检查。"""

    def test_base_omj_task_mixins_mro(self):
        from src.tasks.BaseOmjTask import BaseOmjTask
        from src.tasks.mixins import HomeNavMixin, HumanizeMixin, SwipeBackendMixin

        for mixin in (HomeNavMixin, HumanizeMixin, SwipeBackendMixin):
            self.assertTrue(issubclass(BaseOmjTask, mixin))

    def test_dungeon_and_youkai_base_hierarchy(self):
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
        from src.tasks.BaseYoukaiTask import BaseYoukaiTask
        from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.SoulZonesTask import SoulZonesTask

        self.assertTrue(issubclass(AwakeTask, BaseTeamDungeonTask))
        self.assertTrue(issubclass(SoulZonesTask, BaseTeamDungeonTask))
        self.assertTrue(issubclass(GoldYoukaiTask, BaseYoukaiTask))
        self.assertTrue(issubclass(ExperienceYoukaiTask, BaseYoukaiTask))


@_requires_ok
class FlowchartTest(unittest.TestCase):
    """所有声明了 FLOW_CHART 的任务都必须能通过 DSL 归一化并完整渲染。"""

    def test_all_task_flowcharts_render(self):
        # 离屏平台渲染：不弹窗口、不依赖显示器；Qt 需在首次创建应用前设定
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from src.ui.flow_dsl import normalize
        from src.ui.flowchart import render_flow_png

        checked = 0
        with tempfile.TemporaryDirectory(prefix='omj_flow_test_') as tmp:
            for module_name, class_name in (config["onetime_tasks"]
                                            + config["trigger_tasks"]):
                module = __import__(module_name, fromlist=[class_name])
                cls = getattr(module, class_name)
                chart = vars(cls).get("FLOW_CHART")
                if chart is None:
                    continue
                with self.subTest(task=class_name):
                    nodes = normalize(chart)
                    self.assertGreater(len(nodes), 0)
                    ok, height = render_flow_png(
                        chart, os.path.join(tmp, f'{class_name}.png'),
                        readme=vars(cls).get("README") or '')
                    self.assertTrue(ok, f"{class_name} 流程图导出失败")
                    self.assertGreater(height, 0, f"{class_name} 渲染高度异常")
                    checked += 1
        self.assertGreater(checked, 0)


@_requires_ok
class MigrationAndBootstrapTest(unittest.TestCase):
    """旧配置迁移与启动装配入口验证。"""

    def test_legacy_task_name_migration(self):
        from src.globals import ALL_TASK_NAMES, TASK_MAP, migrate_legacy_task_names

        sample = {
            "schedules": {
                "日常-战斗-个人突破": {"enabled": True},
                "日常-逢魔之时": {"enabled": True},
                "战斗-魂土": {"enabled": False},
            },
            "list": ["日常-战斗-个人突破", "日常-逢魔之时", "战斗-魂土"],
        }
        migrated = migrate_legacy_task_names(sample)
        self.assertIn("日常-战斗-个人、寮突破", migrated["schedules"])
        self.assertNotIn("日常-战斗-个人突破", migrated["schedules"])
        self.assertNotIn("日常-逢魔之时", migrated["schedules"])
        self.assertEqual(migrated["list"], ["日常-战斗-个人、寮突破", "战斗-魂土"])
        for name in ALL_TASK_NAMES:
            self.assertIn(name, TASK_MAP)

    def test_bootstrap_ui_patch_entrypoints(self):
        import src.bootstrap  # noqa: F401
        from src.ui.favorite_patch import install_favorite_patch
        from src.ui.flow_patch import install_flow_patch
        from src.ui.log_patch import install_log_patches
        from src.ui.profile_patch import install_profile_patch
        from src.ui.screenshot_patch import install_screenshot_retention_patch

        for fn in (install_profile_patch, install_favorite_patch, install_flow_patch,
                   install_log_patches, install_screenshot_retention_patch):
            self.assertTrue(callable(fn))


@_requires_ok
class VerifyTasksTest(unittest.TestCase):
    """验证任务包与兼容层的一致性。"""

    def test_verify_package_and_compat_export_match(self):
        from src.tasks import VerifyTasks
        from src.tasks import verify

        self.assertEqual(VerifyTasks.VERIFY_CLASSES, verify.VERIFY_CLASSES)
        self.assertGreater(len(verify.VERIFY_CLASSES), 0)
        for cls in verify.VERIFY_CLASSES:
            self.assertIs(getattr(VerifyTasks, cls.__name__), cls)

    def test_verify_titles_unique(self):
        from src.tasks.verify import VERIFY_CLASSES
        names = [cls.__name__ for cls in VERIFY_CLASSES]
        self.assertEqual(len(names), len(set(names)),
                         "VERIFY_CLASSES 存在重复类名")


if __name__ == "__main__":
    unittest.main()
