"""回放阴界之门入口和重启后的登录流程。设备输入在点击边界替换。"""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._vision_frames import VisionFrameTest


class GateAndRestartFrameTest(VisionFrameTest):
    def replay_clicks(self, task, steps):
        self.replay_wait_ocr(task)
        upcoming = iter(steps)

        def advance(text, **_):
            expected, frame = next(upcoming)
            self.assertIn(expected, text.name)
            self.set_frame(frame)

        def wait_click(match, box, **_):
            hits = task.wait_ocr(match=match, box=box)
            if hits:
                advance(hits[0])
            return hits

        task.click_box = advance
        task.wait_click_ocr = wait_click
        return upcoming

    def test_gate_route_starts_and_completes_the_requested_round(self):
        from src.tasks.GateTask import GateTask

        for start_from_progress, target, button in ((True, 36, '确定'), (False, 1, '取消')):
            with self.subTest(button=button):
                task = self.task(GateTask)
                task.config.update({'Start From Progress': start_from_progress, 'Target Round': target})
                self.set_frame('198')
                self.assertEqual(task._read_start_round(), 36)
                self.set_frame('196')
                task._enabled = True
                task.in_home_and_back = Mock()
                task.enter_lodge = Mock()
                task.log_summary = Mock()
                task._back_home_after_task = Mock()
                task.change_auto = Mock()
                task.Find_finish = Mock(return_value=1)
                task._leave_and_settle = Mock(return_value=True)
                transitions = [('阴界之门', '197'), ('阴界之门', '198')]
                if start_from_progress:
                    task.config.update({'Preset Enable': True, 'Team Name': '阴界之门', 'Group Name': '默认分组'})
                    transitions.extend([('默认分组', '199'), ('阴界之门', '199'), ('出战', '198')])

                    def open_preset(x, y, **_):
                        self.assertEqual((x, y), task.PRESET_ENTRY_POINT)
                        self.set_frame('199')

                    task.click_relative = open_preset
                    task.wait_until = lambda condition, **_: condition()
                transitions.extend([('挑战', '200'), (button, '201'), ('准备', '202')])
                steps = self.replay_clicks(task, transitions)

                def start_challenge(rect, **_):
                    self.assertEqual(rect, task.ROOM_CHALLENGE_RECT)
                    self.set_frame('202')

                task.click_rect_random = start_challenge
                self.assertTrue(task.run())
                self.assertEqual(list(steps), [])
                task.Find_finish.assert_called_once()
                task._leave_and_settle.assert_called_once()
                task._back_home_after_task.assert_called_once()

    def test_gate_unknown_page_after_a_round_is_incomplete(self):
        from src.tasks.GateTask import GateTask

        task = self.task(GateTask)
        task._enabled = True
        task.change_auto = Mock()
        task.Find_finish = Mock(return_value=1)
        self.set_frame('202')
        self.replay_clicks(task, [('准备', '92')])
        self.assertFalse(task._ready_loop())
        task.Find_finish.assert_called_once()

    def test_gate_room_level_range_is_not_a_start_round(self):
        from src.tasks.GateTask import GateTask

        task = self.task(GateTask)
        self.set_frame('201')
        self.assertIsNone(task._read_start_round())

    def test_restart_waits_for_a_recognized_game_scene(self):
        from ok import og
        from src.tasks.RestartGameTask import RestartGameTask

        task = self.task(RestartGameTask)
        task.adb_shell = Mock()
        task.sleep = Mock()
        with patch.dict(self.executor.config, {'adb': {'packages': ['test.game']}}), \
                patch.object(og, 'my_app', SimpleNamespace(logged_in=False)):
            self.set_frame('92')
            self.assertFalse(task.base_scene())
            steps = self.replay_clicks(task, [('进入游戏', '171')])

            def wait_for_scene(condition, time_out, pre_action, **_):
                self.assertEqual(time_out, 120)
                pre_action()
                return condition()

            task.wait_until = wait_for_scene
            self.assertTrue(task.run())
            self.assertTrue(task.logged_in)
            self.assertEqual(list(steps), [])
            self.assertEqual([call.args[0] for call in task.adb_shell.call_args_list],
                             ['am force-stop test.game',
                              'monkey -p test.game -c android.intent.category.LAUNCHER 1'])

            self.set_frame('93')
            task.wait_until = lambda condition, **_: condition()
            self.assertFalse(task.run())
            self.assertFalse(task.logged_in)
