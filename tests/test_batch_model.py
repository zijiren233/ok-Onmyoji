"""一键多任务数据层单元测试：批次存取、顺序持久化与结构归一。"""
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 与 test_smoke 相同的框架引入兜底：unittest 按字母序收集，本模块可能先于 test_smoke
# 被导入，因此必须自带路径探测（默认安装位置的 working/ok）
try:
    import ok  # noqa: F401
except ImportError:
    _fallback = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                             "ok-Onmyoji", "data", "apps", "ok-Onmyoji", "working")
    if os.path.isdir(os.path.join(_fallback, "ok")):
        sys.path.append(_fallback)

from ok.util import config as ok_config  # noqa: E402


class BatchStoreTest(unittest.TestCase):
    """batch.json 存取：临时目录隔离，覆盖批次管理与项顺序语义。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_default_and_isolation(self):
        from src import batch_model as bm
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["name"], "默认批次")
        first = bm.add_batch("日常批", items=[{"task": "日常-签到", "profile": ""},
                                             {"task": "战斗-八岐大蛇", "profile": "魂土-1小时"}])
        self.assertEqual(len(bm.load_batches()["batches"]), 2)
        batch = bm.get_batch(first["id"])
        # 顺序即执行顺序：按添加顺序持久化
        self.assertEqual([i["task"] for i in batch["items"]], ["日常-签到", "战斗-八岐大蛇"])
        self.assertEqual(batch["items"][1]["profile"], "魂土-1小时")

    def test_set_items_reorders(self):
        """拖拽排序 = 整体替换项列表，新顺序落盘。"""
        from src import batch_model as bm
        batch = bm.add_batch("周末批", items=[{"task": "日常-签到"}, {"task": "周常-秘闻竞速"}])
        bm.set_items(batch["id"], [batch["items"][1], batch["items"][0]])
        items = bm.get_batch(batch["id"])["items"]
        self.assertEqual([i["task"] for i in items], ["周常-秘闻竞速", "日常-签到"])
        # 空任务项被清洗掉
        bm.set_items(batch["id"], items + [{"task": "  ", "profile": ""}])
        self.assertEqual(len(bm.get_batch(batch["id"])["items"]), 2)

    def test_copy_rename_delete(self):
        from src import batch_model as bm
        batch = bm.add_batch("原批", items=[{"task": "日常-签到", "profile": "", "last_run": "x"}])
        dup = bm.copy_batch(batch["id"], "副本")
        self.assertIsNotNone(dup)
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 3)              # 默认批次 + 原批 + 副本
        dup_batch = bm.get_batch(dup["id"], data)
        self.assertEqual([i["task"] for i in dup_batch["items"]], ["日常-签到"])
        self.assertNotIn("last_run", dup_batch["items"][0])    # 项结构只保留 task/profile
        self.assertNotEqual(dup["id"], batch["id"])
        bm.rename_batch(dup["id"], "改名")
        self.assertEqual(bm.get_batch(dup["id"])["name"], "改名")
        bm.delete_batch(batch["id"])
        self.assertEqual(len(bm.load_batches()["batches"]), 2)
        # 删光自动重建空默认批次
        for leftover in list(bm.load_batches()["batches"]):
            bm.delete_batch(leftover["id"])
        data = bm.load_batches()
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["name"], "默认批次")
        self.assertEqual(data["batches"][0]["items"], [])

    def test_get_batch_by_name_and_migration(self):
        """引擎按名取批次；旧任务名在读取时自动迁移。"""
        import json
        import os
        from src import batch_model as bm
        path = bm.batch_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"batches": [{"id": "bX", "name": "旧批",
                                    "items": [{"task": "战斗-魂土", "profile": ""}]}]}, f)
        batch = bm.get_batch_by_name("旧批")
        self.assertIsNotNone(batch)
        self.assertEqual(batch["items"][0]["task"], "战斗-八岐大蛇")   # 改名映射生效
        self.assertIsNone(bm.get_batch_by_name("不存在"))

    def test_corrupt_file_recovers(self):
        from src import batch_model as bm
        path = bm.batch_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{broken json")
        data = bm.load_batches(use_cache=False)
        self.assertEqual(len(data["batches"]), 1)
        self.assertEqual(data["batches"][0]["items"], [])


if __name__ == "__main__":
    unittest.main()
