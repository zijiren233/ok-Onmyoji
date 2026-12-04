"""后台模式守卫（src/bootstrap.install_background_guard）单测。

覆盖：require_bg 灰名单判定（前台截屏/真实键鼠后端告警、WGC+PostMessage 达标通过）、
补丁安装后 DeviceManager.do_start 与通知 emit 均被包装、「最小化暂停」英文通知被替换
为本地化指引、普通通知原样透传。需 ok-script 框架环境运行（缺失时整模块跳过）：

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
        import ok
        OK_AVAILABLE = True
    except ImportError:
        pass

_requires_ok = unittest.skipUnless(OK_AVAILABLE, "需要 ok-script 框架（Windows 运行目录环境）")

if OK_AVAILABLE:
    import src.bootstrap as bootstrap
    from ok.device.DeviceManager import DeviceManager

_MINIMIZED_EN = 'Paused because game window is minimized or out of screen!'


class BackgroundSupportWarningsTest(unittest.TestCase):
    """灰名单判定：纯函数，无框架依赖。"""

    def test_default_chain_passes(self):
        """默认链路 WGC + PostMessageInteraction 达标，零告警。"""
        self.assertEqual(
            bootstrap.background_support_warnings('WindowsGraphicsCaptureMethod',
                                                  'PostMessageInteraction'), [])

    def test_foreground_capture_warns_with_wgc_advice(self):
        out = bootstrap.background_support_warnings('ForegroundBitBltCaptureMethod',
                                                    'PostMessageInteraction')
        self.assertEqual(len(out), 1)
        kind, name, msg = out[0]
        self.assertEqual((kind, name), ('capture', 'ForegroundBitBltCaptureMethod'))
        self.assertIn('Windows Graphics Capture', msg)

    def test_stale_frame_capture_warns(self):
        out = bootstrap.background_support_warnings('BitBltCaptureMethod', '')
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], 'capture')

    def test_real_mouse_interaction_warns_with_postmessage_advice(self):
        out = bootstrap.background_support_warnings('WindowsGraphicsCaptureMethod',
                                                    'PynputInteraction')
        self.assertEqual(len(out), 1)
        kind, name, msg = out[0]
        self.assertEqual((kind, name), ('interaction', 'PynputInteraction'))
        self.assertIn('PostMessage', msg)

    def test_none_and_unknown_backends_pass(self):
        """空后端（未连接）与未知类名（如 ADB/Nemu IPC）不误报。"""
        self.assertEqual(bootstrap.background_support_warnings(None, None), [])
        self.assertEqual(bootstrap.background_support_warnings('ADBCaptureMethod',
                                                               'ADBInteraction'), [])


@_requires_ok
class InstallBackgroundGuardTest(unittest.TestCase):
    """补丁安装：do_start/通知 emit 被包装；最小化通知本地化；用后还原全局状态。"""

    def setUp(self):
        self._orig_do_start = DeviceManager.do_start
        self._orig_emit = ok.communicate.notification.emit

    def tearDown(self):
        DeviceManager.do_start = self._orig_do_start
        ok.communicate.notification.emit = self._orig_emit

    def test_install_wraps_hooks_and_localizes_minimized_notice(self):
        bootstrap.install_background_guard()

        self.assertIsNot(DeviceManager.do_start, self._orig_do_start)

        signal = ok.communicate.notification
        self.assertIsNot(signal.emit, self._orig_emit)

        got = []

        def sink(message, *a):
            got.append(message)   # emit 派发全部位置参数，只收 message

        signal.connect(sink)
        try:
            # 英文最小化通知 → 本地化指引
            signal.emit(_MINIMIZED_EN, None, True, True, "start", None, None)
            self.assertEqual(len(got), 1)
            self.assertIn('最小化', got[0])
            self.assertIn('遮挡', got[0])
            # 普通通知原样透传
            signal.emit('Game Exited', None, True, True, None, None, None)
            self.assertEqual(got[1], 'Game Exited')
        finally:
            signal.disconnect(sink)

    def test_require_bg_false_skips_warning(self):
        """require_bg=False：即使选中前台后端也不告警（逃生开关）。"""
        from unittest import mock

        dm = mock.Mock()
        dm.windows_capture_config = {'require_bg': False}
        dm.capture_method = type('ForegroundBitBltCaptureMethod', (), {})()
        dm.interaction = type('PynputInteraction', (), {})()
        with mock.patch.object(bootstrap, 'logger') as mlog:
            bootstrap._warn_require_bg(dm, set())
            mlog.warning.assert_not_called()

    def test_require_bg_true_warns_once_per_backend(self):
        """require_bg=True：选中前台后端告警；同后端第二次连接不重复告警。"""
        from unittest import mock

        dm = mock.Mock()
        dm.windows_capture_config = {'require_bg': True}
        dm.capture_method = type('ForegroundBitBltCaptureMethod', (), {})()
        dm.interaction = None   # 未连接交互后端 → 只告警截图侧
        warned = set()
        with mock.patch.object(bootstrap, 'logger') as mlog:
            bootstrap._warn_require_bg(dm, warned)
            bootstrap._warn_require_bg(dm, warned)
            self.assertEqual(mlog.warning.call_count, 1)


if __name__ == '__main__':
    unittest.main()
