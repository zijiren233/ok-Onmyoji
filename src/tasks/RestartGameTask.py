from src.tasks.BaseOmjTask import BaseOmjTask


class RestartGameTask(BaseOmjTask):
    """重启游戏：通过 ADB 强制停止并重新启动阴阳师。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "其他-重启游戏"
        self.description = "强制停止阴阳师并重新启动"

    def run(self):
        self._humanize_reset()
        if self.restart_game():
            # restart_game 只表示进程已拉起，需确认真正进入场景才算成功
            if self.wait_until(condition=lambda: self.base_scene(),
                               time_out=120, pre_action=lambda: self.log_page(),
                               raise_if_not_found=False):
                self.logged_in = True
                self.log_info("游戏重启成功", notify=True)
                return True
            self.log_warning("游戏已重启但 120 秒内未确认进入场景，请人工查看", notify=True, screenshot=True)
            return False
        self.log_error("游戏重启失败")
        return False
