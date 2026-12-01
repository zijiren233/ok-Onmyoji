"""后台调度器：按用户配置的时间表自动执行任务。"""
import json
import os
import re
from src.tasks.BaseOmjTask import BaseOmjTask
from datetime import datetime, timedelta

from ok import TriggerTask, TaskDisabledException
from ok.util.config import Config
from src.globals import ALL_TASK_NAMES, TASK_MAP


# ---- 文件路径 ----
def _cfg_path(filename):
    return os.path.join(Config.config_folder, filename)

CONFIG_FILE = _cfg_path("schedule_runner.json")       # 唯一数据源：{任务: {enabled, last_run, interval, next_run}}


# ---- 解析工具 ----
def parse_time(s):
    """ "YYYY.M.D HH:MM" → datetime，失败返回 None """
    try:
        date_part, time_part = str(s).strip().split()
        y, m, d = [int(x) for x in date_part.split(".")]
        h, mi = [int(x) for x in time_part.split(":")]
        return datetime(y, m, d, h, mi)
    except (ValueError, IndexError):
        return None

def parse_interval(s):
    """ "H:MM" → 分钟数 """
    try:
        s = str(s).strip()
        if ":" in s:
            h, m = s.split(":")
            return max(1, int(h.strip() or 0) * 60 + int(m.strip() or 0))
        return max(1, int(float(s)) * 60)
    except (ValueError, IndexError):
        return 60

def fmt_time(dt):
    """ datetime → "2026.7.14 15:35" """
    return f"{dt.year}.{dt.month}.{dt.day} {dt.hour}:{dt.minute:02d}"

def calc_next(last_run_str, interval_str):
    """ 下次运行 = last_run + interval，跳过已过时间点 """
    last = parse_time(last_run_str)
    if last is None:
        return None
    m = parse_interval(interval_str)
    nr = last + timedelta(minutes=m)
    if nr <= datetime.now():
        elapsed = (datetime.now() - last).total_seconds()
        nr = last + timedelta(minutes=int(elapsed / (m * 60) + 1) * m)
    return nr


# ---- 默认配置 ----
def _default_schedules():
    return {n: {"enabled": False, "last_run": "2000.1.1 0:0", "interval": "24:0",
                "next_run": "2000.1.1 0:0"} for n in ALL_TASK_NAMES}


# ---- JSON 读写 ----
def _load_cfg():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"schedules": _default_schedules()}

def _save_cfg(data):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


class ScheduleRunner(TriggerTask,BaseOmjTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "后台调度器"
        self.description = "按设定的时间表自动执行日常任务"
        self.trigger_count = 0
        self._sched_rest_log = ''      # v57: 作息提示只在新状态时打一次（调度器每秒触发）
        self.default_config = {'_enabled': True}
        self.default_config.update({"轮询间隔(秒)": 1,
                                    # v57 宏观作息（默认关闭；借鉴同类项目 OAS 的夜间休息窗 + 每日活跃上限）
                                    "Rest Window": "", "Daily Active Hours": 0, "Long Rest Minutes": 120})
        self.config_type.update({"Daily Active Hours": {"min": 0, "max": 24}, "Long Rest Minutes": {"min": 0, "max": 1440}})
        self.config_description.update({"轮询间隔(秒)": "检查间隔，默认 1 秒。",
            "Rest Window": "夜间休息窗（默认空=不用）：如 2:00-8:00，处在这个时段内不启动到期任务，留到时段结束后再跑",
            "Daily Active Hours": "每日活跃上限（小时，默认 0=不限）：当天经本调度器运行的子任务累计时长达标后长休息一次",
            "Long Rest Minutes": "达到每日活跃上限后的长休息时长（分钟）"})

    def enable(self):
        super().enable()
        # 如果设备未连接，通过 StartController 启动游戏（和 onetime 任务行为一致）
        if self.executor.device_manager and not self.executor.device_manager.device_connected():
            from ok import og
            og.app.start_controller.start()
        self.executor.start()          # 确保 executor 线程启动

    def on_create(self):
        super().on_create()
        self.trigger_interval = self.config.get("轮询间隔(秒)", 1)
        # 每次启动强制关闭，不记住上次勾选状态
        self._enabled = False
        self.config['_enabled'] = False

    # ==================== 主循环 ====================

    def run(self):
        """
        now >= next_run → 执行 → 更新 last_run 和 next_run。
        """
        self._humanize_reset()
        self.trigger_count += 1
        self.log_debug(f'MyTriggerTask run {self.trigger_count}')
        now = datetime.now()
        cfg = _load_cfg()
        schedules = cfg.get("schedules", _default_schedules())
        changed = False
        self.log_info(f"{fmt_time(now)},{self.trigger_interval}")
        if self.logged_in is False:
            self.log_info("没登陆等待登录")
            if not self.wait_until(condition=lambda: self.base_scene(),
                                   time_out=120, pre_action=lambda: self.log_page(), raise_if_not_found=False):
                self.log_warning("登录失败，请检查环境")
                return False
        for name, s in schedules.items():
            if not s.get("enabled") or name not in TASK_MAP:
                continue
            self.log_info(f"{name},{s.get('next_run', '未设置')}")
            next_run = parse_time(s.get("next_run", ""))
            if next_run is None:
                continue

            if now >= next_run:                                    # 时间到了
                from ok import og
                if not og.my_app.logged_in:
                    self.log_info(f"  {name}: 未登录，跳过（等待 AutoLoginTask）")
                    continue                                     # 不更新 next_run，下一轮再试
                # v57 宏观作息（默认关闭）：处在休息窗 / 当日活跃已满时不启动子任务。
                # 同样不更新 next_run——休息结束后的下一次触发会再轮到它（放在写回之后拦截会把任务整整推迟一个间隔）
                blocked, why = self.humanize_schedule_blocked()
                if blocked:
                    if self._sched_rest_log != why:
                        self._sched_rest_log = why
                        self.log_info(f"作息：{why}，暂不启动 {name}", notify=True)
                    continue
                self._sched_rest_log = ''
                s["last_run"] = fmt_time(now)

                next_time = now + timedelta(
                    minutes=parse_interval(
                        s.get("interval", "6:0")
                    )
                )

                s["next_run"] = fmt_time(next_time)

                changed = True
                # v50: 调度器自身被停止（或子任务的停止指令已向上传播过）就不再启动下一个到期任务。
                # 默认 last_run/next_run 都是 2000.1.1，应用启动后所有启用的行通常同时到期——
                # 不在这里截断的话，"停止"只会停掉当前那个，后面的照跑
                if not self.enabled:
                    break
                ok = self._execute_task(name)
                if not ok:
                    # v60: 同一任务连续失败要让人知道（此前每次只打一行日志，无人值守时失败一整夜都没人发现）。
                    # 同类项目（OAS）的做法是同一任务连续失败 3 次就停机并推送；这里只推送、不停用调度行，
                    # 第 3 次推一条、之后每 10 次再提醒一次，由用户决定要不要关
                    streak = self._sched_streak(name, ok=False)
                    self.log_warning(f"[{name}] 执行失败（连续 {streak} 次）",
                                     notify=streak == 3 or streak % 10 == 0)
                else:
                    self._sched_streak(name, ok=True)

                # 立即保存，让UI马上看到
                _save_cfg(cfg)
                # ok = self._execute_task(name)                     # → 执行
                # if ok:                                           # 成功才更新
                #     s["last_run"] = fmt_time(now)
                #     s["next_run"] = fmt_time(now + timedelta(
                #         minutes=parse_interval(s.get("interval", "6:0"))))
                #     changed = True
                # elif og.my_app.fail_count.get(name, 0) >= 2:
                #     self.log_warning(f"[{name}] 第二次执行失败，取消调度")
                #     s["enabled"] = False
                #     og.my_app.fail_count[name] = 0
                #     changed = True
                # else:
                #     self.log_info(f"  {name}: 执行失败，next_run 保持不变，下轮重试")

        if changed:
            _save_cfg(cfg)                                         # 持久化
        return changed

    # ==================== 执行任务 ====================

    def _sched_streak(self, name, ok):
        """v60: 记录并返回某调度行当前「连续失败」次数（成功清零）。计数只在内存里（应用重启重新计）。"""
        streaks = getattr(self, '_fail_streak', None)
        if streaks is None:
            streaks = self._fail_streak = {}
        streaks[name] = 0 if ok else streaks.get(name, 0) + 1
        return streaks[name]

    def _execute_task(self, name: str):
        task_cls = TASK_MAP.get(name)
        if task_cls is None:
            return False
        try:
            t = task_cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            ok = t.run_safe()
            if not ok:
                from ok import og
                og.my_app.schedule_failed = True  # 调度器额外标记
            return ok
        except TaskDisabledException:
            # v50: 停止指令不是"执行异常"。run_safe 故意重新抛出它，这里必须继续向上传播；
            # 原先被下面的 except Exception 吞掉后 for 循环会接着执行下一个到期任务
            raise
        except Exception as e:
            self.log_error(f"[调度] {name} 执行异常", e)
            from ok import og
            og.my_app.schedule_failed = True
            return False
