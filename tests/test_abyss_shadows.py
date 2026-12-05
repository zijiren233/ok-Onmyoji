# -*- coding: utf-8 -*-
"""狭间暗域任务单测：入口导航 / 选择页开闭态与代开 / 战报排程 / 四模式战斗收尾 /
可恢复接管。几何锚点均为真实帧 OCR 实测中心（真实引擎口径）。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest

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
    task._humanize_reset = lambda: None
    task.log_summary = lambda *a, **k: None
    task._back_home_after_task = lambda: task.clicks.append(('nav', 'back_home'))
    task.in_home_and_back = lambda: task.clicks.append(('nav', 'home'))
    return task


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

    def test_pick_card_quota_and_skip(self):
        task = _fake_task()
        task.config["Elite Tier"] = "不打"
        elite = task.CARDS[0]
        boss = task.CARDS[5]
        quota = {'elite': 6, 'general': 0, 'boss': 0}
        self.assertIs(task._pick_card([elite, boss], quota), boss)      # 精英配额满+不打
        quota = {'elite': 0, 'general': 4, 'boss': 2}
        self.assertIsNone(task._pick_card([elite], quota))              # 「不打」跳过
        task2 = _fake_task()                                            # 默认 5档：精英可选
        quota = {'elite': 0, 'general': 0, 'boss': 0}
        self.assertIs(task2._pick_card([elite, boss], quota), elite)    # 类型顺序精英优先
        task3 = _fake_task()                                            # 游戏侧奖励耗尽整类跳过
        task3._type_exhausted.add('elite')
        self.assertIsNone(task3._pick_card([elite], quota))

    def test_tier_target_modes(self):
        task = _fake_task()
        task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "2档",
                            "General Tier": "不打", "Boss Tier": "6档"})
        self.assertEqual(task._tier_target('elite'), 437)    # 2档下界
        self.assertEqual(task._tier_target('general'), 0)    # 不打
        self.assertEqual(task._tier_target('boss'), 17521)   # 满档
        task.config.update({"Score Mode": "自定义成绩", "Elite Score": 800})
        self.assertEqual(task._tier_target('elite'), 800)
        task.config.update({"Score Mode": "限时打满"})
        self.assertIsNone(task._tier_target('elite'))
        task.config.update({"Score Mode": "打死为止"})
        self.assertIsNone(task._tier_target('boss'))

    def test_config_sub_configs_declaration(self):
        """框架 sub_configs 契约：成绩模式按所选值显隐参数行（奖励挡位→三档位、
        自定义成绩→三成绩、限时/打死无参数行）；难度随代开开关、队伍参数随预设
        开关显隐。被引用键必须已声明且有描述（防拼错键名静默失效）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        task = AbyssShadowsTask(stub, None)
        rule = task.config_type["Score Mode"]["sub_configs"]
        self.assertEqual(set(rule), {"奖励挡位", "自定义成绩"})
        self.assertEqual(set(rule["奖励挡位"]), {"Elite Tier", "General Tier", "Boss Tier"})
        self.assertEqual(set(rule["自定义成绩"]), {"Elite Score", "General Score", "Boss Score"})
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

    def test_refight_needed_by_mode(self):
        task = _fake_task()
        elite = task.CARDS[0]
        key = ('神龙暗域', 0)
        task.config["Score Mode"] = "限时打满"
        self.assertFalse(task._refight_needed(elite, key, {key: 1}))
        task.config["Score Mode"] = "打死为止"
        self.assertTrue(task._refight_needed(elite, key, {key: 1}))
        self.assertFalse(task._refight_needed(elite, key, {key: 3}))  # 补打上限
        task.config.update({"Score Mode": "奖励挡位", "Elite Tier": "2档"})
        task._accum = {}
        self.assertTrue(task._refight_needed(elite, key, {key: 1}))
        task._accum[key] = 437
        self.assertFalse(task._refight_needed(elite, key, {key: 1}))  # 已达标


@_requires_ok
class FightFlowTest(unittest.TestCase):
    """fight_card 全链：目标达标提前退出→结算读数→点继续；点卡不开页判死。"""

    def _battle_task(self, mode="奖励挡位", tier="2档", score_text=SCORE_NUM):
        task = _fake_task()
        task.config.update({"Score Mode": mode, "Elite Tier": tier, "BattleTime": 240})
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
            elif kind == 'rel' and k == EXIT_CENTER:
                order.append('exit')
                task.texts.append(CONFIRM)
            elif kind == 'ocr' and key == '确定':
                order.append('ok')
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and k == CONTINUE_CENTER:
                task.remove_text(TIP)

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
                task.remove_text(TIP)

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual((status, damage), ('ok', 6436))
        self.assertNotIn(('rel', EXIT_CENTER), task.clicks)
        self.assertNotIn(('ocr', '确定'), task.clicks)
        self.assertIn(('box', '挑战'), task.clicks)
        self.assertIn(('rel', CONTINUE_CENTER), task.clicks)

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
                task.remove_text(TIP)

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
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [card_click := ('rel', task.CARDS[0]['click'])] * 2)

    def test_no_go_button_means_dead(self):
        """怪物页打开但无前往/挑战（他人刚击杀）：按已击败跳过。"""
        task = self._battle_task()
        task.texts = [TAG]
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'dead')
        self.assertTrue(any(label.startswith('判死') for label in task.snapshots))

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
                task.remove_text(TIP)

        task.on_click = on_click
        status, damage = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(seen, ['go', 'check', 'ok'])
        self.assertIn('elite', task._type_exhausted)   # 零奖励弹窗=该类型奖励已耗尽

    def test_reward_left_zero_marks_type_exhausted(self):
        """怪物页「奖励剩余 0/6」→ 该类型本轮整类跳过。"""
        task = self._battle_task(mode="限时打满")
        task.texts = [TAG, CHALLENGE_BTN, (0.88, 0.938, '奖励剩余0/6')]

        def on_click(kind, key):
            if kind == 'box' and key == '挑战':
                task.texts.extend([SETTLE_TXT, DAMAGE_NUM, TIP])
            elif kind == 'rel' and key == CONTINUE_CENTER:
                task.remove_text(TIP)

        task.on_click = on_click
        status, _ = task.fight_card(task.CARDS[0], '神龙暗域#1')
        self.assertEqual(status, 'ok')
        self.assertEqual(task._type_exhausted, {'elite'})
        self.assertIsNone(task._pick_card([task.CARDS[0]], {'elite': 0, 'general': 0, 'boss': 0}))

    def test_read_score_strips_commas(self):
        """成绩读数兜底路径剥逗号（'3,083,419' 不剥只抓到 '3' → 误判 0 万）。"""
        task = _fake_task()
        task.texts = [(0.162, 0.186, '3,083,419')]
        self.assertEqual(task._read_score(), 308)
        task.texts = [(0.162, 0.186, '5000000')]
        self.assertEqual(task._read_score(), 500)
        task.texts = []
        self.assertEqual(task._read_score(), 0)


@_requires_ok
class LoopAndResumeTest(unittest.TestCase):
    """主循环与可恢复：配额收口恒 PASS、挑战结束即收、接管崩溃残留战斗。"""

    def _loop_task(self):
        task = _fake_task()
        task.calls = []
        task.enter_region = lambda region, first=False: task.calls.append(('enter', region)) or True
        task._open_report = lambda: task.calls.append(('report',)) or True
        task._close_report_if_open = lambda: None
        task.wait_assembly = lambda: 'ready'
        return task

    def test_all_dead_regions_pass_without_fights(self):
        task = self._loop_task()
        task.plan_cards = lambda: ([], True)
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in task.BOOK_POINTS])

    def test_finish_banner_ends_immediately(self):
        task = self._loop_task()
        task.wait_assembly = lambda: 'finish'
        task.plan_cards = lambda: self.fail('挑战结束后不应再排卡')
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'], [('enter', '神龙暗域')])

    def test_each_card_fought_once_per_region(self):
        """配额按「只」：同区每卡只打一场（限时一场即换下一只），不重复打同一只；
        跨区配额封顶后整类跳过（精英 6/副将 4/首领 2）。"""
        task = self._loop_task()
        task.config["Score Mode"] = "限时打满"
        task.plan_cards = lambda: (list(task.CARDS), False)
        fights = []
        task.fight_card = lambda c, k: fights.append(k) or ('ok', 100)
        self.assertTrue(task._hunt_loop())
        # 区1 全打 6 场；区2 再 6 场（精英 3+3=6 满、副将 2+2=4 满、首领 1+1=2 满）
        # → 区3/区4 三类全封顶，零场次
        self.assertEqual(len(fights), 12)
        self.assertEqual(len(set(fights)), len(fights))   # 无重复场次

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
        task = self._loop_task()
        task.config["Score Mode"] = "限时打满"
        card = task.CARDS[0]
        task.plan_cards = lambda: ([card], False)
        task.fight_card = lambda c, k: ('ok', 100)
        task.texts = [(0.513, 0.105, '挑战结束 00:36')]
        self.assertTrue(task._hunt_loop())
        self.assertEqual([c for c in task.calls if c[0] == 'enter'], [('enter', '神龙暗域')])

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

    def test_resume_battle_collects_then_continues(self):
        """崩溃恢复-战斗内：先收完接管场（无成绩提前退出）再从所在区排卡。"""
        task = self._loop_task()
        task.config["Score Mode"] = "限时打满"
        watched = []
        task._battle_watch = lambda card, key, target=None: watched.append((card, key, target)) or 55
        task._wait_settle_click_through = lambda: True
        task.plan_cards = lambda: ([], True)
        self.assertTrue(task._hunt_loop(resume=('battle', '孔雀暗域')))
        self.assertEqual(watched, [({'type': 'elite'}, '恢复场', None)])
        # 起始区（孔雀）不点书册，仅后续区切区
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in list(task.BOOK_POINTS)[2:]])

    def test_resume_scene_skips_first_entry(self):
        """崩溃恢复-场景内：所在区不再点书册，后续区正常切。"""
        task = self._loop_task()
        task.plan_cards = lambda: ([], True)
        self.assertTrue(task._hunt_loop(resume=('scene', '白藏主暗域')))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', '黑豹暗域')])

    def test_resume_scene_missing_region_falls_back_to_first(self):
        """崩溃恢复-区名读不出：回退首区续打（后续区正常切）。"""
        task = self._loop_task()
        task.plan_cards = lambda: ([], True)
        self.assertTrue(task._hunt_loop(resume=('scene', None)))
        self.assertEqual([c for c in task.calls if c[0] == 'enter'],
                         [('enter', r) for r in list(task.BOOK_POINTS)[1:]])

    def test_dead_card_blacklisted_after_two_strikes(self):
        """同卡连续两次判死（点卡开不了页）→ 拉黑不再选，防章漏判死循环。"""
        task = self._loop_task()
        card = task.CARDS[0]
        task.plan_cards = lambda: ([card], False)
        count = {'n': 0}

        def fake_fight(c, k):
            count['n'] += 1
            return 'dead', None

        task.fight_card = fake_fight
        self.assertTrue(task._hunt_loop())
        # 拉黑按（区, 卡位）键：每区两连死后拉黑该卡，切下区重新计数 → 4 区 × 2 = 8
        self.assertEqual(count['n'], 8)

    def test_resume_state_detection(self):
        task = _fake_task()
        self.assertIsNone(task._resume_state())
        task.texts = [(0.086, 0.141, '当前成绩')]
        self.assertEqual(task._resume_state(), ('battle', None))
        task.texts = [(0.5, 0.044, '神龙暗域')]
        self.assertEqual(task._resume_state(), ('scene', '神龙暗域'))
        # 战斗 HUD 血条锚（首段伤害打出前、「当前成绩」标签未出现的崩溃窗口）
        task.texts = [(0.5, 0.044, '59532328/67200000')]
        self.assertEqual(task._resume_state(), ('battle', None))


if __name__ == '__main__':
    unittest.main()
