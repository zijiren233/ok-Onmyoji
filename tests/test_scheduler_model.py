"""计划任务数据层单元测试：cron 解析/推算/描述与 schedule.json 存取（含同任务多行）。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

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

# 2026-12-03=周四、12-04=周五、12-11=周五、12-13=周日（isoweekday 4/5/5/7）


class CronTest(unittest.TestCase):

    def test_parse_and_validate(self):
        from src.scheduler_model import parse_cron, validate_cron
        for expr in ("0 8 * * *", "*/30 * * * *", "0 9 * * 1-5", "5 6 1,15 */2 *", "0 0 * * 0"):
            self.assertIsNone(validate_cron(expr), expr)
        for expr in ("60 8 * * *", "0 8 * *", "0 8 * * 9", "a b c d e", "*/0 * * * *"):
            self.assertIsNotNone(validate_cron(expr), expr)
        # 周日 0 与 7 等价
        self.assertEqual(parse_cron("0 0 * * 0"), parse_cron("0 0 * * 7"))

    def test_next_daily(self):
        from src.scheduler_model import cron_next
        self.assertEqual(cron_next("0 8 * * *", datetime(2026, 12, 3, 7, 30)),
                         datetime(2026, 12, 3, 8, 0))
        self.assertEqual(cron_next("0 8 * * *", datetime(2026, 12, 3, 9, 0)),
                         datetime(2026, 12, 4, 8, 0))
        # 严格晚于：恰好等于触发时刻 → 下一轮
        self.assertEqual(cron_next("0 8 * * *", datetime(2026, 12, 3, 8, 0)),
                         datetime(2026, 12, 4, 8, 0))

    def test_next_weekly(self):
        from src.scheduler_model import cron_next
        # 2026-12-03 周四 10:00：周五=12-04；周四 12:30 当天尚未过 → 就是今天
        self.assertEqual(cron_next("30 12 * * 5", datetime(2026, 12, 3, 10, 0)),
                         datetime(2026, 12, 4, 12, 30))
        self.assertEqual(cron_next("30 12 * * 4", datetime(2026, 12, 3, 10, 0)),
                         datetime(2026, 12, 3, 12, 30))
        self.assertEqual(cron_next("30 12 * * 4", datetime(2026, 12, 3, 13, 0)),
                         datetime(2026, 12, 10, 12, 30))

    def test_next_dom_dow_union(self):
        """POSIX 语义：「日」「周」同时受限取并集（任一命中即触发）。"""
        from src.scheduler_model import cron_next
        nxt = cron_next("0 8 13 * 5", datetime(2026, 12, 6, 0, 0))
        self.assertEqual(nxt, datetime(2026, 12, 11, 8, 0))     # 12-11 周五（早于 13 号）
        nxt = cron_next("0 8 13 * 5", datetime(2026, 12, 11, 9, 0))
        self.assertEqual(nxt, datetime(2026, 12, 13, 8, 0))     # 周五已过 → 13 号周日

    def test_next_step_minutes(self):
        from src.scheduler_model import cron_next
        self.assertEqual(cron_next("*/15 * * * *", datetime(2026, 12, 3, 8, 31)),
                         datetime(2026, 12, 3, 8, 45))

    def test_describe(self):
        from src.scheduler_model import cron_describe
        self.assertEqual(cron_describe("*/30 * * * *"), "每 30 分钟")
        self.assertEqual(cron_describe("0 * * * *"), "每小时第 0 分")
        self.assertEqual(cron_describe("30 8 * * *"), "每天 08:30")
        self.assertEqual(cron_describe("30 12 * * 1,5"), "每周周一、周五 12:30")
        self.assertEqual(cron_describe("0 9 1 * *"), "每月 1 日 09:00")
        self.assertEqual(cron_describe("30 8 1,15 * *"), "每月 1,15 日 08:30")
        # 日/周同时受限 → 无自然语言形态
        self.assertTrue(cron_describe("30 8 1,15 * 1,5").startswith("自定义"))

    def test_preview(self):
        from src.scheduler_model import cron_preview
        times = cron_preview("0 8 * * *", 3, datetime(2026, 12, 3, 9, 0))
        self.assertEqual(len(times), 3)
        self.assertEqual(times[0], datetime(2026, 12, 4, 8, 0))
        self.assertEqual(times[2], datetime(2026, 12, 6, 8, 0))


class ExpandTest(unittest.TestCase):
    """时间线展开：按天/按周、禁用行排除、高频截断与「每天固定」判定。"""

    def _rows(self):
        return [
            {"id": "a", "task": "任务A", "enabled": True, "cron": "0 8 * * *"},
            {"id": "b", "task": "任务B", "enabled": True, "cron": "0 12 * * 5"},
            {"id": "c", "task": "任务C", "enabled": False, "cron": "0 6 * * *"},
            {"id": "d", "task": "任务D", "enabled": True, "cron": "*/30 * * * *"},
        ]

    def test_expand_day(self):
        from src import scheduler_model as sm
        rows = self._rows()
        monday = datetime(2026, 12, 7).date()                     # 周一
        fires = sm.expand_day(rows, monday)
        # d 每天触发 48 次 + a 1 次；b 仅周五、c 禁用
        self.assertEqual(len(fires), 49)
        self.assertEqual(fires[0][0].hour, 0)                     # d 的首个触发在 00:00
        self.assertEqual(sum(1 for _dt, r in fires if r["id"] == "a"), 1)
        friday = datetime(2026, 12, 11).date()
        fri = sm.expand_day(rows, friday)
        self.assertEqual(len(fri), 50)                            # 48 + a + b
        self.assertTrue(any(dt.hour == 12 for dt, r in fri if r["id"] == "b"))

    def test_expand_day_truncates_high_frequency(self):
        from src import scheduler_model as sm
        fires = sm.expand_day(self._rows(), datetime(2026, 12, 7).date(), max_per_row=10)
        self.assertEqual(len(fires), 11)                          # d 截断为 10 + a

    def test_daily_rows(self):
        from src import scheduler_model as sm
        rows = self._rows()
        monday = datetime(2026, 12, 7).date()
        week = [monday + timedelta(days=i) for i in range(7)]
        self.assertEqual([r["id"] for r in sm.daily_rows(rows, week)], ["a", "d"])

    def test_week_expand(self):
        from src import scheduler_model as sm
        rows = self._rows()
        monday = datetime(2026, 12, 7).date()
        week = sm.expand_week(rows, monday)
        self.assertEqual(len(week), 7)
        friday = datetime(2026, 12, 11).date()
        self.assertEqual(len(week[friday]), 50)


class StoreTest(unittest.TestCase):
    """schedule.json 存取：临时目录隔离，含同任务多行（备注区分）语义。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def test_duplicate_task_rows(self):
        from src import scheduler_model as sm
        sm.add_row({"task": "战斗-八岐大蛇", "remark": "上午 1 小时",
                    "cron": "0 9 * * *", "enabled": True})
        sm.add_row({"task": "战斗-八岐大蛇", "remark": "下午 100 次",
                    "cron": "0 14 * * *", "enabled": True})
        rows = sm.load_schedule()["rows"]
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["remark"] for r in rows], ["上午 1 小时", "下午 100 次"])

    def test_update_and_delete(self):
        from src import scheduler_model as sm
        row = sm.add_row({"task": "日常-签到", "enabled": True})
        self.assertTrue(sm.update_row(row["id"], {"priority": 5, "last_status": "ok"}))
        rows = sm.load_schedule()["rows"]
        self.assertEqual(rows[0]["priority"], 5)
        self.assertEqual(rows[0]["last_status"], "ok")
        self.assertFalse(sm.update_row("missing", {"priority": 1}))
        sm.delete_row(row["id"])
        self.assertEqual(sm.load_schedule()["rows"], [])

    def test_run_now(self):
        from src import scheduler_model as sm
        sm.add_row({"task": "日常-签到", "enabled": True})
        sm.add_row({"task": "日常-式神委派", "enabled": False})
        sm.run_now()
        rows = sm.load_schedule()["rows"]
        self.assertNotEqual(rows[0]["next_run"], "")
        self.assertEqual(rows[1]["next_run"], "")   # 未启用行不被拨快


if __name__ == "__main__":
    unittest.main()
