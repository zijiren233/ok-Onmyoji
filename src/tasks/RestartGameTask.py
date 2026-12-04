from src.tasks.BaseOmjTask import BaseOmjTask


class RestartGameTask(BaseOmjTask):
    """重启游戏：通过 ADB 强制停止并重新启动阴阳师。"""

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
通过 ADB 强制停止阴阳师并重新启动，适用于卡死/黑屏等需要冷重启的场景。
进程拉起不算完成：重启后须在 120 秒内确认真正进入游戏场景才算成功。
## 要点
- 120 秒内未确认进入场景按失败结束并推送截图留证（notify+screenshot）；
- 重启成功会置位登录态（logged_in），后续任务不再重复登录检测。"""
    FLOW_CHART = [
        ("start", "启动：其他-重启游戏"),
        ("step", "ADB 强制停止游戏 → 重新拉起进程"),
        ("dec", "120 秒内确认进入游戏场景?", [
            ("是", [("step", "置位登录态，重启成功")]),
            ("否", [("step", "推送截图留证，按失败结束")]),
        ]),
        ("end", "结束"),
    ]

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
                               raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.5)):
                self.logged_in = True
                self.log_info("游戏重启成功", notify=True)
                return True
            self.log_warning("游戏已重启但 120 秒内未确认进入场景，请人工查看", notify=True, screenshot=True)
            return False
        self.log_error("游戏重启失败")
        return False
