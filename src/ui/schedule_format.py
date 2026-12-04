"""计划任务共享格式层：cron 可视化模式常量与生成、人性化时间文案。

纯函数层（无 Qt 控件依赖）：_cron_from_mode/_single_step 服务于行编辑对话框
的可视化 cron 构造/形态反推，_when_words/_in_words 与 _STATUS_TEXT 服务于
「接下来」条、行状态与时间线摘要的展示；ScheduleTab 与 _RowEditor 两侧共用。
"""
from datetime import datetime

from src import scheduler_model as sm


# cron 可视化模式 → 生成函数（参数widgets值 → cron 文本）
_MODE_EVERY_MIN = "每 N 分钟"
_MODE_EVERY_HOUR = "每 N 小时"
_MODE_DAILY = "每天"
_MODE_WEEKLY = "每周"
_MODE_MONTHLY = "每月"
_MODE_CUSTOM = "自定义"
_MODES = (_MODE_EVERY_MIN, _MODE_EVERY_HOUR, _MODE_DAILY, _MODE_WEEKLY, _MODE_MONTHLY, _MODE_CUSTOM)

_STATUS_TEXT = {"": "—", "running": "… 运行中", "ok": "✓ 成功", "failed": "✗ 失败"}



def _cron_from_mode(mode, widgets):
    """按可视化模式的参数生成 cron 文本（自定义模式返回 None，交给用户手写）。"""
    if mode == _MODE_EVERY_MIN:
        return f"*/{widgets['step_min'].value()} * * * *"
    if mode == _MODE_EVERY_HOUR:
        return f"{widgets['hour_minute'].value()} */{widgets['step_hour'].value()} * * *"
    t = widgets["daily_time"].time()
    minute, hour = t.minute(), t.hour()
    if mode == _MODE_DAILY:
        return f"{minute} {hour} * * *"
    if mode == _MODE_WEEKLY:
        days = ",".join(str(i + 1) for i, cb in enumerate(widgets["weekdays"]) if cb.isChecked())
        return f"{minute} {hour} * * {days or '1'}"
    if mode == _MODE_MONTHLY:
        return f"{minute} {hour} {widgets['dom'].value()} * *"
    return None



def _single_step(values):
    """[a, a+n, a+2n, ...] 形态返回步长 n，否则 0。"""
    if len(values) < 2:
        return 0
    step = values[1] - values[0]
    if step <= 0:
        return 0
    return step if all(values[i + 1] - values[i] == step for i in range(len(values) - 1)) else 0



def _when_words(dt, now=None):
    """人性化时刻：今天/明天/周X + HH:MM，更远退回日期。"""
    now = now or datetime.now()
    days = (dt.date() - now.date()).days
    hm = f"{dt.hour:02d}:{dt.minute:02d}"
    if days == 0:
        return f"今天 {hm}"
    if days == 1:
        return f"明天 {hm}"
    if 1 < days < 7:
        return f"{sm.WEEKDAY_NAMES[dt.isoweekday()]} {hm}"
    return sm.fmt_time(dt)



def _in_words(dt, now=None):
    """人性化倒计时：即将运行 / N 分钟后 / N 小时 M 分后 / N 天后。"""
    now = now or datetime.now()
    seconds = (dt - now).total_seconds()
    if seconds <= 45:
        return "即将运行"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} 分钟后"
    hours, rest = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} 小时 {rest} 分后" if rest else f"{hours} 小时后"
    return f"{hours // 24} 天后"
