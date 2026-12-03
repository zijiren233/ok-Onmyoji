"""组队入口三路分流与匹配消费桩单测（Q1：御魂/觉醒/经验/金币妖怪）。

不启动窗口、不截图、不连接游戏：用可编程 Fake 桩复现素材实测状态
（155/163/165/166/188/189/190/191/114 的 OCR 中心与文案），断言：
- 御魂「智能匹配」第三路：auto_match 消费（wait 上限）、失败即败不回落、
  匹配后队员语义（leader_page/invitation 跳过、leader_battle 等房主开打后交队员骨架）；
- 觉醒「组队入口」场景/大厅双路：属性塔项映射、buff 前置庭院开、失败即败；
- 经验/金币妖怪三路：首轮建队分流、163 两列弹窗自实现（权限蓝勾像素复核）、
  第二轮起沿用场景路、匹配路队员战斗循环。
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
    import numpy as np

    from src.tasks.AwakeTask import AwakeTask
    from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
    from src.tasks.BaseYoukaiTask import BaseYoukaiTask
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.mixins.home_buff import HomeBuffMixin
    from src.tasks.mixins.team_hub import TeamHubNavigator

    from tests.test_team_hub import FakeFrame, FakePrimitives, _hub_page_state, set_title


class Q1Primitives(FakePrimitives):
    """补齐任务级测试需要的框架原语桩（结算点击/切自动/回主页/探索导航）。
    不覆写 __init__（构造见 _make_task 的显式双链初始化）。"""

    def click_rect_random(self, rect, **kw):
        self.rect_clicks.append(rect)

    def change_auto(self, green, num=0, **kw):
        self.change_auto_calls += 1

    def Back_Home(self, **kw):
        self.back_home_calls += 1
        return True

    def into_explore(self, **kw):
        self.explore_calls.append('into_explore')

    def click_explore_entrance(self, **kw):
        self.explore_calls.append('explore_entrance')
        return True


def _make_task(cls, **config):
    """真实任务类 + 桩原语：FakePrimitives 方法优先，业务逻辑全真。
    显式双链初始化：FakePrimitives 只有无参 __init__，任务类 __init__ 需手动续链；
    frame 用类属性遮蔽框架只读 property（HomeBuffMixinTest 同款手法）。"""
    stub = type('StubExecutor', (), {'scene': None})()
    task_cls = type('Q1Fake', (Q1Primitives, cls), {'frame': None})
    t = task_cls.__new__(task_cls)
    FakePrimitives.__init__(t)      # 桩状态（texts/features/clicks/swipes/snapshots/frame/on_click）
    t.rect_clicks = []
    t.back_home_calls = 0
    t.change_auto_calls = 0
    t.explore_calls = []
    cls.__init__(t, stub, None)     # 任务配置链（default_config/config_description/config_type）
    t.config = dict(t.default_config)
    t.config.update(config)
    t.frame = FakeFrame()  # 蓝勾像素/帧几何用例可再覆写为真 ndarray
    return t


@_requires_ok
class MroCompatTest(unittest.TestCase):
    """P 组 BuffBattleTask 混入 HomeBuffMixin 后，四个任务类不得再显式声明该 Mixin。"""

    def test_all_tasks_resolve_and_keep_abilities(self):
        for cls, base in ((SoulZonesTask, BaseTeamDungeonTask),
                          (AwakeTask, BaseTeamDungeonTask),
                          (ExperienceYoukaiTask, BaseYoukaiTask),
                          (GoldYoukaiTask, BaseYoukaiTask)):
            self.assertTrue(issubclass(cls, TeamHubNavigator), cls.__name__)
            self.assertTrue(issubclass(cls, HomeBuffMixin), cls.__name__)  # 经 BuffBattleTask 传入
            self.assertTrue(issubclass(cls, base), cls.__name__)


@_requires_ok
class SoulZonesMatchEntryTest(unittest.TestCase):
    """御魂「智能匹配」第三路：auto_match 消费、失败即败、队员语义三步消费。"""

    def _matched_task(self):
        t = _make_task(SoulZonesTask, UserStatus='队长', **{'Team Entry': '智能匹配'})
        calls = []
        t.open_buff = lambda selected: calls.append('buff') or True
        t.open_hub = lambda: calls.append('open_hub') or True
        t.select_target = lambda item, sub=None: calls.append((item, sub)) or True

        def auto_match(item, sub_item=None, wait=0):
            calls.append(('auto_match', item, sub_item, wait))
            return True

        t.auto_match = auto_match
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        return t, calls

    def test_match_routing_consumes_auto_match_with_wait(self):
        t, calls = self._matched_task()
        self.assertTrue(t.dungeon_page())
        self.assertTrue(t._hub_matched)
        self.assertEqual(calls[0], 'buff')  # 先庭院开加成
        # 匹配链（进大厅/选目标/点匹配/等进房）由 auto_match 组件全程完成，
        # 任务侧不得重复导航（auto_match 内部自做 open_hub/select_target）
        self.assertNotIn('open_hub', calls)
        self.assertNotIn(('御魂', '悲鸣'), calls)
        am = [c for c in calls if isinstance(c, tuple) and c[0] == 'auto_match'][0]
        self.assertEqual(am[1], '御魂')
        self.assertEqual(am[2], '悲鸣')
        self.assertEqual(am[3], t.MATCH_WAIT_SECONDS)  # 等匹配进房上限透传组件

    def test_match_failure_does_not_fall_back_to_scene(self):
        t, calls = self._matched_task()
        t.auto_match = lambda *a, **k: False
        self.assertFalse(t.dungeon_page())
        self.assertFalse(t._hub_matched)
        self.assertNotIn('SCENE_SENTINEL', calls)  # 失败即败，不回落场景路

    def test_scene_and_single_ignore_entry(self):
        t = _make_task(SoulZonesTask, UserStatus='队长', **{'Team Entry': '场景'})
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        self.assertEqual(t.dungeon_page(), 'SCENE_SENTINEL')
        t2 = _make_task(SoulZonesTask, UserStatus='单人', **{'Team Entry': '智能匹配'})
        t2.SoulZones_page = lambda: 'SCENE_SENTINEL'
        self.assertEqual(t2.dungeon_page(), 'SCENE_SENTINEL')  # 仅队长生效（SoulZones 试点口径）

    def test_member_semantics_through_leader_chain(self):
        t, calls = self._matched_task()
        t.dungeon_page()
        # leader_page：跳过场景建队链且不清标志（invitation/leader_battle 还要分路）
        t._enter_team_room = lambda: (_ for _ in ()).throw(AssertionError('场景建队链不得执行'))
        self.assertTrue(t.leader_page())
        self.assertTrue(t._hub_matched)
        # invitation：匹配路绝不邀请（配置了好友也不得触碰邀请原语）
        t.config['Friend 1'] = '好友甲'
        t._invite_one = lambda *a, **k: (_ for _ in ()).throw(AssertionError('匹配路不得邀请'))
        self.assertTrue(t.invitation())
        # leader_battle：消费标志 → 等房主开打 → 队员骨架（bool 归一返回）
        t._wait_matched_room_start = lambda: calls.append('wait_start') or True
        t.Member_battle = lambda: calls.append('member_battle') or 'MEMBER_OK'
        self.assertTrue(t.leader_battle())
        self.assertNotIn('SCENE_SENTINEL', calls)
        self.assertIn('wait_start', calls)
        self.assertIn('member_battle', calls)
        self.assertFalse(t._hub_matched)  # 标志在 leader_battle 消费复位

    def test_leader_battle_scene_path_untouched(self):
        t = _make_task(SoulZonesTask, UserStatus='队长', **{'Team Entry': '场景', 'AttackNumber': 1})
        self.assertFalse(t._hub_matched)
        t.add_text(0.17, 0.765, '通关时间00:23')  # 66/67 结算常驻文字：桩环境假胜一轮
        # 场景路走基类队长循环：不误入匹配路分支
        self.assertTrue(t.leader_battle())
        self.assertEqual(t.back_home_calls, 1)  # SoulZones LEADER_EXIT_HOME_AND_BACK=False → Back_Home

    def _room_task(self, texts_with_room=True, remove_on_second_wait=False):
        t = _make_task(SoulZonesTask, UserStatus='队长', **{'Team Entry': '智能匹配'})
        if texts_with_room:
            t.add_text(0.122, 0.057, '协战队伍')  # 114/161/162/191 房间标题实测同位
        calls = []

        def on_wait():
            calls.append(1)
            if remove_on_second_wait and len(calls) >= 2:
                t.remove_text('协战队伍')

        def wait_until(condition, time_out=0, settle_time=-1, raise_if_not_found=False,
                       post_action=None, pre_action=None):
            on_wait()
            return condition()

        t.wait_until = wait_until
        return t, calls

    def test_wait_matched_room_start_two_phases(self):
        t, calls = self._room_task(remove_on_second_wait=True)
        self.assertTrue(t._wait_matched_room_start())  # 先确认进房、再等标题消失=开打
        self.assertEqual(len(calls), 2)

    def test_wait_matched_room_never_enters_fails(self):
        t, calls = self._room_task(texts_with_room=False)
        self.assertFalse(t._wait_matched_room_start())
        self.assertTrue(any('未进入房间' in s for s in t.snapshots))

    def test_wait_matched_room_host_never_starts_fails(self):
        t, calls = self._room_task()  # 房间标题一直在：房主不开打 → 超时失败
        self.assertFalse(t._wait_matched_room_start())
        self.assertTrue(any('等房主开打超时' in s for s in t.snapshots))


@_requires_ok
class AwakeHubEntryTest(unittest.TestCase):
    """觉醒「组队入口」场景/大厅双路：属性塔映射、buff 前置、失败即败。"""

    def test_config_ownership(self):
        t = _make_task(AwakeTask)
        self.assertEqual(t.default_config.get('Team Entry'), '场景')
        self.assertEqual(t.config_type['Team Entry']['options'], ['场景', '大厅'])
        self.assertIn('Team Entry', t.config_description)
        self.assertFalse(t._hub_room_ready)

    def _hub_task(self, awake='火', layer='拾层'):
        t = _make_task(AwakeTask, UserStatus='队长', **{'Team Entry': '大厅',
                                                        'Awake': awake, 'Awake Zones': layer})
        calls = []
        t.open_buff = lambda selected: calls.append('buff') or True
        t.open_hub = lambda: calls.append('open_hub') or True
        t.select_target = lambda item, sub=None: calls.append((item, sub)) or True
        t.create_team = lambda item, sub=None: calls.append('create_team') or True
        t.awake_page = lambda: 'SCENE_SENTINEL'
        return t, calls

    def test_hub_routing_with_element_mapping(self):
        t, calls = self._hub_task(awake='火')
        self.assertTrue(t.dungeon_page())
        self.assertTrue(t._hub_room_ready)
        self.assertIn(('觉醒业火轮', '拾层'), calls)  # 165 实测左列项+层列二级
        self.assertIn('create_team', calls)
        t2, calls2 = self._hub_task(awake='风', layer='壹层')
        self.assertTrue(t2.dungeon_page())
        self.assertIn(('觉醒风转符', '壹层'), calls2)

    def test_hub_fail_does_not_fall_back_to_scene(self):
        t, calls = self._hub_task()
        t.open_hub = lambda: calls.append('open_hub_fail') or False
        self.assertFalse(t.dungeon_page())
        self.assertNotIn('SCENE_SENTINEL', calls)  # 失败即败，不回落场景路

    def test_single_and_scene_ignore_entry(self):
        t, calls = self._hub_task()
        t.config['UserStatus'] = '单人'
        self.assertEqual(t.dungeon_page(), 'SCENE_SENTINEL')
        t2, calls2 = self._hub_task()
        t2.config['Team Entry'] = '场景'
        self.assertEqual(t2.dungeon_page(), 'SCENE_SENTINEL')

    def test_leader_page_consumes_hub_flag(self):
        t, calls = self._hub_task()
        t.dungeon_page()
        t._enter_team_room = lambda: (_ for _ in ()).throw(AssertionError('场景建队链不得执行'))
        self.assertTrue(t.leader_page())  # 大厅路已在房间，跳过场景「组队→创建队伍」
        self.assertFalse(t._hub_room_ready)

    def test_awake_page_buff_moved_to_start(self):
        """buff 前置：awake_page 先庭院开加成再进探索（探索路径不再碰加成）。"""
        t = _make_task(AwakeTask, UserStatus='队长', **{'Team Entry': '场景'})
        order = []
        t.open_buff = lambda selected: order.append('buff') or False
        t.info_set = lambda *a, **k: None
        t.awake_page()  # 探索入口后无觉醒特征/文案 → 返回 False，但顺序可断言
        self.assertEqual(order, ['buff'])
        self.assertEqual(t.explore_calls, ['explore_entrance'])


@_requires_ok
class YoukaiHubEntryTest(unittest.TestCase):
    """经验/金币妖怪三路：首轮建队分流、163 两列弹窗、匹配路队员战斗循环。"""

    def _youkai_task(self, cls, **extra):
        cfg = {'Team Entry': '场景', 'AttackNumber': 1, 'UserStatus': '队长'}
        cfg.update(extra)
        return _make_task(cls, **cfg)

    def test_config_ownership_both_tasks(self):
        for cls in (ExperienceYoukaiTask, GoldYoukaiTask):
            t = _make_task(cls)
            self.assertEqual(t.default_config.get('Team Entry'), '场景', cls.__name__)
            self.assertEqual(t.config_type['Team Entry']['options'], ['场景', '大厅', '智能匹配'],
                             cls.__name__)
            self.assertIn('Team Entry', t.config_description, cls.__name__)
            self.assertEqual(t.HUB_ITEM, '经验妖怪' if cls is ExperienceYoukaiTask else '金币妖怪')

    def test_youkai_page_hub_entry_skips_scene_nav(self):
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '大厅'})
        buff = []
        t.open_buff = lambda selected: buff.append(1) or True
        self.assertTrue(t.youkai_page())  # 庭院开完加成直接交大厅建队，不进妖气页
        self.assertEqual(buff, [1])
        self.assertEqual(t.explore_calls, [])

    def test_youkai_page_scene_nav_kept_for_scene_and_single(self):
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '场景'})
        buff = []
        t.open_buff = lambda selected: buff.append(1) or True
        t.features.append((0.5, 0.9, 'Exploration_Youkai'))
        self.assertTrue(t.youkai_page())
        self.assertEqual(buff, [1])  # buff 仍在任务开头（庭院）开
        self.assertEqual(t.explore_calls, ['into_explore'])
        self.assertIn(('feature', 'Exploration_Youkai'), t.clicks)
        t2 = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '智能匹配', 'UserStatus': '单人'})
        t2.features.append((0.5, 0.9, 'Exploration_Youkai'))
        self.assertTrue(t2.youkai_page())  # 单人不受入口配置影响（保留单人能力）
        self.assertEqual(t2.explore_calls, ['into_explore'])

    def test_create_team_room_first_round_hub(self):
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '大厅'})
        t.count = 1
        t._hub_create_room = lambda: t.clicks.append(('hub', 'create_room')) or True
        self.assertTrue(t._create_team_room())
        self.assertIn(('hub', 'create_room'), t.clicks)
        # 大厅路第二轮起沿用场景路（游戏已回妖气页）：super 路径在桩环境快速失败，不走大厅
        t.count = 2
        self.assertFalse(t._create_team_room())
        self.assertEqual(len([c for c in t.clicks if c == ('hub', 'create_room')]), 1)

    def test_create_team_room_matched_round2_keeps_team(self):
        """匹配路第二轮起队伍仍在：绝不可再走创建（会把匹配到的队伍换成自己的新队），
        直接返回 True 交由战斗循环等房主开打下一场。"""
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '智能匹配'})
        t.count = 2
        t._hub_match_room = lambda: (_ for _ in ()).throw(AssertionError('匹配路第二轮不得再匹配'))
        self.assertTrue(t._create_team_room())

    def test_hub_create_dialog_happy_path_163(self):
        """163 两列弹窗实测态：标题 (0.499,0.254)、不公开行 (0.424,0.593)（勾图标本体
        OCR 读不出 ✅ → 蓝勾像素判定）、创建 (0.533,0.714)、创建后房间标题落位。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        x1, y1, x2, y2 = t.HUB_PRIVATE_CHECK_PATCH
        frame[int(y1 * 1080):int(y2 * 1080), int(x1 * 1920):int(x2 * 1920)] = (255, 40, 20)  # BGR 蓝勾
        t.frame = frame
        t.add_text(0.499, 0.254, '创建队伍')
        t.add_text(0.424, 0.593, '不公开（仅邀请）')  # 无 ✅ 前缀（163 实测）
        t.add_text(0.533, 0.714, '创建')

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建':
                t.add_text(0.122, 0.057, '协战队伍')  # 191 房间标题

        t.on_click = on_click
        self.assertTrue(t._hub_create_dialog())
        self.assertIn(('ocr', '创建'), t.clicks)

    def test_hub_create_dialog_unchecked_private_fails_without_frame(self):
        """无 ✅ 前缀 + 无帧像素可判 → 补点后仍不通过 → 失败留证（未勾态无实拍）。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        t.frame = None
        t.add_text(0.499, 0.254, '创建队伍')
        t.add_text(0.424, 0.593, '不公开（仅邀请）')
        self.assertFalse(t._hub_create_dialog())
        self.assertTrue(any('权限设不上不公开' in s for s in t.snapshots))

    def test_hub_create_dialog_missing_fails(self):
        t = self._youkai_task(ExperienceYoukaiTask)
        self.assertFalse(t._hub_create_dialog())
        self.assertTrue(any('弹窗未打开' in s for s in t.snapshots))

    def test_hub_create_room_sequence(self):
        t = self._youkai_task(GoldYoukaiTask)
        seq = []
        t.open_hub = lambda: seq.append('open_hub') or True
        t.select_target = lambda item, sub=None: seq.append(('select', item)) or True
        t._hub_create_dialog = lambda: seq.append('dialog') or True
        self.assertTrue(t._hub_create_room())
        self.assertEqual(seq, ['open_hub', ('select', '金币妖怪'), 'dialog'])

    def test_hub_match_room_consumes_auto_match(self):
        t = self._youkai_task(GoldYoukaiTask, **{'Team Entry': '智能匹配'})
        seq = []

        def auto_match(item, sub_item=None, wait=0):
            seq.append(('auto_match', item, sub_item, wait))
            return True

        t.open_hub = lambda: seq.append('open_hub') or True
        t.select_target = lambda item, sub=None: seq.append(('select', item)) or True
        t.auto_match = auto_match
        self.assertTrue(t._hub_match_room())
        # 匹配链由组件全程完成（内部自做 open_hub/select_target）：任务侧一次导航都不做
        self.assertEqual(seq, [('auto_match', '金币妖怪', None, 180)])

    def test_matched_battle_loop_member_semantics(self):
        """匹配路战斗循环：首轮匹配进房后等房主开打（等「预设|加成」），点准备、
        切自动、等结算；循环结束 Back_Home 退出别人的房间。全程无邀请/等好友。"""
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '智能匹配'})
        t.add_text(0.06, 0.93, '预设')  # 准备页竖签（开打信号）
        seq = []
        t._create_team_room = lambda: seq.append('room') or True
        t._wait_and_click_settle = lambda rect=None: seq.append('settle') or True
        self.assertTrue(t.Leader_battle())
        self.assertEqual(seq, ['room', 'settle'])
        self.assertGreaterEqual(t.change_auto_calls, 1)
        self.assertIn((0.93, 0.85, 0.98, 0.94), t.rect_clicks)  # 准备鼓点击
        self.assertEqual(t.back_home_calls, 1)

    def test_matched_battle_loop_fail_paths(self):
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '智能匹配'})
        t._create_team_room = lambda: False
        self.assertFalse(t.Leader_battle())  # 匹配进房失败 → False
        t2 = self._youkai_task(GoldYoukaiTask, **{'Team Entry': '智能匹配'})
        t2._create_team_room = lambda: True  # 房主迟迟不开打（无「预设|加成」信号）→ 超时失败
        self.assertFalse(t2.Leader_battle())
        self.assertTrue(any('匹配房间未开打' in s for s in t2.snapshots))

    def test_leader_battle_scene_path_untouched(self):
        t = self._youkai_task(ExperienceYoukaiTask, **{'Team Entry': '场景'})
        # 场景路走基类队长循环：建队原语全落空 → False（基类行为，不误入匹配路）
        self.assertFalse(t.Leader_battle())
        self.assertEqual(t.back_home_calls, 0)  # 基类建队失败直接返回，不经过 Back_Home


if __name__ == '__main__':
    unittest.main()
