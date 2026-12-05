"""秘闻竞速两段式换装与首场解锁单测。

- 配了队伍（预设换队开+队伍名）：首场先解锁（锁=自动准备直进，准备页不出现就没
  机会换式神）→ 准备页预设面板换式神（出战无提示直接关闭，只换式神）→ 点准备开战；
  第二场重新上锁走自动准备直进（用户定版流程）。
- 未配队伍：保持原流程（首场即上锁，逐层直进，无准备页）。
- 准备页/面板几何与悬赏秘闻同源（219/220 实测，BaseBattleTask.PREP_* 常量）。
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
    from src.tasks.SecretTask import SecretTask
    from tests.test_team_hub import FakeFrame, FakePrimitives


@_requires_ok
class SecretBattleSwapTest(unittest.TestCase):
    """竞速战斗循环：首场解锁换式神、第二场上锁直进；未配队伍保持原流程。"""

    def _task(self, preset=True, team="竞速队", battles=2):
        """状态机：层表页（未通关+阵容锁）→点进入战斗→[解锁态:准备页→面板→准备]/
        [锁定态:直进战斗]→结算→回层表页（打满 battles 场后不再出现未通关）。"""
        class FakeSecret(FakePrimitives, SecretTask):
            frame = None

        task = FakeSecret()
        task.config = {"Preset Enable": preset, "Team Name": team, "BattleTime": 300}
        task.frame = FakeFrame()
        task.texts = [(0.38, 0.30, '未通关'), (0.5, 0.92, '自动')]
        task.features = [(0.885, 0.965, 'Secret_Not_Lock')]   # 初始解锁态
        task.lock_clicks = []
        task.order = []
        task.battles = 0
        task._stamina_recent = lambda: False

        def _click(box, **kw):   # Lock_team 用 self.click(res) 翻转锁
            task.lock_clicks.append(box.name)
            if task.on_click:
                task.on_click('click', box.name)

        task.click = _click

        def fake_find_finish():
            task.battles += 1
            task.order.append('fight')
            names = [t[2] for t in task.texts]
            task.texts = [t for t in task.texts if t[2] != '自动']
            if task.battles < battles:
                if '未通关' not in names:
                    task.texts.append((0.38, 0.30, '未通关'))
            return 1

        task.secret_battle_find_finish = fake_find_finish
        task.change_auto = lambda: task.order.append('auto')
        task.click_green = lambda: task.order.append('green')
        task.Back_Home = lambda: True

        enter_btn = ((0.87 + 0.94) / 2, (0.77 + 0.89) / 2)   # 与桩同源计算，浮点全等

        def on_click(kind, key):
            if key == enter_btn:   # 「进入战斗」钮：解锁态→准备页；锁定态→直进战斗
                task.texts = [t for t in task.texts if t[2] not in ('未通关', '自动')]
                if team and preset and task.battles == 0:
                    task.texts.append((0.918, 0.815, '准备'))
                    task.texts.append((0.047, 0.947, '预设'))
                else:
                    task.texts.append((0.5, 0.92, '自动'))
            elif key == (0.047, 0.95):   # 预设入口 → 面板打开（入口可能仍可见，状态以「出战」为判据）
                task.texts = [t for t in task.texts if t[2] != '预设']
                task.texts.append((0.332, 0.925, '出战'))
                if team:
                    task.texts.append((0.218, 0.338, team))
            elif key == '出战':   # 面板关闭（无提示），按「出战」消失判收，仍在准备页
                task.texts = [t for t in task.texts if t[2] not in ('出战', team)]
                task.texts.append((0.047, 0.947, '预设'))
                task.order.append('panel')
            elif key == '准备':   # 准备页 → 战斗开始
                task.texts = [t for t in task.texts if t[2] != '准备']
                task.texts.append((0.5, 0.92, '自动'))
            elif key == 'Secret_Not_Lock':   # 锁翻转
                task.features = [(0.885, 0.965, 'Secret_Lock')]
            elif key == 'Secret_Lock':
                task.features = [(0.885, 0.965, 'Secret_Not_Lock')]
        task.on_click = on_click
        return task

    def test_team_path_unlock_swap_then_relock(self):
        """配队伍：首场解锁进准备页换式神（出战/准备各一次），第二场上锁直进。"""
        task = self._task()
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.battles, 2)
        self.assertEqual(task.order, ['panel', 'auto', 'fight', 'green', 'fight'])
        self.assertEqual(task.lock_clicks, ['Secret_Not_Lock'])   # 仅第二场补锁一次
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 1)
        box_clicks = [c for c in task.clicks if c[0] == 'box']
        self.assertEqual(box_clicks.count(('box', '准备')), 1)
        self.assertEqual(box_clicks.count(('box', '竞速队')), 1)
        self.assertEqual([f for _, _, f in task.features], ['Secret_Lock'])   # 收尾已上锁

    def test_no_team_keeps_locked_direct_flow(self):
        """未配队伍：首场即上锁直进（原流程），无准备页无面板。"""
        task = self._task(preset=True, team="")
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.battles, 2)
        self.assertEqual(task.order, ['auto', 'fight', 'green', 'fight'])
        self.assertEqual(task.lock_clicks, ['Secret_Not_Lock'])   # 首场上锁
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 0)
        box_clicks = [c for c in task.clicks if c[0] == 'box']
        self.assertEqual(box_clicks.count(('box', '准备')), 0)

    def test_prep_swap_fail_fails_task(self):
        """首场面板换队失败 → 失败即败（准备页已到、未开战）。"""
        task = self._task()
        task.prep_panel_swap = lambda name, group="": False
        res = task.secret_battle()
        self.assertFalse(res)
        self.assertEqual(task.battles, 0)
        self.assertEqual(task.order, [])

    def test_preset_off_no_unlock(self):
        """预设换队关（有队伍名）：不解锁不换面板，走锁定直进原流程。"""
        task = self._task(preset=False, team="竞速队")
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.order, ['auto', 'fight', 'green', 'fight'])
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 0)


if __name__ == '__main__':
    unittest.main()
