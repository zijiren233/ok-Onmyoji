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
        self.assertIn("战斗-八岐大蛇", migrated["schedules"])
        self.assertNotIn("战斗-魂土", migrated["schedules"])
        self.assertEqual(migrated["list"], ["日常-战斗-个人、寮突破", "战斗-八岐大蛇"])
        # 改名映射里的旧名仍要能查到任务（运行时兼容），但不进规范名列表
        self.assertIs(TASK_MAP.get("战斗-魂土"), TASK_MAP.get("战斗-八岐大蛇"))
        self.assertNotIn("战斗-魂土", ALL_TASK_NAMES)
        for name in ALL_TASK_NAMES:
            self.assertIn(name, TASK_MAP)

    def test_packed_task_config_migration(self):
        from src.globals import _migrate_task_config

        # 伪装人类打包串 "开关,下限,上限" → 三个独立键
        data = {"Humanize": "0,15,40", "AttackNumber": 3}
        self.assertTrue(_migrate_task_config(data, "DuelTask.json"))
        self.assertEqual(data["Humanize Enable"], False)
        self.assertEqual(data["Humanize Min"], 15)
        self.assertEqual(data["Humanize Max"], 40)
        self.assertNotIn("Humanize", data)
        self.assertEqual(data["AttackNumber"], 3)

        # 序号换队方案整体下线：旧键（含同名不同型的 "组,队" 字符串）直接移除
        data = {"Preset Team": "2,3", "Preset Group": 2, "Lock Team Enable": True,
                "RealmRaid_Team": "", "Team Name": "一阵"}
        self.assertTrue(_migrate_task_config(data, "GoryouRealmTask.json"))
        self.assertNotIn("Preset Team", data)
        self.assertNotIn("Preset Group", data)
        self.assertNotIn("Lock Team Enable", data)
        self.assertNotIn("RealmRaid_Team", data)
        self.assertEqual(data["Team Name"], "一阵")

        # 超鬼王 6 段票数字符串 → 整数列表；活动爬塔的同名 int 键不动
        data = {"ApTickets": "1,2,3"}
        self.assertTrue(_migrate_task_config(data, "UberBossTask.json"))
        self.assertEqual(data["Ap Tickets"], [1, 2, 3, 0, 0, 0])
        self.assertNotIn("ApTickets", data)
        data = {"ApTickets": 7}
        self.assertFalse(_migrate_task_config(data, "GameEventsBattleTask.json"))
        self.assertEqual(data["ApTickets"], 7)

        # 幂等：无旧键的文件不动
        data = {"Humanize Enable": True, "Team Name": "一阵"}
        self.assertFalse(_migrate_task_config(data, "SoulZonesTask.json"))
        self.assertEqual(data, {"Humanize Enable": True, "Team Name": "一阵"})

    def test_humanize_gap_reads_typed_config(self):
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        t.config = {"Humanize Enable": True, "Humanize Min": 10, "Humanize Max": 25}
        self.assertEqual(t._humanize_gap_minutes(), (10, 25))
        t.config["Humanize Enable"] = False
        self.assertIsNone(t._humanize_gap_minutes())
        t.config["Humanize Enable"] = True
        t.config["Humanize Min"] = 30
        t.config["Humanize Max"] = 20          # 上下限颠倒时自动交换
        self.assertEqual(t._humanize_gap_minutes(), (20, 30))

    def test_preset_resolution_is_name_based(self):
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        t.config = {"Team Name": "  一阵 ", "Preset Enable": True}
        self.assertEqual(t._resolve_preset(), ("name", "一阵"))
        t.config["Team Name"] = ""
        self.assertIsNone(t._resolve_preset())
        self.assertFalse(hasattr(t, "_parse_preset"))   # 编号制解析已删除

    def test_preset_paths_are_split_by_scenario(self):
        """预设应用双路径契约：式神录御魂 API 在基类；战斗内弹窗换队 API 整体删除。"""
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        for method in ("_apply_preset_souls", "_shikigami_apply_souls", "_warn_preset_panel_pending"):
            self.assertTrue(callable(getattr(t, method, None)), f"缺少 {method}")
        for gone in ("switch_team_on_prep", "apply_preset_on_prep", "_preset_pending",
                     "switch_task_preset", "SwitchSoul_by_name", "switch_preset_team"):
            self.assertFalse(hasattr(t, gone), f"{gone} 应已删除")

        # 开关关闭或未填队伍名时不动作
        t.config = {"Preset Enable": True, "Team Name": ""}
        self.assertFalse(t._apply_preset_souls())
        t.config["Preset Enable"] = False
        t.config["Team Name"] = "一阵"
        self.assertFalse(t._apply_preset_souls())

    def test_preset_config_ownership_matches_scenario(self):
        """预设配置归属契约：面板类任务含分组键，式神录御魂类任务无分组键，不换队任务无预设键。"""
        from src.tasks.AreaBossTask import AreaBossTask
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.BondlingTask import BondlingTask
        from src.tasks.DuelTask import DuelTask
        from src.tasks.ExplorationTask import ExplorationTask
        from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
        from src.tasks.GameEventsBattleTask import GameEventsBattleTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.GoryouRealmTask import GoryouRealmTask
        from src.tasks.HeroTask import HeroTask
        from src.tasks.HuntTask import HuntTask
        from src.tasks.RealmRaidTask import RealmRaidTask
        from src.tasks.SecretTask import SecretTask
        from src.tasks.SoulZonesTask import SoulZonesTask
        from src.tasks.UberBossTask import UberBossTask
        from src.tasks.WantedQuestsTask import WantedQuestsTask

        def keys(t):
            return set(t.default_config)

        # 不换队的任务：不出现任何预设配置
        for cls in (ExplorationTask, WantedQuestsTask):
            t = cls(_stub_executor(), None)
            for key in ("Preset Enable", "Team Name", "Group Name"):
                self.assertNotIn(key, keys(t), f"{cls.__name__} 不应声明 {key}")

        # 页面「队伍预设」面板类（已接入）：开关 + 队伍名 + 分组名
        panel_tasks = (AreaBossTask, GoryouRealmTask, HeroTask, HuntTask,
                       AwakeTask, SoulZonesTask, RealmRaidTask, BondlingTask, ExploreRaidLoopTask)
        for cls in panel_tasks:
            t = cls(_stub_executor(), None)
            for key in ("Preset Enable", "Team Name", "Group Name"):
                self.assertIn(key, keys(t), f"{cls.__name__} 缺少 {key}")
                self.assertIn(key, t.config_description, f"{cls.__name__} 缺少 {key} 描述")

        # 面板未接入的 pending 任务：只保留开关供诚实告警，队伍名/分组名不上界面
        for cls in (UberBossTask,):
            t = cls(_stub_executor(), None)
            self.assertIn("Preset Enable", keys(t), f"{cls.__name__} 缺少 Preset Enable")
            for key in ("Team Name", "Group Name"):
                self.assertNotIn(key, keys(t), f"{cls.__name__} 未接入不应声明 {key}")
                self.assertNotIn(key, t.config_description, f"{cls.__name__} 未接入不应声明 {key} 描述")

        # 式神录御魂类：开关 + 队伍名，无分组名（式神录列表搜索不用分组过滤）
        souls_tasks = (DuelTask, SecretTask, GoldYoukaiTask)
        for cls in souls_tasks:
            t = cls(_stub_executor(), None)
            self.assertIn("Preset Enable", keys(t), f"{cls.__name__} 缺少 Preset Enable")
            self.assertIn("Team Name", keys(t), f"{cls.__name__} 缺少 Team Name")
            self.assertNotIn("Group Name", keys(t), f"{cls.__name__} 不应声明 Group Name")

        # 活动爬塔两段走专用队伍名（Relic/Instant Team），不声明通用 Team Name
        t = GameEventsBattleTask(_stub_executor(), None)
        self.assertIn("Preset Enable", keys(t))
        self.assertNotIn("Team Name", keys(t))
        self.assertNotIn("Group Name", keys(t))
        self.assertIn("Relic Team", keys(t))
        self.assertIn("Instant Team", keys(t))

    def test_findmode_declared_only_by_invite_tasks(self):
        """邀请好友的查找页签只由有邀请流程的任务声明。"""
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.ExplorationTask import ExplorationTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.GoryouRealmTask import GoryouRealmTask
        from src.tasks.HeroTask import HeroTask
        from src.tasks.HuntTask import HuntTask

        for cls in (GoldYoukaiTask, AwakeTask, ExplorationTask):
            t = cls(_stub_executor(), None)
            self.assertIn("FindMode", t.default_config, f"{cls.__name__} 缺少 FindMode")
        for cls in (GoryouRealmTask, HeroTask, HuntTask):
            t = cls(_stub_executor(), None)
            self.assertNotIn("FindMode", t.default_config,
                             f"{cls.__name__} 无邀请流程不应声明 FindMode")

    def test_bootstrap_ui_patch_entrypoints(self):
        import src.bootstrap  # noqa: F401
        from src.ui.diagnosis_patch import install_diagnosis_patch
        from src.ui.favorite_patch import install_favorite_patch
        from src.ui.flow_patch import install_flow_patch
        from src.ui.log_patch import install_log_patches
        from src.ui.profile_patch import install_profile_patch
        from src.ui.screenshot_patch import install_screenshot_retention_patch
        from src.ui.spinbox_patch import install_spinbox_patch

        for fn in (install_spinbox_patch, install_profile_patch, install_favorite_patch,
                   install_flow_patch, install_log_patches, install_diagnosis_patch,
                   install_screenshot_retention_patch):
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
