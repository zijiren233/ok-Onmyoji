# -*- coding: utf-8 -*-
"""阴界之门连战收尾两路共同口径：
- 目标轮数达成 → 下一轮准备页落定 → 左上退出按钮（基类 BATTLE_EXIT_RECT 单源）→
  确认弹窗点确定 → 模式结算页点屏幕继续 → 主界面标题回归；
- 打满自然结束（70 层）→ 无准备鼓无标题 → 模式结算页出现即点屏幕继续收工。"""
import unittest

from src.tasks.GateTask import GateTask
from tests.test_team_hub import FakeFrame, FakePrimitives

DRUM = (0.91, 0.85, '准备')
TITLE = (0.49, 0.09, '阴界之门')
SETTLE = (0.727, 0.403, '共击退了51轮妖怪')
CONFIRM = (0.589, 0.607, '确定')   # 退出确认弹窗「确定」（POPUP_OK_BOX 内，实机 19:27）
EXIT_CENTER = (0.03, 0.049)        # BATTLE_EXIT_RECT 中心（基类单源）
CONTINUE_CENTER = (0.51, 0.89)     # 结算页点屏幕继续矩形中心


class GateReadyLoopTest(unittest.TestCase):
    """_ready_loop 收尾路径：目标达成退出链 / 打满自然结束 / 标题直接回归。"""

    def _task(self, texts):
        class FakeGate(FakePrimitives, GateTask):
            frame = None

        task = FakeGate()
        task.frame = FakeFrame()
        task.texts = list(texts)
        task._enabled = True
        task.config = {"BattleTime": 300}
        task.trigger_count = 2
        task.order = []
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        task.change_auto = lambda: task.order.append('auto')
        return task

    def test_target_reached_exits_and_settles(self):
        """打满目标轮：准备页落定 → 左上退出按钮 → 确定弹窗 → 结算页点继续 → 主界面。"""
        task = self._task([DRUM])
        finds = []

        def fake_find(bt):
            finds.append(bt)
            task.texts.remove(DRUM)
            task.texts.append(DRUM)   # 下一轮准备鼓（目标轮结算后转入，不点）
            return 1

        task.Find_finish = fake_find

        def on_click(kind, key):
            k = (round(key[0], 3), round(key[1], 3)) if kind == 'rel' else key
            if kind == 'rel' and k == EXIT_CENTER:
                task.texts.append(CONFIRM)   # 点退出按钮弹「退出后根据当前消灭数…」确认弹窗
            if kind == 'ocr' and key == '确定':
                task.texts.append(SETTLE)    # 确认退出后落模式结算页
            if kind == 'rel' and k == CONTINUE_CENTER:
                task.texts.append(TITLE)     # 点屏幕继续后回主界面

        task.on_click = on_click
        res = task._ready_loop(target=2, start_round=1)
        self.assertTrue(res)
        self.assertEqual(len(finds), 2)   # 从第 1 轮开始，打完第 2 轮后退出
        names = task.clicks
        self.assertIn(('ocr', '确定'), names)                       # 退出确认弹窗点确定
        self.assertEqual(names.count(('rel', EXIT_CENTER)), 1)      # 左上退出按钮一次
        self.assertEqual(names.count(('rel', CONTINUE_CENTER)), 1)  # 结算页点屏幕继续一次
        # 顺序：退出按钮 → 确定 → 屏幕继续
        self.assertLess(names.index(('rel', EXIT_CENTER)), names.index(('ocr', '确定')))
        self.assertLess(names.index(('ocr', '确定')), names.index(('rel', CONTINUE_CENTER)))

    def test_natural_end_settlement_clicked(self):
        """打满自然结束：准备鼓消失、标题未回 → 结算页出现点屏幕继续收工，无告警。"""
        task = self._task([DRUM])
        finds = []

        def fake_find(bt):
            finds.append(bt)
            task.texts.remove(DRUM)
            task.texts.append(SETTLE)   # 最后一轮结算即模式终点页
            return 1

        task.Find_finish = fake_find

        def on_click(kind, key):
            if kind == 'rel' and key == CONTINUE_CENTER:
                task.texts.append(TITLE)

        task.on_click = on_click
        res = task._ready_loop()   # 无目标：打满自然结束
        self.assertTrue(res)
        self.assertEqual(len(finds), 1)
        self.assertIn(('rel', CONTINUE_CENTER), task.clicks)
        self.assertEqual(task.warnings, [])

    def test_gate_map_banner_click_confirms(self):
        """寮活动地图横幅点击走 click_entry_confirm：点击后主界面标题出现即收口。"""
        task = self._task([])
        task.texts.append((0.92, 0.90, '阴界之门 攻打中'))   # 寮活动地图横幅（MAP_BANNER_BOX 内）

        def on_click(kind, key):
            if kind == 'box' and key == '阴界之门 攻打中':
                task.texts.append(TITLE)   # 点击横幅后进主界面

        task.on_click = on_click
        self.assertTrue(task._to_gate_main())
        self.assertIn(('box', '阴界之门 攻打中'), task.clicks)

    def test_title_return_finishes_without_fights(self):
        """主界面标题直接回归（异常兜底口径）→ True，零战斗零退出点击。"""
        task = self._task([TITLE])
        task.Find_finish = lambda bt: self.fail('不应进战斗')
        res = task._ready_loop()
        self.assertTrue(res)
        self.assertNotIn(('ocr', '准备'), task.clicks)
        self.assertNotIn(('rel', EXIT_CENTER), task.clicks)


class GateEntryTest(unittest.TestCase):
    """gate_page 入口编排（HomeNavMixin.enter_lodge_schedule_card 单源，与狭间暗域共用）：
    寮首页入口横幅直达 / 兜底底栏神社排期卡 / 两路都找不到按失败收。"""

    LODGE = (0.5, 0.917, 'YinYang_Lodge')
    SHRINE = (0.705, 0.91, 'YinYang_Shrine')
    ENTRY = (0.3, 0.3, '阴界之门')       # 寮首页入口横幅
    CARD = (0.27, 0.6, '阴界之门')       # 神社排期卡（GATE_CARD_BOX 内）

    def _task(self, features, texts):
        class FakeGate(FakePrimitives, GateTask):
            frame = None

        task = FakeGate()
        task.features = list(features)
        task.texts = list(texts)
        task.order = []
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task._to_gate_main = lambda: task.order.append('main') or True
        return task

    def test_direct_from_guild_home(self):
        """寮首页 OCR 到「阴界之门」入口直接点入：不进神社、不上滑。"""
        task = self._task([self.LODGE], [self.ENTRY])
        self.assertTrue(task.gate_page())
        self.assertEqual(task.order, ['main'])
        self.assertIn(('feature', 'YinYang_Lodge'), task.clicks)
        self.assertLess(task.clicks.index(('feature', 'YinYang_Lodge')),
                        task.clicks.index(('ocr', '阴界之门')))
        self.assertNotIn(('feature', 'YinYang_Shrine'), task.clicks)
        self.assertEqual(task.swipes, 0)

    def test_shrine_board_fallback(self):
        """寮首页无入口：底栏神社 → 排期卡点入 → 主界面。"""
        task = self._task([self.LODGE, self.SHRINE], [])

        def on_click(kind, key):
            if kind == 'feature' and key == 'YinYang_Shrine':
                task.texts.append(self.CARD)       # 进神社后才看得见排期卡

        task.on_click = on_click
        self.assertTrue(task.gate_page())
        self.assertEqual(task.order, ['main'])
        self.assertLess(task.clicks.index(('feature', 'YinYang_Shrine')),
                        task.clicks.index(('ocr', '阴界之门')))

    def test_no_card_anywhere_fails(self):
        """寮首页与神社排期板都没有（不在开放时段）：告警一次、不进主界面、False。"""
        task = self._task([self.LODGE, self.SHRINE], [])
        self.assertFalse(task.gate_page())
        self.assertEqual((task.order, len(task.warnings)), ([], 1))
        self.assertNotIn(('ocr', '阴界之门'), task.clicks)


if __name__ == "__main__":
    unittest.main()
