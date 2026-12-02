"""调度共用工具：时间解析/格式化与 schedule_runner.json 路径。

调度面板（src/ui/ScheduleTab.py）与后台调度器（src/tasks/AutoScheduleRunner.py）
共用同一份时间语义与同一份配置文件，工具函数集中在这里，避免两处实现漂移。
"""
import os
from datetime import datetime, timedelta

from ok.util.config import Config

DEFAULT_TIME = "2000.1.1 0:00"
DEFAULT_INTERVAL = "24:00"


def schedule_config_file():
    """延迟读取 Config.config_folder，确保多开子目录生效后再拼接路径。"""
    return os.path.join(Config.config_folder or "configs", "schedule_runner.json")


def parse_time(s):
    """ "YYYY.M.D HH:MM" → datetime，失败返回 None。"""
    try:
        date_part, time_part = str(s).strip().split()
        y, m, d = [int(x) for x in date_part.split(".")]
        h, mi = [int(x) for x in time_part.split(":")]
        return datetime(y, m, d, h, mi)
    except (ValueError, IndexError):
        return None


def parse_interval(s):
    """ "H:MM" 或小时数（支持全角冒号与小数小时） → 分钟数。"""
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


def calc_next(last_run_str, interval_str):
    """上次运行时间 + 间隔 → 下次运行时间；已过期则按整间隔顺延到未来。"""
    last = parse_time(last_run_str)
    if last is None:
        return None
    m = parse_interval(interval_str)
    nr = last + timedelta(minutes=m)
    if nr <= datetime.now():
        elapsed = (datetime.now() - last).total_seconds()
        nr = last + timedelta(minutes=int(elapsed / (m * 60) + 1) * m)
    return nr
