# -*- coding: utf-8 -*-
"""突破任务「个人↔寮交替」编排的单测：阶段顺序（寮突破优先）、阶段间页签直切
（不绕主页）、直切失败的整套导航回退、收尾关页与交替守卫上限。
需要 ok-script 框架环境运行（缺失时整模块跳过）：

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

if OK_AVAILABLE:
    from src.tasks.RealmRaidTask import RealmRaidTask
    from tests.test_team_hub import FakePrimitives

    RYOU_TAB = (0.95, 0.6)
    PERSONAL_TAB = (0.955, 0.43)


def _fake(config=None, page_visible=True, tickets=20, ryou_attempts=6,
          ryou_done=True, pause_rounds=0):
    """突破任务桩：导航/读票/读次数/战斗全换桩并记账。
    pause_rounds=前 N 次个人战斗以「盘面打空且刷新冷却中」收尾（个人保持待打）。"""
    # frame=None 遮蔽任务的只读 frame 属性——FakePrimitives.__init__ 要给它赋值
    task = type('FakeTask', (FakePrimitives, RealmRaidTask), {'frame': None})()
    task.config = {
        "Tickets": 1, "Raid Level": 58, "RealmRaid": True, "RyouToppa": True,
        "Ryou First": False, "Preset Enable": False, "Team Name": "", "Group Name": "",
    }
    task.config.update(config or {})
    task.page_visible = page_visible
    task.tickets_now = tickets
    task.ryou_left = ryou_attempts
    task.ryou_done = ryou_done
    task.pause_rounds = pause_rounds
    task.navigations = []      # RealmRaid_page 调用次数（整套导航）
    task.battles = []          # 战斗阶段顺序 ['personal','ryou',...]
    task.homes = []            # Back_Home 调用
    task.tab_clicks = []       # 页签直切落点

    def realmraid_battle(max_attacks=None, tickets=None):
        task.battles.append('personal')
        if task.pause_rounds > 0:
            task.pause_rounds -= 1
            task.personal_wait_refresh = True   # 交给编排层读走并清零
        return True

    def ryoutoppa_battle():
        task.battles.append('ryou')
        if task.ryou_done:
            task.ryou_certainly_done = True     # 全破：寮阶段不再进入
        return True

    task.RealmRaid_page = lambda: task.navigations.append('raid') or True
    task._raid_page_visible = lambda: task.page_visible
    task._personal_tickets = lambda: task.tickets_now
    task._ryou_attempts = lambda: task.ryou_left
    task._daily_capped = lambda name: False
    task.realmraid_battle = realmraid_battle
    task.ryoutoppa_battle = ryoutoppa_battle
    task.Back_Home = lambda: task.homes.append(1)
    # 页签直切单独记账（其余相对坐标点击走基类桩）
    real_click = task.click_relative

    def click_relative(x, y, **kw):
        if (x, y) in (RYOU_TAB, PERSONAL_TAB):
            task.tab_clicks.append((x, y))
        return real_click(x, y, **kw)

    task.click_relative = click_relative
    # 真 __init__ 里的交替状态标志（跳过真构造后手动种上）
    task.personal_wait_refresh = False
    task.ryou_may_have_work = False
    task.ryou_detoured = False
    task.ryou_certainly_done = False
    return task


@_requires_ok
class RaidAlternationTest(unittest.TestCase):
    """个人↔寮编排：顺序、页签直切、回退、收尾。"""

    def test_default_order_direct_switch_single_home(self):
        """默认先个人后寮：个人打完不回主页、直接页签切到寮；全程只归主页一次。"""
        task = _fake()
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'ryou'])
        self.assertEqual(task.navigations, ['raid'])              # 只做一次整套导航
        self.assertEqual(task.homes, [1])                         # 收尾一次归主页
        self.assertEqual(task.tab_clicks, [RYOU_TAB])             # 阶段间一次直切

    def test_ryou_first_runs_ryou_before_personal(self):
        """《寮突破优先》：每轮先寮后个人；从主页进寮页走整套导航，随后直切个人页签。"""
        task = _fake(config={"Ryou First": True})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['ryou', 'personal'])
        self.assertEqual(task.navigations, ['raid'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB, PERSONAL_TAB])
        self.assertEqual(task.homes, [1])

    def test_direct_switch_falls_back_to_full_nav(self):
        """直切后确认不了页面（页可见性检查失败）：回退整套导航再切页签，不失败。"""
        task = _fake(page_visible=False)
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'ryou'])
        self.assertEqual(task.navigations, ['raid', 'raid'])      # 第二次走了整套导航
        self.assertEqual(task.tab_clicks, [RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_ryou_tab_verify_reads_attempts(self):
        """直切到寮页签必须读「击败次数」复核：读到了才就地开打。"""
        task = _fake(ryou_attempts=3)
        reads = []
        task._ryou_attempts = lambda: reads.append(1) or 3
        self.assertTrue(task._raid_alternation())
        self.assertGreaterEqual(len(reads), 1)                    # 直切后复核过
        self.assertEqual(task.battles, ['personal', 'ryou'])

    def test_tickets_short_skips_personal_still_visits_ryou(self):
        """票不足：个人阶段不开打，寮阶段照常（页签直切衔接），收尾归主页。"""
        task = _fake(tickets=0, config={"Tickets": 5})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['ryou'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_paused_personal_loops_back_via_tab(self):
        """盘面打空且刷新冷却：个人转寮消耗冷却后，下一轮直切回个人页签续打。"""
        task = _fake(pause_rounds=1)
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'ryou', 'personal'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB, PERSONAL_TAB])
        self.assertEqual(task.navigations, ['raid'])
        self.assertEqual(task.homes, [1])

    def test_ryou_zero_attempts_in_limited_window_skips(self):
        """限次时段寮次数为 0：本轮跳过寮（不换预设），个人等冷却时下轮再查寮恢复；
        阶段间依旧页签直切。"""
        task = _fake(ryou_attempts=0, pause_rounds=1)
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=True):
            self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal', 'personal'])  # 寮两次都跳过
        self.assertEqual(task.navigations, ['raid'])
        self.assertEqual(task.tab_clicks, [RYOU_TAB, PERSONAL_TAB, RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_only_personal_never_visits_ryou_tab(self):
        task = _fake(config={"RyouToppa": False})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['personal'])
        self.assertEqual(task.tab_clicks, [])
        self.assertEqual(task.homes, [1])

    def test_only_ryou_skips_personal(self):
        task = _fake(config={"RealmRaid": False})
        self.assertTrue(task._raid_alternation())
        self.assertEqual(task.battles, ['ryou'])
        self.assertEqual(task.navigations, ['raid'])              # 从主页整套进寮页
        self.assertEqual(task.tab_clicks, [RYOU_TAB])
        self.assertEqual(task.homes, [1])

    def test_guard_cap_ends_with_home(self):
        """交替守卫 5 轮打满：个人一直冷却、寮一直零次数——照旧收尾归主页，不死循环。"""
        task = _fake(ryou_attempts=0, pause_rounds=99)
        with mock.patch('src.tasks.RealmRaidTask._in_ryou_limited_window', return_value=True):
            self.assertTrue(task._raid_alternation())
        self.assertEqual(len(task.battles), 5)                    # 守卫上限
        self.assertEqual(task.battles, ['personal'] * 5)
        self.assertEqual(task.homes, [1])


if __name__ == "__main__":
    unittest.main()
