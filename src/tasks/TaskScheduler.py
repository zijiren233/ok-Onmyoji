"""任务编排器：勾选任务并设优先级后一键启动。"""
from ok import TaskDisabledException, communicate
from src.globals import (
    ALL_TASK_NAMES,
    TASK_MAP as TM,
    _TASK_NAME_RENAMES,
    migrate_legacy_task_names,
)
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
            "任务列表": "勾选要执行的任务，数字越小，越快执行（支持 0，默认 20）。",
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

    def load_config(self):
        # Config.verify_config 会剔除不在 default_config 中的旧键，
        # 加载前先读取磁盘原值，待 load_config 完成后回填新键以保留旧优先级
        from ok.util.config import Config
        from ok.util.file import get_relative_path, read_json_file
        raw_path = get_relative_path(Config.config_folder, f"{self.__class__.__name__}.json")
        raw = read_json_file(raw_path)
        legacy_pri = {}
        if isinstance(raw, dict):
            for old_name, new_name in _TASK_NAME_RENAMES.items():
                if old_name not in raw:
                    continue
                cur = raw.get(new_name)
                if cur is None or (isinstance(cur, str) and not cur.strip()):
                    legacy_pri[new_name] = raw.get(old_name)
        super().load_config()
        if legacy_pri and self.config is not None:
            for new_name, pri in legacy_pri.items():
                if pri is not None:
                    self.config[new_name] = pri

    def after_init(self, executor=None, scene=None):
        super().after_init(executor=executor, scene=scene)
        if not self.config:
            return
        # 在 after_init（load_config 之后）无条件迁移任务列表与旧任务名优先级键，
        # 避免残留旧名或已移除任务名导致配置丢失或列表异常
        lst = self.config.get("任务列表")
        if isinstance(lst, list):
            migrated = migrate_legacy_task_names(lst)
            if migrated != lst:
                self.config["任务列表"] = migrated
        for old_name, new_name in _TASK_NAME_RENAMES.items():
            if old_name not in self.config:
                continue
            old_pri = self.config.pop(old_name)
            cur_pri = self.config.get(new_name)
            if cur_pri is None or (isinstance(cur_pri, str) and not cur_pri.strip()):
                self.config[new_name] = old_pri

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
            raw = self.config.get(name)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                pri = 20
            else:
                try:
                    pri = int(raw)
                except (ValueError, TypeError):
                    self.log_warning(f"任务 {name} 优先级配置无效（{raw!r}），按默认 20 处理")
                    pri = 20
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
