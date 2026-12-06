"""右上角红叉弹窗与活动入口入场收尾单测（归席补给透明弹窗实机复盘 15:05）。

断言：
- In_Home 右上红叉框放宽（x≥0.80、加 Cancel_Old）后能关归席补给 X——旧框 x≥0.85
  把 X（左缘 0.829）裁掉漏检，透明弹窗盖住庭院特征，永远判不在主页；
- Back_Home 起手先试红叉（透明弹窗页左上按钮点击被吞，只有红叉真正关页）；
- event_page 入场后有界交错收尾：长动画里领票弹窗晚到也能收掉并确认主界面，
  期限（ENTRY_SETTLE_SECONDS）到期按失败收不再空转。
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
    import src.tasks.GameEventsBattleTask as ge_module
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_in_home_transient import _Box, _Frame
    from tests.test_team_hub import FakePrimitives, _make_fake

    SUPPLY_X = (0.856, 0.197)      # 归席补给紫粉光 X 实测中心（左缘 0.829）
    WANTED_X = (0.949, 0.150)      # 悬赏封印关闭钮实测中心带 (0.927-0.971, 0.121-0.182)
    DOCK = (0.5, 0.9, 'Home_Store')   # B('bottom') 桩返回全帧，任意位可命中底栏


def _nav_task(dock=True):
    """HomeNavMixin 桩：红叉/庭院按 features 现值实时判定。"""
    task = _make_fake(HomeNavMixin)
    task.frame = _Frame()
    task.texts = []
    task.features = [DOCK] if dock else []
    task.infos = []
    task.log_info = lambda msg, **kw: task.infos.append(msg)
    return task


def _stub_home_probe(task, closed_flag):
    """_find_home_features 桩：弹窗未关（closed_flag False）时庭院不可见，关后可见。"""
    task._find_home_features = lambda: (
        [_Box('Fox_Home_Feature', 1100, 400)] if closed_flag[0] else [])


@_requires_ok
class InHomeCancelXTest(unittest.TestCase):
    """In_Home 右上红叉检查：放宽后的框罩住归席补给 X，悬赏封印 X 不回归。"""

    def test_supply_x_closed_then_home(self):
        """归席补给 X（中心 0.856，旧框 x≥0.85 裁掉左缘）→ 关掉后判在主页。"""
        task = _nav_task()
        task.features.append((SUPPLY_X[0], SUPPLY_X[1], 'Daily_New_Cancel'))
        closed = [False]
        _stub_home_probe(task, closed)

        def on_click(kind, key):
            if kind == 'feature' and key in ('Daily_New_Cancel', 'Cancel_Old'):
                task.features = [f for f in task.features if f[2] not in
                                 ('Daily_New_Cancel', 'Cancel_Old')]
                closed[0] = True
        task.on_click = on_click
        self.assertTrue(task.In_Home())
        self.assertIn(('feature', 'Daily_New_Cancel'), task.clicks)
        self.assertTrue(any('右上角红叉弹窗' in m for m in task.infos))

    def test_wanted_x_still_closed(self):
        """悬赏封印 X（旧位置 0.949,0.150）不回归：同样关掉后判在主页。"""
        task = _nav_task()
        task.features.append((WANTED_X[0], WANTED_X[1], 'Daily_New_Cancel'))
        closed = [False]
        _stub_home_probe(task, closed)

        def on_click(kind, key):
            if kind == 'feature' and key in ('Daily_New_Cancel', 'Cancel_Old'):
                task.features = [DOCK]
                closed[0] = True
        task.on_click = on_click
        self.assertTrue(task.In_Home())
        self.assertIn(('feature', 'Daily_New_Cancel'), task.clicks)

    def test_no_x_no_click_and_home(self):
        """无红叉：零特征点击，常规主页判定不受影响。"""
        task = _nav_task()
        closed = [True]
        _stub_home_probe(task, closed)
        self.assertTrue(task.In_Home())
        feature_clicks = [c for c in task.clicks if c[0] == 'feature']
        self.assertEqual(feature_clicks, [])


@_requires_ok
class BackHomeCancelXTest(unittest.TestCase):
    """Back_Home 与右上红叉：起手先试红叉；左上按钮被透明弹窗吞点击时红叉救场。"""

    def _back_home_task(self):
        task = _make_fake(HomeNavMixin)
        task.frame = _Frame()
        task.texts = []
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.infos.append(msg)
        task._stat_dict = {}
        task._bump = lambda key: None
        task.remember_frame = lambda: None
        return task

    def test_cancel_x_first_when_transparent_popup(self):
        """透明弹窗页起手：红叉关掉 → 直接判主页（主页按钮阶段不跑，吞点击的空转消失）。"""
        task = self._back_home_task()
        task.features = [(SUPPLY_X[0], SUPPLY_X[1], 'Daily_New_Cancel')]
        closed = [False]
        _stub_home_probe(task, closed)
        home_button_clicks = []
        x_clicks = []

        def on_click(kind, key):
            if kind == 'rel':
                x, y = key
                if x > 0.7 and y < 0.4:               # 红叉：关弹窗、庭院显现
                    x_clicks.append(key)
                    task.features = [DOCK]
                    closed[0] = True
                else:
                    home_button_clicks.append(key)    # 左上按钮：被弹窗吞，无效果
        task.on_click = on_click
        self.assertTrue(task.Back_Home())
        self.assertEqual(len(x_clicks), 1)
        self.assertEqual(home_button_clicks, [])      # 起手红叉已回主页，按钮阶段没跑

    def test_late_x_saved_after_home_button_swallowed(self):
        """红叉晚到（主页按钮两发被吞后）：In_Home 右上红叉检查收场，回主页成功。"""
        task = self._back_home_task()
        task.features = [(0.087, 0.056, 'Home_Button')]   # 透明弹窗下左上按钮模板照样命中
        closed = [False]
        _stub_home_probe(task, closed)
        swallows = {'n': 0}
        x_clicks = []

        def on_click(kind, key):
            if kind == 'rel':
                x, y = key
                if x > 0.7 and y < 0.4:
                    x_clicks.append(key)
                    task.features = [DOCK]
                    closed[0] = True
                elif x < 0.2:
                    swallows['n'] += 1
                    if swallows['n'] >= 2:            # 第二发吞点击后弹窗才渲染出红叉
                        task.features.append((SUPPLY_X[0], SUPPLY_X[1], 'Cancel_Old'))
        task.on_click = on_click
        self.assertTrue(task.Back_Home())
        self.assertEqual(swallows['n'], 2)             # 主页按钮两发都被弹窗吞掉
        self.assertEqual(len(x_clicks), 1)             # 红叉收场一次到位
        self.assertTrue(any('点击主页按钮' in m for m in task.infos))


@_requires_ok
class EventPageSettleLoopTest(unittest.TestCase):
    """event_page 入场有界交错收尾：长动画里领票弹窗晚到也收得住；期限到期快速失败。"""

    def _task(self):
        # GameEventsBattleTask 的 frame 是只读 property——影子子类用类属性 None 遮蔽
        task = type('FakeGE', (FakePrimitives, GameEventsBattleTask), {'frame': None})()
        task.frame = _Frame()
        task.texts = []
        task.features = [(0.708, 0.437, 'GameEvents_Entry')]   # 庭院蓝鸟入口（实测位）
        task.infos = []
        task.warnings = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        return task

    def test_late_claim_popup_still_settles(self):
        """转场动画长、领票弹窗第 2 轮收尾才出现：交错收尾收掉后确认主界面。"""
        task = self._task()
        task.on_click = lambda kind, key: (
            task.features.__setitem__(slice(None), [])   # 点击生效：入口图标消失=转场启动
            if kind == 'feature' else None)

        def noop_masks(*a, **k):
            pass
        dismiss_calls = {'n': 0}

        def dismiss(names=None):
            dismiss_calls['n'] += 1
            if dismiss_calls['n'] >= 2:                  # 弹窗晚到：第 2 轮后才见主界面
                task.add_text(0.20, 0.50, '罪狱试炼')     # EVENT_MAIN_BOX 左缘竖排卡名
        with mock.patch.object(ge_module, 'apply_feature_masks', noop_masks):
            task._dismiss_daily_entry_claim = dismiss
            self.assertTrue(task.event_page())
        self.assertGreaterEqual(dismiss_calls['n'], 2)
        self.assertIn('进入活动主界面', task.infos)

    def test_settle_deadline_fails_fast(self):
        """主界面一直不出现：期限（可注入）到期按失败收，不再无限空转。"""
        task = self._task()
        task.on_click = lambda kind, key: task.features.__setitem__(slice(None), [])
        task.ENTRY_SETTLE_SECONDS = 0

        def noop_masks(*a, **k):
            pass
        with mock.patch.object(ge_module, 'apply_feature_masks', noop_masks):
            task._dismiss_daily_entry_claim = lambda names=None: None
            self.assertFalse(task.event_page())
        self.assertTrue(any('点了活动入口但没等到活动主界面' in w for w in task.warnings))

    def test_supply_close_one_click_within_own_budget(self):
        """补给页 X 关闭走独立预算：命中即关（1 次点击），不动入场检测预算。"""
        task = self._task()
        task.add_text(0.25, 0.35, '归席补给')          # SUPPLY_TITLE_BOX (0.06,0.24,0.44,0.48) 内

        def on_click(kind, key):
            if kind == 'rel' and key[0] > 0.7 and key[1] < 0.4:   # SUPPLY_CLOSE_RECT 内
                task.remove_text('归席补给')
        task.on_click = on_click
        task._dismiss_daily_entry_claim()
        self.assertEqual(len([c for c in task.clicks if c[0] == 'rel']), 1)
        self.assertFalse(any('仍未关闭' in w for w in task.warnings))

    def test_supply_close_budget_exhaust_warns(self):
        """关闭预算（可注入）耗尽：不再点击、按警告收（调用方主界面确认兜底留证）。"""
        task = self._task()
        task.POPUP_SETTLE_SECONDS = 0
        task.add_text(0.25, 0.35, '归席补给')
        task._dismiss_daily_entry_claim()
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])
        self.assertTrue(any('归席补给页关闭预算内仍未关闭' in w for w in task.warnings))

    def test_anchor_scan_single_pass_all_three(self):
        """联合框单次 OCR 三锚点同时探测（罪狱试炼/获得奖励/归席补给一帧全命中）。"""
        task = self._task()
        task.add_text(0.20, 0.50, '罪狱试炼')
        task.add_text(0.499, 0.217, '获得奖励')
        task.add_text(0.25, 0.35, '归席补给')
        self.assertEqual(task._entry_anchor_names(), {'罪狱试炼', '获得奖励', '归席补给'})

    def test_single_pass_handles_both_popups_one_round(self):
        """获得奖励+归席补给同轮命中：一轮内点确认+关 X 各一次（不逐锚点轮询）。"""
        task = self._task()
        task.add_text(0.499, 0.217, '获得奖励')
        task.add_text(0.25, 0.35, '归席补给')

        def on_click(kind, key):
            if kind == 'rel':
                if key[0] < 0.7:                       # 弹窗内空白条确认
                    task.remove_text('获得奖励')
                else:                                  # 补给页右上 X
                    task.remove_text('归席补给')
        task.on_click = on_click
        task._dismiss_daily_entry_claim()
        rels = [c[1] for c in task.clicks if c[0] == 'rel']
        self.assertEqual(len([r for r in rels if r[0] < 0.7]), 1)   # 确认一次
        self.assertEqual(len([r for r in rels if r[0] > 0.7]), 1)   # 关 X 一次


if __name__ == '__main__':
    unittest.main()
