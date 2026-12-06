# -*- coding: utf-8 -*-
"""跨任务共享单源的单测：按日状态文件（DailyStateMixin）、「获得奖励」弹窗收口
（BaseOmjTask.dismiss_reward_scroll）、OCR 取首个整数（_first_int 认千分位）、寮神社排期卡
入口编排（HomeNavMixin.enter_lodge_schedule_card），以及各任务调用点改引单源后的回归。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import re
import sys
import tempfile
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
    from src.tasks.BaseOmjTask import BaseOmjTask
    from src.tasks.BondlingTask import BondlingTask
    from src.tasks.DailyTask import DailyTask
    from src.tasks.ExplorationTask import ExplorationTask
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.MailTask import MailTask
    from src.tasks.WantedQuestsTask import WantedQuestsTask
    from src.tasks.mixins.daily_state import DailyStateMixin
    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_team_hub import FakePrimitives, _make_fake

    REWARD_SCROLL_TAP = (0.2, 0.23)      # 基类缺省动作区 REWARD_SCROLL_TAP_RECT 中心
    SCROLL_TITLE = (0.499, 0.217, '获得奖励')     # 高卷轴型（邮件/狭间）：标题靠上
    PANEL_TITLE = (0.5, 0.345, '获得奖励')        # 矮面板型（悬赏/地域鬼王）：标题居中


def _fake_of(task_cls):
    """不链框架 Task.__init__ 的任务桩（FakePrimitives 在前，原语全走可编程桩）；类属性
    frame=None 遮蔽任务的只读 frame 属性——FakePrimitives.__init__ 要给它赋值。"""
    return type('Fake', (FakePrimitives, task_cls), {'frame': None})()


def _recording(task):
    task.warnings = []
    task.log_warning = lambda msg, **kw: task.warnings.append(msg)
    return task


def _taps(task):
    return [c for c in task.clicks if c[0] == 'rel']


@_requires_ok
class DailyStateTest(unittest.TestCase):
    """按日状态文件：同日同戳才有效、原子落盘、读盘宽容。"""

    DAY = '2030-01-05'

    def test_round_trip_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'nested', 'state.json')      # 子目录不存在：写盘时建
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY))
            data = {'names': ['甲寮'], 'count': 2}
            DailyStateMixin.save_day_state(path, data, self.DAY, version=1)
            self.assertEqual(data, {'names': ['甲寮'], 'count': 2})   # 不改调用方的 dict
            self.assertFalse(os.path.exists(path + '.tmp'))          # 原子写不留临时文件
            loaded = DailyStateMixin.load_day_state(path, self.DAY, version=1)
            self.assertEqual(loaded, {'names': ['甲寮'], 'count': 2, 'day': self.DAY, 'version': 1})
            self.assertIsNone(DailyStateMixin.load_day_state(path, '2030-01-06'))     # 隔日失效
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY, version=2))   # 戳不符（结构版本变了）
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY, version=1, kind='boss'))

    def test_unreadable_or_foreign_file_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'state.json')
            for content in ('{bad', '[1, 2]', '"text"', ''):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(content)
                self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY), content)
            DailyStateMixin.save_day_state(path, {'n': 1}, '2029-12-31')   # 别的日子的存档
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY))

    def test_unreadable_file_reads_as_empty(self):
        """文件被占用等读不了的情况：按没有存档处理，不抛。"""
        with mock.patch('src.tasks.mixins.daily_state.read_json_file', side_effect=OSError('被占用')):
            self.assertIsNone(DailyStateMixin.load_day_state(os.path.join('d', 'state.json'), self.DAY))

    def test_path_is_config_folder_file(self):
        self.assertTrue(DailyStateMixin.day_state_path('abyss_ledger.json').endswith('abyss_ledger.json'))

    def test_failed_write_leaves_no_tmp(self):
        """写盘中途失败（盘满/占用）：异常照抛给调用方记告警，半截临时文件不留。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'state.json')
            with mock.patch('src.tasks.mixins.daily_state.json.dump', side_effect=OSError('盘满')):
                with self.assertRaises(OSError):
                    DailyStateMixin.save_day_state(path, {'n': 1}, self.DAY)
            self.assertEqual(os.listdir(d), [])


@_requires_ok
class RewardScrollTest(unittest.TestCase):
    """「获得奖励」通用弹窗收口：公共框认两种标题位置、全词门控、点到消失为止。"""

    def _task(self, texts=()):
        task = _recording(_fake_of(BaseOmjTask))
        task.texts = list(texts)
        return task

    def test_absent_returns_none_without_click(self):
        task = self._task([])
        self.assertIsNone(task.dismiss_reward_scroll())
        self.assertEqual(task.clicks, [])

    def test_host_page_reward_text_does_not_open(self):
        """宿主页面上的「奖励」类文字（奖励页表头、领取确认弹窗）不算弹窗：全词门控。"""
        for text in ('奖励', '已领取', '或鬼王奖励', '获得'):
            task = self._task([(0.5, 0.3, text)])
            self.assertIsNone(task.dismiss_reward_scroll(), text)
            self.assertEqual(task.clicks, [])

    def test_both_title_positions_closed_by_one_tap(self):
        for title in (SCROLL_TITLE, PANEL_TITLE):
            task = self._task([title])
            task.on_click = lambda kind, key: setattr(task, 'texts', [])
            self.assertTrue(task.dismiss_reward_scroll(), title)
            self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)])

    def test_persists_retries_then_reports_false(self):
        task = self._task([PANEL_TITLE])
        self.assertFalse(task.dismiss_reward_scroll(attempts=3))
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)] * 3)
        self.assertEqual(len(task.warnings), 1)
        self.assertEqual(task.snapshots, ['获得奖励卷轴-未关'])
        task = self._task([SCROLL_TITLE])
        self.assertFalse(task.dismiss_reward_scroll(what="清扫奖励卷轴"))
        self.assertEqual(task.snapshots, ['清扫奖励卷轴-未关'])       # 留证标签跟随调用方

    def test_custom_tap_rect_and_wait(self):
        task = self._task([SCROLL_TITLE])
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        probes = []
        real_wait = task.wait_ocr

        def wait_ocr(box=None, match=None, time_out=0, **kw):
            probes.append((match.pattern, time_out))
            return real_wait(box=box, match=match, time_out=time_out, **kw)

        task.wait_ocr = wait_ocr
        self.assertTrue(task.dismiss_reward_scroll(time_out=1.5, tap_rect=(0.42, 0.57, 0.58, 0.63)))
        self.assertEqual(probes[0], ('获得奖励', 1.5))              # time_out>0：先等它弹出
        self.assertEqual(_taps(task), [('rel', (0.5, 0.6))])       # 弹窗内空白条（调用方自带）


@_requires_ok
class FirstIntTest(unittest.TestCase):
    """OCR 文本取首个整数：千分位逗号（半角/全角）先剥。"""

    def test_comma_thousands(self):
        first = BaseOmjTask._first_int
        self.assertEqual(first('3,083,419'), 3083419)
        self.assertEqual(first('1，234'), 1234)
        self.assertEqual(first('12/30'), 12)
        self.assertEqual(first('剩余 5'), 5)

    def test_missing_returns_default(self):
        first = BaseOmjTask._first_int
        self.assertIsNone(first(''))
        self.assertIsNone(first(None))
        self.assertEqual(first('无数字', 0), 0)


@_requires_ok
class LodgeScheduleCardTest(unittest.TestCase):
    """寮神社排期卡入口编排：排期板下移一屏再找（scroll_board）/ 不下移直接按找不到收。"""

    LODGE = (0.5, 0.917, 'YinYang_Lodge')
    SHRINE = (0.705, 0.91, 'YinYang_Shrine')
    CARD = (0.6, 0.688, '狭间暗域')      # 排期卡：卡片框内、寮首页宽框之外

    def _task(self, texts):
        task = _recording(_make_fake(HomeNavMixin))
        task.features = [self.LODGE, self.SHRINE]
        task.texts = list(texts)
        task.swiped = []
        task.swipe_relative = lambda x, y, to_x, to_y, duration=0, settle_time=0, **k: (
            task.swiped.append((x, y, to_x, to_y)), task._swipe(x, y, to_x, to_y, duration))[1]
        task.entered = []
        return task

    def test_scroll_board_finds_card_below_first_screen(self):
        """排期卡不在首屏：上滑一屏后再找，找到点入并复核目标页。"""
        task = self._task([])
        task.on_swipe = lambda: task.texts.append(self.CARD)
        self.assertTrue(task.enter_lodge_schedule_card(
            re.compile('狭间暗域'), (0.0, 0.42, 1.0, 0.95),
            lambda: task.entered.append(1) or True, scroll_board=True))
        self.assertEqual(task.swiped, [(0.5, 0.75, 0.5, 0.45)])      # 方向锁定：向上滑一屏
        self.assertEqual(task.entered, [1])
        self.assertLess(task.clicks.index(('feature', 'YinYang_Shrine')),
                        task.clicks.index(('ocr', '狭间暗域')))
        self.assertEqual(task.warnings, [])

    def test_without_scroll_board_missing_card_fails(self):
        """不要求下移的玩法（阴界之门）：首屏没有就直接按找不到收，不做上滑。"""
        task = self._task([])
        self.assertFalse(task.enter_lodge_schedule_card(
            re.compile('阴界之门'), (0.05, 0.5, 0.5, 0.72), lambda: True))
        self.assertEqual(task.swiped, [])
        self.assertEqual(len(task.warnings), 1)
        self.assertIn('阴界之门', task.warnings[0])


@_requires_ok
class CallSiteRegressionTest(unittest.TestCase):
    """各任务调用点改引单源后的行为回归。"""

    def test_gift_store_scroll_absent_means_direct_grant(self):
        task = _fake_of(DailyTask)
        task.texts = []
        task._claim_reward_scroll()
        self.assertEqual(task.clicks, [])
        task.texts = [SCROLL_TITLE]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        task._claim_reward_scroll()
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)])

    def test_mail_unclosable_scroll_fails_claim(self):
        """邮件：卷轴点了三次仍在 → 领取按失败收；领取后木牌消失（已领态）时正常走完。"""
        task = _recording(_fake_of(MailTask))
        task.features = [(0.1, 0.85, 'Email_Finish')]
        task.texts = [SCROLL_TITLE]
        self.assertFalse(task._claim_all())
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)] * 3)
        task = _fake_of(MailTask)
        task.features = [(0.1, 0.85, 'Email_Finish')]
        task.texts = []
        task.on_click = lambda kind, key: setattr(task, 'features', [])   # 领取后木牌消失
        self.assertTrue(task._claim_all())

    def test_wanted_claim_closes_reward_panel(self):
        task = _fake_of(WantedQuestsTask)
        task.texts = [(0.3, 0.56, '领取')]

        def on_click(kind, key):
            if kind == 'box' and key == '领取':
                task.remove_text('领取')                               # 该卡转已封印
                task.texts.append(PANEL_TITLE)
            elif kind == 'rel':
                task.remove_text('获得奖励')                           # 点空白 → 弹窗消失

        task.on_click = on_click
        self.assertTrue(task._claim_ready())
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)])

    def test_event_entry_claim_taps_inside_popup(self):
        """活动首进领票：卷轴在场时点弹窗内下方空白条；平日两处锚点都不在，零点击。"""
        task = _fake_of(GameEventsBattleTask)
        task.texts = [SCROLL_TITLE]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        task._dismiss_daily_entry_claim()
        self.assertEqual(task.clicks, [('rel', (0.5, 0.6))])
        task = _fake_of(GameEventsBattleTask)
        task._dismiss_daily_entry_claim()
        self.assertEqual(task.clicks, [])

    def test_sweep_popup_ladder_continues_on_scroll(self):
        task = _fake_of(ExplorationTask)
        task.texts = []
        self.assertFalse(task._dismiss_sweep_popups())         # 无弹窗：本轮没处理东西
        task.texts = [PANEL_TITLE]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        self.assertTrue(task._dismiss_sweep_popups())          # 处理过弹窗：调用方继续循环

    def test_bondling_buy_plate_scroll_marks_success(self):
        """契灵购盘：点购买后弹「获得奖励」=买到了（单源卷轴关掉 → 再点一次关购买框 →
        复核余量）；没弹卷轴=契忆不足，同样关购买框但按失败收。"""
        def make(on_click=None):
            task = _fake_of(BondlingTask)
            task.config = {"Bondling Mode": "低级盘子", "Buy Low Plate": True}
            task._plate_left = lambda: 2
            if on_click is not None:
                task.on_click = on_click
            return task

        def buy_then_scroll(task):
            def on_click(kind, key):
                if key == (0.5, 0.8):                    # 点「购买」→ 奖励卷轴出现
                    task.texts.append(SCROLL_TITLE)
                else:                                    # 点空白 → 卷轴关闭
                    task.remove_text('获得奖励')
            return on_click

        task = make()
        task.on_click = buy_then_scroll(task)
        task.texts = [(0.5, 0.2, '百物式盘')]            # 购买弹窗
        self.assertTrue(task._try_buy_plate())
        self.assertEqual(_taps(task), [('rel', (0.518, 0.041)),  # 顶部「+」
                                        ('rel', (0.5, 0.8)),     # 「购买」
                                        ('rel', REWARD_SCROLL_TAP),   # 关奖励卷轴（默认动作区）
                                        ('rel', (0.2, 0.23))])   # 再关购买框（同中心点）

        task = make()
        task.texts = [(0.5, 0.2, '百物式盘')]            # 点购买后没弹卷轴 = 契忆不足
        self.assertFalse(task._try_buy_plate())
        self.assertEqual(_taps(task), [('rel', (0.518, 0.041)),
                                        ('rel', (0.5, 0.8)),
                                        ('rel', (0.2, 0.23))])

    def test_bondling_battle_scroll_settles_via_left_blank(self):
        """结契战斗等待：结算屏不是通用版式，「获得奖励」卷轴在场=战斗已结算——
        用调用方自带动作区点左上空白（禁点屏幕中心，会弹物品详情）。"""
        task = _fake_of(BondlingTask)
        task.config = {"Continuous Catch": False, "BattleTime": 100}
        task.texts = [SCROLL_TITLE]
        task.on_click = lambda kind, key: task.remove_text('获得奖励')
        bumps = []
        task._bump = lambda key: bumps.append(key)
        task._dismiss_continue_screens = lambda **kw: None
        self.assertFalse(task._catch_battle_wait())            # 卷轴结算未知胜负，按未胜记账
        self.assertEqual(_taps(task), [('rel', (0.25, 0.25))])  # 调用方自带动作区的中心
        self.assertEqual(bumps, ['lose'])


if __name__ == "__main__":
    unittest.main()
