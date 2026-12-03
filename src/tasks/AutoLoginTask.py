from src.tasks.BaseOmjTask import BaseOmjTask
from ok import TriggerTask


class AutoLoginTask(TriggerTask, BaseOmjTask):
    """后台自动登录任务：定时检测登录状态并在未登录时尝试进入游戏。"""

    # 只点击不滑动，不并入「滑动方式」配置（与旧行为一致：覆写 default_config 后无滑动键）
    SWIPE_CONFIG = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config = {'_enabled': True}
        self.trigger_interval = 5
        self.count = 0
        self.name = "自动登录"
        self.description = "游戏启动后自动检测并完成登录"

    def on_create(self):
        super().on_create()
        self._enabled = False
        self.logged_in = False  # 每次启动强制重置

    def run(self):
        self._humanize_reset()
        if self.logged_in:
            self.log_debug("当前已登录，跳过登录检查")
        elif self.base_scene():
            self.logged_in = True
            # 现状：会清除全局手动任务失败标志，若同时启用 AutoRecover 可能吞掉待恢复的失败状态
            self.onetime_failed = False
        else:
            while self.count < 10 and self.logged_in is False:
                self.count += 1
                if self.log_page():
                    self.count = 0  # 登录成功后归零，避免实例跨轮复用残留计数
                    return True
            self.count = 0
            if self.logged_in:
                # 「切换账号/右侧竖条」恢复路径只置位 logged_in 不返回 True：
                # 这里收口，避免把刚恢复的会话误重启
                return True
            self.restart_game()
