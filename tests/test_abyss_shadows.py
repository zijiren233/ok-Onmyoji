# -*- coding: utf-8 -*-
"""狭间暗域任务单测：入口导航 / 选择页开闭态与代开 / 战报排程 / 四模式战斗收尾 /
可恢复接管。几何锚点均为真实帧 OCR 实测中心（真实引擎口径）。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

# 本地素材库（AGENTS.md 约定路径，可由 OK_ASSET_LIB 覆写）；缺失时依赖真实帧的用例整类跳过
_ASSET_LIB = Path(os.environ.get("OK_ASSET_LIB") or Path.home() / ".zcode/assets/ok-Onmyoji")


def _asset_frame(num):
    """读素材库里序号 num 的干净原图（`<num>_..._orig.png`，BGR）。"""
    import cv2
    import numpy as np
    paths = list(_ASSET_LIB.glob(f'{num}_*_orig.png'))
    if len(paths) != 1:
        raise AssertionError(f'素材 {num} 应有一张原图，找到 {len(paths)} 张')
    image = cv2.imdecode(np.fromfile(paths[0], dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise AssertionError(f'无法解码素材 {num}，请检查 Git LFS 图片是否已下载')
    return image


def _vision_task(**executor_options):
    executor = SimpleNamespace(scene=None, device_manager=SimpleNamespace(supported_ratio=None),
                               **executor_options)
    task = AbyssShadowsTask(executor, None)
    task._coop_gate = lambda: None
    return task


def _set_vision_frame(task, frame_id, size=None):
    import cv2

    image = _asset_frame(frame_id)
    native_size = image.shape[1::-1]
    if size and size != native_size:
        image = cv2.resize(image, size, interpolation=cv2.INTER_CUBIC)
    width, height = image.shape[1::-1]
    task.executor.method = SimpleNamespace(width=width, height=height)
    task.executor.frame = image


if OK_AVAILABLE:
    from src.tasks.abyss_ledger import AbyssLedger
    from src.tasks.AbyssShadowsTask import AbyssShadowsTask
    from tests.test_team_hub import FakeFrame, FakePrimitives

# 实测锚点（素材库帧归一化中心）
LODGE = (0.5, 0.917, 'YinYang_Lodge')            # 底栏阴阳寮（真模板由 features 桩表达）
CARD = (0.598, 0.688, '狭间暗域')                 # 神社排期卡标题
SELECT_TITLE = (0.168, 0.05, '狭间暗域')          # 选择页标题
OPEN_BTN = (0.911, 0.874, '开启')                 # 未开启态菱形钮
DIFF_OK = (0.588, 0.608, '确定')                  # 开启确认弹窗（POPUP_OK_BOX）
TAG = (0.330, 0.242, '精英')                      # 怪物页类型签
GO_BTN = (0.906, 0.875, '前往')                   # 怪物页菱形前往
CHALLENGE_BTN = (0.904, 0.874, '挑战')            # 怪物页菱形挑战（就近怪/走图后）
CONFIRM = (0.588, 0.608, '确定')                  # 退出确认弹窗
EXIT_CENTER = (0.030, 0.049)                      # BATTLE_EXIT_RECT 中心
SCORE_NUM = (0.162, 0.186, '5000000')             # 战斗内当前成绩 500 万
BATTLE_HP = (0.5, 0.044, '29532328/33600000')
SETTLE_TXT = (0.361, 0.557, '本次伤害')            # 结算锚
DAMAGE_NUM = (0.508, 0.657, '64363257')           # 结算伤害数字
TIP = (0.5, 0.961, '点击屏幕继续')
CONTINUE_CENTER = (0.8, 0.87)                     # CONTINUE_TAP_RECT 中心


_PROTO = None


def _default_config():
    """从真实例（StubExecutor 桩，同 test_task_registry 口径）取 default_config，
    保证测试与任务声明的默认值单源。"""
    global _PROTO
    if _PROTO is None:
        stub = type('StubExecutor', (), {'scene': None})()
        _PROTO = AbyssShadowsTask(stub, None)
    return dict(_PROTO.default_config)


def _fake_task():
    class FakeAbyss(FakePrimitives, AbyssShadowsTask):
        frame = None

    task = FakeAbyss()
    task.frame = FakeFrame()
    task._enabled = True
    task.config = _default_config()
    # FakeAbyss 不链 Task.__init__：任务在 __init__ 声明的实例态在此补齐
    task._type_exhausted = set()
    task._ledger = AbyssLedger()
    task._fought_run = set()
    task._reopen = False
    task._finish = False
    task._deadline = None
    task._tier_scale_live = None
    task._regions = list(task.BOOK_POINTS)
    task._report_region_selected = lambda region: True
    task._ghost_g = {}
    task._ghost_miss = {}
    task._ledger_save = lambda: None      # 单测不落盘（主循环用例另有计数桩）
    task._humanize_reset = lambda: None
    task.log_summary = lambda *a, **k: None
    task._back_home_after_task = lambda: task.clicks.append(('nav', 'back_home'))
    task.in_home_and_back = lambda: task.clicks.append(('nav', 'home'))
    return task


@contextmanager
def _window_clock(task):
    """click_entry_confirm 的确认窗按 BaseBattleTask 模块里的 time.time() 计时：换成假时钟，
    并让桩的 sleep 推进它——窗耗尽/补点路径不必空转真实秒数。"""
    import src.tasks.BaseBattleTask as bbt
    real_time, real_sleep = bbt.time, task.sleep

    class Clock:
        t = 1000.0

        @staticmethod
        def time():
            return Clock.t

    def sleep(seconds):
        Clock.t += seconds

    bbt.time, task.sleep = Clock, sleep
    try:
        yield Clock
    finally:
        bbt.time, task.sleep = real_time, real_sleep


def _icon_center(region):
    """战报左列该区头像盘搜索框的中心（归一化）。"""
    x0, y0, x1, y1 = AbyssShadowsTask.REGION_ICON_BOXES[region]
    return (x0 + x1) / 2, (y0 + y1) / 2


@_requires_ok
class RegionStateTest(unittest.TestCase):
    """战报左列条目状态：红蛋/「封」两模板=该区已全部打完；头像原样与识别不出一律 None。"""

    def test_egg_and_sealed_mean_cleared(self):
        task = _fake_task()
        for name, want in (('Abyss_Red_Egg', 'egg'), ('Abyss_Region_Sealed', 'sealed')):
            task.features = [(*_icon_center('白藏主暗域'), name)]
            self.assertEqual(task.region_state('白藏主暗域'), want)

    def test_unfinished_or_unknown_is_none(self):
        task = _fake_task()
        self.assertIsNone(task.region_state('孔雀暗域'))       # 头像原样：两模板都不中
        task.features = [(*_icon_center('白藏主暗域'), 'Abyss_Red_Egg')]
        self.assertIsNone(task.region_state('孔雀暗域'))       # 别区的蛋不算本区
        task.features = [(0.5, 0.5, 'Abyss_Red_Egg')]
        self.assertIsNone(task.region_state('孔雀暗域'))       # 搜索框外的命中不算
        self.assertIsNone(task.region_state('未知暗域'))

    def test_search_uses_task_templates_box_and_threshold(self):
        """红蛋与封印只在指定分区的头像范围内匹配。"""
        task = _fake_task()
        seen = []

        def find_one(name, box=None, threshold=0, **kw):
            seen.append((name, box, threshold))
            return None

        task.find_one = find_one
        self.assertIsNone(task.region_state('黑豹暗域'))
        box = AbyssShadowsTask.REGION_ICON_BOXES['黑豹暗域']
        self.assertEqual(seen, [(name, box, threshold)
                                for name, (_, threshold) in AbyssShadowsTask.REGION_DONE_TEMPLATES.items()])

    def test_icon_boxes_one_per_region_and_disjoint(self):
        """四个区各一个搜索框，上下正好相接：一次模板命中只可能落进一个区的框。"""
        boxes = AbyssShadowsTask.REGION_ICON_BOXES
        self.assertEqual(set(boxes), set(AbyssShadowsTask.BOOK_POINTS))
        spans = sorted((y0, y1) for _, y0, _, y1 in boxes.values())
        self.assertEqual([s[1] for s in spans[:-1]], [s[0] for s in spans[1:]])

    def test_templates_registered_with_crop_files(self):
        """两模板在 coco 有分类，且仓库里有同名裁片（FeatureSet 以裁片覆盖 coco 图）。"""
        assets = os.path.join(REPO_ROOT, 'assets')
        with open(os.path.join(assets, 'coco_annotations.json'), encoding='utf-8') as f:
            names = {c['name'] for c in json.load(f)['categories']}
        crops = os.listdir(os.path.join(assets, 'templates'))
        for name in AbyssShadowsTask.REGION_DONE_TEMPLATES:
            self.assertIn(name, names)
            self.assertTrue(any(p.startswith(name + '_') for p in crops), name)


@_requires_ok
class SelectPageNavTest(unittest.TestCase):
    """入口：寮首页直入 / 神社排期卡兜底 → 选择页标题复核（click_entry_confirm 单源）。"""

    def test_direct_from_guild_home(self):
        """寮首页 OCR 到「狭间暗域」直接点入：底栏阴阳寮 + 卡片 + 标题复核。"""
        task = _fake_task()
        task.features = [LODGE]
        task.texts = [CARD]

        def on_click(kind, key):
            if kind == 'ocr' and key == '狭间暗域':
                task.texts.append(SELECT_TITLE)

        task.on_click = on_click
        self.assertTrue(task.abyss_select_page())
        self.assertIn(('feature', 'YinYang_Lodge'), task.clicks)
        self.assertLess(task.clicks.index(('feature', 'YinYang_Lodge')),
                        task.clicks.index(('ocr', '狭间暗域')))

    def test_shrine_board_fallback(self):
        """寮首页无入口：底栏神社 → 排期卡（首屏未见则下滑一屏后命中）。"""
        task = _fake_task()
        # 真实 swipe_relative 走框架输入通道（需 executor）；转发真实参数到桩并捕获
        # 方向向量（防滑反方向回归假绿）
        swiped = []
        task.swipe_relative = lambda x, y, to_x, to_y, duration=0, settle_time=0, **k: (
            swiped.append((x, y, to_x, to_y)), task._swipe(x, y, to_x, to_y, duration))
        task.features = [LODGE, (0.705, 0.91, 'YinYang_Shrine')]
        task.texts = []          # 寮首页无狭间入口；进神社后首屏也没有（swipe 后出现）
        state = {'in_shrine': False}

        def on_click(kind, key):
            if kind == 'feature' and key == 'YinYang_Shrine':
                state['in_shrine'] = True

        def on_swipe():
            if state['in_shrine']:
                task.texts.append(CARD)
                task.texts.append(SELECT_TITLE)   # 点卡后落选择页（第二次 wait_click 命中）

        task.on_click = on_click
        task.on_swipe = on_swipe
        self.assertTrue(task.abyss_select_page())
        self.assertIn(('feature', 'YinYang_Shrine'), task.clicks)
        self.assertEqual(task.swipes, 1)
        self.assertEqual(swiped, [(0.5, 0.75, 0.5, 0.45)])   # 方向锁定：向上滑一屏


@_requires_ok
class SelectStateTest(unittest.TestCase):
    """选择页开闭态：未开启+不代开=按完成收工；未开启+代开=切难度→开启→确认。"""

    def test_state_detection(self):
        task = _fake_task()
        task.texts = [OPEN_BTN]
        self.assertEqual(task.select_page_state(), 'closed')
        task.remove_text('开启')
        self.assertEqual(task.select_page_state(), 'open')

    def test_closed_without_open_enable_ends_pass(self):
        task = _fake_task()
        task.config["Open Enable"] = False
        task.abyss_select_page = lambda: True
        task.texts = [OPEN_BTN, SELECT_TITLE]
        task.select_page_state = lambda: 'closed'
        opened = []
        task.open_activity = lambda: opened.append(1) or True
        self.assertTrue(task.run())
        self.assertEqual(opened, [])
        self.assertIn(('nav', 'back_home'), task.clicks)

    def test_open_enable_clicks_difficulty_then_open(self):
        task = _fake_task()
        task.config["Open Enable"] = True
        task.config["Difficulty"] = "难"
        task.abyss_select_page = lambda: True
        task.select_page_state = lambda: 'closed'
        task.texts = [OPEN_BTN, DIFF_OK]

        def on_click(kind, key):
            k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
            if kind == 'rel' and k == (0.911, 0.874):
                task.remove_text('开启')      # 点开启后按钮消失=开启成功
            if kind == 'ocr' and key == '确定':
                pass

        task.on_click = on_click
        task._hunt_loop = lambda resume=None: task.clicks.append(('nav', 'loop')) or True
        self.assertTrue(task.run())
        names = task.clicks
        self.assertIn(('rel', (0.565, 0.933)), names)      # 难度圆圈箭头（261/264 实测中心）
        self.assertIn(('rel', (0.516, 0.76)), names)       # 「难」圆标
        self.assertIn(('rel', (0.911, 0.874)), names)      # 开启钮
        self.assertIn(('ocr', '确定'), names)              # 开启确认弹窗
        self.assertLess(names.index(('rel', (0.516, 0.76))),
                        names.index(('rel', (0.911, 0.874))))

    def test_open_activity_missing_confirm_fails(self):
        """无开启权限等：确认弹窗没出现 → open_activity False（run 传播为任务失败）。"""
        task = _fake_task()
        task.texts = [OPEN_BTN]     # 点开启后不出现确认弹窗
        self.assertFalse(task.open_activity())

    def test_open_activity_button_not_disappearing_fails(self):
        """点了开启但按钮未消失（开启未生效）→ False。"""
        task = _fake_task()
        task.texts = [OPEN_BTN, DIFF_OK]   # 确定可点，但点后按钮不消失
        self.assertFalse(task.open_activity())

    def test_run_open_failure_returns_false(self):
        """开启失败 → run() False + 回主页收尾（调度记失败，当周可重试）。"""
        task = _fake_task()
        task.config["Open Enable"] = True
        task.abyss_select_page = lambda: True
        task.select_page_state = lambda: 'closed'
        task.open_activity = lambda: False
        self.assertFalse(task.run())
        self.assertIn(('nav', 'back_home'), task.clicks)


@_requires_ok
class PlanAndPickTest(unittest.TestCase):
    """战报排程：已击败章跳过、类型顺序、配额与「不打」跳过、补打判定。"""

    def test_plan_cards_seal_skip(self):
        task = _fake_task()
        e1 = task.CARDS[0]
        task.features = [(sum(e1['box'][::2]) / 2, sum(e1['box'][1::2]) / 2, 'Abyss_Sealed')]
        alive, all_dead = task.plan_cards()
        self.assertEqual(len(alive), 5)
        self.assertFalse(all_dead)
        self.assertNotIn(e1, alive)
        task.features = [(sum(c['box'][::2]) / 2, sum(c['box'][1::2]) / 2, 'Abyss_Sealed')
                         for c in task.CARDS]
        alive, all_dead = task.plan_cards()
        self.assertEqual((len(alive), all_dead), (0, True))

    def test_first_round_pick_order_and_skips(self):
        """阶段一候选：按「挑战顺序」排类型、同类型按卡位；名额满/不打/游戏侧耗尽/
        已占过名额/本次运行打过的怪不选；首扫跳过已知低血量，补扫不再跳。"""
        task = _fake_task()
        region = '神龙暗域'
        def pick(cards, defer):
            return [c['idx'] for c in task._pick_first_round(cards, region, defer)]
        self.assertEqual(pick(task.CARDS, True), [5, 3, 4, 0, 1, 2])      # 默认 首领→副将→精英
        task.config["Challenge Order"] = "精英→副将→首领"
        self.assertEqual(pick(task.CARDS, True), [0, 1, 2, 3, 4, 5])
        task.config["Challenge Order"] = task.TYPE_ORDERS[0]
        task.config["Score Mode"] = "打死为止"
        self.assertEqual(pick(task.CARDS, True), [0, 1, 2, 3, 4, 5])      # 打死为止固定连协顺序
        task.config["Score Mode"] = "奖励挡位"
        task._ledger.slots('elite')['used'] = 6                           # 精英名额满
        self.assertEqual(pick(task.CARDS, True), [5, 3, 4])
        task.config["General Tier"] = "不打"
        self.assertEqual(pick(task.CARDS, True), [5])
        task._type_exhausted.add('boss')                                   # 游戏侧耗尽
        self.assertEqual(pick(task.CARDS, True), [])
        task2 = _fake_task()
        task2._ledger.rec('神龙暗域#1', 'elite')['rw'] = True              # 已占过名额
        task2._fought_run.add('神龙暗域#2')                                # 本次运行打过
        task2._ledger.rec('神龙暗域#3', 'elite')['hp'] = 11.5             # 已知低血量
        def pick2(cards, defer):
            return [c['idx'] for c in task2._pick_first_round(cards, region, defer)]
        self.assertEqual(pick2(task2.CARDS, True), [5, 3, 4])              # 首扫：低血量延后
        self.assertEqual(pick2(task2.CARDS, False), [5, 3, 4, 2])          # 补扫：回头打

    def test_refight_pick_cheapest_gap_first(self):
        """回打候选：只选计入过奖励、未达标、未封顶、未放弃的；距下一档最近的排前。"""
        task = _fake_task()
        task.config.update({"Difficulty": "难", "Elite Tier": "5档"})   # 档位线=档位表原值，目标 5 档
        region = '神龙暗域'
        led = task._ledger
        led.fought('神龙暗域#1', 'elite', 1600, reward=True)    # 距 3档(1748) 还差 148
        led.fought('神龙暗域#2', 'elite', 300, reward=True)     # 距 2档(437) 还差 137
        led.fought('神龙暗域#3', 'elite', 6200, reward=True)    # 已过 5档
        led.fought('神龙暗域#4', 'general', 10, reward=False)   # 没占过奖励名额
        def pick():
            return [c['idx'] for c in task._pick_refight(task.CARDS, region)]
        self.assertEqual(pick(), [1, 0])
        task.config["Refight Cap"] = 1
        self.assertEqual(pick(), [])                            # 各只都已打过 1 场=封顶
        task.config["Refight Cap"] = 0
        led.monsters['神龙暗域#2']['stall'] = task.STALL_GIVEUP
        self.assertEqual(pick(), [0])                           # 读不到伤害放弃的不回打

    def test_refight_skips_tapped_low_hp(self):
        """《低血量打法》=摸一下：残血怪只为占名额，摸过之后不进回打候选；默认「延后补打」
        时残血怪照常回打；「低血量延后」=0（未启用）时没有低血量怪可言。"""
        task = _fake_task()
        task.config.update({"Difficulty": "难", "Elite Tier": "5档"})   # 档位线=档位表原值，目标 5 档
        region = '神龙暗域'
        led = task._ledger
        led.fought('神龙暗域#1', 'elite', 1600, reward=True)
        led.fought('神龙暗域#2', 'elite', 300, reward=True)
        led.monsters['神龙暗域#2']['hp'] = 11.5                 # 摸一下占过名额的残血怪
        def pick():
            return [c['idx'] for c in task._pick_refight(task.CARDS, region)]
        self.assertEqual(pick(), [1, 0])                        # 默认：残血怪照常回打（距 2 档最近）
        task.config["Low HP Tactic"] = "摸一下"
        self.assertEqual(pick(), [0])                           # 摸一下：残血怪不回打
        task.config["Low HP Skip"] = 0
        self.assertEqual(pick(), [1, 0])

    def test_help_pick_skips_no_fight_types_and_capped(self):
        """帮打候选：「不打」的类型照旧不打；达连打上限的跳过。"""
        task = _fake_task()
        task.config.update({"Boss Tier": "不打", "Refight Cap": 1})
        task._ledger.fought('神龙暗域#4', 'general', 10, reward=True)
        self.assertEqual([c['idx'] for c in task._pick_help(task.CARDS, '神龙暗域')], [0, 1, 2, 4])

    def test_tier_target_modes(self):
        task = _fake_task()
        task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "2档",
                            "General Tier": "不打", "Boss Tier": "6档"})
        self.assertEqual(task._tier_target('elite'), 874)    # 2档下界（默认极=档位表×2）
        self.assertEqual(task._tier_target('general'), 0)    # 不打
        self.assertEqual(task._tier_target('boss'), 35042)   # 满档
        task.config["Difficulty"] = "难"
        self.assertEqual((task._tier_target('elite'), task._tier_target('boss')), (437, 17521))
        task.config.update({"Score Mode": "自定义成绩", "Elite Score": 800})
        self.assertEqual(task._tier_target('elite'), 800)
        task.config.update({"Score Mode": "限时打满"})
        self.assertIsNone(task._tier_target('elite'))
        task.config.update({"Score Mode": "打死为止"})
        self.assertIsNone(task._tier_target('boss'))

    def test_tier_bounds_scale_by_difficulty(self):
        """档位下界随「档位表难度」缩放：档位表本身是「难」的口径（极=×2、普≈×2/3、易≈×1/3）；
        默认跟随「挑战难度」；手动指定覆盖；未知难度按极保守处理（线偏高=最多少退）。"""
        task = _fake_task()
        task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "5档"})
        self.assertEqual(task._tier_bounds('elite'), [1, 874, 3496, 6116, 12232])     # 默认极
        task.config["Difficulty"] = "难"
        self.assertEqual(task._tier_bounds('elite'), [1, 437, 1748, 3058, 6116])     # 档位表原值
        self.assertEqual(task._tier_target('elite'), 6116)
        task.config["Difficulty"] = "普"
        self.assertEqual(task._tier_bounds('elite'), [1, 288, 1154, 2018, 4037])
        task.config["Difficulty"] = "易"
        self.assertEqual(task._tier_bounds('elite'), [1, 144, 577, 1009, 2018])
        task.config.update({"Tier Difficulty": "难"})                                 # 手动指定优先
        self.assertEqual(task._tier_target('elite'), 6116)
        task.config["Tier Difficulty"] = "未来难度"
        self.assertEqual(task._tier_bounds('elite')[1], 874)                          # 未知难度按极保守处理

    def test_default_targets_and_live_hp_scale(self):
        """默认目标档位=各怪拿到 2 次随机奖励的档位，即顺位寮攻略的「极」参考线（倍率 1 下
        874/1682/2922 万）：精英/副将是有 2 次的最低一档，首领各档都有 2 次、取 3 档。三条线
        都不超过主怪血量的一成半；3 次随机奖励的档则是半倍多到近两倍、一场接近打满。战斗内
        按主怪血量校准出的倍率优先于配置推算——极难度的线随血量倍率浮动。"""
        from src.tasks.abyss_vision import hp_base
        task = _fake_task()
        T = AbyssShadowsTask
        self.assertEqual([task._tier_target(t) for t in ('elite', 'general', 'boss')],
                         [874, 1682, 2922])
        draws = {k: [r[2] for r in v] for k, v in T.TIER_REWARDS.items()}
        for key, tier in T.DEFAULT_TIERS.items():
            self.assertEqual(draws[key][int(tier[:-1]) - 1], 2, key)         # 各拿 2 次
        for key in ('elite', 'general'):
            self.assertEqual(int(T.DEFAULT_TIERS[key][:-1]), draws[key].index(2) + 1)   # 2 次的最低一档
        self.assertEqual(int(T.DEFAULT_TIERS['boss'][:-1]), 3)               # 首领：攻略参考线，非最低档
        # 档位线占主怪血量的比例（「难」口径下线/血量，与难度无关）
        hp = {t: hp_base(t) / 10000 for t in T.TYPE_ZH}

        def share(key, n):
            return T.TIER_DAMAGE[key][n - 1] / hp[key]

        self.assertTrue(all(share(k, int(t[:-1])) <= 0.15 for k, t in T.DEFAULT_TIERS.items()))
        # 3 次档（精英 5/副将 5/首领 4）：精英 5 档高于主怪总血量、副将 5 档近九成——这两类
        # 一场接近打满，10 场就超过 30 分钟挑战期
        for key, want in zip(T.TYPE_ZH, (1.8, 0.9, 0.3), strict=True):
            self.assertAlmostEqual(share(key, draws[key].index(3) + 1), want, places=1, msg=key)
        self.assertEqual((T.TIER_REWARDS['boss'][2][0], T.TIER_REWARDS['boss'][0][0]), (10000, 2000))  # 3 档金币=1 档 5 倍
        task._tier_scale_live = 2.4
        self.assertEqual(task._tier_bounds('elite')[1], 1049)                 # 437×1.2
        self.assertEqual(task._tier_bounds('general')[2], 2018)               # 841×2.4
        self.assertEqual(task._tier_target('elite'), 1049)                    # 2 档线 437×2.4
        self.assertEqual(task._scale_label(2.4), '极·血量倍率 1.2')
        self.assertEqual([task._scale_label(s) for s in (0.33, 0.66, 1.0)], ['易', '普', '难'])

    def test_config_sub_configs_declaration(self):
        """框架 sub_configs 契约：成绩模式按所选值显隐参数行（奖励挡位→三档位+连打上限+档位表
        难度+低血量打法、自定义成绩→三成绩+连打上限+低血量打法、打死为止/限时打满→连打上限，
        帮打轮换在各模式下都受限所以行要可见）；难度随代开开关、队伍参数随预设开关显隐。
        被引用键必须已声明且有描述（防拼错键名静默失效）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        task = AbyssShadowsTask(stub, None)
        rule = task.config_type["Score Mode"]["sub_configs"]
        self.assertEqual(set(rule), {"奖励挡位", "自定义成绩", "限时打满", "打死为止"})
        self.assertEqual(set(rule["奖励挡位"]),
                         {"Elite Tier", "General Tier", "Boss Tier", "Refight Cap", "Tier Difficulty",
                          "Low HP Tactic"})
        self.assertEqual(set(rule["自定义成绩"]),
                         {"Elite Score", "General Score", "Boss Score", "Refight Cap", "Low HP Tactic"})
        self.assertEqual(rule["打死为止"], ["Refight Cap"])
        for choice, keys in rule.items():
            self.assertIn(choice, task.config_type["Score Mode"]["options"])
            for key in keys:
                self.assertIn(key, task.default_config)
                self.assertIn(key, task.config_description)
        self.assertEqual(task.config_type["Open Enable"]["sub_configs"], {True: ["Difficulty"]})
        self.assertIn("Difficulty", task.default_config)
        self.assertEqual(task.config_type["Preset Enable"]["sub_configs"],
                         {True: ["Team Name", "Group Name"]})
        for key in ("Team Name", "Group Name"):
            self.assertIn(key, task.default_config)
        # 新增四个顶层配置：默认值与声明齐备
        self.assertEqual(task.default_config["After Round"], "回打达标后帮打")
        self.assertEqual(task.config_type["After Round"]["options"], task.AFTER_ROUND_OPTIONS)
        self.assertEqual((task.default_config["Refight Cap"], task.default_config["Low HP Skip"]), (0, 30))
        self.assertEqual(task.default_config["Challenge Order"], "首领→副将→精英")
        self.assertEqual(task.default_config["Tier Difficulty"], "跟随挑战难度")
        self.assertEqual(task.config_type["Challenge Order"]["options"], task.TYPE_ORDERS)
        # 默认档位和下拉档数。
        self.assertEqual([task.default_config[k] for k in ("Elite Tier", "General Tier", "Boss Tier")],
                         ["2档", "3档", "3档"])
        self.assertEqual([task.default_config[k] for k in ("Elite Tier", "General Tier", "Boss Tier")],
                         [task.DEFAULT_TIERS[k] for k in ('elite', 'general', 'boss')])
        self.assertEqual(task.config_type["Elite Tier"]["options"], ["不打", "1档", "2档", "3档", "4档", "5档"])
        self.assertEqual(task.config_type["General Tier"]["options"],
                         ["不打", "1档", "2档", "3档", "4档", "5档", "6档"])
        self.assertEqual(task.config_type["Boss Tier"]["options"], task.config_type["General Tier"]["options"])
        # 设置页每一行都要有描述（防改文案时整条被误删而静默留空）
        for key in task.default_config:
            self.assertTrue(task.config_description.get(key), f'配置 {key} 缺少行描述')
        for card_type, key in task.TIER_KEYS.items():
            desc = task.config_description[key]
            self.assertIn('极难度参考伤害', desc)
            self.assertIn('1 档 1、', desc)
            for tier, bound in enumerate(task.TIER_DAMAGE[card_type][1:], 2):
                self.assertIn(f'{tier} 档 {bound * 2}', desc)
        for key in ("After Round", "Refight Cap", "Challenge Order", "Low HP Skip", "Tier Difficulty"):
            self.assertIn(key, task.config_description)
            self.assertIn(key, task.config_type)

    def test_flow_chart_parses(self):
        """流程页 DSL 必须能被 GUI 渲染器解析（写错节点类型会让「流程」页签直接报解析失败）；
        README 渲染器逐行成块：续行以 '- ' 开头会被当成新列表项、竖线表格不支持。"""
        from src.ui.flow_dsl import normalize
        nodes = normalize(AbyssShadowsTask.FLOW_CHART)
        self.assertGreaterEqual(len(nodes), 5)
        self.assertEqual(nodes[0]['kind'], 'start')
        for line in AbyssShadowsTask.README.splitlines():
            self.assertFalse(line.strip().startswith('|'), 'README 不支持表格')
            if line.startswith(' '):
                self.assertFalse(line.lstrip().startswith(('- ', '## ')),
                                 f'续行会被当成新块：{line!r}')

    def test_readme_marks_and_covers_configs(self):
        """README 书写约定与配置覆盖：成对符号逐行闭合（渲染器逐行成块，跨行引号在界面上
        会断开）；无重复小节/列表项；《》只用于真实的配置译名或下拉选项值（游戏内文案用
        「」、强调用 **）；每个业务配置键都要被文档讲到（提到键名或其任一下拉选项）。"""
        import re
        import polib
        task = AbyssShadowsTask(type('StubExecutor', (), {'scene': None})(), None)
        lines = AbyssShadowsTask.README.splitlines()
        for i, line in enumerate(lines, 1):
            for a, b in (('「', '」'), ('《', '》'), ('**', '**')):
                self.assertEqual(line.count(a), line.count(b), f'README 第 {i} 行 {a}{b} 未闭合: {line!r}')
        for seq in ([ln for ln in lines if ln.startswith('## ')],
                    [ln for ln in lines if ln.lstrip().startswith('- ')]):
            self.assertEqual(len(seq), len(set(seq)), 'README 有重复小节或重复列表项')
        po = polib.pofile(os.path.join(REPO_ROOT, 'i18n', 'zh_CN', 'LC_MESSAGES', 'ok.po'))
        zh = {e.msgid: e.msgstr for e in po if e.msgstr}
        options = {o for typ in task.config_type.values() if isinstance(typ, dict)
                   for o in (typ.get('options') or [])}
        valid = {zh[k] for k in task.default_config if zh.get(k)} | options
        refs = re.findall(r'《([^《》\n]+)》', AbyssShadowsTask.README)
        self.assertGreater(len(refs), 10)
        self.assertEqual(sorted({r for r in refs if r not in valid}), [], '《》引用了不存在的配置/选项')
        generic = {'BattleTime', 'Green Enable', 'Evidence Shots', '翻页上限'}   # 继承的通用键
        for key in task.default_config:
            if not zh.get(key) or key in generic:
                continue
            mentioned = zh[key] in refs or any(
                o in refs for o in ((task.config_type.get(key) or {}).get('options') or []
                                    if isinstance(task.config_type.get(key), dict) else []))
            self.assertTrue(mentioned, f'README 未讲到配置 {key}（{zh[key]}）')

    def test_settings_rows_follow_decision_order(self):
        """设置页行序=决策顺序（开活动 → 每场怎么打 → 残血怪 → 先打哪种 → 一轮后 → 阵容），
        继承来的通用调参项排最后；低血量打法只在达标即退的两种模式下出现。复刻表单的
        排序与显隐规则（非子配置键按 default_config 键序，子配置键紧跟父项）。"""
        task = AbyssShadowsTask(type('StubExecutor', (), {'scene': None})(), None)
        rules = {k: t['sub_configs'] for k, t in task.config_type.items()
                 if isinstance(t, dict) and isinstance(t.get('sub_configs'), dict)}
        controlled = {c for r in rules.values() for cs in r.values() for c in cs}

        def rows(config):
            out = []

            def add(key):
                out.append(key)
                for sub in (rules[key].get(config.get(key), []) if key in rules else []):
                    add(sub)

            for key in task.default_config:
                if key not in controlled:
                    add(key)
            return out

        base = dict(task.default_config)
        tier_mode = rows(base)
        self.assertEqual(tier_mode[:3], ['Open Enable', 'Score Mode', 'Elite Tier'])
        for before, after in (('Low HP Tactic', 'Low HP Skip'), ('Low HP Skip', 'Challenge Order'),
                              ('Challenge Order', 'After Round'), ('After Round', 'Preset Enable'),
                              ('Preset Enable', 'BattleTime')):
            self.assertLess(tier_mode.index(before), tier_mode.index(after), f'{before} 应排在 {after} 前')
        self.assertIn('Low HP Tactic', rows(dict(base, **{'Score Mode': '自定义成绩'})))
        for mode in ('限时打满', '打死为止'):
            shown = rows(dict(base, **{'Score Mode': mode}))
            self.assertNotIn('Low HP Tactic', shown)      # 达标即退才有意义：其余模式不显示
            self.assertNotIn('Elite Tier', shown)

    def test_flow_tables_mirror_tier_data(self):
        """「流程」页签的奖励档位表与调度用的档位数据同源：每种怪一条分组带 + 各档一行，
        伤害/奖励逐格等于常量；「极」列=「难」列×2；最高档只有下界。"""
        T = AbyssShadowsTask
        table, = T.FLOW_TABLES
        self.assertEqual(table['columns'],
                         ['档位', '伤害·难（万）', '伤害·极（按难×2 换算）', '金币', '御魂', '奖励随机次数'])
        rows = table['rows']
        self.assertEqual([r for r in rows if len(r) == 1], [['精英'], ['副将'], ['首领']])
        data = [r for r in rows if len(r) > 1]
        self.assertEqual(len(data), sum(len(T.TIER_DAMAGE[t]) for t in T.TYPE_ZH))
        self.assertEqual(data[0], ['1档', '1–437', '1–874', '2000', '2', '1'])
        self.assertEqual(data[4], ['5档', '6116 以上', '12232 以上', '10000', '10', '3'])
        self.assertEqual(data[5], ['1档', '1–169', '1–338', '2000', '2', '1'])
        self.assertEqual(data[-1], ['6档', '17521 以上', '35042 以上', '25000', '10', '3'])
        i = 0
        for key in T.TYPE_ZH:
            bounds, rewards = T.TIER_DAMAGE[key], T.TIER_REWARDS[key]
            for n, (gold, soul, draws) in enumerate(rewards):
                row = data[i]
                i += 1
                self.assertEqual(row[0], f'{n + 1}档')
                self.assertEqual(row[1].split(' ')[0].split('–')[0], str(bounds[n]))
                self.assertEqual(row[1].split(' ')[0].split('–')[-1],
                                 str(bounds[n + 1]) if n + 1 < len(bounds) else str(bounds[n]))
                self.assertEqual(row[2].split(' ')[0].split('–')[-1],
                                 str(bounds[n + 1] * 2) if n + 1 < len(bounds) else str(bounds[n] * 2))
                self.assertEqual(row[3:], [str(gold), str(soul), str(draws)])
        # 各档奖励数据与攻略图一致：随机次数按档位跳档。精英的「3」只占 5 档一格、「2」跨 2-4 档
        # ——图上该列是合并格，按列内横格线量测定准
        draws = {k: [r[2] for r in v] for k, v in T.TIER_REWARDS.items()}
        self.assertEqual(draws, {'elite': [1, 2, 2, 2, 3], 'general': [1, 1, 2, 2, 3, 3],
                                 'boss': [2, 2, 2, 3, 3, 3]})
        for key, tier in T.DEFAULT_TIERS.items():
            self.assertEqual(draws[key][int(tier[:-1]) - 1], 2)
        note = table['note']
        for card_type, tier in T.DEFAULT_TIERS.items():
            self.assertIn(f'{T.TYPE_ZH[card_type]} {tier[:-1]} 档', note)
        for word in ('非官方', '按「难」的 2 倍换算', '倍率', '游戏内「奖励」页'):
            self.assertIn(word, note)
        self.assertEqual(note.count('「'), note.count('」'))

    def test_flow_page_renders_with_tables(self):
        """「流程」页签整页可渲染（说明 + 档位表 + 流程图），带表比不带表高。"""
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from src.ui.flowchart import render_flow_png
        T = AbyssShadowsTask
        with tempfile.TemporaryDirectory() as d:
            plain = os.path.join(d, 'plain.png')
            full = os.path.join(d, 'full.png')
            saved1, h1 = render_flow_png(T.FLOW_CHART, plain, readme=T.README, scale=0.5)
            saved2, h2 = render_flow_png(T.FLOW_CHART, full, readme=T.README, scale=0.5,
                                         tables=T.FLOW_TABLES)
        self.assertTrue(saved1 and saved2)
        self.assertGreater(h2 - h1, 400)


@_requires_ok
class BarMaxHpTest(unittest.TestCase):
    """顶栏主怪血条解析：真实战斗帧的两种读法都认，非战斗页与对不上已知血量的读数不认。"""

    def test_real_battle_frame_reads(self):
        from src.tasks.abyss_vision import bar_max_hp
        # 三张真实战斗帧在 BOSS_HP_BOX 下的 OCR 原样输出（含同框的无关块）
        self.assertEqual(bar_max_hp(['49', '59532328/67200000', '不懈努力'], 'elite'), 67200000)
        self.assertEqual(bar_max_hp(['40', '38968591/67200000', '远乡的梦之', '米', 'V'], 'elite'),
                         67200000)
        # 紧框形态：斜杠被读成 7 粘成一长串（上限在串尾，按已知血量后缀匹配）
        self.assertEqual(bar_max_hp(['53558917767200000', '米'], 'elite'), 67200000)
        self.assertEqual(bar_max_hp(['389685917134400000'], 'boss'), 134400000)
        self.assertEqual(bar_max_hp(['53558917780640000'], 'elite'), 80640000)    # 极·倍率 1.2

    def test_non_battle_and_unknown_reads_rejected(self):
        from src.tasks.abyss_vision import bar_max_hp
        # 同一框在场景/大地图/结算页的真实读数：只有标题与人名
        for texts in (['神龙暗域', '小徐徐博硕'], ['集结'], ['日师帝释天'], [], ['', None]):
            self.assertIsNone(bar_max_hp(texts, 'elite'), texts)
        # 小怪血条、没有斜杠的长串、位数不够：都不是主怪血条
        for texts in (['345678/1200000'], ['12345678'], ['12/345'], ['1/6720000']):
            self.assertIsNone(bar_max_hp(texts, 'elite'), texts)
        # 带斜杠的读数只要是「难的 2 倍起」就认（极的倍率不限定在 0.2 的整数倍）
        self.assertEqual(bar_max_hp(['59532328/71234567'], 'elite'), 71234567)

    def test_known_hp_per_type_and_difficulty(self):
        from src.tasks.abyss_vision import bar_max_hp, hp_base
        self.assertEqual([hp_base(t) for t in ('elite', 'general', 'boss')],
                         [33600000, 67200000, 134400000])
        # 易/普/难 = 难难度血量的 0.33/0.66/1 倍（容差 1.5%）；极 = 2 倍×倍率（不低于 1.95 倍）
        for t in ('elite', 'general', 'boss'):
            base = hp_base(t)
            for s in (0.33, 0.66, 1.0):
                hp = int(round(base * s))
                self.assertEqual(bar_max_hp([f'1234567/{hp}'], t), hp, (t, s))
                self.assertEqual(bar_max_hp([f'1234567/{hp + 1234}'], t), hp + 1234, (t, s))
                self.assertEqual(bar_max_hp([f'{hp}/12345'], t), None)          # 数字在斜杠左侧=当前血量，不是上限
            for a in (1.0, 1.2, 2.0):
                hp = int(round(base * 2 * a))
                self.assertEqual(bar_max_hp([f'1/{hp}'], t), hp, (t, a))
            self.assertIsNone(bar_max_hp([f'1/{int(base * 1.5)}'], t))      # 介于难与极之间：没有这种血量
            self.assertIsNone(bar_max_hp([f'1/{int(base * 0.5)}'], t))      # 介于普与难之间
            self.assertIsNone(bar_max_hp([f'1/{int(base * 1.1)}'], t))      # 离「难」差一成：超容差


@_requires_ok
class HpCalibrationTest(unittest.TestCase):
    """战斗内档位线校准：顶栏主怪血量连续读一致才改目标；校准完成前不放行达标退出；
    读不出/对不上就按配置推算执行；没有目标档位的场不校准。"""

    BAR = (0.5, 0.044)       # 顶栏主怪血条中心（BOSS_HP_BOX 内）

    def _run(self, bar, score, bump=None):
        """直接跑战斗看护（精英；配置按「难」推算，目标 2 档=437 万）。bar=顶栏血条读数；
        bump=(第几拍起, 新成绩万) 让成绩在后半程上涨。返回 (task, 记录, 是否结算)。"""
        import src.tasks.AbyssShadowsTask as ab
        real_time = ab.time

        class Clock:
            t = real_time.time()

            def time(self):
                Clock.t += 1                 # 每次读时钟推进 1 秒：循环靠假时钟收敛，不空转真实时间
                return Clock.t

        ab.time = Clock()
        try:
            task = _fake_task()
            task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "2档", "Difficulty": "难",
                                "BattleTime": 240})
            task.texts = ([(*self.BAR, bar)] if bar else []) + [(0.162, 0.186, str(score * 10000))]
            seen = {'poll': 0, 'exit': None, 'logs': []}
            task.log_info = lambda msg, **kw: seen['logs'].append(msg)

            def on_click(kind, key):
                if kind == 'rel' and key == EXIT_CENTER:
                    seen['exit'] = (seen['poll'], task._tier_scale_live)
                    task.texts.append(CONFIRM)
                elif kind == 'ocr' and key == '确定':
                    task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
                elif kind == 'rel' and key == CONTINUE_CENTER:
                    task.texts.clear()

            def sleep(seconds):
                seen['poll'] += 1
                if bump and seen['poll'] >= bump[0]:
                    task.replace_text(str(score * 10000), str(bump[1] * 10000))

            task.on_click, task.sleep = on_click, sleep
            settled, _ = task._battle_watch({'type': 'elite'}, '神龙暗域#1')
            return task, seen, settled
        finally:
            ab.time = real_time

    def test_calibrated_before_exit(self):
        """配置按「难」推算（精英 2 档 437 万），实战血条上限 6720 万=极·倍率 1：连续 3 拍
        同值后目标改 874 万。成绩 500 万已过旧目标却不退（否则极线上浮时会差一个档）；
        第 3 拍后涨到 900 万才退，退出时校准已生效。"""
        task, seen, settled = self._run('59532328/67200000', 500, bump=(3, 900))
        self.assertTrue(settled)
        self.assertEqual(task._tier_scale_live, 2.0)
        self.assertEqual(seen['exit'], (3, 2.0))            # 校准生效后退出，且只退一次
        self.assertEqual(task.clicks.count(('rel', EXIT_CENTER)), 1)
        self.assertTrue(any('改按实测' in m for m in seen['logs']), seen['logs'])
        # 成绩停在 500 万（≥ 旧目标 437、< 校准后 874）：整场不退，等到超时
        task, seen, settled = self._run('59532328/67200000', 500)
        self.assertFalse(settled)
        self.assertIsNone(seen['exit'])
        self.assertEqual(task.clicks.count(('rel', EXIT_CENTER)), 0)

    def test_fused_read_form_calibrates_too(self):
        """紧框形态（斜杠被读成 7 的长串）同样能校准。"""
        task, seen, settled = self._run('53558917767200000', 500, bump=(3, 900))
        self.assertTrue(settled)
        self.assertEqual(task._tier_scale_live, 2.0)

    def test_matching_config_keeps_target(self):
        """实战血量与配置推算一致（难精英 3360 万）：校准只留一条日志，目标不变、照常退出。"""
        task, seen, settled = self._run('59532328/33600000', 500)
        self.assertTrue(settled)
        self.assertEqual(task._tier_scale_live, 1.0)
        self.assertEqual(seen['exit'], (task.HP_VOTES - 1, 1.0))
        self.assertFalse(any('改按实测' in m for m in seen['logs']))

    def test_unreadable_bar_falls_back_after_grace(self):
        """血条读不出/对不上已知血量：等满 HP_POLLS 拍放行，按配置推算的目标（437 万）退出。"""
        for bar in (None, '神龙暗域', '345678/1200000'):
            task, seen, settled = self._run(bar, 500)
            self.assertTrue(settled, bar)
            self.assertIsNone(task._tier_scale_live, bar)
            self.assertEqual(seen['exit'], (task.HP_POLLS - 1, None), bar)     # 500 万 ≥ 437 万：宽限用尽即退

    def test_inconsistent_reads_never_adopted(self):
        """读数忽有忽无凑不够连续票数：不校准，宽限用尽后按配置目标执行。"""
        import src.tasks.AbyssShadowsTask as ab
        real = ab.bar_max_hp
        flip = {'n': 0}

        def flaky(texts, card_type):
            flip['n'] += 1
            return real(texts, card_type) if flip['n'] % 2 else None
        ab.bar_max_hp = flaky
        try:
            task, seen, settled = self._run('59532328/67200000', 500)
        finally:
            ab.bar_max_hp = real
        self.assertTrue(settled)
        self.assertIsNone(task._tier_scale_live)
        self.assertEqual(seen['exit'], (task.HP_POLLS - 1, None))

    def test_no_calibration_without_tier_target(self):
        """帮打/崩溃恢复接管场（怪物类型未必可知）与自定义成绩模式不做校准。"""
        task = _fake_task()
        task.texts = [(*self.BAR, '59532328/67200000')]
        self.assertIsNone(task._hp_scale_watcher('elite', None))           # 无目标档位
        self.assertEqual(task._hp_scale_watcher('elite', 2)(437), (437, False))   # 第 1 拍：投票中，不放行
        self.assertIsNone(task._tier_scale_live)
        task.config["Score Mode"] = "自定义成绩"
        self.assertEqual(task._fight_target('elite'), (0, None))            # 成绩配置为 0=不碰
        task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "2档"})
        self.assertEqual(task._fight_target('elite'), (874, 2))             # 默认极：437×2
        self.assertEqual(task._fight_target('elite', early_exit=False), (None, None))   # 帮打
        self.assertEqual(task._fight_target('elite', tap=True), (1, None))              # 摸一下
        self.assertEqual(task._fight_target('boss'), (2922, 3))             # 默认首领 3 档
        task._tier_scale_live = 1.0
        self.assertIsNone(task._hp_scale_watcher('elite', 2))               # 已校准的运行不再读血条


@_requires_ok
class SharedSourceWiringTest(unittest.TestCase):
    """狭间接入共享单源的回归：战报入口走 click_entry_confirm、奖励弹窗走基类公共框、
    整数配置走 _num_config 容错。"""

    REPORT_ANCHOR = (0.305, 0.236, '怪物分布')
    REPORT_BTN = (0.954, 0.588, '战报')

    def _report_task(self, texts):
        task = _fake_task()
        task.texts = list(texts)
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        return task

    def test_open_report_already_open_passes_through(self):
        task = self._report_task([self.REPORT_ANCHOR])
        self.assertTrue(task._open_report())
        self.assertEqual(task.clicks, [])          # 已在战报页：零点击直通

    def test_open_report_clicks_then_confirms_anchor(self):
        task = self._report_task([self.REPORT_BTN])

        def on_click(kind, key):
            if kind == 'ocr' and key == '战报':
                task.texts.append(self.REPORT_ANCHOR)

        task.on_click = on_click
        self.assertTrue(task._open_report())
        self.assertEqual(task.clicks, [('ocr', '战报')])

    def test_open_report_swallows_first_click_then_reclicks(self):
        """首点被吞（确认窗内锚点没出现）→ 自动补点一次，第二次生效。"""
        task = self._report_task([self.REPORT_BTN])
        clicks = {'n': 0}

        def on_click(kind, key):
            if kind == 'ocr' and key == '战报':
                clicks['n'] += 1
                if clicks['n'] == 2:
                    task.texts.append(self.REPORT_ANCHOR)

        task.on_click = on_click
        with _window_clock(task):
            self.assertTrue(task._open_report())
        self.assertEqual((clicks['n'], task.warnings), (2, []))

    def test_open_report_never_opens_fails(self):
        """补点后战报页仍不出现 → False 告警；战报按钮本身不在则一次不点直接 False。"""
        task = self._report_task([self.REPORT_BTN])
        with _window_clock(task):
            self.assertFalse(task._open_report())
        self.assertEqual(task.clicks.count(('ocr', '战报')), 2)
        self.assertEqual(len(task.warnings), 1)
        task = self._report_task([])
        with _window_clock(task):
            self.assertFalse(task._open_report())
        self.assertEqual(task.clicks, [])

    def _switch_task(self, on_click=None):
        """战报页已开、人在神龙暗域；点左列条目后的状态迁移由 on_click 给定。"""
        task = self._report_task([self.REPORT_ANCHOR, (0.5, 0.044, '神龙暗域')])
        task.on_click = on_click
        task.selected_region = '神龙暗域'
        task._report_region_selected = lambda region: task.selected_region == region
        return task

    def test_switch_region_confirms_report_selection(self):
        """点击左列条目后，角色位置不变，战报切换到白藏主。"""
        entry = AbyssShadowsTask.SIDE_POINTS['白藏主暗域']

        def on_click(kind, key):
            if kind == 'rel' and key == entry:
                task.selected_region = '白藏主暗域'

        task = self._switch_task(on_click)
        with _window_clock(task):
            self.assertTrue(task._switch_region_via_report('白藏主暗域'))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', (0.128, 0.679))])
        self.assertEqual(task.warnings, [])

    def test_switch_egg_after_missed_state_returns_done(self):
        """点分区时弹出奖励并出现「封」，关弹窗后跳过该区。"""
        entry = AbyssShadowsTask.SIDE_POINTS['白藏主暗域']

        def on_click(kind, key):
            if kind == 'rel' and key == entry:     # 首点/补点都落在红蛋条目上
                task.texts = [self.REPORT_ANCHOR, (0.5, 0.217, '获得奖励')]
                task.features = [(*_icon_center('白藏主暗域'), 'Abyss_Region_Sealed')]
            elif kind == 'rel':                    # 点底部空白关弹窗
                task.texts = [self.REPORT_ANCHOR]

        task = self._switch_task(on_click)
        with _window_clock(task):
            self.assertEqual(task._switch_region_via_report('白藏主暗域'), 'done')
        rel = [c[1] for c in task.clicks if c[0] == 'rel']
        self.assertEqual(rel, [entry, (0.6, 0.925)])

    def test_switch_failure_without_cleared_state_fails(self):
        """点击被吞、条目也不是红蛋/「封」：补点一次仍没到 → 照旧「切区没到」判 False。"""
        task = self._switch_task()
        with _window_clock(task):
            self.assertFalse(task._switch_region_via_report('白藏主暗域'))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', (0.128, 0.679))] * 2)
        self.assertEqual(task.warnings, ['战报未选中白藏主暗域'])

    def test_dismiss_gain_popup_shared_box_bottom_tap(self):
        """「获得奖励」弹窗（点到红蛋条目触发的暗域奖励）：标题在卷轴型（靠上）/面板型（居中）两种
        竖直位置都认——基类公共框；点本场景底部空白，关掉即停。不在场不点。"""
        task = _fake_task()
        self.assertIsNone(task._dismiss_gain_popup())
        self.assertEqual(task.clicks, [])
        for cy in (0.217, 0.345):
            task.texts = [(0.5, cy, '获得奖励')]
            task.on_click = lambda kind, key: setattr(task, 'texts', [])
            self.assertTrue(task._dismiss_gain_popup())
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', (0.6, 0.925))] * 2)
        task.texts = [(0.5, 0.217, '奖励')]             # 宿主页的「奖励」类文字：不算弹窗
        task.on_click = None
        self.assertIsNone(task._dismiss_gain_popup())

    def test_int_config_tolerant(self):
        """整数配置项：留空/非数字/负数按 0（_num_config 容错单源），正常值照读。"""
        task = _fake_task()
        for raw, want in ((30, 30), ('45', 45), (0, 0), (None, 0), ('abc', 0), (-5, 0)):
            task.config["Low HP Skip"] = raw
            self.assertEqual(task._low_hp_threshold(), want, raw)
            task.config["Refight Cap"] = raw
            self.assertEqual(task._refight_cap(), want, raw)
        task.config.update({"Score Mode": "自定义成绩", "Elite Score": "abc"})
        self.assertEqual(task._tier_target('elite'), 0)        # 非数字=不打该类型
        task.config["Elite Score"] = 312
        self.assertEqual(task._tier_target('elite'), 312)


@_requires_ok
class LedgerTest(unittest.TestCase):
    """个人账本的按日持久化、奖励名额和怪物记录。"""

    def test_unreadable_monster_map_reopens_first_round(self):
        ledger = AbyssLedger({'p1_done': True, 'monsters': None, 'slots': {'elite': {'used': 2}}})
        self.assertFalse(ledger.data['p1_done'])
        self.assertEqual(ledger.used('elite'), 2)

    def _ledger_task(self, folder, day):
        """账本落盘走真实文件（临时目录）；游戏日由测试给定。"""
        task = _fake_task()
        task.day_state_path = lambda name: os.path.join(folder, name)
        task._game_day = lambda: day
        task._ledger_fresh = False
        task._ledger_save = lambda: AbyssShadowsTask._ledger_save(task)   # 撤掉夹具的「不落盘」桩
        return task

    def test_round_trip_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            today = date(2030, 1, 1).isoformat()          # 账本键：任意固定「今日」
            tomorrow = date(2030, 1, 2).isoformat()
            task = self._ledger_task(d, today)
            task._ledger_load()
            led = task._ledger                                   # 文件缺失=空账本
            self.assertTrue(led.fought('神龙暗域#1', 'elite', 312, reward=True))
            self.assertFalse(led.fought('神龙暗域#1', 'elite', 298, reward=True))   # 同怪不重复占名额
            led.fought('神龙暗域#2', 'elite', 100, reward=False)
            led.data['p1_done'] = True
            task._ledger_save()
            self.assertNotIn('day', led.data)                    # 日戳只进文件，不混进内存账本
            self.assertFalse(os.path.exists(os.path.join(d, 'abyss_ledger.json.tmp')))   # 原子写不留临时文件
            task._ledger_load()
            again = task._ledger
            self.assertEqual((again.used('elite'), again.open_slots('elite', 6)), (1, 5))
            rec = again.monsters['神龙暗域#1']
            self.assertEqual((rec['fights'], AbyssLedger.total(rec), rec['rw']), (2, 610, True))
            self.assertTrue(again.data['p1_done'])
            other = self._ledger_task(d, tomorrow)
            other._ledger_load()
            self.assertEqual(other._ledger.used('elite'), 0)   # 隔日失效
            path = os.path.join(d, 'abyss_ledger.json')
            with open(path, 'w', encoding='utf-8') as f:
                f.write('{bad')
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 损坏从空起步
            stale = dict(again.data, version=999)              # 内容有效但结构版本不符
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(stale, f, ensure_ascii=False)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 旧结构存档按无效处理
            malformed = dict(again.data, slots=None, monsters={'坏记录': None})
            task._ledger_save()
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(dict(malformed, day=today, version=AbyssLedger.VERSION), f,
                          ensure_ascii=False)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)    # 损坏字段按空结构恢复
            self.assertEqual(task._ledger.monsters, {})
            partial = dict(again.data, slots={'elite': {'used': 'bad'}},
                           monsters={'可用记录': {'type': 'elite', 'fights': 2,
                                                'dmg': [10, 'bad'], 'rw': True},
                                     '坏记录': {'type': 'unknown'}}, p1_done='true')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(dict(partial, day=today, version=AbyssLedger.VERSION), f,
                          ensure_ascii=False)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 1)
            self.assertFalse(task._ledger.data['p1_done'])
            self.assertEqual(AbyssLedger.total(task._ledger.monsters['可用记录']), 10)
            self.assertEqual(task._ledger.monsters['可用记录']['fights'], 2)
            self.assertNotIn('坏记录', task._ledger.monsters)

    def test_fresh_flag_starts_empty_even_with_valid_file(self):
        """本任务刚开启活动=新一场：盘上有当日的有效账本也不沿用，从空起步。"""
        with tempfile.TemporaryDirectory() as d:
            today = date(2030, 1, 1).isoformat()
            task = self._ledger_task(d, today)
            task._ledger_load()
            task._ledger.fought('神龙暗域#1', 'elite', 312, reward=True)
            task._ledger_save()
            task._ledger_fresh = True
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 0)
            self.assertFalse(task._ledger_fresh)
            task._ledger_load()
            self.assertEqual(task._ledger.used('elite'), 1)    # 标志只清一次，之后照常续算

    def test_identity_lost_and_close(self):
        led = AbyssLedger()
        led.fought('神龙暗域#1', 'elite', 10, reward=True)
        led.fought('神龙暗域#3', 'elite', 10, reward=True)
        led.fought('神龙暗域#4', 'general', 10, reward=True)
        led.identity_lost('elite', 3)            # 游戏侧已用 3：精英记录作废、名额重建
        self.assertEqual(led.used('elite'), 3)
        self.assertEqual([k for k, v in led.monsters.items() if v['type'] == 'elite'], [])
        self.assertIn('神龙暗域#4', led.monsters)  # 其他类型记录保留
        led.close_type('boss', 2)
        self.assertEqual(led.open_slots('boss', 2), 0)
        led.set_total('general', 5)               # 游戏侧名额与内置不一致以游戏侧为准
        self.assertEqual(led.open_slots('general', 4), 4)

    def test_progress_displays_reported_quota(self):
        task = _fake_task()
        updates = {}
        task.info_set = updates.__setitem__
        task._ledger.set_total('general', 5)
        task._ledger.fought('神龙暗域#4', 'general', 10, reward=True)
        task._progress('神龙暗域')
        self.assertIn('副将 1/5', updates['步骤'])


@_requires_ok
class FightFlowTest(unittest.TestCase):
    """fight_card 全链：目标达标提前退出→结算读数→点继续；点卡不开页判死。"""

    def _battle_task(self, mode="奖励挡位", tier="2档", score_text=SCORE_NUM):
        task = _fake_task()
        task.config.update({"Score Mode": mode, "Elite Tier": tier, "BattleTime": 240,
                            "Difficulty": "难"})        # 档位线=档位表原值（精英 2 档 437 万）
        task._open_report = lambda: True            # 点卡前「确保战报开着」在战斗夹具里直通
        task._accum = {}
        task.texts = [TAG, GO_BTN]
        task.change_auto_calls = 0
        task.change_auto = lambda: setattr(task, 'change_auto_calls', task.change_auto_calls + 1)
        return task

    def test_target_reached_exits_and_settles(self):
        """精英 2 档（437 万）：前往→走图变挑战→点挑战→当前成绩 500 万≥目标 →
        左上退出 → 确认弹窗 → 结算 6436 万 → 继续（同区前往两段式全链）。"""
        task = self._battle_task()
        task.texts.append(SCORE_NUM)
        order = []

        def on_click(kind, key):
            k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
            if kind == 'box' and key == '前往':
                order.append('go')
                task.texts.append(CHALLENGE_BTN)     # 同区走图后按钮变「挑战」
            elif kind == 'box' and key == '挑战':
                order.append('challenge')
                task.texts = [SCORE_NUM, BATTLE_HP]
            elif kind == 'rel' and k == EXIT_CENTER:
                order.append('exit')
                task.texts.append(CONFIRM)
            elif kind == 'ocr' and key == '确定':
                order.append('ok')
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and k == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', 6436))
        self.assertEqual(order, ['go', 'challenge', 'exit', 'ok'])
        names = task.clicks
        self.assertIn(('box', '前往'), names)
        self.assertIn(('box', '挑战'), names)
        self.assertLess(names.index(('box', '前往')), names.index(('box', '挑战')))
        self.assertEqual(names.count(('rel', EXIT_CENTER)), 1)
        self.assertIn(('ocr', '确定'), names)
        self.assertLess(names.index(('rel', EXIT_CENTER)), names.index(('ocr', '确定')))
        self.assertIn(('rel', CONTINUE_CENTER), names)
        self.assertEqual(task.change_auto_calls, 1)

    def test_phase_ended_never_records_a_fight(self):
        for path in ('direct', 'walk', 'no_reward'):
            with self.subTest(path=path):
                task = self._battle_task(mode='限时打满')
                task.texts = [TAG, GO_BTN if path == 'walk' else CHALLENGE_BTN]
                ended = (0.5, 0.33, '挑战阶段已束')

                def click(kind, key):
                    if kind == 'box' and key == '前往':
                        task.texts = [TAG, CHALLENGE_BTN]
                    elif kind == 'box' and key == '挑战':
                        if path == 'no_reward':
                            task.texts = [TAG, CHALLENGE_BTN, (0.5, 0.39, '无法获得奖励'), CONFIRM]
                        else:
                            task.texts = [TAG, CHALLENGE_BTN, ended]
                    elif kind == 'ocr' and key == '确定':
                        task.texts = [TAG, CHALLENGE_BTN, ended]

                task.on_click = click
                task._battle_watch = lambda *args, **kw: self.fail('被拒绝的挑战不应等结算')
                self.assertEqual(task._fight_once('神龙暗域', task.CARDS[0]), 'finish')
                self.assertTrue(task._finish)
                self.assertEqual(task.change_auto_calls, 0)
                record = task._ledger.rec('神龙暗域#1', 'elite')
                self.assertEqual((record['fights'], record['dmg'], record['rw']), (0, [], False))
                self.assertEqual(task.clicks.count(('box', '挑战')), 1)

    def test_rate_limit_has_at_most_one_retry(self):
        for after_cooldown, expected, clicks in (
                ('busy', 'failed', 1), ('still_blocked', 'failed', 2), ('finish', 'finish', 1),
                ('battle', 'ok', 1), ('retry_allowed', 'ok', 2)):
            with self.subTest(after_cooldown=after_cooldown):
                task = self._battle_task(mode='限时打满')
                task.texts = [TAG, CHALLENGE_BTN]
                busy = (0.5, 0.33, '请勿频繁点击')

                def click(kind, key):
                    if kind == 'box' and key == '挑战':
                        task.texts = ([BATTLE_HP] if after_cooldown == 'retry_allowed'
                                      and task.clicks.count(('box', '挑战')) == 2 else [TAG, CHALLENGE_BTN, busy])

                def sleep(seconds):
                    self.assertEqual(seconds, 3)
                    task.texts = {'busy': [TAG, CHALLENGE_BTN, busy],
                                  'finish': [TAG, CHALLENGE_BTN, (0.5, 0.33, '挑战阶段已结束')],
                                  'battle': [BATTLE_HP]}.get(after_cooldown, [TAG, CHALLENGE_BTN])

                task.on_click, task.sleep = click, sleep
                task._battle_watch = lambda *args, **kw: (True, 150)
                self.assertEqual(task._fight_from_page(task.CARDS[0], '神龙暗域#1')[0], expected)
                self.assertEqual(task.clicks.count(('box', '挑战')), clicks)
                self.assertEqual(task.change_auto_calls, int(expected == 'ok'))

    def test_click_without_page_transition_does_not_wait_for_battle(self):
        task = self._battle_task(mode='限时打满')
        task.texts = [TAG, CHALLENGE_BTN]
        task._battle_watch = lambda *args, **kw: self.fail('怪物详情未关闭')
        self.assertEqual(task._fight_from_page(task.CARDS[0], '神龙暗域#1'), ('failed', None))

    def test_time_mode_waits_settlement(self):
        """限时打满：不提前退（零退出点击），等到结算自然出现再点继续。"""
        task = self._battle_task(mode="限时打满")
        task.texts.append(SCORE_NUM)

        def on_click(kind, key):
            if kind == 'box' and key == '前往':
                task.texts.append(CHALLENGE_BTN)
            elif kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', 6436))
        self.assertNotIn(('rel', EXIT_CENTER), task.clicks)
        self.assertNotIn(('ocr', '确定'), task.clicks)
        self.assertIn(('box', '挑战'), task.clicks)
        self.assertIn(('rel', CONTINUE_CENTER), task.clicks)

    def test_stuck_settlement_fails_with_or_without_continue_tip(self):
        for tip in ([], [TIP]):
            with self.subTest(tip=bool(tip)):
                task = self._battle_task(mode="限时打满")
                task.texts = [TAG, CHALLENGE_BTN, SETTLE_TXT, DAMAGE_NUM, *tip]
                self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1'), ('failed', None))

    def test_settle_damage_unreadable_still_ok(self):
        """结算页「本次伤害」读不到（特效遮挡/OCR 抖动）：这场照常算打完（'ok', None），
        既不补等也不判失败——伤害读不到与没等到结算是两回事，两者不能共用一个返回值。"""
        task = self._battle_task(mode="限时打满")
        task.texts = [TAG, CHALLENGE_BTN]
        waits = []
        real_wait = task.wait_ocr

        def record_wait(box=None, match=None, time_out=0, **kw):
            waits.append(time_out)
            return real_wait(box=box, match=match, time_out=time_out, **kw)

        task.wait_ocr = record_wait

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, TIP])     # 有结算页，但伤害数字读不出
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', None))
        self.assertNotIn(15, waits)                      # 读不到伤害 ≠ 没等到结算：不触发超时补等

    def test_read_settle_damage_reads_big_numbers(self):
        """结算伤害：千分位逗号（半角/全角）照读，零星单个数字不算伤害。"""
        task = _fake_task()
        NUM = (0.508, 0.657)
        for text, want in (('64363257', 6436), ('64,363,257', 6436), ('64，363，257', 6436),
                           ('本次伤害 1', None), ('', None)):
            task.texts = [(*NUM, text)] if text else []
            self.assertEqual(task._read_settle_damage(), want, text)

    def test_battle_timeout_marks_failed(self):
        """战斗看护超时（结算永不出现）→ fight ('failed', None)，超时记账。"""
        import src.tasks.AbyssShadowsTask as ab
        real_time = ab.time

        class FakeClock:
            def __init__(self):
                self.t = real_time.time()

            def time(self):
                self.t += 50
                return self.t

        clock = FakeClock()
        ab.time = clock
        try:
            task = self._battle_task(mode="限时打满")
            task.texts = [TAG, CHALLENGE_BTN]   # 直接挑战、永不结算
            task.on_click = lambda kind, key: setattr(task, 'texts', [BATTLE_HP]) if key == '挑战' else None
            status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        finally:
            ab.time = real_time
        self.assertEqual((status, damage), ('failed', None))
        self.assertEqual(task._stat_dict.get('timeout_fight'), 1)

    def test_goto_popup_confirms_then_challenge(self):
        """跨暗域前往确认（点前往后出现）：确定 → 等挑战 → 点挑战 → 战斗。"""
        task = self._battle_task(mode="限时打满")
        order = []

        def on_click(kind, key):
            if kind == 'box' and key == '前往':
                order.append('go')
                task.texts.extend([(0.5, 0.397, '是否前往白藏主暗域挑战该怪物？'), CONFIRM])
            elif kind == 'ocr' and key == '确定':
                order.append('ok')
                task.remove_text('是否前往白藏主暗域挑战该怪物？')
                task.texts.append(CHALLENGE_BTN)
            elif kind == 'box' and key == '挑战':
                order.append('challenge')
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', 6436))
        self.assertEqual(order, ['go', 'ok', 'challenge'])

    def test_click_swallow_reclick_then_dead(self):
        """点卡被吞：清弹窗后补点一次仍无怪物页 → 判已击败跳过（防误判死怪补点在先）。"""
        task = self._battle_task()
        task.texts = []     # 点击后不出现怪物页
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('dead', None))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [('rel', task.CARDS[0]['click'])] * 2)

    def test_no_go_button_means_dead(self):
        """怪物页打开但无前往/挑战（他人刚击杀）：按已击败跳过。"""
        task = self._battle_task()
        task.texts = [TAG]
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'dead')
        self.assertTrue(any(label.startswith('判死') for label in task.snapshots))

    def test_fight_card_ensures_report_open_first(self):
        """点卡前先确保战报开着。怪物页叠在哪一层看来源：从战报点卡弹出时叠在战报上
        （关闭回战报），点过「前往」后叠在地图上（关闭回地图）；战斗结算也回地图。任务不断言
        上一步停在哪一层——上一次关过怪物页或打完一场回到地图时，直接点卡位会点空、把活卡
        误判死；战报打不开则本场失败、不点卡。"""
        task = self._battle_task(mode="限时打满")
        order = []
        task._open_report = lambda: order.append('report') or True

        def on_click(kind, key):
            order.append(kind)
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        task.texts = [TAG, CHALLENGE_BTN]
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(order[:2], ['report', 'rel'])        # 先开战报，再点卡
        task2 = self._battle_task(mode="限时打满")
        task2._open_report = lambda: False
        self.assertEqual(task2.fight_card(task2.CARDS[0], '神龙暗域#1'), ('failed', None))
        self.assertEqual(task2.clicks, [])                    # 战报打不开不点卡

    def test_close_monster_page_clicks_top_right_x(self):
        """关怪物页点右上红叉（通用 Daily_New_Cancel 复用）：左上返回箭头是外层地图页的
        组件，弹窗背景透明才看得见，点它关不掉怪物页。页没开着直接算已关、不点任何东西。"""
        task = _fake_task()
        self.assertTrue(task._close_monster_page())
        self.assertEqual(task.clicks, [])
        task.texts = [TAG]
        task.features = [(0.796, 0.158, 'Daily_New_Cancel')]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])      # 点红叉 → 类型签消失
        self.assertTrue(task._close_monster_page())
        self.assertEqual(task.clicks, [('feature', 'Daily_New_Cancel')])

    def test_close_monster_page_reports_failure(self):
        """红叉点不到、类型签还在 → 关闭失败返回 False；搜索框外的同名红叉不点。"""
        task = _fake_task()
        task.texts = [TAG]
        self.assertFalse(task._close_monster_page())
        task.features = [(0.90, 0.80, 'Daily_New_Cancel')]
        self.assertFalse(task._close_monster_page())
        self.assertNotIn(('feature', 'Daily_New_Cancel'), task.clicks)

    def test_close_report_clicks_top_right_x(self):
        """收尾关战报页点其右上红叉（不是左上返回——那是外层地图的退出钮）；战报没开着不点。"""
        task = _fake_task()
        task._close_report_if_open()
        self.assertEqual(task.clicks, [])
        task.texts = [(0.305, 0.236, '怪物分布')]
        task.features = [(0.914, 0.158, 'Daily_New_Cancel')]
        task._close_report_if_open()
        self.assertEqual(task.clicks, [('feature', 'Daily_New_Cancel')])

    def test_preset_swap_failure_fails_fight(self):
        """预设换队失败 → fight ('failed', None)；换队成功则锁阵容收 (LOCK_BOX, lock=True)。"""
        task = self._battle_task()
        task.config.update({"Preset Enable": True, "Team Name": "葛叶土"})
        task.switch_team_by_page_panel = lambda *a, **k: False
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'failed')
        lock_calls = []
        task2 = self._battle_task()
        task2.config.update({"Preset Enable": True, "Team Name": "葛叶土"})
        task2.switch_team_by_page_panel = lambda *a, **k: True
        task2.Lock_team = lambda box, lock=True, confirm=0: lock_calls.append((box, lock))
        task2.texts = [TAG, CHALLENGE_BTN]
        self.assertTrue(task2._deploy_preset_and_lock())
        self.assertEqual(lock_calls, [(task2.LOCK_BOX, True)])

    def test_no_reward_popup_checks_remember_then_confirms(self):
        """零奖励弹窗：勾「本次活动不再提醒」→ 确定 → 等挑战 → 正常进战斗。"""
        task = self._battle_task(mode="限时打满")
        task.texts.extend([TAG, GO_BTN])
        seen = []

        def on_click(kind, key):
            if kind == 'box' and key == '前往':
                seen.append('go')
                task.texts.extend([(0.5, 0.391, '无法获得奖励，是否继续挑战?'),
                                   (0.536, 0.5, '本次活动不再提醒'),
                                   CONFIRM])
            elif kind == 'rel' and key == task.NO_REMEMBER_POINT:
                seen.append('check')
            elif kind == 'ocr' and key == '确定':
                seen.append('ok')
                task.remove_text('无法获得奖励，是否继续挑战?')
                task.texts.append(CHALLENGE_BTN)
            elif kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(seen, ['go', 'check', 'ok'])
        self.assertIn('elite', task._type_exhausted)   # 零奖励弹窗=该类型奖励已耗尽

    def test_help_can_fight_when_rewards_are_exhausted(self):
        """回打或帮打仍可挑战零名额类型，账本中该类型的奖励名额已用完。"""
        task = self._battle_task(mode="限时打满")
        task.texts = [TAG, CHALLENGE_BTN, (0.88, 0.938, '奖励剩余0/6')]

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(task._type_exhausted, {'elite'})
        self.assertFalse(task._type_open('elite'))

    def test_impossible_reward_counter_is_ignored(self):
        task = self._battle_task()
        task.texts = [(0.88, 0.938, '奖励剩余8/6'), (0.88, 0.938, '奖励剩余0/0')]
        self.assertIsNone(task._read_reward_left())

    def test_read_score_strips_commas(self):
        """完整数字优先，带千分位的读数也只做一次 OCR。"""
        from unittest.mock import patch

        task = _fake_task()
        task.texts = [(0.162, 0.186, '3,083,419')]
        with patch.object(task, 'ocr', wraps=task.ocr) as ocr:
            self.assertEqual(task._read_score(), 308)
            ocr.assert_called_once()
        task.texts = [(0.162, 0.16, '3,083,419'), (0.162, 0.186, '5000000')]
        self.assertEqual(task._read_score(), 500)
        task.texts = []
        self.assertEqual(task._read_score(), 0)

    def test_read_hp(self):
        """怪物页血量百分比（真实帧取值 100.00/81.35/11.50，文字 @(0.502,0.750)）；
        提示行「减少50%」无小数点不匹配；读不出 None。"""
        task = _fake_task()
        HP = (0.502, 0.750)
        task.texts = [(*HP, '100.00%'), (0.5026, 0.6995, '血量减少50%')]
        self.assertEqual(task._read_hp(), 100.0)
        task.texts = [(*HP, '81.35%')]
        self.assertEqual(task._read_hp(), 81.35)
        task.texts = [(*HP, '11.50%')]
        self.assertEqual(task._read_hp(), 11.5)
        task.texts = [(0.5026, 0.6995, '血量减少50%')]
        self.assertIsNone(task._read_hp())
        task.texts = []
        self.assertIsNone(task._read_hp())


    def test_fight_card_defers_low_hp(self):
        """首扫（defer_hp）读到血量 11.5% < 阈值 30% → 关页延后不开打并记血量；
        补扫（defer_hp=False）照常打；血量读不出按不低处理。"""
        task = self._battle_task(mode="限时打满")
        task.texts = [TAG, CHALLENGE_BTN, (0.502, 0.750, '11.50%')]

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.clear()

        task.on_click = on_click
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=True),
                         ('deferred', 11.5))
        self.assertNotIn(('box', '挑战'), task.clicks)
        self.assertEqual(task._ledger.rec('神龙暗域#1', 'elite')['hp'], 11.5)
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=False)[0], 'ok')
        task.texts = [TAG, CHALLENGE_BTN]
        self.assertEqual(task.fight_card(task.CARDS[0], '神龙暗域#2', defer_hp=True)[0], 'ok')

    def test_tap_low_hp_exits_at_first_score(self):
        """《低血量打法》=摸一下：残血怪（11.5% < 延后阈值 30%）战斗内一出成绩就退——
        500 万远不到 5 档目标 6116 万也退出。默认「延后补打」没到目标不退；满血怪、
        限时打满（本就要打满一场）下摸一下都不生效。"""
        import src.tasks.AbyssShadowsTask as ab
        real = ab.time

        class Clock:
            t = real.time()

            def time(self):
                Clock.t += 50            # 看护循环几轮即到等待上限，不空转真实时间
                return Clock.t

        def run(mode, tactic, hp_text):
            ab.time = Clock()
            try:
                task = self._battle_task(mode=mode, tier="5档")
                task.config["Low HP Tactic"] = tactic
                task.texts = [TAG, CHALLENGE_BTN, (0.502, 0.750, hp_text), SCORE_NUM]

                def on_click(kind, key):
                    if kind == 'box' and key == '挑战':
                        task.texts = [SCORE_NUM, BATTLE_HP]
                    elif kind == 'rel' and key == EXIT_CENTER:
                        task.texts.append(CONFIRM)
                    elif kind == 'ocr' and key == '确定':
                        task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])     # 提前退出即结算
                    elif kind == 'rel' and key == CONTINUE_CENTER:
                        task.texts.clear()

                task.on_click = on_click
                status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1', defer_hp=False)
                return status, task.clicks.count(('rel', EXIT_CENTER))
            finally:
                ab.time = real

        self.assertEqual(run("奖励挡位", "摸一下", '11.50%'), ('ok', 1))
        self.assertEqual(run("奖励挡位", "延后补打", '11.50%'), ('failed', 0))   # 没到目标，等结算到超时
        self.assertEqual(run("奖励挡位", "摸一下", '100.00%'), ('failed', 0))    # 满血怪不受影响
        self.assertEqual(run("限时打满", "摸一下", '11.50%'), ('failed', 0))

    def test_reward_left_mismatch_rebuilds_slots(self):
        """怪物页「奖励剩余」校验账本：一致不动；对不上 → 该类型记录作废、名额按游戏侧
        重建并要求补扫；重建后游戏侧没动=空打，连续两次停打该类型。"""
        task = self._battle_task()
        task._ledger.fought('神龙暗域#1', 'elite', 10, reward=True)
        task._note_reward_left('elite', (5, 6))
        self.assertFalse(task._reopen)
        task._note_reward_left('elite', (6, 6))            # 游戏侧一只没打（换号/当天第二场）
        self.assertTrue(task._reopen)
        self.assertEqual((task._ledger.used('elite'), task._ledger.monsters), (0, {}))
        task._reopen = False
        task._ledger.fought('神龙暗域#1', 'elite', 10, reward=True)
        task._note_reward_left('elite', (6, 6))            # 游戏侧名额没动 → 空打一次
        self.assertEqual(task._ghost_miss['elite'], 1)
        task._ledger.fought('神龙暗域#2', 'elite', 10, reward=True)
        task._note_reward_left('elite', (6, 6))            # 再空打 → 连续两次停打
        self.assertIn('elite', task._type_exhausted)
        self.assertEqual(task._ledger.open_slots('elite', 6), 0)


@_requires_ok
class LoopAndResumeTest(unittest.TestCase):
    """两阶段主循环与可恢复：先打一轮恒 PASS、挑战结束即收、接管崩溃残留战斗、
    「打满一轮后」各行为、低血量延后、连打上限、账本续算。"""

    def _loop_task(self, alive=None):
        """主循环夹具：导航/战报/落盘全部桩化；默认「打满一轮后=退出」只跑阶段一。
        alive=callable(region) → 该区活卡列表（默认全区无活卡）。"""
        task = _fake_task()
        task.calls = []
        task.config["After Round"] = "退出"
        task.enter_region = lambda region: task.calls.append(('book', region)) or True
        task.selected_region = None
        task._report_region_selected = lambda region: task.selected_region == region

        def select_tab(kind, key):
            if kind == 'rel' and key in task.SIDE_POINTS.values():
                task.selected_region = next(region for region, point in task.SIDE_POINTS.items() if point == key)
                task.calls.append(('enter', task.selected_region))

        task.on_click = select_tab
        task._open_report = lambda: task.calls.append(('report',)) or True
        task._close_report_if_open = lambda: None
        task.wait_assembly = lambda: 'ready'
        task._ledger_load = lambda: None
        task.saves = []
        task._ledger_save = lambda: task.saves.append(1)
        task.plan_cards = lambda: (alive(task.selected_region) if alive else [], False)
        return task

    def test_all_dead_regions_pass_without_fights(self):
        task = self._loop_task()
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS])

    def test_first_round_skips_new_boss_with_no_reward_slots(self):
        task = self._loop_task(lambda region: [task.CARDS[5]])
        task.texts = [(0.33, 0.242, '首领'), CHALLENGE_BTN, (0.88, 0.938, '奖励剩余0/2')]
        task._close_monster_page = lambda: task.calls.append(('close_detail',)) or True
        task._deploy_preset_and_lock = lambda: self.fail('名额已满不应换队或开新场')
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.calls.count(('close_detail',)), 1)
        self.assertEqual(task._ledger.open_slots('boss', 2), 0)
        self.assertTrue(all(rec['fights'] == 0 for rec in task._ledger.monsters.values()))

    def test_cleared_regions_skipped_without_switching(self):
        """战报左列出现红蛋或「封」时，该区已全部打完，直接查看下一区。"""
        task = self._loop_task(lambda region: [] if region in ('神龙暗域', '白藏主暗域')
                               else self.fail(f'{region} 已打完不应排卡'))
        task.features = [(*_icon_center('孔雀暗域'), 'Abyss_Red_Egg'),
                         (*_icon_center('黑豹暗域'), 'Abyss_Region_Sealed')]
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', '神龙暗域'), ('enter', '白藏主暗域')])
        self.assertTrue(task._ledger.data['p1_done'])            # 照常走完阶段一

    def test_all_cleared_regions_finish_without_visits(self):
        """四个区全是「封」：一圈只读四次左列，不切区不排卡，按打完收工。"""
        task = self._loop_task(lambda region: self.fail('全区已打完不应排卡'))
        task.features = [(*_icon_center(r), 'Abyss_Region_Sealed') for r in task.BOOK_POINTS]
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'], [])
        self.assertEqual(task._ledger.monsters, {})

    def test_cleared_current_region_not_visited_on_resume(self):
        """崩溃恢复落在已打完的区：所在区不排卡（也不切区），从下一区续打。"""
        task = self._loop_task(lambda region: self.fail('已打完的区不应排卡')
                               if region == '孔雀暗域' else [])
        task.features = [(*_icon_center('孔雀暗域'), 'Abyss_Red_Egg')]
        self.assertTrue(task._hunt_loop(resume=('scene', '孔雀暗域')))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in ('白藏主暗域', '黑豹暗域', '神龙暗域')])

    def test_switch_that_hit_egg_skips_region(self):
        """切区点到的其实是红蛋（状态漏判，enter_region 返回 'done'）：该区按打完跳过。"""
        task = self._loop_task(lambda region: self.fail('点到红蛋的区不应排卡')
                               if region == '孔雀暗域' else [])
        select = task._switch_region_via_report

        def enter(region):
            return 'done' if region == '孔雀暗域' else select(region)

        task._switch_region_via_report = enter
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS if r != '孔雀暗域'])

    def test_finish_banner_ends_immediately(self):
        task = self._loop_task()
        task.wait_assembly = lambda: 'finish'
        task._alive_cards = lambda region: self.fail('挑战结束后不应再排卡')
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.calls, [('book', '神龙暗域')])

    def test_each_card_fought_once_per_region(self):
        """先打一轮：同区每卡只打一场（限时一场即换下一只），不重复打同一只；
        跨区名额封顶后整类跳过（精英 6/副将 4/首领 2）；每场后账本落盘。"""
        task = self._loop_task(lambda region: list(task.CARDS))
        task.config["Score Mode"] = "限时打满"
        fights = []
        task.fight_card = lambda c, k, **kw: fights.append(k) or ('ok', 100)
        self.assertTrue(task._hunt_loop())
        # 区1 全打 6 场；区2 再 6 场（精英 3+3=6 满、副将 2+2=4 满、首领 1+1=2 满）
        # → 区3/区4 三类全封顶，零场次
        self.assertEqual(len(fights), 12)
        self.assertEqual(len(set(fights)), len(fights))   # 无重复场次
        self.assertEqual(len(task.saves), 13)             # 12 场各存一次 + 阶段一收口
        led = task._ledger
        self.assertEqual([led.used(t) for t in ('elite', 'general', 'boss')], [6, 4, 2])
        self.assertTrue(led.data['p1_done'])
        self.assertEqual(led.monsters['神龙暗域#1']['fights'], 1)
        self.assertTrue(led.monsters['神龙暗域#1']['rw'])

    def test_enter_region_failure_fails_task(self):
        """点书册进场景失败 → 任务 False（调度记失败，不静默吞）。"""
        task = self._loop_task()
        task.enter_region = lambda region, first=False: False
        self.assertFalse(task._hunt_loop())

    def test_open_report_failure_fails_task(self):
        """战报打不开 → 任务 False。"""
        task = self._loop_task()
        task._open_report = lambda: False
        self.assertFalse(task._hunt_loop())

    def test_finish_banner_after_fight_stops_loop(self):
        """战后顶栏「挑战结束」复检命中 → 立即收工，不再进下一区。"""
        task = self._loop_task(lambda region: [task.CARDS[0]])
        task.config["Score Mode"] = "限时打满"
        task.fight_card = lambda c, k, **kw: ('ok', 100)
        task.texts = [(0.513, 0.105, '挑战结束 00:36')]
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.calls, [('book', '神龙暗域')])

    def test_finish_banner_checked_between_regions(self):
        """扫完一区后活动结束，不再选下一区。"""
        task = self._loop_task()
        def finish():
            task.texts = [(0.513, 0.105, '挑战结束 00:36')]
            return [], True

        task.plan_cards = finish
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'], [('enter', '神龙暗域')])
        self.assertTrue(task._finish)

    def test_finish_banner_checked_on_map_after_settlement(self):
        """战后回到怪物所在地图，直接查结束横幅。"""
        task = self._loop_task(lambda region: [task.CARDS[0]])
        task._close_monster_page = lambda: self.fail('结算返回地图后不应关闭怪物详情')
        task.config["Score Mode"] = "限时打满"
        fights = []

        def fight_then_banner(card, key, **kw):
            fights.append(key)
            task.texts = [(0.513, 0.105, '挑战结束 00:36')]         # 这场打完活动正好结束
            return 'ok', 100

        task.fight_card = fight_then_banner
        self.assertTrue(task._hunt_loop())
        self.assertEqual(len(fights), 1)
        # 战报只在开打前开过一次；战后读到横幅就不再开
        self.assertEqual([c for c in task.calls if c[0] == 'report'], [('report',)])
        self.assertTrue(task._finish)

    def test_fight_ledger_saved_even_if_report_reopen_fails(self):
        """战后战报打不开（任务失败）也不丢这一场的账：落盘先于导航。"""
        task = self._loop_task(lambda region: [task.CARDS[0]])
        task.config["Score Mode"] = "限时打满"
        task.fight_card = lambda c, k, **kw: ('ok', 100)

        def report():
            task.calls.append(('report',))
            return len([c for c in task.calls if c[0] == 'report']) <= 1     # 战后那一次打不开

        task._open_report = report
        self.assertFalse(task._hunt_loop())
        self.assertEqual(task.saves, [1])
        self.assertEqual(task._ledger.monsters['神龙暗域#1']['fights'], 1)

    def test_wait_assembly_states(self):
        """集结等待三态：挑战结束→finish；无集结签→ready；超时 fail-open→ready。"""
        task = _fake_task()
        task.texts = [(0.513, 0.105, '挑战结束 00:36')]
        self.assertEqual(task.wait_assembly(), 'finish')
        task.texts = []
        self.assertEqual(task.wait_assembly(), 'ready')
        task.texts = [(0.51, 0.104, '集结中 02:25')]
        task.ASSEMBLY_WAIT = 0
        self.assertEqual(task.wait_assembly(), 'ready')

    def test_wait_assembly_ignores_single_frame_miss(self):
        """「集结中」单帧漏读：下一拍又读到 → 继续等；连续两拍不见才放行
        （单帧漏读就放行会提前开打、把活动截止算早）。"""
        task = _fake_task()
        polls = {'n': 0}
        real_ocr = task.ocr

        def flaky_ocr(box=None, match=None, **kw):
            polls['n'] += 1
            task.texts = [(0.51, 0.104, '集结中 02:25')] if polls['n'] in (2, 3) else []
            return real_ocr(box=box, match=match, **kw)

        task.ocr = flaky_ocr
        self.assertEqual(task.wait_assembly(), 'ready')
        self.assertEqual(polls['n'], 5)             # 漏读一拍 → 读到两拍 → 连续两拍不见

    def test_late_entry_and_resume_use_the_visible_attack_timer(self):
        for resume in (None, ('scene', '神龙暗域')):
            with self.subTest(resume=resume):
                task = self._loop_task()
                task.wait_assembly = lambda: AbyssShadowsTask.wait_assembly(task)
                task.texts = [(0.51, 0.105, '进攻中00:27')]
                task._alive_cards = lambda region: self.fail('进入收尾窗口后不应再挑怪')
                self.assertTrue(task._hunt_loop(resume=resume))
                self.assertTrue(task._finish)

    def test_resume_from_open_monster_detail(self):
        for notice in ('finish', 'busy', None):
            with self.subTest(notice=notice):
                task = self._loop_task()
                task.texts = [(0.33, 0.242, '首领'), CHALLENGE_BTN]
                task._challenge_notice = lambda: notice
                task._close_monster_page = lambda: task.calls.append(('close_detail',)) or True
                self.assertTrue(task._hunt_loop(resume=('scene', '黑豹暗域')))
                self.assertEqual(task.calls[0], ('close_detail',))
                self.assertEqual(task._finish, notice == 'finish')
                self.assertEqual(('report',) in task.calls, notice != 'finish')

    def test_captured_deadline_survives_a_hidden_timer(self):
        from unittest.mock import patch

        task = _fake_task()
        with patch('src.tasks.AbyssShadowsTask.time.time', return_value=1000):
            for text in ('集结中 02:25', '01:23', '进攻中01:83', '进攻中 30:01'):
                task.texts = [(0.51, 0.105, text)]
                task._check_finish()
                self.assertIsNone(task._deadline)
            task.texts = [(0.49, 0.105, '进攻中'), (0.54, 0.105, '01:23')]
            task._check_finish()
            self.assertEqual(task._deadline, 1083)
            self.assertFalse(task._finish)
        with patch('src.tasks.AbyssShadowsTask.time.time', return_value=1040):
            task.texts = []
            task._check_finish()
            self.assertTrue(task._finish)

    def test_resume_battle_collects_then_continues(self):
        """崩溃恢复-战斗内：先收完接管场（无成绩提前退出）再从所在区环形续打。"""
        task = self._loop_task()
        watched = []
        task._battle_watch = lambda card, key, target=None: watched.append((card, key, target)) or (True, 55)
        self.assertTrue(task._hunt_loop(resume=('battle', '孔雀暗域')))
        self.assertEqual(watched, [({'type': 'elite'}, '恢复场', None)])
        # 所在区（孔雀）不切区；其后环形 白藏主 → 黑豹 → 神龙（回到首区补未占的名额）
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in ('孔雀暗域', '白藏主暗域', '黑豹暗域', '神龙暗域')])

    def test_resume_scene_continues_cyclic(self):
        """崩溃恢复-场景内：所在区不切区，其后环形推进回到首区前的区。"""
        task = self._loop_task()
        self.assertTrue(task._hunt_loop(resume=('scene', '白藏主暗域')))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in ('白藏主暗域', '黑豹暗域', '神龙暗域', '孔雀暗域')])

    def test_settlement_resume_reenters_named_region_before_fighting(self):
        task = self._loop_task()
        task._close_monster_page = lambda: self.fail('恢复结算后已在地图上')
        task._settle_click_through = lambda: (True, 6436)
        self.assertTrue(task._hunt_loop(('settlement', None)))
        self.assertEqual([r for action, *r in task.calls if action == 'enter'],
                         [[region] for region in task.BOOK_POINTS])
        task._settle_click_through = lambda: (False, None)
        self.assertFalse(task._hunt_loop(('settlement', None)))

    def test_resume_confirms_pending_exit_before_watching_battle(self):
        task = self._loop_task()
        task.texts = [(0.5, 0.4, '确认退出战斗吗？'), CONFIRM]
        task._battle_watch = lambda *a, **kw: (('ocr', '确定') in task.clicks, None)
        self.assertTrue(task._hunt_loop(('battle', None)))

    def test_resume_scene_missing_region_falls_back_to_first(self):
        """崩溃恢复-区名读不出：回退首区续打（后续区正常切）。"""
        task = self._loop_task()
        self.assertTrue(task._hunt_loop(resume=('scene', None)))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS])

    def test_dead_card_blacklisted_after_two_strikes(self):
        """同卡连续两次判死（点卡开不了页）→ 拉黑不再选，防章漏判死循环。"""
        task = self._loop_task(lambda region: [task.CARDS[0]] if f"{region}#1" not in task._skip_keys
                               else [])
        count = {'n': 0}

        def fake_fight(c, k, **kw):
            count['n'] += 1
            return 'dead', None

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        # 拉黑按 '区#卡位' 键：每区两连死后拉黑该卡，切下区重新计数 → 4 区 × 2 = 8
        self.assertEqual(count['n'], 8)

    def test_resume_state_detection(self):
        task = _fake_task()
        self.assertIsNone(task._resume_state())
        task.texts = [(0.086, 0.141, '当前成绩')]
        self.assertIsNone(task._resume_state())
        task.texts = [(0.5, 0.044, '神龙暗域')]
        self.assertEqual(task._resume_state(), ('scene', '神龙暗域'))
        # 战斗 HUD 共享血池锚（首段伤害打出前、「当前成绩」标签未出现的崩溃窗口）；
        # 裁剪 OCR 会把斜杠读成 7（真实帧 275 形态），两种写法都要认
        task.texts = [(0.5, 0.044, '59532328/67200000')]
        self.assertEqual(task._resume_state(), ('battle', None))
        task.texts = [(0.5, 0.044, '53558917767200000')]
        self.assertEqual(task._resume_state(), ('battle', None))
        task.texts = [(0.5, 0.044, '206678/336570')]
        self.assertIsNone(task._resume_state())
        task.texts = [(0.5, 0.044, '集结中 02:12')]
        self.assertIsNone(task._resume_state())

    def test_stop_during_first_round_does_not_persist_completion(self):
        from ok import TaskDisabledException

        task = self._loop_task()

        def stop_during_pass(*args, **kwargs):
            task._enabled = False
            return True

        task._pass_regions = stop_during_pass
        with self.assertRaises(TaskDisabledException):
            task._first_round()
        self.assertFalse(task._ledger.data['p1_done'])

    # ---- 「打满一轮后」行为 ----
    def _refight_task(self, after):
        """只有神龙有 3 只精英活卡；每场伤害按卡固定（e1=300/e2=100/e3=400 万）。"""
        task = self._loop_task(lambda region: task.CARDS[:3] if region == '神龙暗域' else [])
        task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "2档",   # 目标 437 万
                            "Difficulty": "难", "General Tier": "不打", "Boss Tier": "不打",
                            "After Round": after})
        dmg = {'神龙暗域#1': 300, '神龙暗域#2': 100, '神龙暗域#3': 400}
        fights = []
        task.fight_card = lambda c, k, **kw: fights.append(k) or ('ok', dmg[k])
        return task, fights

    def test_after_round_quit(self):
        """打满一轮后=退出：阶段一打完即收工，不再加场。"""
        task, fights = self._refight_task("退出")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3'])

    def test_after_round_refight_cheapest_first_until_target(self):
        """回打达标：距下一档最近的先补，达标即换；全部达标收工。"""
        task, fights = self._refight_task("回打达标")
        self.assertTrue(task._hunt_loop())
        # 阶段一各一场后：e3=400（差 37）、e1=300（差 137）、e2=100（差 337）
        self.assertEqual(fights[3:], ['神龙暗域#3', '神龙暗域#1'] + ['神龙暗域#2'] * 4)
        led = task._ledger
        self.assertEqual([led.total(led.monsters[k]) for k in ('神龙暗域#1', '神龙暗域#2', '神龙暗域#3')],
                         [600, 500, 800])
        self.assertEqual(task._pick_refight(task.CARDS[:3], '神龙暗域'), [])
        self.assertEqual(led.used('elite'), 3)             # 回打不重复占名额

    def test_after_round_refight_respects_cap(self):
        """同怪连打上限=1：回打一场即封顶换下一只（默认 0=不限见上一例）。"""
        task, fights = self._refight_task("回打达标")
        task.config["Refight Cap"] = 1
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3'])

    def test_after_round_help_passes_until_nothing_left(self):
        """帮打：不看目标，活卡轮流打到没有能打的怪为止（限时模式「回打达标」等同帮打）。"""
        task = self._loop_task()
        task.config.update({"Score Mode": "限时打满", "After Round": "回打达标"})
        state = {'alive': 2}
        card = task.CARDS[0]
        task._alive_cards = lambda region: [card] if region == '神龙暗域' and state['alive'] else []
        fights = []

        def fake_fight(c, k, **kw):
            fights.append(kw.get('early_exit'))
            state['alive'] -= 1
            return 'ok', 100

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, [True, False])     # 阶段一 1 场 + 帮打一圈 1 场，随后无活卡
        self.assertEqual(task._ledger.monsters['神龙暗域#1']['fights'], 2)

    def test_after_round_refight_then_help(self):
        """回打达标后帮打：先补到达标，再把活怪按顺序轮流打一圈（这里打完怪就没了）。"""
        task, fights = self._refight_task("回打达标后帮打")
        state = {'left': 12}                   # 神龙三怪合计还能被打 12 场
        task._alive_cards = lambda region: (task.CARDS[:min(3, state['left'])]
                                            if region == '神龙暗域' else [])
        dmg = {'神龙暗域#1': 300, '神龙暗域#2': 100, '神龙暗域#3': 400}

        def fake_fight(c, k, **kw):
            fights.append(k)
            state['left'] -= 1
            return 'ok', dmg[k]

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3',      # 一轮
                                  '神龙暗域#3', '神龙暗域#1'] + ['神龙暗域#2'] * 4   # 回打
                                 + ['神龙暗域#1', '神龙暗域#2', '神龙暗域#3'])   # 帮打一圈

    # ---- 打死为止与连打上限 ----
    def _kill_task(self, cap, lives):
        task = self._loop_task()
        task.config.update({"Score Mode": "打死为止", "Refight Cap": cap})
        card = task.CARDS[0]
        state = {'lives': lives}
        task._alive_cards = lambda region: [card] if region == '神龙暗域' and state['lives'] else []

        def fake_fight(c, k, **kw):
            state['lives'] -= 1
            return 'ok', 100

        task.fight_card = fake_fight
        return task

    def test_kill_mode_unlimited_until_dead(self):
        """打死为止默认不限：同怪连打到已击败（章出现）才换，名额只占一次。"""
        task = self._kill_task(0, lives=3)
        self.assertTrue(task._hunt_loop())
        rec = task._ledger.monsters['神龙暗域#1']
        self.assertEqual((rec['fights'], rec['rw'], task._ledger.used('elite')), (3, True, 1))

    def test_kill_mode_cap_stops_focusing(self):
        """连打上限=2：打满 2 场仍未击败即换下一只。"""
        task = self._kill_task(2, lives=9)
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task._ledger.monsters['神龙暗域#1']['fights'], 2)

    # ---- 低血量延后 / 账本续算 ----
    def test_low_hp_deferred_then_swept(self):
        """首扫读到低血量 → 关页延后，其余照打；全区扫完再回头补扫这些怪。"""
        task = self._loop_task(lambda region: list(task.CARDS[:3]) if region == '神龙暗域' else [])
        task.config["Score Mode"] = "限时打满"
        calls = []

        def fake_fight(card, key, **kw):
            calls.append((key, kw.get('defer_hp')))
            if kw.get('defer_hp') and card['idx'] == 0:
                task._ledger.rec(key, 'elite')['hp'] = 11.5
                return 'deferred', 11.5
            return 'ok', 100

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(calls, [('神龙暗域#1', True), ('神龙暗域#2', True), ('神龙暗域#3', True),
                                 ('神龙暗域#1', False)])
        self.assertEqual(task._ledger.used('elite'), 3)

    def test_no_sweep_when_nothing_deferred(self):
        task = self._loop_task(lambda region: list(task.CARDS[:3]) if region == '神龙暗域' else [])
        task.config["Score Mode"] = "限时打满"
        task.fight_card = lambda c, k, **kw: ('ok', 100)
        self.assertTrue(task._hunt_loop())
        # 首扫一圈 4 区（含书册进场），无延后 → 不再补扫（有延后会再切 4 次）
        self.assertEqual(len([c for c in task.calls if c[0] == 'enter']), 4)

    def test_ledger_done_skips_first_round(self):
        """重启续算：账本已标记一轮打完 → 直接进入「打满一轮后」阶段，不再重打一轮。"""
        task, fights = self._refight_task("回打达标")
        led = AbyssLedger()
        for key, dmg in (('神龙暗域#1', 300), ('神龙暗域#2', 100), ('神龙暗域#3', 400)):
            led.fought(key, 'elite', dmg, reward=True)
        led.data['p1_done'] = True
        task._ledger_load = lambda: setattr(task, '_ledger', led)
        self.assertTrue(task._hunt_loop())
        self.assertEqual(fights, ['神龙暗域#3', '神龙暗域#1'] + ['神龙暗域#2'] * 4)

    def test_ledger_reopen_after_game_side_mismatch(self):
        """阶段二里怪物页「奖励剩余」与账本对不上（同实例换了号）→ 该类型名额按游戏侧
        重建、回头补一轮；重建后的战斗重新占名额并记账。"""
        task = self._loop_task()
        task.config.update({"Score Mode": "限时打满", "After Round": "帮打"})
        led = AbyssLedger()
        led.fought('神龙暗域#1', 'elite', 100, reward=True)
        led.fought('神龙暗域#2', 'elite', 100, reward=True)
        led.data['p1_done'] = True
        task._ledger_load = lambda: setattr(task, '_ledger', led)
        game = {'used': 0}                      # 这个号其实一只都没打过
        task._alive_cards = lambda region: (task.CARDS[:2] if region == '神龙暗域'
                                            and game['used'] < 2 else [])
        fights = []

        def fake_fight(card, key, **kw):
            fights.append(key)
            # 怪物页在开打前读到游戏侧「奖励剩余 (6-已打)/6」
            AbyssShadowsTask._note_reward_left(task, 'elite', (6 - game['used'], 6))
            game['used'] += 1
            return 'ok', 100

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        # 第一场读到 6/6（账本记已用 2）→ 重建为 0 并要求补一轮；此后两场各占一个名额
        self.assertEqual(fights, ['神龙暗域#1', '神龙暗域#2'])
        self.assertEqual(task._ledger.used('elite'), 2)
        self.assertTrue(all(task._ledger.monsters[k]['rw'] for k in ('神龙暗域#1', '神龙暗域#2')))
        self.assertTrue(task._ledger.data['p1_done'])

    # ---- 活动级截止（「挑战结束」横幅 OCR 漏读的硬兜底）----
    def _endless_task(self):
        """怪永远打不完的帮打场景：每场 60 秒（假时钟），没有「挑战结束」横幅。"""
        import src.tasks.AbyssShadowsTask as ab
        task = self._loop_task(lambda region: [task.CARDS[0]] if region == '神龙暗域' else [])
        task.config.update({"Score Mode": "限时打满", "After Round": "帮打"})
        clock = {'t': 1_000_000.0}

        class FakeTime:
            @staticmethod
            def time():
                return clock['t']

        def fake_fight(card, key, **kw):
            clock['t'] += 60          # 每场战斗推进 60 秒
            return 'ok', 100

        task.fight_card = fake_fight
        return task, ab, FakeTime, clock

    def test_deadline_stops_help_stage(self):
        """亲历集结结束 → 设 30 分钟截止；横幅从未出现时，截止前 FIGHT_RESERVE 起不再开新场
        （帮打不会再无限开新场），手头一场打完即收工。不为一场预留整场时间——挑战期在
        战斗中结束照常结算。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            self.assertTrue(task._hunt_loop())
        finally:
            ab.time = real
        # 每场 60 秒：截止前 45 秒起不再开新场 → 共开 30 场，最后一场恰好打到截止时刻
        self.assertGreaterEqual(len([c for c in task.calls if c[0] == 'report']), 28)
        self.assertLessEqual(clock['t'] - 1_000_000.0, task.CHALLENGE_SECS)
        self.assertTrue(task._finish)

    def test_no_deadline_on_resume_path(self):
        """崩溃恢复路径不知道活动何时开场 → 不设截止（只靠「挑战结束」横幅）。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            # 恢复路径没有截止：这里让第 5 场后横幅出现，验证收工靠的是横幅而非时间
            inner = task.fight_card
            n = {'i': 0}

            def fight_then_banner(card, key, **kw):
                n['i'] += 1
                if n['i'] >= 5:
                    task.texts = [(0.513, 0.105, '挑战结束 00:36')]
                return inner(card, key, **kw)

            task.fight_card = fight_then_banner
            self.assertTrue(task._hunt_loop(resume=('scene', '孔雀暗域')))
        finally:
            ab.time = real
        self.assertIsNone(task._deadline)
        self.assertEqual(n['i'], 5)
        self.assertTrue(task._finish)

    def test_late_entry_with_hidden_timer_uses_an_upper_bound(self):
        """迟到进场（到场时集结已结束）没法亲历开场 → 按「此刻=开场」给一个上界：
        真实截止只会更早（最多早一个迟到量），届时由横幅收工；兜底范围缩小但仍有上界。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            self.assertTrue(task._hunt_loop())
        finally:
            ab.time = real
        self.assertEqual(task._deadline, 1_000_000.0 + task.CHALLENGE_SECS)

    def test_failed_entry_in_ending_window_finishes(self):
        """收尾窗口（截止前 FIGHT_RESERVE+ENDING_SLACK）内进场失败——多为跑图途中挑战期
        结束、点挑战无效——按活动结束收工（任务 True），且不反复进场。"""
        task, ab, FakeTime, clock = self._endless_task()
        real = ab.time
        ab.time = FakeTime
        try:
            window = 1_000_000.0 + task.CHALLENGE_SECS - task.FIGHT_RESERVE - task.ENDING_SLACK
            inner = task.fight_card
            failed = []

            def fail_inside_window(card, key, **kw):
                if clock['t'] > window:
                    failed.append(key)
                    return 'failed', None
                return inner(card, key, **kw)

            task.fight_card = fail_inside_window
            self.assertTrue(task._hunt_loop())
        finally:
            ab.time = real
        self.assertEqual(len(failed), 1)            # 只失败这一次就收工
        self.assertTrue(task._finish)

    def test_failed_entry_outside_window_fails_task(self):
        """窗口之前的进场失败照旧判任务失败；崩溃恢复路径没设截止，同样不放宽。"""
        for resume in (None, ('scene', '孔雀暗域')):
            with self.subTest(resume=resume):
                task, ab, FakeTime, clock = self._endless_task()
                clock['t'] = 10_000_000.0       # 距开场很久：恢复路径下没有截止，不能据时间放宽
                real = ab.time
                ab.time = FakeTime
                try:
                    task.fight_card = lambda c, k, **kw: ('failed', None)
                    self.assertFalse(task._hunt_loop(resume=resume))
                    self.assertFalse(task._finish)
                finally:
                    ab.time = real


@_requires_ok
@unittest.skipUnless(os.path.isdir(_ASSET_LIB), "需要本地素材库（怪物页血条真实帧）")
class HpFillRatioTest(unittest.TestCase):
    """血量像素兜底：条上文字 OCR 失败时量血条红色填充占比。真实帧验证——五帧怪物页与
    条上文字读数一致（≤0.15 个百分点），非怪物页一律定位不到（None），重采样分辨率稳定。"""

    def test_fill_ratio_matches_bar_text(self):
        from src.tasks.abyss_vision import hp_fill_ratio
        for num, want in (('270', 100.0), ('271', 100.0), ('278', 81.35), ('279', 100.0), ('289', 11.5)):
            with self.subTest(frame=num):
                got = hp_fill_ratio(_asset_frame(num))
                self.assertIsNotNone(got)
                self.assertLessEqual(abs(got - want), 0.15)

    def test_resampled_resolutions(self):
        import cv2
        from src.tasks.abyss_vision import hp_fill_ratio
        for height, width in ((720, 1280), (1440, 2560)):
            for num, want in (('278', 81.35), ('289', 11.5)):
                with self.subTest(frame=num, res=height):
                    img = cv2.resize(_asset_frame(num), (width, height), interpolation=cv2.INTER_CUBIC)
                    got = hp_fill_ratio(img)
                    self.assertIsNotNone(got)
                    self.assertLessEqual(abs(got - want), 0.3)

    def test_non_monster_pages_return_none(self):
        import numpy as np
        from src.tasks.abyss_vision import hp_fill_ratio
        for num in ('274', '275', '276', '280', '281', '283', '284', '285', '287', '290', '292',
                    '261', '268', '272', '286'):
            with self.subTest(frame=num):
                self.assertIsNone(hp_fill_ratio(_asset_frame(num)))
        self.assertIsNone(hp_fill_ratio(np.zeros((1080, 1920, 3), np.uint8)))   # 测试桩假帧


_requires_report_frames = unittest.skipUnless(_ASSET_LIB.is_dir(), "需要本地战报素材")


@_requires_ok
class RegionStateFrameTest(unittest.TestCase):
    """用运行时模板验证战报左列的红蛋与封印，以及怪物卡片上的已击败印章。"""

    CLEARED = {'290': ('白藏主暗域', 'egg'), '291': ('白藏主暗域', 'sealed')}   # 帧 → (区, 状态)

    def setUp(self):
        from ok.feature.FeatureSet import FeatureSet
        assets = os.path.join(REPO_ROOT, 'assets')
        # 与运行时同参（src/config.py template_matching：方差 0.002、默认阈值 0.8）
        fs = FeatureSet(False, os.path.join(assets, 'coco_annotations.json'), 0.002, 0.002,
                        default_threshold=0.8, template_folder=os.path.join(assets, 'templates'))
        self.task = _vision_task(feature_set=fs)

    def test_stamp_over_red_portrait(self):
        import cv2
        import numpy as np

        crop = Path(__file__).with_name('fixtures') / 'abyss_elite_cards.png'
        portraits = cv2.imdecode(np.fromfile(crop, np.uint8), cv2.IMREAD_COLOR)
        report = np.zeros((1080, 1920, 3), dtype=np.uint8)
        report[610:750, 650:1150] = portraits
        for w, h in ((1920, 1080), (1280, 720), (2560, 1440)):
            with self.subTest(size=(w, h)):
                self.task.executor.method = SimpleNamespace(width=w, height=h)
                self.task.executor.frame = cv2.resize(report, (w, h), interpolation=cv2.INTER_CUBIC)
                self.assertFalse(self.task._card_sealed(self.task.CARDS[0]))
                self.assertTrue(self.task._card_sealed(self.task.CARDS[1]))

    @_requires_report_frames
    def test_states_on_real_frames(self):
        for size in ((1920, 1080), (2560, 1440), (1280, 720)):
            for num in ('284', '285', '287', '290', '291'):
                _set_vision_frame(self.task, num, size)
                for region in AbyssShadowsTask.BOOK_POINTS:
                    want = self.CLEARED.get(num)
                    want = want[1] if want and want[0] == region else None
                    with self.subTest(frame=num, region=region, size=size):
                        self.assertEqual(self.task.region_state(region), want)

    @_requires_report_frames
    def test_card_stamps_on_real_reports(self):
        # 卡位按 CARDS 排列，自下而上、同排从左到右。奖励弹窗盖住底层红章。
        defeated = {'284': {2}, '285': {0, 1, 2}, '287': {1, 2, 3, 4},
                    '290': {0, 1, 2, 3, 4, 5}, '291': set(), '281': set()}
        for size in ((1920, 1080), (2560, 1440), (1280, 720)):
            for num, expected in defeated.items():
                with self.subTest(frame=num, size=size):
                    _set_vision_frame(self.task, num, size)
                    hits = {card['idx'] for card in self.task.CARDS if self.task._card_sealed(card)}
                    self.assertEqual(hits, expected)

    @_requires_report_frames
    def test_selected_report_region(self):
        for size in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            for num, region in (('284', '孔雀暗域'), ('285', '神龙暗域'), ('287', '白藏主暗域'),
                                ('290', None), ('291', None)):
                with self.subTest(frame=num, size=size):
                    _set_vision_frame(self.task, num, size)
                    selected = [r for r in self.task.SIDE_POINTS if self.task._report_region_selected(r)]
                    self.assertEqual(selected, [region] if region else [])


def _ocr_replay_task():
    from tools.ocr_audit import _create_engine

    engine = _create_engine(None)
    return _vision_task(
        config={'ocr': {'default': {'lib': 'onnxocr'}}}, ocr_po_translation=None, text_fix={},
        debug=False, blocked_by_pause=lambda: False, ocr_lib=lambda lib: engine,
    )


@_requires_ok
@unittest.skipUnless(find_spec('onnxocr'), "需要应用 OCR")
class ChallengeNoticeFrameTest(unittest.TestCase):
    def test_cropped_refusals_at_supported_sizes(self):
        import cv2
        import numpy as np

        task = _ocr_replay_task()
        crop = Path(__file__).with_name('fixtures') / 'abyss_challenge_notices.png'
        sheet = cv2.imdecode(np.fromfile(crop, dtype=np.uint8), cv2.IMREAD_COLOR)
        x, y, right, bottom = task.CHALLENGE_NOTICE_BOX
        for pixels, expected in zip(np.vsplit(sheet, 2), ('busy', 'finish'), strict=True):
            frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
            frame[int(1080 * y):int(1080 * bottom), int(1920 * x):int(1920 * right)] = pixels
            for w, h in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
                with self.subTest(size=(w, h), expected=expected):
                    task.executor.method = SimpleNamespace(width=w, height=h)
                    task.executor.frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_CUBIC)
                    self.assertEqual(task._challenge_notice(), expected)


@_requires_ok
@unittest.skipUnless(os.path.isdir(_ASSET_LIB) and find_spec('onnxocr'), "需要本地截图和应用 OCR")
class AbyssOcrFrameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task = _ocr_replay_task()

    def test_challenge_notice_ignores_monster_battle_and_popup_text(self):
        for number in ('270', '271', '274', '275', '276', '277', '278', '279', '286', '288', '289', '293'):
            with self.subTest(frame=number):
                _set_vision_frame(self.task, number)
                self.assertIsNone(self.task._challenge_notice())

    def test_monster_page(self):
        for num, expected in (
            ('270', (True, 100.0, (6, 6))),
            ('278', (True, 81.35, (4, 4))),
            ('279', (True, 100.0, (2, 2))),
            ('289', (True, 11.5, (1, 6))),
            ('269', (False, None, None)),
            ('281', (False, None, None)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.assertEqual((self.task._monster_page_open(), self.task._read_hp(),
                                  self.task._read_reward_left()), expected)

    def test_resume_state_uses_abyss_battle_signatures(self):
        for num, expected in (
            ('76', None), ('211', None), ('274', ('battle', None)), ('275', ('battle', None)),
            ('276', ('battle', None)), ('277', ('settlement', None)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.assertEqual(self.task._resume_state(), expected)

    def test_switch_region_from_report_preview(self):
        from unittest.mock import patch

        task = self.task
        _set_vision_frame(task, '284')
        self.assertEqual(task._current_region_name(), '孔雀暗域')

        def select_tab(x, y, **_):
            self.assertEqual((x, y), task.SIDE_POINTS['神龙暗域'])
            _set_vision_frame(task, '285')

        with (patch.object(task, 'click_relative', side_effect=select_tab) as select,
              patch.object(task, 'region_state', return_value=None),
              patch.object(task, 'wait_click_ocr') as click_text):
            self.assertTrue(task._switch_region_via_report('孔雀暗域'))
            select.assert_not_called()
            self.assertTrue(task._switch_region_via_report('神龙暗域'))
            self.assertTrue(task._report_region_selected('神龙暗域'))
            self.assertEqual(task._current_region_name(), '孔雀暗域')
            select.assert_called_once()
            click_text.assert_not_called()

    def test_fight_card_rejects_a_different_monster_type(self):
        from unittest.mock import patch

        _set_vision_frame(self.task, '270')
        def read(match, box, **_):
            return self.task.ocr(match=match, box=box)

        with (patch.object(self.task, '_switch_region_via_report', return_value=True),
              patch.object(self.task, 'click_relative'), patch.object(self.task, 'log_warning'),
              patch.object(self.task, 'wait_ocr', side_effect=read),
              patch.object(self.task, '_close_monster_page') as close):
            result = self.task.fight_card(self.task.CARDS[3], '神龙暗域#4')
            self.assertEqual(result, ('failed', None))
            close.assert_called_once_with()

    def test_deferred_remote_card_reselects_tab_after_return(self):
        from unittest.mock import patch

        task = self.task
        region = '神龙暗域'
        card = task.CARDS[3]
        _set_vision_frame(task, '284')
        clicks = []

        def click(x, y, **_):
            clicks.append((x, y))
            if (x, y) == task.SIDE_POINTS[region]:
                _set_vision_frame(task, '285')
            else:
                self.assertEqual((x, y), card['click'])
                self.assertTrue(task._report_region_selected(region))
                _set_vision_frame(task, '278')

        with (patch.object(task, '_ledger', AbyssLedger()),
              patch.object(task, 'config', dict(task.default_config, **{'Low HP Skip': 90})),
              patch.object(task, 'region_state', return_value=None),
              patch.object(task, 'click_relative', side_effect=click),
              patch.object(task, 'wait_ocr', side_effect=lambda match, box, **_: task.ocr(match=match, box=box)),
              patch.object(task, '_close_monster_page', side_effect=lambda: _set_vision_frame(task, '284')),
              patch.object(task, 'plan_cards', return_value=([card], False)) as read_cards):
            self.assertEqual(task._fight_once(region, card, defer_hp=True), 'deferred')
            self.assertEqual(task._ledger.monsters['神龙暗域#4']['hp'], 81.35)
            self.assertNotIn('孔雀暗域#4', task._ledger.monsters)
            self.assertTrue(task._report_region_selected('孔雀暗域'))
            self.assertEqual(task._alive_cards(region), [card])
            self.assertTrue(task._report_region_selected(region))
            read_cards.assert_called_once()
            self.assertEqual(clicks, [task.SIDE_POINTS[region], card['click'], task.SIDE_POINTS[region]])

    def test_cross_region_walk_and_reward_confirmation(self):
        from unittest.mock import patch

        task = self.task
        _set_vision_frame(task, '270')
        clicks = []
        frames = iter(('288', '289', '286', '274'))
        def read(match, box, **_):
            return task.ocr(match=match, box=box)

        def click(hit, **_):
            clicks.append(hit.name)
            _set_vision_frame(task, next(frames))

        def click_text(match, box, **_):
            hits = read(match, box)
            if hits:
                click(hits[0])
            return bool(hits)

        with (patch.object(task, 'wait_until', side_effect=lambda cond, **kw: cond()),
              patch.object(task, 'wait_ocr', side_effect=read),
              patch.object(task, 'wait_click_ocr', side_effect=click_text),
              patch.object(task, 'click_box', side_effect=click),
              patch.object(task, 'click_relative') as remember, patch.object(task, '_close_type') as close_type,
              patch.object(task, 'change_auto'), patch.object(task, '_fight_target', return_value=(None, None)),
              patch.object(task, '_battle_watch', return_value=(True, None)), patch.object(task, '_enabled', True)):
            self.assertEqual(task._fight_from_page(task.CARDS[0], '神龙暗域#1'), ('ok', None))
            self.assertEqual(clicks, ['前往', '确定', '挑战', '确定'])
            remember.assert_called_once_with(*task.NO_REMEMBER_POINT, after_sleep=0.6)
            close_type.assert_called_once_with('elite', '零奖励确认弹窗')

    def test_battle_score_and_settlement_damage(self):
        for num, expected in (
            ('274', (0, None)), ('275', (308, None)), ('277', (0, 6436)), ('281', (0, None)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.assertEqual((self.task._read_score(), self.task._read_settle_damage()), expected)

    def test_boss_hp_bar(self):
        from src.tasks.abyss_vision import bar_max_hp

        for num, expected in (
            ('274', 67_200_000), ('275', 67_200_000), ('276', 67_200_000),
            ('268', None), ('269', None), ('277', None),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                box = self.task.box_of_screen(*self.task.BOSS_HP_BOX)
                texts = [hit.name for hit in self.task.ocr(box=box)]
                self.assertEqual(bar_max_hp(texts, 'elite'), expected)

    def test_finish_banner(self):
        for num, expected in (('268', False), ('284', False), ('293', True), ('277', False)):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                self.task._finish = False
                self.task._deadline = None
                self.task._check_finish()
                self.assertEqual(self.task._finish, expected)

    def test_popup_text_distinguishes_entry_prompts(self):
        from src.tasks.AbyssShadowsTask import _GOTO_RE, _NO_REWARD_RE

        for num, expected in (
            ('286', (False, True)), ('288', (True, False)), ('266', (False, False)),
            ('273', (False, False)), ('276', (False, False)), ('289', (False, False)),
        ):
            with self.subTest(frame=num):
                _set_vision_frame(self.task, num)
                box = self.task.box_of_screen(*self.task.POPUP_TEXT_BOX)
                self.assertEqual(tuple(bool(self.task.ocr(box=box, match=pattern))
                                       for pattern in (_GOTO_RE, _NO_REWARD_RE)), expected)


if __name__ == '__main__':
    unittest.main()
