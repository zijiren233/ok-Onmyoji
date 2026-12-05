"""入场幂等检查（遭遇卡「剩余挑战次数」）单测（2026-12 定版）。

不启动窗口、不截图、不连接游戏：用可编程 Fake 桩复现素材实测状态
（222/223 遭遇卡「剩余挑战次数」行中心与文案），断言：
- 读数正则：锚「挑战次数」容「剩→刺」误读/全半角冒号/分隔摆动，读不出 None；
- 入场检查：0 次 → True（收工）、有剩余 → False、页面没进去 → None（fail-open）、
  卡行读不出跳过；完成后回主页；
- 身份口径：队长/自动匹配/单人开局检查（检查先于预设御魂/加成），队员跟随
  邀请不做检查；
- 石距：仅周末（愤怒的石距窗口，_is_weekend 单源）读愤怒的石距卡，平日不检查。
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
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.SekijiTask import SekijiTask
    from src.tasks.mixins.youkai_card import YoukaiCardMixin

    from tests.test_team_entry_q1 import _make_task
    from tests.test_team_hub import FakePrimitives


@_requires_ok
class CardAttemptsReaderTest(unittest.TestCase):
    """读数正则与读框过滤：222/223 实测文案与形近变体。"""

    def _task(self, texts):
        t = _make_task(GoldYoukaiTask)
        t.texts = list(texts)
        return t

    def test_label_variants(self):
        """「剩余挑战次数：N/M」实测读法 + 「剩→刺」误读 + 冒号全/半角。"""
        t = self._task([(0.203, 0.387, '剩余挑战次数：2/2')])
        self.assertEqual(t._card_attempts_left(YoukaiCardMixin.EXP_ATTEMPTS_BOX), 2)
        t = self._task([(0.203, 0.764, '剩余挑战次数:0/2')])
        self.assertEqual(t._card_attempts_left(YoukaiCardMixin.GOLD_ATTEMPTS_BOX), 0)
        t = self._task([(0.203, 0.764, '刺余挑战次数：2/2')])
        self.assertEqual(t._card_attempts_left(YoukaiCardMixin.GOLD_ATTEMPTS_BOX), 2)
        t = self._task([(0.524, 0.701, '剩余挑战次数：1/1')])
        self.assertEqual(t._card_attempts_left(YoukaiCardMixin.ANGRY_SEKIJI_ATTEMPTS_BOX), 1)

    def test_out_of_box_ignored(self):
        """读框外的杂行不参与读数（框过滤生效）。"""
        t = self._task([(0.524, 0.701, '剩余挑战次数：1/1')])
        self.assertIsNone(t._card_attempts_left(YoukaiCardMixin.EXP_ATTEMPTS_BOX))

    def test_unreadable_returns_none(self):
        """无次数行（如卡片描述文字/空帧）→ None，不瞎猜。"""
        t = self._task([(0.203, 0.387, '挑战经验妖怪获得大量经验')])
        self.assertIsNone(t._card_attempts_left(YoukaiCardMixin.EXP_ATTEMPTS_BOX))
        t2 = self._task([])
        self.assertIsNone(t2._card_attempts_left(YoukaiCardMixin.GOLD_ATTEMPTS_BOX))

    def test_exp_zero_state_line_position(self):
        """零态行位浮动（13-57-48 实拍）：次数行 0.354（满态 0.387）、刷新倒计时行
        0.385 同框——正则锚「挑战次数」只认次数行，刷新行误伤不了。"""
        t = self._task([(0.202, 0.298, '经验妖怪'),
                        (0.203, 0.354, '剩余挑战次数：0/2'),
                        (0.206, 0.385, '刷新时间：10:02:16')])
        self.assertEqual(t._card_attempts_left(YoukaiCardMixin.EXP_ATTEMPTS_BOX), 0)


@_requires_ok
class HubCooldownBadgeTest(unittest.TestCase):
    """大厅左列倒计时角标检测（13-57-19 零态实拍：'10时2分' @ 名上方 delta 0.034）。"""

    def _task(self, texts, frame=True):
        t = _make_task(GoldYoukaiTask)
        t.texts = list(texts)
        if not frame:
            t.frame = None
        return t

    def test_badge_detected_zero_state(self):
        """零态实拍几何：角标 (0.147,0.436) +「经验妖怪」名 (0.199,0.470)。"""
        t = self._task([(0.147, 0.436, '10时2分'), (0.199, 0.470, '经验妖怪')])
        self.assertTrue(t._hub_item_in_cooldown('经验妖怪'))

    def test_no_badge_available_state(self):
        """可用态（186-189 实拍）：列内只有项名 → False。"""
        t = self._task([(0.199, 0.470, '经验妖怪'), (0.199, 0.572, '金币妖怪')])
        self.assertFalse(t._hub_item_in_cooldown('经验妖怪'))

    def test_neighbor_badge_not_matched(self):
        """邻项角标（名上方 -0.136）不入本项角标带：金币的角标不算经验的。"""
        t = self._task([(0.199, 0.470, '经验妖怪'),
                        (0.147, 0.538, '8时5分'),
                        (0.199, 0.572, '金币妖怪')])
        self.assertFalse(t._hub_item_in_cooldown('经验妖怪'))
        self.assertTrue(t._hub_item_in_cooldown('金币妖怪'))

    def test_no_frame_fail_open(self):
        """无帧像素坐标可用 → False（fail-open 放行）。"""
        t = self._task([(0.147, 0.436, '10时2分'), (0.199, 0.470, '经验妖怪')], frame=False)
        self.assertFalse(t._hub_item_in_cooldown('经验妖怪'))


@_requires_ok
class HubRoomExhaustedTest(unittest.TestCase):
    """_hub_room 角标分支：置位收工标记；队长/单人循环消费后按完成收场。"""

    def test_hub_room_sets_exhausted_flag(self):
        """选中后角标可见 → 置位标记 + False，不进创建弹窗。"""
        t = _make_task(GoldYoukaiTask)
        seq = []
        t.open_hub = lambda: seq.append('hub') or True
        t.select_target = lambda item, sub=None: seq.append(('sel', item)) or True
        t._hub_item_in_cooldown = lambda item: seq.append('badge') or True
        t._hub_create_dialog = lambda: seq.append('dialog') or True
        self.assertFalse(t._hub_room())
        self.assertTrue(t._attempts_exhausted)
        self.assertEqual(seq, ['hub', ('sel', '金币妖怪'), 'badge'])

    def test_leader_loop_consumes_flag_as_pass(self):
        """队长循环：角标失败轮消费标记 → True（收工不算失败），标记复位。"""
        t = _make_task(GoldYoukaiTask, AttackNumber=1)
        rooms = []

        def fake_room():
            rooms.append(1)
            t._attempts_exhausted = True
            return False

        t._hub_room = fake_room
        t._stamina_recent = lambda: False
        self.assertTrue(t._leader_battle_invite_loop())
        self.assertEqual(rooms, [1])
        self.assertFalse(t._attempts_exhausted)

    def test_leader_loop_plain_failure_still_false(self):
        """无标记的建队失败照旧 False（收工语义只给角标分支）。"""
        t = _make_task(GoldYoukaiTask, AttackNumber=1)
        t._hub_room = lambda: False
        t._stamina_recent = lambda: False
        self.assertFalse(t._leader_battle_invite_loop())

    def test_alone_loop_consumes_flag_as_pass(self):
        t = _make_task(ExperienceYoukaiTask, AttackNumber=1)
        t._hub_room = lambda: setattr(t, '_attempts_exhausted', True) or False
        t._stamina_recent = lambda: False
        self.assertTrue(t.Alone_battle())
        self.assertFalse(t._attempts_exhausted)


@_requires_ok
class EntryCheckFlowTest(unittest.TestCase):
    """_daily_attempts_exhausted 分支与回主页落位。"""

    def _task(self, texts=(), entry_ok=True):
        t = _make_task(GoldYoukaiTask)
        t.texts = list(texts)
        calls = {'back': 0}
        t.Back_Home = lambda: calls.__setitem__('back', calls['back'] + 1) or True
        t._enter_youkai_card_page = lambda: entry_ok
        return t, calls

    def test_exhausted_true_and_back_home(self):
        """0/2 → True（今日已打完），检查完回主页一次。"""
        t, calls = self._task([(0.203, 0.764, '剩余挑战次数:0/2')])
        self.assertTrue(t._daily_attempts_exhausted([t.ATTEMPTS_CARD]))
        self.assertEqual(calls['back'], 1)

    def test_remaining_false(self):
        """2/2 有剩余 → False，继续流程。"""
        t, calls = self._task([(0.203, 0.764, '剩余挑战次数：2/2')])
        self.assertFalse(t._daily_attempts_exhausted([t.ATTEMPTS_CARD]))
        self.assertEqual(calls['back'], 1)

    def test_entry_fail_none_fail_open(self):
        """探索页没进去 → None（fail-open 放行），仍回主页落位。"""
        t, calls = self._task(entry_ok=False)
        self.assertIsNone(t._daily_attempts_exhausted([t.ATTEMPTS_CARD]))
        self.assertEqual(calls['back'], 1)

    def test_unreadable_card_fail_open(self):
        """卡行读不出 → 跳过该卡（不瞎猜），其余卡照读。"""
        t, _ = self._task([])
        self.assertFalse(t._daily_attempts_exhausted([t.ATTEMPTS_CARD]))

    def test_multi_cards_any_zero(self):
        """多卡逐读：任一卡 0 次即 True（读不出的卡跳过不拦）。"""
        t = _make_task(GoldYoukaiTask)
        t.texts = [(0.203, 0.764, '剩余挑战次数：0/2')]
        t.Back_Home = lambda: True
        t._enter_youkai_card_page = lambda: True
        self.assertTrue(t._daily_attempts_exhausted(
            [('金币妖怪', YoukaiCardMixin.GOLD_ATTEMPTS_BOX),
             ('经验妖怪', YoukaiCardMixin.EXP_ATTEMPTS_BOX)]))


@_requires_ok
class RunImplIdentityTest(unittest.TestCase):
    """_run_impl 身份口径：队长/自动匹配/单人开局检查（先于预设/加成），
    队员跟随邀请不做检查。"""

    def _youkai(self, cls, status, **cfg):
        t = _make_task(cls, UserStatus=status, AttackNumber=1, **cfg)
        t.calls = []
        t.in_home_and_back = lambda: t.calls.append('home') or True
        return t

    def test_exhausted_short_circuits_before_leader_loop(self):
        t = self._youkai(GoldYoukaiTask, '队长')
        t._daily_attempts_exhausted = lambda cards: True
        t._leader_battle_invite_loop = lambda: t.calls.append('leader') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home'])   # 0 次：预设/加成/循环都不再执行

    def test_check_precedes_preset(self):
        """检查在预设御魂之前（0 次时不在式神录白跑一趟）。"""
        t = self._youkai(ExperienceYoukaiTask, '队长', **{'Preset Enable': True})
        t._daily_attempts_exhausted = lambda cards: True
        t._apply_preset_souls = lambda: t.calls.append('preset') or True
        t._leader_battle_invite_loop = lambda: t.calls.append('leader') or True
        self.assertTrue(t._run_impl())
        self.assertNotIn('preset', t.calls)

    def test_leader_proceeds_when_not_exhausted(self):
        t = self._youkai(GoldYoukaiTask, '队长', **{'Buff Enable': ['金币增加50']})
        t._daily_attempts_exhausted = lambda cards: False
        t._open_buff_logged = lambda: t.calls.append('buff')
        t._leader_battle_invite_loop = lambda: t.calls.append('leader') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'buff', 'leader'])

    def test_match_proceeds_when_unreadable(self):
        """fail-open：读不出（None）也继续走匹配路。"""
        t = self._youkai(GoldYoukaiTask, '自动匹配', **{'Buff Enable': ['金币增加50']})
        t._daily_attempts_exhausted = lambda cards: None
        t._open_buff_logged = lambda: t.calls.append('buff')
        t._matched_battle_loop = lambda: t.calls.append('matched') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'buff', 'matched'])

    def test_single_identity_checked(self):
        t = self._youkai(ExperienceYoukaiTask, '单人')
        t._daily_attempts_exhausted = lambda cards: True
        t.Alone_battle = lambda: t.calls.append('alone') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home'])

    def test_member_identity_skips_check(self):
        t = self._youkai(ExperienceYoukaiTask, '队员')
        t._daily_attempts_exhausted = lambda cards: t.calls.append('check') or True
        t.Member_battle = lambda: t.calls.append('member') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'member'])
        self.assertNotIn('check', t.calls)

    def test_card_constants_wired(self):
        """两子类的遭遇卡读框接线（读框单源于 Mixin 常量）。"""
        self.assertEqual(GoldYoukaiTask.ATTEMPTS_CARD,
                         ('金币妖怪', YoukaiCardMixin.GOLD_ATTEMPTS_BOX))
        self.assertEqual(ExperienceYoukaiTask.ATTEMPTS_CARD,
                         ('经验妖怪', YoukaiCardMixin.EXP_ATTEMPTS_BOX))


@_requires_ok
class SekijiWeekendEntryTest(unittest.TestCase):
    """石距入场幂等：仅周末（愤怒的石距窗口）检查，单源 _is_weekend。"""

    def _task(self, weekend):
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.config['UserStatus'] = '自动匹配'   # 默认「队长」会走真 dungeon_page，本组聚焦入口检查
        t.calls = []
        t._is_weekend = lambda: weekend   # 实例属性遮蔽 staticmethod（测试缝）
        t.in_home_and_back = lambda: t.calls.append('home') or True
        t.Back_Home = lambda: t.calls.append('back') or True   # 建队路否决收工落点（审计 A-F7）
        t.open_buff = lambda selected: t.calls.append('buff') or False
        return t

    def test_weekend_exhausted_short_circuits(self):
        t = self._task(weekend=True)
        t._daily_attempts_exhausted = lambda cards: True
        t.auto_match = lambda *a, **k: t.calls.append('match') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home'])   # 0 次：加成/匹配不再执行

    def test_weekend_reads_angry_card(self):
        """周末读的是愤怒的石距卡（读框单源于 Mixin 常量）。"""
        t = self._task(weekend=True)
        holder = []
        t._daily_attempts_exhausted = lambda cards: holder.append(cards) or False
        t._matched_room_battle = lambda match=None: t.calls.append('matched') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(holder[0][0], ('愤怒的石距', YoukaiCardMixin.ANGRY_SEKIJI_ATTEMPTS_BOX))
        self.assertIn('matched', t.calls)

    def test_weekday_skips_check(self):
        """平日石距卡无次数行实拍（NEEDS LIVE）：不检查、直接走匹配路。"""
        t = self._task(weekend=False)

        def _no_check(cards):
            raise AssertionError('平日不得做遭遇卡检查')

        t._daily_attempts_exhausted = _no_check
        t._matched_room_battle = lambda match=None: t.calls.append('matched') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'buff', 'matched'])

    def test_is_weekend_matches_cap_semantics(self):
        """默认次数与入场检查共用 _is_weekend 单源（口径不裂开）。"""
        import datetime
        t = self._task(weekend=datetime.datetime.now().weekday() >= 5)
        cap = 1 if t._is_weekend() else 2
        self.assertEqual(t.default_config['AttackNumber'], cap)

    def test_dungeon_page_badge_sets_flag(self):
        """队长建队路：选中石距后角标可见 → 置位标记 False（不轮换不建队）。"""
        t = self._task(weekend=False)
        t.config['UserStatus'] = '队长'
        t.calls = []
        t.open_buff = lambda selected: True
        t.open_hub = lambda: t.calls.append('hub') or True
        t.select_target = lambda item, sub=None: t.calls.append(('sel', item)) or True
        t._hub_item_in_cooldown = lambda item: t.calls.append('badge') or True
        t._toggle_hub_rotation = lambda: t.calls.append('rotation')
        t.create_team = lambda item, sub=None: t.calls.append('create') or True
        self.assertFalse(t.dungeon_page())
        self.assertTrue(t._attempts_exhausted)
        self.assertEqual(t.calls, ['hub', ('sel', '石距'), 'badge'])

    def test_created_run_impl_consumes_flag_as_pass(self):
        """队长路：dungeon_page 角标失败被 _run_impl 消费 → True 收工、标记复位。"""
        t = self._task(weekend=False)
        t.config['UserStatus'] = '队长'
        t._daily_attempts_exhausted = lambda cards: None

        def fake_dungeon():
            t._attempts_exhausted = True
            return False

        t.dungeon_page = fake_dungeon
        self.assertTrue(t._run_impl())
        self.assertFalse(t._attempts_exhausted)

    def test_matched_hook_rotation_and_veto(self):
        """匹配路合并钩子：轮换开启→先轮换再角标；轮换关闭→只角标复核。"""
        t = self._task(weekend=False)
        t.config['Auto Rotation'] = True
        seq = []
        t._toggle_hub_rotation = lambda: seq.append('rotation')
        t._hub_badge_veto = lambda item: seq.append(('veto', item)) or False
        t._matched_selected_hook()
        self.assertEqual(seq, ['rotation', ('veto', '石距')])

        t2 = self._task(weekend=False)
        t2.config['Auto Rotation'] = False
        seq2 = []
        t2._toggle_hub_rotation = lambda: seq2.append('rotation')
        t2._hub_badge_veto = lambda item: seq2.append(('veto', item)) or False
        t2._matched_selected_hook()
        self.assertEqual(seq2, [('veto', '石距')])


@_requires_ok
class EntryCheckNavTest(unittest.TestCase):
    """_enter_youkai_card_page 全身回归（审计 E-F2：入口第一步此前零执行）。"""

    def test_success_clicks_youkai_entry(self):
        t = _make_task(GoldYoukaiTask)
        t.into_explore = lambda: True
        t.features.append((0.5, 0.9, 'Exploration_Youkai'))
        self.assertTrue(t._enter_youkai_card_page())
        self.assertIn(('feature', 'Exploration_Youkai'), t.clicks)

    def test_explore_fail_returns_false(self):
        t = _make_task(GoldYoukaiTask)
        t.into_explore = lambda: False
        t.features.append((0.5, 0.9, 'Exploration_Youkai'))   # 入口在也不该点到
        self.assertFalse(t._enter_youkai_card_page())
        self.assertEqual(t.clicks, [])

    def test_entry_missing_returns_false(self):
        """探索进了但底栏「妖气探索」特征不在 → False（fail-open 由调用方兜）。"""
        t = _make_task(GoldYoukaiTask)
        t.into_explore = lambda: True
        self.assertFalse(t._enter_youkai_card_page())


@_requires_ok
class StaminaQuitBranchTest(unittest.TestCase):
    """三循环体力收工分支（审计 E-F3：定版口径此前无测试锚点）。"""

    def test_matched_room_stamina_quit(self):
        """石距/年兽共享匹配循环：体力窗内收工，不再匹配进房。"""
        t = _make_task(NianBeastTask, AttackNumber=0)
        t.trigger_count = 0
        t._lock_team = lambda: None
        t._stamina_recent = lambda: True
        t._still_in_room = lambda: False
        t.in_home_and_back = lambda: True

        def _no_match(*a, **k):
            raise AssertionError('体力收工不得再匹配')

        self.assertTrue(t._matched_room_battle(match=_no_match))

    def test_youkai_matched_loop_stamina_quit(self):
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t._stamina_recent = lambda: True

        def _no_room():
            raise AssertionError('体力收工不得再匹配')

        t._hub_match_room = _no_room
        self.assertTrue(t._matched_battle_loop())
        self.assertEqual(t.back_home_calls, 1)   # 退出可能仍在的陌生人房间

    def test_leader_loop_stamina_quit(self):
        t = _make_task(GoldYoukaiTask, AttackNumber=1)
        t._stamina_recent = lambda: True

        def _no_room():
            raise AssertionError('体力收工不得再建队')

        t._hub_room = _no_room
        self.assertTrue(t._leader_battle_invite_loop())

    def test_alone_loop_stamina_quit(self):
        t = _make_task(ExperienceYoukaiTask, AttackNumber=1)
        t._stamina_recent = lambda: True
        t._hub_room = lambda: (_ for _ in ()).throw(AssertionError('体力收工不得再建队'))
        self.assertTrue(t.Alone_battle())


@_requires_ok
class MatchedBadgeVetoTest(unittest.TestCase):
    """匹配路角标否决（2026-12 幂等定版）：on_selected 钩子 → auto_match 中止不点
    匹配按钮 → 两条匹配循环消费标记按完成收工。金币/经验/石距/年兽同判据。"""

    def _component_fake(self, cls):
        """组件级桩（FakePrimitives + 真任务类，显式双链初始化）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        task_cls = type('VetoFake', (FakePrimitives, cls), {'frame': None})
        t = task_cls.__new__(task_cls)
        FakePrimitives.__init__(t)
        cls.__init__(t, stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        return t

    def test_auto_match_veto_before_match_button(self):
        """钩子置位标记 → auto_match 中止，「自动匹配」按钮在位也不点。"""
        t = self._component_fake(GoldYoukaiTask)
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.add_text(0.617, 0.869, '自动匹配')   # 匹配按钮在位（若未否决会被点击）
        t._hub_badge_veto = lambda item: setattr(t, '_attempts_exhausted', True) or True
        self.assertFalse(t.auto_match('金币妖怪', None, wait=10,
                                      on_selected=lambda: t._hub_badge_veto('金币妖怪')))
        self.assertEqual(t.clicks, [])

    def test_badge_veto_semantics(self):
        """可见→True+置位；不可见→False+不置位（fail-open 不误伤）。"""
        t = _make_task(GoldYoukaiTask)
        t.texts = [(0.147, 0.436, '10时2分'), (0.199, 0.470, '经验妖怪')]
        self.assertTrue(t._hub_badge_veto('经验妖怪'))
        self.assertTrue(t._attempts_exhausted)
        t2 = _make_task(GoldYoukaiTask)
        t2.texts = [(0.199, 0.470, '经验妖怪')]
        self.assertFalse(t2._hub_badge_veto('经验妖怪'))
        self.assertFalse(getattr(t2, '_attempts_exhausted', False))

    def test_matched_youkai_loop_consumes_flag(self):
        """金币/经验匹配循环：匹配被否决 → break 收工 True、标记复位、回主页。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配', AttackNumber=1)

        def fake_room():
            t._attempts_exhausted = True
            return False

        t._hub_match_room = fake_room
        t._stamina_recent = lambda: False
        self.assertTrue(t._matched_battle_loop())
        self.assertFalse(t._attempts_exhausted)
        self.assertEqual(t.back_home_calls, 1)   # 循环收尾 Back_Home

    def test_matched_room_battle_consumes_flag(self):
        """石距/年兽共享匹配循环（MatchedRoomBattleMixin）：否决 → 收工 True。"""
        t = self._component_fake(NianBeastTask)
        t.trigger_count = 0
        t._lock_team = lambda: None
        t._stamina_recent = lambda: False
        t._still_in_room = lambda: False
        t.in_home_and_back = lambda: True

        def match():
            t._attempts_exhausted = True
            return False

        self.assertTrue(t._matched_room_battle(match))
        self.assertFalse(t._attempts_exhausted)

    def test_nian_beast_wiring_passes_badge_hook(self):
        """年兽接线：auto_match(wait=120, on_selected=角标否决钩子)。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = NianBeastTask(stub, None)
        t.config = dict(t.default_config)
        t.in_home_and_back = lambda: True
        t.open_buff = lambda selected: False
        veto_items = []
        t._hub_badge_veto = lambda item: veto_items.append(item) or False
        hooks = []

        def fake_auto_match(item, sub_item=None, wait=None, on_selected=None):
            hooks.append((item, wait, on_selected))
            return True

        t.auto_match = fake_auto_match
        t._matched_room_battle = lambda match: (match(), True)[1]
        self.assertTrue(t._run_impl())
        item, wait, hook = hooks[0]
        self.assertEqual(item, '年兽')
        self.assertEqual(wait, 120)
        self.assertIsNotNone(hook)
        hook()                                  # 钩子复核角标（否决单源）
        self.assertEqual(veto_items, ['年兽'])


@_requires_ok
class CancelMatchAndRotationTest(unittest.TestCase):
    """组件编排补盲（审计 E-F4/E-F5/E-F6）：取消匹配成功分支、轮换开关编排、
    石距建队失败留证。"""

    def _component_fake(self, cls):
        stub = type('StubExecutor', (), {'scene': None})()
        task_cls = type('CmpFake', (FakePrimitives, cls), {'frame': None})
        t = task_cls.__new__(task_cls)
        FakePrimitives.__init__(t)
        cls.__init__(t, stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        return t

    def test_cancel_match_success_with_confirm_dialog(self):
        """点横幅 X → 容错确认弹窗命中并确认 → 横幅消失（审计 E-F4 成功分支）。"""
        t = self._component_fake(GoldYoukaiTask)
        t.add_text(0.401, 0.099, '前方约有0排队......')   # 匹配横幅副行（190）
        t.add_text(0.5, 0.65, '确定')                     # 确认弹窗按钮（MATCH_CONFIRM_BAND 内）

        def on_click(kind, key):
            if kind == 'ocr' and key == '确定':
                t.remove_text('前方约有0排队......')      # 确认后横幅消失

        t.on_click = on_click
        self.assertFalse(t._cancel_match())               # 取消语义=未进房 False
        self.assertIn(('ocr', '确定'), t.clicks)          # 容错确认弹窗被点到
        self.assertNotIn('前方约有0排队......', [x[2] for x in t.texts])
        self.assertNotIn('自动匹配-取消后横幅仍在', t.snapshots)

    def test_toggle_rotation_already_on_no_click(self):
        """已开启 → 不点按钮直接返回（审计 E-F5 编排段一）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        clicks = []
        t.ocr_and_click = lambda match, **k: clicks.append(match) or True
        t._hub_rotation_on = lambda: True
        self.assertTrue(t._toggle_hub_rotation())
        self.assertEqual(clicks, [])

    def test_toggle_rotation_click_then_confirmed(self):
        """未开 → 点一次复核开启 → True。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        clicks = []
        t.ocr_and_click = lambda match, **k: clicks.append(match) or True
        states = iter([False, True])
        t._hub_rotation_on = lambda: next(states)
        self.assertTrue(t._toggle_hub_rotation())
        self.assertEqual(clicks, [['自动轮换']])

    def test_toggle_rotation_click_but_still_off_warns_only(self):
        """点了仍没开（未配置轮换式神）：只告警返回 False，流程不中断。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        clicks = []
        t.ocr_and_click = lambda match, **k: clicks.append(match) or True
        states = iter([False, False])
        t._hub_rotation_on = lambda: next(states)
        warns = []
        t.log_warning = lambda *a, **k: warns.append(a)
        self.assertFalse(t._toggle_hub_rotation())
        self.assertEqual(clicks, [['自动轮换']])
        self.assertEqual(len(warns), 1)
        self.assertIn('不影响流程继续', warns[0][0])

    def test_sekiji_create_team_missing_button_snapshots(self):
        """大厅无「创建队伍」钮 → 留证 False（审计 E-F6 失败分支）。"""
        t = self._component_fake(SekijiTask)
        self.assertFalse(t.create_team('石距'))
        self.assertIn('石距大厅-找不到创建队伍按钮', t.snapshots)

    def test_matched_loop_round_fail_room_gone_direct_false(self):
        """单场失败且房间已散：不经退房确认直接 False（审计 E-F9①）。"""
        t = _make_task(NianBeastTask, AttackNumber=1)
        t.trigger_count = 0
        t._lock_team = lambda: None
        t._stamina_recent = lambda: False
        t._still_in_room = lambda: False
        homes = []
        t.in_home_and_back = lambda: homes.append('home') or True
        exits = []
        t._exit_with_back_confirm = lambda box=None: exits.append(1) or True
        self.assertFalse(t._matched_room_battle(match=lambda: True))
        self.assertEqual(exits, [])              # 房间已散：无退房确认
        self.assertEqual(homes, [])              # 直接失败收场，不做收尾回主页

    def test_youkai_matched_loop_settle_timeout_false(self):
        """匹配路结算等待超时 → 任务 False（审计 E-F9③）。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配', AttackNumber=1)
        t.add_text(0.06, 0.93, '预设')           # 开打信号常驻
        t._hub_match_room = lambda: True
        t._wait_and_click_settle = lambda rect=None: False
        self.assertFalse(t._matched_battle_loop())

    def test_hub_room_open_hub_fail_no_select(self):
        """进大厅失败即 False，不触目标选择（审计 E-F9④）。"""
        t = _make_task(GoldYoukaiTask)
        t.count = 1
        t.open_hub = lambda: False

        def _no_select(*a, **k):
            raise AssertionError('进大厅失败不得选目标')

        t.select_target = _no_select
        self.assertFalse(t._hub_room())


if __name__ == '__main__':
    unittest.main()
