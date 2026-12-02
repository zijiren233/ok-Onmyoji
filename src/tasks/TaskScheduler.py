"""任务编排器：勾选任务并设优先级后一键启动。"""
from ok import TaskDisabledException, communicate
from src.globals import ALL_TASK_NAMES, TASK_MAP as TM, migrate_legacy_task_names
from src.tasks.BaseOmjTask import BaseOmjTask


class TaskScheduler(BaseOmjTask):

    TASK_MAP = TM
    ALL_TASKS = ALL_TASK_NAMES

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "一键多任务"
        self.description = "勾选任务、设置优先级后启动"
        self._active_task = None

        self.default_config.update({
            "任务列表": self.ALL_TASKS.copy(),
            # 宏观作息配置（默认关闭：夜间休息窗与每日活跃上限）
            "Rest Window": "", "Daily Active Hours": 0, "Long Rest Minutes": 120,
        })
        self.config_type.update({"Daily Active Hours": {"min": 0, "max": 24}, "Long Rest Minutes": {"min": 0, "max": 1440}})
        for name in self.ALL_TASKS:
            self.default_config.update({f"{name}": 20})

        self.config_description.update({
            "任务列表": "勾选要执行的任务，数字越小，越快执行。",
            "Rest Window": "夜间休息窗（默认空=不用）：如 2:00-8:00，处在这个时段内每个任务开工前先原地等到时段结束（可随时停止）",
            "Daily Active Hours": "每日活跃上限（小时，默认 0=不限）：当天累计运行时长达标后长休息一次，再重新累计",
            "Long Rest Minutes": "达到每日活跃上限后的长休息时长（分钟）",
        })

        self.config_type.update({
            "任务列表": {
                "type": "multi_selection",
                "options": self.ALL_TASKS.copy(),
            },
        })

    def after_init(self, executor=None, scene=None):
        super().after_init(executor=executor, scene=scene)
        # 在 after_init 中迁移旧任务名配置：此时框架已完成 load_config，
        # 避免旧名键在保存时丢失或在多选列表中无法显示与取消
        lst = self.config.get("任务列表") if self.config else None
        if isinstance(lst, list) and "日常-战斗-个人突破" in lst:
            self.config["任务列表"] = migrate_legacy_task_names(lst)

    def disable(self):
        super().disable()
        if self._active_task is not None:
            self._active_task.disable()
            self._active_task.unpause()

    def run(self):

        self._humanize_reset()
        enabled = self.config.get("任务列表", [])

        tasks = []
        for name in enabled:
            pri = int(self.config.get(name, "20") or 20)
            idx = ALL_TASK_NAMES.index(name) if name in ALL_TASK_NAMES else 99
            tasks.append((pri, idx, name))
        tasks.sort(key=lambda x: (x[0], x[1]))
        ordered = [t[2] for t in tasks]

        self._clear_flags()

        for i, name in enumerate(ordered, 1):
            if not self.enabled:
                self.log_info("一键多任务已停止")
                break
            task_cls = self.TASK_MAP.get(name)
            if task_cls is None:
                self.log_warning(f"未找到任务: {name}")
                continue
            # 每个任务启动前检查夜间休息窗与每日活跃上限，触发作息则等待至恢复
            self.humanize_schedule_pause()
            if not self.enabled:                      # 休息途中被停止
                self.log_info("一键多任务已停止")
                break
            self.log_info(f"--- [{i}] 开始: {name} ---")
            t = task_cls(self.executor, self._app)  # 构造子任务实例，参数顺序为 (executor, app)
            t.after_init(executor=self.executor, scene=self.scene)
            t._enabled = True
            self._active_task = t
            self.executor.current_task = t
            communicate.task.emit(t)
            if not self.enabled:                # 再次检查停止状态，防止赋值间隙的停止信号未转发给子任务
                t.disable()

            try:
                ok = t.run_safe()
            except TaskDisabledException:
                self.log_info(f"--- [{i}] 已停止: {name} ---")
                raise
            finally:
                self._active_task = None
                self.executor.current_task = self
                communicate.task.emit(self)
            self.log_info(f"--- [{i}] 结束: {name} ---")
            if not self.enabled:
                self.log_info("一键多任务已停止")
                break
            if not ok:
                # 现状：子任务失败仅记录警告并继续执行下一任务，不做连续失败计数或推送通知
                self.log_warning(f"--- [{i}] {name} 失败，继续下一任务 ---")
                continue
