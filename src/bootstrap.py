"""应用启动装配：框架补丁、UI 补丁与多开支持。

ok-script 是外部框架，本应用对它的少量定制都以运行时补丁形式在这里集中安装。
main.py（正常启动）与 main_debug.py（调试模式）共用这份装配逻辑。

补丁分两层，安装顺序固定：
- 框架层：日志过滤、窗口闪烁容差、后台模式守卫（require_bg 校验 + 最小化指引）、
  多开日志分目录、多窗口设备枚举；
- UI 层：src/ui 下各 *_patch 模块（数字框行编辑区 → 配置档案 → 收藏 → 流程图 →
  日志 → 诊断页复制路径 → 截图保留），顺序敏感：flow_patch 会在「流程」页签短路
  profile_patch 的页签钩子，调整顺序前先阅读 src/ui/flow_patch.py 与
  src/ui/profile_patch.py 中的说明。
"""
import logging
import os
import time

import ok
from ok import get_path_relative_to_exe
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
                except Exception as e:
                    logger.debug(f"窗口尺寸稳定化：executor resume 失败（忽略）: {e}")

    hwnd_mod.HwndWindow.do_update_window_size = stable_do_update


def install_ui_patches():
    """按固定顺序安装 src/ui 下的界面补丁，单个失败不影响启动。"""
    installers = [
        ("src.ui.spinbox_patch", "install_spinbox_patch", "数字框行编辑区"),
        ("src.ui.profile_patch", "install_profile_patch", "配置档案"),
        ("src.ui.favorite_patch", "install_favorite_patch", "任务收藏"),
        ("src.ui.flow_patch", "install_flow_patch", "任务流程图"),
        ("src.ui.log_patch", "install_log_patches", "日志显示"),
        ("src.ui.diagnosis_patch", "install_diagnosis_patch", "诊断页复制路径"),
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


def install_config_migration():
    """启动早期迁移任务配置文件里的旧版打包字符串键（详见 src/globals）。"""
    from src.globals import migrate_packed_task_configs
    configs_dir = get_path_relative_to_exe(
        os.path.join(getattr(ok.Config, "config_folder", "configs")))
    migrate_packed_task_configs(configs_dir)


# require_bg 校验灰名单（框架 capture_methods/interaction_methods 的类名，随框架升级需复核）：
# 截图侧吃不掉遮挡、交互侧会占用真实键鼠或抢前台的，都不满足「边用电脑边挂机」
BACKGROUND_UNSAFE_CAPTURES = {
    'ForegroundBitBltCaptureMethod': '仅前台截屏，窗口不在前台就取不到帧',
    'BitBltCaptureMethod': 'GetWindowDC 直拷，被遮挡时取到旧帧',
}
BACKGROUND_UNSAFE_INTERACTIONS = {
    'PynputInteraction': '占用真实鼠标键盘',
    'PyDirectInteraction': '占用真实鼠标键盘',
    'ForegroundPostMessageInteraction': '强制窗口到前台才能点击',
    'GenshinInteraction': '短暂屏蔽输入并移动真实光标',
}


def background_support_warnings(capture_name, interaction_name):
    """按后端类名产出 require_bg 告警 (kind, name, message) 列表；达标返回空。"""
    out = []
    reason = BACKGROUND_UNSAFE_CAPTURES.get(capture_name or '')
    if reason:
        out.append(('capture', capture_name,
                    f'截图方式 {capture_name} 不满足后台运行（{reason}），'
                    f'建议在连接设置改回「Windows Graphics Capture」'))
    reason = BACKGROUND_UNSAFE_INTERACTIONS.get(interaction_name or '')
    if reason:
        out.append(('interaction', interaction_name,
                    f'交互方式 {interaction_name} 不满足后台运行（{reason}），'
                    f'建议在连接设置改回「PostMessage」'))
    return out


def _warn_require_bg(dm, warned):
    """对已连接的设备管理器做 require_bg 校验，每 (kind, name) 只告警一次。"""
    if not getattr(dm, 'windows_capture_config', None) or \
            not dm.windows_capture_config.get('require_bg', True):
        return
    for kind, name, msg in background_support_warnings(
            type(getattr(dm, 'capture_method', None)).__name__,
            type(getattr(dm, 'interaction', None)).__name__):
        if (kind, name) not in warned:
            warned.add((kind, name))
            logger.warning(msg)


def install_background_guard():
    """把 require_bg 声明（config['windows']）落成真校验，并本地化「最小化暂停」通知。

    连接/重连完成后检查当前截图与交互后端的后台能力，不达标只告警不阻断（可能是有意
    选择；ADB/Nemu IPC/浏览器等设备的后端类不在 PC 灰名单内，不会误报）；框架
    「最小化即暂停」的英文通知换成本地化指引——遮挡不影响挂机（WGC 后台截图），
    只有最小化会停帧。require_bg 配为 False 可整体跳过校验。"""
    from ok.device.DeviceManager import DeviceManager
    from ok import communicate

    original_do_start = DeviceManager.do_start
    warned = set()

    def do_start_check_bg(self, notify=True):
        result = original_do_start(self, notify)
        try:
            _warn_require_bg(self, warned)
        except Exception as e:
            logger.debug(f"require_bg 校验失败（忽略）: {e}")
        return result

    DeviceManager.do_start = do_start_check_bg

    original_emit = communicate.notification.emit
    minimized_en = 'Paused because game window is minimized or out of screen!'

    def emit_localized(message, *args, **kwargs):
        if message == minimized_en:
            message = ('已暂停：游戏窗口被最小化或移出屏幕。遮挡窗口不影响挂机（WGC 后台截图），'
                       '只有最小化会停帧——把游戏窗口摆在屏幕内（可以被其他窗口盖住）即自动恢复')
        return original_emit(message, *args, **kwargs)

    communicate.notification.emit = emit_localized


def main(debug=False):
    """装配全部补丁并启动应用。debug=True 时开启框架调试模式。"""
    install_log_filter()
    try:
        install_config_migration()
    except Exception as e:
        logger.warning(f"任务配置迁移失败: {e}")
    try:
        install_window_flicker_fix()
    except Exception as e:
        logger.warning(f"窗口闪烁容差补丁安装失败: {e}")
    try:
        install_background_guard()
    except Exception as e:
        logger.warning(f"后台模式守卫补丁安装失败: {e}")
    install_ui_patches()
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
