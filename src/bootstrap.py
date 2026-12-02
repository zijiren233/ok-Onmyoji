"""应用启动装配：框架补丁、UI 补丁与多开支持。

ok-script 是外部框架，本应用对它的少量定制都以运行时补丁形式在这里集中安装。
main.py（正常启动）与 main_debug.py（调试模式）共用这份装配逻辑。

补丁分两层，安装顺序固定：
- 框架层：日志过滤、窗口闪烁容差、多开日志分目录、多窗口设备枚举、原生窗口边框守卫；
- UI 层：src/ui 下各 *_patch 模块（配置档案 → 收藏 → 流程图 → 日志 → 截图保留），
  顺序敏感：flow_patch 会在「流程」页签短路 profile_patch 的页签钩子，
  调整顺序前先阅读 src/ui/flow_patch.py 与 src/ui/profile_patch.py 中的说明。
"""
import ctypes
import logging
import time

import ok
from src.config import config

logger = logging.getLogger("ok")


def install_log_filter():
    """过滤框架日志中两条已知的无害刷屏消息。"""

    class LogNoiseFilter(logging.Filter):
        def filter(self, record):
            msg = record.getMessage()
            return ("player id check failed" not in msg
                    and "get_exe_by_hwnd" not in msg)

    logger.addFilter(LogNoiseFilter())


def install_window_flicker_fix():
    """窗口消失/尺寸变化时先等 0.3 秒确认稳定，避免游戏窗口瞬间重绘被误判为关闭。"""
    import ok.device.capture_methods.hwnd_window as hwnd_mod
    original_do_update = hwnd_mod.HwndWindow.do_update_window_size

    def stable_do_update(self):
        was_visible = self.visible
        old_size = (self.width, self.height)
        original_do_update(self)
        if was_visible and (not self.visible or
                            (self.width, self.height) != old_size):
            time.sleep(0.3)
            original_do_update(self)
            if self.visible and self.device_manager and self.device_manager.executor:
                try:
                    self.device_manager.executor.resume()
                except Exception:
                    pass

    hwnd_mod.HwndWindow.do_update_window_size = stable_do_update


def install_ui_patches():
    """按固定顺序安装 src/ui 下的界面补丁，单个失败不影响启动。"""
    installers = [
        ("src.ui.profile_patch", "install_profile_patch", "配置档案"),
        ("src.ui.favorite_patch", "install_favorite_patch", "任务收藏"),
        ("src.ui.flow_patch", "install_flow_patch", "任务流程图"),
        ("src.ui.log_patch", "install_log_patches", "日志显示"),
        ("src.ui.screenshot_patch", "install_screenshot_retention_patch", "截图保留策略"),
    ]
    for module_name, func_name, label in installers:
        try:
            module = __import__(module_name, fromlist=[func_name])
            getattr(module, func_name)()
        except Exception as e:
            logger.warning(f"{label}补丁安装失败: {e}")


def install_per_instance_log():
    """多开时日志按实例分目录：logs/{instance_id}/ok-script.log。"""
    import os
    original_config_logger = ok.config_logger

    def config_logger_for_instance(cfg=None, name='ok-script'):
        instance_id = cfg.get('instance_id', 1) if cfg else 1
        # 日志文件名沿用调用方传入的 name，统一落到实例子目录 logs/{instance_id}/ 下
        return original_config_logger(cfg, os.path.join(str(instance_id), name))

    ok.config_logger = config_logger_for_instance


def install_multi_window_devices():
    """同一游戏进程开多个窗口时，把每个窗口都作为独立设备列出供用户选择。

    框架默认按 exe 只识别一个 PC 设备；这里按 hwnd 逐一枚举（pc_{hwnd}），
    用户选中后框架会把 hwnd 写入 config['selected_hwnd']，截图与点击据此锁定窗口。
    """
    from ok.device.DeviceManager import DeviceManager
    from ok.util.window import find_all_visible_windows, get_window_bounds
    import win32gui

    original_update_pc_device = DeviceManager.update_pc_device

    def update_pc_device_per_window(self):
        capture_config = getattr(self, 'windows_capture_config', None)
        exe_list = capture_config.get('exe') if capture_config else None
        if not exe_list:
            return original_update_pc_device(self)
        if isinstance(exe_list, str):
            exe_list = [exe_list]
        exe_list = [e.lower() for e in exe_list]
        hwnd_class = capture_config.get('hwnd_class')
        selected_hwnd = self.config.get('selected_hwnd')

        devices = {}
        selected_imei = None
        for hwnd, title, exe_name, full_path in find_all_visible_windows():
            try:
                if not exe_name or exe_name.lower() not in exe_list:
                    continue
                if hwnd_class and win32gui.GetClassName(hwnd) != hwnd_class:
                    continue
                x, y, _, _, width, height, _ = get_window_bounds(hwnd)
                if width <= 10 or height <= 10:
                    continue
                imei = f"pc_{hwnd}"
                devices[imei] = {
                    "address": "", "imei": imei, "device": "windows",
                    "model": "", "nick": f"{title} #{hwnd}", "width": width,
                    "height": height, "hwnd": f"{title} #{hwnd}", "capture": "windows",
                    "connected": True, "full_path": full_path,
                    "real_hwnd": hwnd, "exe": exe_list,
                    "resolution": f"{width}x{height}",
                }
                if selected_hwnd and hwnd == selected_hwnd:
                    selected_imei = imei
            except Exception:
                continue

        if devices:
            self._replace_pc_devices(devices)
            return selected_imei
        return original_update_pc_device(self)

    DeviceManager.update_pc_device = update_pc_device_per_window


def install_native_frame_guard():
    """原生窗口边框守卫。

    框架主窗口是自绘无边框窗口：保留原生 WS_THICKFRAME/WS_CAPTION 样式（贴靠、
    Aero 动画、边缘缩放都依赖它），再通过 WM_NCCALCSIZE/WM_NCHITTEST 隐藏原生
    标题栏。这些样式只在首次显示时设置一次。首次创建 QWebEngineView（任务详情
    的「流程」页签）时，Qt 6 WebEngine 切换渲染后端会重建原生窗口（hwnd 变化），
    样式随之丢失且框架不会重设——表现为边缘无法缩放、窗口观感异常。

    这里挂接 QWindow 的销毁信号：hwnd 重建后自动在新窗口上重新应用原生边框
    （带短重试，覆盖渲染后端连续重建的情况）。
    """
    from PySide6.QtCore import QTimer
    from ok.ui.qt.kit.window import KitWindow

    GWL_STYLE = -16
    WS_THICKFRAME = 0x00040000

    original_init_native_frame = KitWindow._init_native_frame

    def init_native_frame_with_guard(self):
        original_init_native_frame(self)
        handle = self.windowHandle()
        if handle is None or handle.property('_frame_guard_attached'):
            return
        handle.setProperty('_frame_guard_attached', True)
        handle.destroyed.connect(lambda *_: self._restore_native_frame())

    def restore_native_frame(self, attempt=0):
        """hwnd 重建后核对并重设原生边框；短窗口期内多次重建时逐次恢复。"""
        def check():
            try:
                hwnd = int(self.winId())
            except Exception:
                return
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
            if not style & WS_THICKFRAME:
                logger.info("检测到原生窗口重建，重新应用窗口边框样式")
                self._native_ready = False
                self._init_native_frame()
            if attempt < 6:
                self._restore_native_frame(attempt + 1)
        QTimer.singleShot(0 if attempt == 0 else 250, check)

    KitWindow._init_native_frame = init_native_frame_with_guard
    KitWindow._restore_native_frame = restore_native_frame


def main(debug=False):
    """装配全部补丁并启动应用。debug=True 时开启框架调试模式。"""
    install_log_filter()
    try:
        install_window_flicker_fix()
    except Exception as e:
        logger.warning(f"窗口闪烁容差补丁安装失败: {e}")
    install_ui_patches()
    try:
        install_native_frame_guard()
    except Exception as e:
        logger.warning(f"原生窗口边框守卫安装失败: {e}")
    try:
        install_per_instance_log()
    except Exception as e:
        logger.warning(f"多开日志分目录补丁安装失败: {e}")
    try:
        install_multi_window_devices()
    except Exception as e:
        logger.warning(f"多窗口设备枚举补丁安装失败: {e}")

    if debug:
        config['debug'] = True

    app = ok.OK(config)
    app.start()
