"""配置备份单元测试：任务/全局 bundle 构建导入与调度依赖校验。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 与 test_smoke 同口径：框架缺失时整模块优雅跳过（路径探测命中 working/ok 后再导入）
from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:

    from ok.util import config as ok_config
    from ok.util.file import read_json_file, write_json_file


@_requires_ok
class BackupTest(unittest.TestCase):
    """备份构建/导入：临时目录隔离，重点验证档案依赖校验。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_task_bundle_roundtrip(self):
        """任务级导出→导入：配置剥离运行时键、档案完整恢复。"""
        from src import config_backup as cb
        from src.task_profiles import ConfigProfiles
        folder = self._tmp.name
        write_json_file(os.path.join(folder, "DailyTask.json"),
                        {"次数": 5, "_enabled": False})
        ConfigProfiles("日常-签到", folder).save("档案A", {"次数": 3})
        bundle = cb.build_task_bundle("日常-签到", folder)
        self.assertIsNotNone(bundle)
        self.assertEqual(bundle["tasks"]["DailyTask"], {"次数": 5})   # _ 键被剥离
        self.assertEqual(bundle["profiles"]["日常-签到"]["档案A"], {"次数": 3})
        self.assertEqual(bundle["kind"], "task")

        folder2 = tempfile.mkdtemp()
        try:
            summary, problems = cb.import_task_bundle(bundle, "日常-签到", None, folder2)
            self.assertEqual(problems, [])
            self.assertEqual(read_json_file(os.path.join(folder2, "DailyTask.json")), {"次数": 5})
            restored = ConfigProfiles("日常-签到", folder2)
            self.assertIn("档案A", restored.list())
            self.assertEqual(restored.load("档案A"), {"次数": 3})
            self.assertTrue(any("配置" in s for s in summary))
        finally:
            import shutil
            shutil.rmtree(folder2, ignore_errors=True)

    def test_task_bundle_missing_task(self):
        from src import config_backup as cb
        self.assertIsNone(cb.build_task_bundle("不存在的任务", self._tmp.name))
        summary, problems = cb.import_task_bundle({"kind": "task", "task": "别的"}, "日常-签到",
                                                  None, self._tmp.name)
        self.assertIsNone(summary)
        self.assertTrue(problems)

    def test_file_restore_keeps_local_task_state(self):
        from src import config_backup as cb

        path = os.path.join(self._tmp.name, 'DailyTask.json')
        write_json_file(path, {'次数': 5})
        bundle = cb.build_task_bundle('日常-签到', self._tmp.name)
        bundle['tasks']['DailyTask']['_enabled'] = False
        for restore in (lambda: cb.import_bundle(bundle, self._tmp.name),
                        lambda: cb.import_task_bundle(bundle, '日常-签到', config_folder=self._tmp.name)):
            write_json_file(path, {'次数': 2, '_enabled': True, '新增设置': 4})
            restore()
            self.assertEqual(read_json_file(path), {'次数': 5, '_enabled': True, '新增设置': 4})

    def test_file_profiles_only_apply_user_settings(self):
        from src.task_profiles import ConfigProfiles

        profiles = ConfigProfiles('日常-签到', self._tmp.name)
        profiles.save('默认', {'_enabled': False})
        self.assertEqual(read_json_file(os.path.join(profiles.dir, '默认.json')), {})
        # 旧版档案可能含任务启停标志。读取、导出和应用时都应忽略该标志。
        write_json_file(os.path.join(profiles.dir, '旧档案.json'), {'_enabled': False, '自动领取': True})
        config = {'_enabled': True, '自动领取': False}
        self.assertEqual(profiles.apply('旧档案', config), (['自动领取'], []))
        self.assertEqual(config, {'_enabled': True, '自动领取': True})

    def test_global_import_reports_missing_profile(self):
        """全局导入后扫描调度行/批次项：引用的档案缺失要逐条报告。"""
        from src import batch_model as bm
        from src import config_backup as cb
        from src import scheduler_model as sm
        folder = self._tmp.name
        row_ok = {"id": "r1", "task": "日常-签到", "enabled": True, "cron": "0 8 * * *",
                  "priority": 20, "profile": "已有档案", "last_run": "", "next_run": "",
                  "last_status": "", "last_message": ""}
        row_missing = dict(row_ok, id="r2", task="战斗-八岐大蛇", profile="被删的档案")
        sm.save_schedule({"version": 2, "plans": [{"id": "p1", "name": "日常方案",
                                                   "rows": [row_ok, row_missing]}],
                          "active_id": "p1"})
        bm.save_batches({"version": 1, "batches": [
            {"id": "b1", "name": "批", "items": [{"task": "日常-签到", "profile": "没有的档案"}]}]})
        from src.task_profiles import ConfigProfiles
        ConfigProfiles("日常-签到", folder).save("已有档案", {"x": 1})

        bundle = cb.build_global_bundle(folder)
        # bundle 自身包含「已有档案」，schedule 引用它 → 不缺；「被删的档案」/「没有的档案」→ 报
        problems = cb.validate_schedule_dependencies(folder)
        self.assertEqual(len(problems), 2)
        self.assertIn("日常方案", problems[0])
        self.assertIn("被删的档案", problems[0])
        self.assertIn("批", problems[1])

        # 导入到全新目录后同样能扫出缺失（跨机迁移场景）；schedule/batch 必须落盘到目标目录
        folder2 = tempfile.mkdtemp()
        try:
            summary, problems2 = cb.import_bundle(bundle, folder2)
            self.assertEqual(len(problems2), 2)
            self.assertTrue(any("调度方案" in s for s in summary))
            self.assertTrue(os.path.exists(os.path.join(folder2, "schedule.json")),
                            "schedule.json 必须写入传入的 config_folder，而不是全局实例目录")
            self.assertTrue(os.path.exists(os.path.join(folder2, "batch.json")))
            # 导入把生效方案启用行排期从现在重算、清掉「运行中」残留
            fresh = sm.load_schedule(use_cache=False, config_folder=folder2)
            for plan in fresh["plans"]:
                for row in plan["rows"]:
                    self.assertNotEqual(row.get("last_status"), "running")
            active_rows = sm.plan_rows(fresh)
            for row in active_rows:
                if row.get("enabled"):
                    nxt = sm.parse_time(row.get("next_run", ""))
                    self.assertIsNotNone(nxt)
                    self.assertGreater(nxt, datetime.now() - timedelta(seconds=5))
            # 包内带上的档案已恢复，不再报缺
            restored = cb.validate_schedule_dependencies(folder2)
            self.assertEqual(len(restored), 2)
            self.assertNotIn("已有档案", "".join(restored))
        finally:
            import shutil
            shutil.rmtree(folder2, ignore_errors=True)

    def test_global_bundle_skips_absent_files(self):
        """本机没有 schedule/batch 文件时 bundle 不带这两个键，导入不动目标数据。"""
        from src import config_backup as cb
        bundle = cb.build_global_bundle(self._tmp.name)
        self.assertIsNone(bundle["schedule"])
        self.assertIsNone(bundle["batches"])
        summary, _problems = cb.import_bundle(bundle, self._tmp.name)
        self.assertFalse(any("调度方案" in s or "批次" in s for s in summary))


    def test_task_bundle_batch_profiles(self):
        """批次任务的"档案"= 批次：导出整批 items，导入按批次落地并报告悬空引用。"""
        from src import batch_model as bm
        from src import config_backup as cb
        from src.tasks.BatchRunnerTask import BatchRunnerTask
        folder = self._tmp.name
        bm.add_batch("日常批", items=[{"task": "日常-签到", "profile": "没有的档案"}])
        bm.add_batch("周末批", items=[{"task": "周常-秘闻竞速", "profile": ""}])
        bundle = cb.build_task_bundle("一键多任务", folder, task_cls=BatchRunnerTask)
        self.assertIsNotNone(bundle)
        profiles = bundle["profiles"]["一键多任务"]
        self.assertEqual(set(profiles), {"默认批次", "日常批", "周末批"})
        self.assertEqual(profiles["日常批"]["items"][0]["task"], "日常-签到")
        # 运行选择键（_batch_id/_batch）按框架约定是 "_" 运行时键，不进备份
        self.assertEqual(bundle["tasks"]["BatchRunnerTask"], {})

        # 导入到全新目录：批次按名落地（同名覆盖 items、其余新建）
        folder2 = tempfile.mkdtemp()
        try:
            summary, problems = cb.import_task_bundle(bundle, "一键多任务", None, folder2)
            data = bm.load_batches(use_cache=False, config_folder=folder2)
            names = {b["name"] for b in data["batches"]}
            self.assertIn("日常批", names)
            self.assertIn("周末批", names)
            self.assertEqual(bm.get_batch_by_name("日常批", data)["items"][0]["profile"],
                             "没有的档案")
            self.assertTrue(any("没有的档案" in p for p in problems))   # 悬空引用逐条报告
        finally:
            import shutil
            shutil.rmtree(folder2, ignore_errors=True)


    def test_task_bundle_relaxed_batch_name_roundtrip(self):
        """放宽后的批次名（含全角括号/空格，如「日常（上午）」）完整导出导入往返。"""
        from src import batch_model as bm
        from src import config_backup as cb
        from src.tasks.BatchRunnerTask import BatchRunnerTask
        folder = self._tmp.name
        bm.add_batch("日常（上午）", items=[{"task": "日常-签到", "profile": ""}])
        bundle = cb.build_task_bundle("一键多任务", folder, task_cls=BatchRunnerTask)
        self.assertIn("日常（上午）", bundle["profiles"]["一键多任务"])

        folder2 = tempfile.mkdtemp()
        try:
            summary, problems = cb.import_task_bundle(bundle, "一键多任务", None, folder2)
            data = bm.load_batches(use_cache=False, config_folder=folder2)
            restored = bm.get_batch_by_name("日常（上午）", data)
            self.assertIsNotNone(restored)
            self.assertEqual([i["task"] for i in restored["items"]], ["日常-签到"])
            self.assertEqual(problems, [])
        finally:
            import shutil
            shutil.rmtree(folder2, ignore_errors=True)

    def test_write_profiles_skips_invalid_entries(self):
        """_write_profiles 对坏条目（非对象 / items 含非对象元素）逐条跳过不断包。"""
        from src import batch_model as bm
        from src import config_backup as cb
        count = cb._write_profiles({"一键多任务": {
            "好批": {"items": [{"task": "日常-签到", "profile": ""}]},
            "坏条目": "not-a-dict",                       # 非对象档案 → 跳过
            "坏项批": {"items": ["not-a-dict"]},           # 批次项类型不合法 → save 抛 ValueError → 跳过
        }}, self._tmp.name)
        self.assertEqual(count, 1)
        self.assertIsNotNone(bm.get_batch_by_name("好批"))
        self.assertIsNone(bm.get_batch_by_name("坏条目"))
        self.assertIsNone(bm.get_batch_by_name("坏项批"))


if __name__ == "__main__":
    unittest.main()
