from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tests._support import OK_AVAILABLE, requires_ok

if OK_AVAILABLE:
    from src.tasks.UtilizeTask import UtilizeTask


@requires_ok
class KekkaiUtilizeTest(unittest.TestCase):
    def make_task(self):
        task = Mock()
        task.config = {}
        task.find_feature.return_value = [SimpleNamespace(name='Shop_Kaiko')]
        return task

    def test_selected_card_requires_entry_and_confirmation(self):
        for failure in ('entry', 'page', 'confirm'):
            with self.subTest(failure=failure):
                task = self.make_task()
                task.ocr_and_click.side_effect = lambda text, *args, **kwargs: (
                    (failure, text) not in (('entry', ['进入', '结界']), ('confirm', '确定'))
                )
                task.wait_ocr.return_value = failure != 'page'
                self.assertFalse(UtilizeTask.KekkaiUtilize(task))
                task.click.assert_called_once()

    def test_unavailable_card_is_a_normal_skip(self):
        task = self.make_task()
        task.find_feature.return_value = []
        self.assertTrue(UtilizeTask.KekkaiUtilize(task))
        self.assertEqual(task.find_feature.call_count, 8)
        task.click.assert_not_called()

    def test_failed_tab_search_is_not_an_empty_list(self):
        task = self.make_task()
        task.ocr_and_click.side_effect = lambda text, *a, **kw: text != '好友'
        task.find_feature.return_value = []
        self.assertFalse(UtilizeTask.KekkaiUtilize(task))
        self.assertEqual(task.find_feature.call_count, 4)
        task.click.assert_not_called()


@requires_ok
class KekkaiActivationTest(unittest.TestCase):
    def test_active_card_closes_panel_before_fostering(self):
        task = Mock(spec=UtilizeTask)
        task.wait_click_feature.side_effect = [True, True]
        task.wait_ocr.side_effect = [[SimpleNamespace(name='结界卡')], [SimpleNamespace(name='20:56:57')]]
        self.assertTrue(UtilizeTask.KekkaiActivation(task))
        self.assertEqual([call.args[0] for call in task.wait_click_feature.call_args_list],
                         ['Kekkai_Activation', 'Cancel_Old'])
        task.wait_click_ocr.assert_not_called()

    def test_no_card_actions_on_unrecognized_page(self):
        task = Mock(spec=UtilizeTask)
        task.config = {'Card Rule': '太鼓'}
        task.wait_ocr.return_value = []
        self.assertFalse(UtilizeTask.KekkaiActivation(task))
        task.wait_click_ocr.assert_not_called()

    def test_renewal_requires_configured_card_and_new_countdown(self):
        for blocked in ('unreadable_card', 'filter', 'no_countdown'):
            with self.subTest(blocked=blocked):
                task = Mock(spec=UtilizeTask)
                task.config = {'Card Rule': '太鼓'}
                task.ocr.return_value = [SimpleNamespace(name='卸下')] if blocked == 'unreadable_card' else []
                task.ocr_and_click.side_effect = lambda text, **_: text != '太鼓' or blocked != 'filter'
                task.wait_ocr.return_value = []
                self.assertFalse(UtilizeTask._activate_new_card(task, None, None))
                if blocked == 'no_countdown':
                    task.click_relative.assert_called_once()
                else:
                    task.click_relative.assert_not_called()
