"""计划任务数据层：cron 解析/计算/中文描述 + schedule.json 存取。

需求隔离的唯一数据源：执行引擎（src/tasks/ScheduledTasksRunner.py）、编辑面板
（src/ui/ScheduleTab.py）与验证项共用本层，时间语义只在这里定义一次。

cron 口径（标准 5 段：分 时 日 月 周）：
- 支持 ``*``、单一值、逗号列表、区间 ``a-b``、步进 ``*/n`` 与 ``a-b/n``；
- 周字段 1-7 = 周一~周日，0/7 = 周日（对用户统一展示 1-7 口径，内部把 0 归一为 7）；
- 「日」「周」同时受限时按 POSIX/Vixie cron 语义取并集（任一命中即触发）；
- 到期语义：next_run 已过 → 补跑一次，随后推进到下一个未来时刻（不叠加补跑）。

存储：``configs/schedule.json``，结构 ``{"version": 2, "plans": [{"id", "name",
"rows": [...]}, ...], "active_id"}``。方案=一整套计划行；同一时刻只有一套
「生效方案」（active_id），引擎只执行生效方案的行，切换方案时启用行的
next_run 一律从当前时间重算（不补跑陈旧排期）。
引擎与面板跨进程共写：所有改动都「重新读盘 → 修改 → 写回」，读侧按
(mtime_ns, size) 缓存，写侧写后立即失效缓存。
"""

import os
import re
import time
import uuid
from datetime import date, datetime, time as dtime, timedelta

from ok import Logger
from ok.util.config import Config

logger = Logger.get_logger(__name__)

SCHEDULE_VERSION = 2

# 周字段数字 → 中文名（下标 1-7 对应周一~周日）
WEEKDAY_NAMES = ("", "周一", "周二", "周三", "周四", "周五", "周六", "周日")

_FIELD_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (1, 7))
_FIELD_PART_RE = re.compile(r"^(\*|\d+)(?:-(\d+))?(?:/(\d+))?$")


# ==================== cron 解析与校验 ====================

def _parse_field(expr, index):
    """解析单个 cron 字段为排序去重后的合法值集合；非法返回 None。"""
    lo, hi = _FIELD_RANGES[index]
    values = set()
    for part in str(expr).strip().split(","):
        m = _FIELD_PART_RE.match(part.strip())
        if not m:
            return None
        start_s, end_s, step_s = m.groups()
        if start_s == "*":
            start, end = lo, hi
        else:
            start = int(start_s)
            end = int(end_s) if end_s else start
            if index == 4:                     # 周字段 0 与 7 都视为周日
                start = 7 if start == 0 else start
                end = 7 if end == 0 else end
        if not (lo <= start <= hi and lo <= end <= hi and start <= end):
            return None
        step = int(step_s) if step_s else 1
        if step < 1:
            return None
        values.update(range(start, end + 1, step))
    return sorted(values) or None


def parse_cron(expr):
    """解析 5 段 cron → (分, 时, 日, 月, 周) 各自的合法值集合；非法返回 None。"""
    parts = str(expr).strip().split()
    if len(parts) != 5:
        return None
    fields = []
    for i, part in enumerate(parts):
        values = _parse_field(part, i)
        if values is None:
            return None
        fields.append(values)
    return tuple(fields)


def validate_cron(expr):
    """校验 cron 表达式；合法返回 None，非法返回中文错误信息。"""
    if not str(expr).strip():
        return "计划不能为空"
    parts = str(expr).strip().split()
    if len(parts) != 5:
        return "需要 5 段：分 时 日 月 周（例如 30 8 * * 1,5）"
    names = ("分钟", "小时", "日", "月", "周")
    for i, part in enumerate(parts):
        if _parse_field(part, i) is None:
            lo, hi = _FIELD_RANGES[i]
            return f"第 {i + 1} 段（{names[i]}，允许 {lo}-{hi}）不合法：{part}"
    return None


def _is_star(values, index):
    lo, hi = _FIELD_RANGES[index]
    return len(values) == hi - lo + 1


def cron_next(expr, after=None):
    """返回严格晚于 after 的下一个触发时刻；表达式非法或 5 年内无触发返回 None。"""
    fields = parse_cron(expr)
    if fields is None:
        return None
    minutes, hours, doms, months, dows = fields
    dom_star, dow_star = _is_star(doms, 2), _is_star(dows, 4)
    base = (after or datetime.now()).replace(second=0, microsecond=0) + timedelta(minutes=1)
    day = base.date()
    limit = date(day.year + 5, 1, 1)
    while day < limit:
        month_ok = day.month in months
        day_ok = dom_star and dow_star
        if not day_ok:
            hit_dom = (not dom_star) and day.day in doms
            hit_dow = (not dow_star) and day.isoweekday() in dows
            day_ok = hit_dom or hit_dow          # POSIX：日/周同时受限取并集
        if month_ok and day_ok:
            for h in hours:
                if h < base.hour:
                    continue
                for m in minutes:
                    if h == base.hour and m < base.minute:
                        continue
                    return datetime.combine(day, dtime(h, m))
        day += timedelta(days=1)
        base = datetime.combine(day, dtime(0, 0))  # 换天后从 00:00 起找
    return None


def cron_preview(expr, count=5, after=None):
    """从 after 之后连续 count 个触发时刻；非法表达式返回空表。"""
    out = []
    cur = after or datetime.now()
    for _ in range(count):
        nxt = cron_next(expr, cur)
        if nxt is None:
            break
        out.append(nxt)
        cur = nxt
    return out


def cron_describe(expr):
    """cron → 中文可读描述（构造器生成的常见形态都有自然语言；复杂形态给摘要）。"""
    fields = parse_cron(expr)
    if fields is None:
        return "无效计划"
    minutes, hours, doms, months, dows = fields
    dom_star, dow_star = _is_star(doms, 2), _is_star(dows, 4)
    month_star = _is_star(months, 3)

    def hm(hs, ms):
        if len(hs) == 1 and len(ms) == 1:
            return f"{hs[0]:02d}:{ms[0]:02d}"
        return None

    # 每 N 分钟（*/n 且其余全 *）
    if _is_star(hours, 1) and dom_star and dow_star and month_star and len(minutes) > 1:
        steps = {minutes[i + 1] - minutes[i] for i in range(len(minutes) - 1)}
        if minutes[0] == 0 and len(steps) == 1:
            return f"每 {steps.pop()} 分钟"
    # 每小时第 m 分
    if _is_star(hours, 1) and len(minutes) == 1 and dom_star and dow_star and month_star:
        return f"每小时第 {minutes[0]} 分"
    # 每天 / 每周 X / 每月 D 日 / 指定月份
    hm_s = hm(hours, minutes)
    prefix = "" if month_star else "、".join(f"{m}月" for m in months)
    if hm_s:
        if dom_star and dow_star:
            return f"{prefix}每天 {hm_s}"
        if dom_star and not dow_star:
            return f"{prefix}每周{'、'.join(WEEKDAY_NAMES[d] for d in dows)} {hm_s}"
        if dow_star and not dom_star:
            return f"{prefix}每月 {','.join(str(d) for d in doms)} 日 {hm_s}"
    return f"自定义计划（{' '.join(str(expr).split())}）"


# ==================== 时间显示 ====================

def fmt_time(dt):
    """格式化为 "YYYY.M.D H:MM"（与既有日志/界面口径一致）。"""
    return f"{dt.year}.{dt.month}.{dt.day} {dt.hour}:{dt.minute:02d}"


def parse_time(s):
    """ "YYYY.M.D HH:MM" → datetime；失败返回 None。"""
    try:
        date_part, time_part = str(s).strip().split()
        y, m, d = [int(x) for x in date_part.split(".")]
        h, mi = [int(x) for x in time_part.split(":")]
        return datetime(y, m, d, h, mi)
    except (ValueError, IndexError):
        return None


# ==================== schedule.json 存取 ====================

_read_cache = {"path": None, "sig": None, "data": None}


def schedule_file():
    """延迟读取 Config.config_folder，确保多开子目录 configs/instance_N 生效。"""
    return os.path.join(Config.config_folder or "configs", "schedule.json")


def default_row():
    return {
        "id": f"r{uuid.uuid4().hex[:10]}",
        "task": "",
        "remark": "",           # 行备注：区分同一任务的多行计划（如 上午 1 小时 / 下午 100 次）
        "enabled": False,
        "cron": "0 8 * * *",
        "priority": 20,
        "profile": "",
        "last_run": "",
        "next_run": "",
        "last_status": "",      # "" | "ok" | "failed"
        "last_message": "",
    }


def _new_plan_id():
    return f"p{uuid.uuid4().hex[:10]}"


def default_plan(name="默认方案"):
    return {"id": _new_plan_id(), "name": name, "rows": []}


def _normalize(raw):
    """任意历史/损坏数据 → 合法 v2 结构：plans 非空、active_id 有效、行任务名迁移。"""
    from src.globals import migrate_legacy_task_names
    if isinstance(raw, dict) and isinstance(raw.get("plans"), list):
        plans = raw["plans"]
    else:
        # v1（单 rows 列表）→ 原样包成单个默认方案
        rows = raw.get("rows", []) if isinstance(raw, dict) else []
        plans = [{"id": _new_plan_id(), "name": "默认方案",
                  "rows": rows if isinstance(rows, list) else []}]
    clean = []
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        rows = [r for r in plan.get("rows", []) if isinstance(r, dict)]
        for row in rows:
            row["task"] = migrate_legacy_task_names(row.get("task", "")) or ""
        clean.append({"id": str(plan.get("id") or _new_plan_id()),
                      "name": str(plan.get("name") or "未命名方案"),
                      "rows": rows})
    if not clean:
        clean = [default_plan()]
    active = str(raw.get("active_id", "")) if isinstance(raw, dict) else ""
    if active not in {p["id"] for p in clean}:
        active = clean[0]["id"]
    return {"version": SCHEDULE_VERSION, "plans": clean, "active_id": active}


def load_schedule(use_cache=True):
    """读取调度数据并归一为 v2 结构；文件缺失/损坏返回含空默认方案的全新表。"""
    path = schedule_file()
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
        if use_cache and _read_cache["path"] == path and _read_cache["sig"] == sig \
                and _read_cache["data"] is not None:
            return _read_cache["data"]
        with open(path, "r", encoding="utf-8") as f:
            import json
            data = _normalize(json.load(f))
        if use_cache:
            _read_cache.update({"path": path, "sig": sig, "data": data})
        return data
    except (OSError, ValueError):
        # json.JSONDecodeError 是 ValueError 子类，一并兜住
        if use_cache:
            _read_cache.update({"path": None, "sig": None, "data": None})
        return _normalize(None)


def save_schedule(data):
    path = schedule_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    import json
    data = _normalize(data)                    # 写前再归一，保证盘上永远是合法结构
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    _read_cache.update({"path": None, "sig": None, "data": None})
    return data


def active_plan(data=None):
    """当前生效方案（active_id 失效时退回第一个方案）。"""
    data = data if data is not None else load_schedule()
    for plan in data["plans"]:
        if plan["id"] == data["active_id"]:
            return plan
    return data["plans"][0]


def plan_rows(data=None):
    """生效方案的全部行——引擎与面板共同的行来源。"""
    return active_plan(data)["rows"]


def mutate_schedule(mutator):
    """「重读盘 → 修改整表 → 写回」的最外层封装；mutator(data) 就地改结构。"""
    data = load_schedule(use_cache=False)
    mutator(data)
    return save_schedule(data)


def mutate_rows(mutator):
    """对生效方案的行做「重读盘 → 修改 → 写回」；mutator(rows) 就地改行。"""

    def _apply(data):
        mutator(active_plan(data)["rows"])

    return mutate_schedule(_apply)


# ==================== 方案操作 ====================

def add_plan(name, rows=None):
    """新建方案（可选带初始行）；不改变当前生效方案，返回新方案。"""
    plan = default_plan(str(name).strip() or "未命名方案")
    if rows:
        plan["rows"] = [dict(r) for r in rows]
    mutate_schedule(lambda data: data["plans"].append(plan))
    return plan


def copy_plan(plan_id, name):
    """复制方案：行运行状态清零、行 id 重新生成，返回新方案（源不存在返回 None）。"""
    source = next((p for p in load_schedule()["plans"] if p.get("id") == plan_id), None)
    if source is None:
        return None
    plan = default_plan(str(name).strip() or f"{source['name']} 副本")
    for row in source["rows"]:
        new_row = dict(row)
        new_row["id"] = default_row()["id"]        # 行 id 全库唯一，复制必须重发
        for key in ("last_run", "next_run", "last_status", "last_message"):
            new_row[key] = ""                      # 副本不继承排期/结果，启用行等切换时重算
        plan["rows"].append(new_row)
    mutate_schedule(lambda data: data["plans"].append(plan))
    return plan


def rename_plan(plan_id, name):
    """重命名方案（空白名忽略）。"""

    def _apply(data):
        for plan in data["plans"]:
            if plan["id"] == plan_id and str(name).strip():
                plan["name"] = str(name).strip()

    mutate_schedule(_apply)


def delete_plan(plan_id):
    """删除方案；删的是生效方案则顺延激活第一个，全删光则重建空的「默认方案」。"""

    def _apply(data):
        data["plans"] = [p for p in data["plans"] if p.get("id") != plan_id]
        if not data["plans"]:
            data["plans"] = [default_plan()]
        if data["active_id"] not in {p["id"] for p in data["plans"]}:
            data["active_id"] = data["plans"][0]["id"]

    mutate_schedule(_apply)


def set_active_plan(plan_id):
    """切换生效方案；该方案启用行的 next_run 一律从现在重算（不补跑陈旧排期）。"""
    now = datetime.now()

    def _apply(data):
        data["active_id"] = plan_id
        for row in active_plan(data)["rows"]:
            if row.get("enabled"):
                row["next_run"] = fmt_time(compute_next_run(row, now))

    mutate_schedule(_apply)


# ==================== 行操作（作用于生效方案） ====================

def add_row(row):
    """向生效方案追加一行（自动补默认字段与全库唯一 id）。"""
    merged = default_row()
    merged.update({k: v for k, v in row.items() if k in merged})
    existing = {r.get("id")
                for plan in load_schedule(use_cache=False)["plans"]
                for r in plan.get("rows", []) if isinstance(r, dict)}
    while merged["id"] in existing:            # 时间戳 id 曾碰撞（毫秒级批量添加），防重名行互串
        merged["id"] = f"r{uuid.uuid4().hex[:10]}"
    mutate_rows(lambda rows: rows.append(merged))
    return merged


def update_row(row_id, patch):
    """按 id 更新生效方案里的一行字段；返回是否命中。"""

    def _apply(rows):
        for row in rows:
            if isinstance(row, dict) and row.get("id") == row_id:
                for k, v in patch.items():
                    if k in default_row():
                        row[k] = v
                return True
        return False

    data = mutate_rows(_apply)
    return any(r.get("id") == row_id for r in active_plan(data)["rows"])


def delete_row(row_id):
    mutate_rows(lambda rows: rows.__delitem__(
        next((i for i, r in enumerate(rows)
              if isinstance(r, dict) and r.get("id") == row_id))))


def run_now(row_id=None):
    """把生效方案的一行（或全部启用行）拨到立刻到期：next_run 置为上一分钟。"""
    now = datetime.now() - timedelta(minutes=1)
    stamp = fmt_time(now)

    def _apply(rows):
        for row in rows:
            if not isinstance(row, dict) or not row.get("enabled"):
                continue
            if row_id is None or row.get("id") == row_id:
                row["next_run"] = stamp

    mutate_rows(_apply)


def compute_next_run(row, after=None):
    """按行的 cron 重算 next_run；cron 非法时退化为 1 分钟后（引擎每轮会重试纠正）。"""
    nxt = cron_next(row.get("cron", ""), after or datetime.now())
    return nxt if nxt else (after or datetime.now()) + timedelta(minutes=1)


# ==================== 时间线展开（面板「今日/本周」视图） ====================

def _day_matches(fields, day):
    """某日期是否命中 cron 的 日/月/周 约束（「日」「周」同限按 POSIX 取并集）。"""
    _minutes, _hours, doms, months, dows = fields
    if day.month not in months:
        return False
    dom_star, dow_star = _is_star(doms, 2), _is_star(dows, 4)
    if dom_star and dow_star:
        return True
    hit_dom = (not dom_star) and day.day in doms
    hit_dow = (not dow_star) and day.isoweekday() in dows
    return hit_dom or hit_dow


def expand_day(rows, day, max_per_row=200):
    """把启用行在某天的全部触发时刻展开为按时间排序的 [(datetime, row)]。

    高频行（如 */1 分钟）用 max_per_row 截断，防止时间线视图被单行刷爆。
    """
    out = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("enabled") or not row.get("task"):
            continue
        fields = parse_cron(row.get("cron", ""))
        if fields is None or not _day_matches(fields, day):
            continue
        minutes, hours = fields[0], fields[1]
        count = 0
        for h in hours:
            for m in minutes:
                out.append((datetime.combine(day, dtime(h, m)), row))
                count += 1
                if count >= max_per_row:
                    break
            if count >= max_per_row:
                break
    out.sort(key=lambda pair: pair[0])
    return out


def expand_week(rows, monday):
    """按周展开：返回 {date: [(datetime, row)]}（monday 为该周周一日期）。"""
    result = {}
    for offset in range(7):
        day = monday + timedelta(days=offset)
        result[day] = expand_day(rows, day)
    return result


def daily_rows(rows, week_dates):
    """「每天固定」行：在给出的全部日期里每天都有触发的启用行（按行声明序返回）。"""
    if not week_dates:
        return []
    per_day = [expand_day(rows, day) for day in week_dates]
    if not per_day or any(not day_fires for day_fires in per_day):
        return []
    common_ids = {r.get("id") for _dt, r in per_day[0]}
    for day_fires in per_day[1:]:
        common_ids &= {r.get("id") for _dt, r in day_fires}
    return [r for r in rows if isinstance(r, dict) and r.get("id") in common_ids]
