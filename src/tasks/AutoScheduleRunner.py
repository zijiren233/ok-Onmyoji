"""后台调度器：按用户配置的时间表自动执行任务。"""
import json
import os
from src.tasks.BaseOmjTask import BaseOmjTask
from datetime import datetime, timedelta

from ok import TriggerTask, TaskDisabledException
from ok.util.config import Config
from src.globals import ALL_TASK_NAMES, TASK_MAP, migrate_legacy_task_names


DEFAULT_TIME = "2000.1.1 0:00"
DEFAULT_INTERVAL = "24:00"


# ---- 文件路径 ----
def _config_file():
    """延迟读取 Config.config_folder，确保多开子目录生效后再拼接路径。"""
    return os.path.join(Config.config_folder or "configs", "schedule_runner.json")


# 保留模块级常量兼容外部引用（如诊断项读取默认路径）
CONFIG_FILE = _config_file()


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
    """ "H:MM" 或小时数（支持全角冒号与小数小时） → 分钟数 """
    try:
        s = str(s).strip().replace("：", ":")
        if ":" in s:
            h, m = s.split(":")
            return max(1, int(h.strip() or 0) * 60 + int(m.strip() or 0))
        return max(1, round(float(s) * 60))
    except (ValueError, IndexError, OverflowError):
        return 60

def fmt_time(dt):
    """格式化时间为 "YYYY.M.D H:MM"。"""
    return f"{dt.year}.{dt.month}.{dt.day} {dt.hour}:{dt.minute:02d}"


# ---- 默认配置 ----
def _default_schedules():
    return {n: {"enabled": False, "last_run": DEFAULT_TIME, "interval": DEFAULT_INTERVAL,
                "next_run": DEFAULT_TIME} for n in ALL_TASK_NAMES}


# ---- JSON 读写（按文件 mtime 缓存，避免每秒轮询重复读盘） ----
_cfg_cache = {"path": None, "sig": None, "data": None}


def _load_cfg(use_cache=True):
    path = _config_file()
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
        if use_cache and _cfg_cache["path"] == path and _cfg_cache["sig"] == sig and _cfg_cache["data"] is not None:
            return _cfg_cache["data"]
        with open(path, "r", encoding="utf-8") as f:
            data = migrate_legacy_task_names(json.load(f))
        if use_cache:
            _cfg_cache.update({"path": path, "sig": sig, "data": data})
        return data
    except (OSError, json.JSONDecodeError):
        if use_cache:
            _cfg_cache.update({"path": None, "sig": None, "data": None})
        return {"schedules": _default_schedules()}

def _save_cfg(data):
    path = _config_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    # 写回后立即失效缓存，防止后续读盘命中旧快照
    _cfg_cache.update({"path": None, "sig": None, "data": None})


class ScheduleRunner(TriggerTask,BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
后台调度器：按设定的时间表自动执行启用的任务，每行可配置开关与运行间隔。每次应用启动默认关闭，需要手动打开开关。
## 宏观作息（默认关闭）
- Rest Window 夜间休息窗（如 2:00-8:00）：处在这个时段不启动到期任务，留到时段结束后再跑。
- Daily Active Hours 每日活跃上限（小时）：当天经本调度器运行的子任务累计时长达标后
  长休息 Long Rest Minutes（默认 120 分钟）。**休息截止时间会持久保存**
  （休息期内每秒轮询都维持休息状态，到点自动恢复）。
- 作息拦截不更新 next_run——休息结束后的下一次触发会再轮到它。
- 确认启动子任务前更新并保存 last_run 与 next_run，无论执行成功或失败均按间隔照常排入下一轮；同一任务连续失败 3 次推送一次、之后每 10 次再提醒；调度器自身被停止后立即中断，不启动也不推进后续到期任务。"""
    FLOW_CHART = [
        ("start", "启动：后台调度器（每 N 秒轮询 schedule_runner.json）"),
        ("step", "未登录 → 等登录（120s，超时报失败）"),
        ("loop", "遍历启用的调度行", [
            ("dec", "到期（now ≥ next_run）?", [
                ("否", [
                    ("step", "跳过该行"),
                ]),
                ("是", [
                    ("dec", "已登录?", [
                        ("否", [
                            ("step", "等待登录完成，下一轮再试（不更新 next_run）"),
                        ]),
                        ("是", [
                            ("dec", "作息拦截：夜间休息窗 / 当日活跃已满?", [
                                ("拦截", [
                                    ("step", "暂不启动", "状态变化才打一条日志（notify）；不更新 next_run"),
                                ]),
                                ("放行", [
                                    ("dec", "调度器已被停止?", [
                                        ("是", [
                                            ("note", "立即中断，不更新 next_run 也不启动后续到期任务"),
                                        ]),
                                        ("否", [
                                            ("step", "更新并保存 last_run / next_run（now + interval）", "绕过缓存直写磁盘，界面即时可见"),
                                            ("step", "启动子任务执行"),
                                            ("dec", "执行失败?", [
                                                ("是", [
                                                    ("step", "连续失败计数 +1", "第 3 次推送、之后每 10 次再提醒"),
                                                ]),
                                                ("否", [
                                                    ("step", "连续失败计数清零"),
                                                ]),
                                            ]),
                                        ]),
                                    ]),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("end", "本轮轮询结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "后台调度器"
        self.description = "按设定的时间表自动执行日常任务"
        self.trigger_count = 0
        self._sched_rest_log = ''      # 记录上次作息提示文案，状态变化时才输出日志
        self.default_config = {'_enabled': True}
        self.default_config.update({"轮询间隔(秒)": 1,
                                    # 宏观作息配置（默认关闭：夜间休息窗与每日活跃上限）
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
        """检查调度表，到期后执行子任务并更新 last_run 与 next_run。"""
        self._humanize_reset()
        self.trigger_count += 1
        self.log_debug(f'后台调度器轮询第 {self.trigger_count} 次')
        cfg = _load_cfg()
        schedules = cfg.get("schedules", _default_schedules())
        changed = False
        self.log_debug(f"调度轮询：{fmt_time(datetime.now())}，间隔 {self.trigger_interval} 秒")
        if self.logged_in is False:
            self.log_info("未登录，等待进入游戏主页")
            if not self.wait_until(condition=lambda: self.base_scene(),
                                   time_out=120, pre_action=lambda: self.log_page(), raise_if_not_found=False):
                self.log_warning("登录失败，请检查环境")
                return False
            self.logged_in = True
        for name, s in schedules.items():
            # 调度器已停止则立即中断，不推进任何未执行任务的调度周期
            if not self.enabled:
                break
            if not s.get("enabled") or name not in TASK_MAP:
                continue
            self.log_debug(f"检查调度行：{name}，下次运行 {s.get('next_run', '未设置')}")
            next_run = parse_time(s.get("next_run", ""))
            if next_run is None:
                continue

            now = datetime.now()
            if now >= next_run:                                    # 时间到了
                from ok import og
                if not og.my_app.logged_in:
                    self.log_info(f"  {name}: 未登录，跳过（等待登录完成后下轮重试）")
                    continue                                     # 不更新 next_run，下一轮再试
                # 宏观作息检查：处于休息窗或当日活跃已满时暂不启动子任务，且不更新 next_run
                blocked, why = self.humanize_schedule_blocked()
                if blocked:
                    if self._sched_rest_log != why:
                        self._sched_rest_log = why
                        self.log_info(f"作息：{why}，暂不启动 {name}", notify=True)
                    continue
                self._sched_rest_log = ''
                # 确认仍处于启用状态且本轮确实执行该任务后，再写回 last_run 与 next_run
                if not self.enabled:
                    break

                next_time = now + timedelta(
                    minutes=parse_interval(
                        s.get("interval", DEFAULT_INTERVAL)
                    )
                )
                # 写回前绕过缓存直读最新磁盘配置，避免覆盖面板期间的修改
                latest_cfg = _load_cfg(use_cache=False)
                latest_schedules = latest_cfg.setdefault("schedules", _default_schedules())
                row = latest_schedules.setdefault(name, dict(s))
                row["last_run"] = fmt_time(now)
                row["next_run"] = fmt_time(next_time)
                _save_cfg(latest_cfg)
                changed = True

                ok = self._execute_task(name)
                if not ok:
                    # 同一任务连续失败第 3 次推送提醒，之后每 10 次再提醒，不自动停用该调度行
                    streak = self._sched_streak(name, ok=False)
                    self.log_warning(f"[{name}] 执行失败（连续 {streak} 次）",
                                     notify=streak == 3 or streak % 10 == 0)
                else:
                    self._sched_streak(name, ok=True)

        return changed

    # ==================== 执行任务 ====================

    def _sched_streak(self, name, ok):
        """记录并返回指定任务当前的连续失败次数（成功清零，仅保存在内存中）。"""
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
            # BaseTask 默认 _enabled=False，显式置 True 以确保子任务内作息等待等循环正常运行
            t._enabled = True
            ok = t.run_safe()
            if not ok:
                from ok import og
                og.my_app.schedule_failed = True  # 调度器额外标记
            return ok
        except TaskDisabledException:
            # 停止异常继续向上传播，避免被常规异常捕获吞掉而继续执行后续任务
            raise
        except Exception as e:
            self.log_error(f"[调度] {name} 执行异常", e)
            from ok import og
            og.my_app.schedule_failed = True
            return False
