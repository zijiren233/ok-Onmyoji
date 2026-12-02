"""配置备份：任务级 / 全局级导出导入（configs 内容打包为单文件 JSON bundle）。

bundle 结构：
``{"version": 1, "app": "ok-Onmyoji", "kind": "task"|"global", "created": ...,
   "task": "任务名",                  # 仅 kind=task：包所属任务
   "task_names": {ClassName: 任务名},  # 类名 ↔ 显示名对照（可读性）
   "tasks": {ClassName: 用户配置dict},  # "_" 开头的运行时键不导出
   "profiles": {任务名: {档案名: dict}},
   "schedule": {...} | None,           # 仅 kind=global：调度方案（文件存在才带上）
   "batches": {...} | None}``

导入语义：
- 任务配置：文件级写回 ``configs/<ClassName>.json``；任务级导入若给了运行中实例，
  就地逐键应用（走框架 ``Config.__setitem__`` 校验+自动落盘，任务页立即生效）；
  全局导入只写盘，运行中的任务页需重启后显示新值（引擎每次触发都重新实例化，
  下次运行即用新配置）；
- 配置档案：合并导入——同名覆盖、其余保留；
- schedule/batches：整体替换（备份恢复语义）；源机器没有对应文件时 bundle 不带该键，
  导入不动本地数据；
- 导入完成后用 :func:`validate_schedule_dependencies` 扫描调度行/批次项的任务与档案
  引用，问题列表返回给调用方告知用户（不阻断恢复——引用缺失的行触发时会跳过并记失败）。
"""

import datetime
import os

from ok import Logger
from ok.util.config import Config
from ok.util.file import read_json_file, write_json_file

logger = Logger.get_logger(__name__)

BUNDLE_VERSION = 1


def _folder(config_folder=None):
    return config_folder or Config.config_folder or "configs"


def _task_config_path(cls_name, folder):
    return os.path.join(folder, f"{cls_name}.json")


def _read_user_config(path):
    """读任务配置文件并剥掉 "_" 开头的运行时键；缺失/损坏返回 {}。"""
    data = read_json_file(path)
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if not str(k).startswith("_")}


def _read_task_profiles(task_name, folder):
    """某任务的全部档案 {档案名: data}；目录不存在返回 {}。"""
    from src.task_profiles import ConfigProfiles
    profiles = ConfigProfiles(task_name, folder)
    out = {}
    for name in profiles.list():
        data = read_json_file(os.path.join(profiles.dir, f"{name}.json"))
        if isinstance(data, dict):
            out[name] = data
    return out


def build_task_bundle(task_name, config_folder=None):
    """任务级导出：该任务配置 + 全部档案；任务不在表里返回 None。"""
    from src.globals import TASK_MAP
    folder = _folder(config_folder)
    cls = TASK_MAP.get(task_name)
    if cls is None:
        return None
    return {
        "version": BUNDLE_VERSION,
        "app": "ok-Onmyoji",
        "kind": "task",
        "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "task": task_name,
        "task_names": {cls.__name__: task_name},
        "tasks": {cls.__name__: _read_user_config(_task_config_path(cls.__name__, folder))},
        "profiles": {task_name: _read_task_profiles(task_name, folder)},
        "schedule": None,
        "batches": None,
    }


def build_global_bundle(config_folder=None):
    """全局导出：全部任务配置 + 全部档案 + 调度方案 + 批次（对应文件不存在则不带该键）。"""
    from src import batch_model as bm
    from src import scheduler_model as sm
    from src.globals import TASK_MAP
    from src.task_profiles import profiles_root
    folder = _folder(config_folder)
    tasks, task_names = {}, {}
    for name, cls in TASK_MAP.items():
        cfg = _read_user_config(_task_config_path(cls.__name__, folder))
        if cfg:
            tasks[cls.__name__] = cfg
            task_names[cls.__name__] = name
    profiles = {}
    root = profiles_root(folder)
    if os.path.isdir(root):
        for task in os.listdir(root):
            subdir = os.path.join(root, task)
            if os.path.isdir(subdir):
                data = _read_task_profiles(task, folder)
                if data:
                    profiles[task] = data
    return {
        "version": BUNDLE_VERSION,
        "app": "ok-Onmyoji",
        "kind": "global",
        "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "task_names": task_names,
        "tasks": tasks,
        "profiles": profiles,
        "schedule": sm.load_schedule(use_cache=False) if os.path.exists(sm.schedule_file()) else None,
        "batches": bm.load_batches(use_cache=False) if os.path.exists(bm.batch_file()) else None,
    }


def read_bundle_file(path):
    """读备份文件；缺失/损坏/不是对象返回 None。"""
    data = read_json_file(path)
    return data if isinstance(data, dict) and data.get("app") == "ok-Onmyoji" else None


def write_bundle_file(path, bundle):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    import json
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=2)


def _apply_live(task, cfg):
    """把用户配置就地写进运行中任务实例（镜像 ConfigProfiles.apply 的键过滤口径）。"""
    default_config = getattr(task, "default_config", None) or {}
    applied = 0
    for key, value in cfg.items():
        if str(key).startswith("_") or key not in default_config:
            continue
        dv = default_config.get(key)
        if value is None and dv is not None:
            continue
        if isinstance(dv, bool) != isinstance(value, bool):
            continue
        try:
            task.config[key] = value
            applied += 1
        except Exception as e:
            logger.warning(f"就地应用配置键失败：{getattr(task, 'name', task)}/{key}: {e}")
    return applied


def _write_profiles(profiles, folder):
    """合并导入档案：同名覆盖、其余保留。返回写入份数。"""
    from src.task_profiles import task_profiles_dir, valid_profile_name
    count = 0
    for task_name, profs in (profiles or {}).items():
        if not isinstance(profs, dict):
            continue
        dir_path = task_profiles_dir(str(task_name), folder)
        os.makedirs(dir_path, exist_ok=True)
        for pname, data in profs.items():
            if valid_profile_name(str(pname)) and isinstance(data, dict):
                write_json_file(os.path.join(dir_path, f"{pname}.json"), data)
                count += 1
    return count


def import_bundle(bundle, config_folder=None, live_tasks=None):
    """导入 bundle 到 configs，返回 (summary_lines, problems)。

    live_tasks: {任务名: 运行中任务实例}——任务级导入传单任务实例做就地应用；
    全局导入只写盘（引擎下次触发即用新配置，任务页重启后显示新值）。
    """
    from src import batch_model as bm
    from src import scheduler_model as sm
    folder = _folder(config_folder)
    summary = []
    restored_tasks = 0
    for cls_name, cfg in (bundle.get("tasks") or {}).items():
        if isinstance(cfg, dict) and cfg and str(cls_name).strip():
            write_json_file(_task_config_path(str(cls_name), folder), cfg)
            restored_tasks += 1
    if restored_tasks:
        summary.append(f"恢复 {restored_tasks} 个任务配置")
    restored_profiles = _write_profiles(bundle.get("profiles"), folder)
    if restored_profiles:
        summary.append(f"恢复 {restored_profiles} 份配置档案")
    # 任务级就地应用（全局导入只写盘，实例配置等下次触发/重启生效）
    task_name = bundle.get("task")
    if task_name and isinstance(live_tasks, dict):
        inst = live_tasks.get(task_name)
        cfg = (bundle.get("tasks") or {}).get(
            next((c for c, n in (bundle.get("task_names") or {}).items() if n == task_name), ""), {})
        if inst is not None and isinstance(cfg, dict) and cfg:
            applied = _apply_live(inst, cfg)
            summary.append(f"已就地应用 {applied} 项到运行中的任务")
    if isinstance(bundle.get("schedule"), dict):
        sm.save_schedule(bundle["schedule"])
        plans = len(bundle["schedule"].get("plans", []))
        summary.append(f"恢复调度方案（{plans} 套）")
    if isinstance(bundle.get("batches"), dict):
        bm.save_batches(bundle["batches"])
        summary.append(f"恢复一键多任务批次（{len(bundle['batches'].get('batches', []))} 个）")
    problems = validate_schedule_dependencies(folder)
    return summary, problems


def import_task_bundle(bundle, task_name, task=None, config_folder=None):
    """任务级导入：只应用 bundle 里属于该任务的部分；返回 (summary_lines, problems)。"""
    folder = _folder(config_folder)
    if bundle.get("kind") != "task" or bundle.get("task") != task_name:
        return None, [f"备份文件不属于任务「{task_name}」"]
    summary = []
    cls_name = next((c for c, n in (bundle.get("task_names") or {}).items() if n == task_name), None)
    cfg = (bundle.get("tasks") or {}).get(cls_name or "", {})
    if isinstance(cfg, dict) and cfg:
        if task is not None:
            applied = _apply_live(task, cfg)          # Config.__setitem__ 自动落盘
            summary.append(f"已应用 {applied} 项配置")
        else:
            write_json_file(_task_config_path(cls_name, folder), cfg)
            summary.append("已写入任务配置文件")
    restored = _write_profiles({task_name: bundle.get("profiles", {}).get(task_name, {})}, folder)
    if restored:
        summary.append(f"导入 {restored} 份配置档案（同名覆盖）")
    problems = validate_schedule_dependencies(folder)
    return summary, problems


def validate_schedule_dependencies(config_folder=None):
    """扫描当前调度方案与批次项的依赖：任务必须在任务表、引用的档案必须存在。

    供导入后告知用户问题所在（档案被删/换机迁移后引用悬空）；返回问题列表，空 = 全部满足。
    """
    from src import batch_model as bm
    from src import scheduler_model as sm
    from src.globals import TASK_MAP
    from src.task_profiles import ConfigProfiles
    folder = _folder(config_folder)
    problems = []
    profiles_cache = {}

    def _has_profile(task, profile):
        names = profiles_cache.get(task)
        if names is None:
            names = profiles_cache[task] = ConfigProfiles(task, folder).list()
        return profile in names

    data = sm.load_schedule(use_cache=False)
    for plan in data.get("plans", []):
        for index, row in enumerate(plan.get("rows", []), start=1):
            task = str(row.get("task", "") or "").strip()
            profile = str(row.get("profile") or "").strip()
            label = f"方案「{plan.get('name', '')}」第{index}行 {task or '（空任务）'}"
            if task not in TASK_MAP:
                problems.append(f"{label}：任务不在任务表里（可能已改名或移除）")
            elif profile and not _has_profile(task, profile):
                problems.append(f"{label}：档案「{profile}」不存在（包内与本机都没有）")
    bdata = bm.load_batches(use_cache=False)
    for batch in bdata.get("batches", []):
        for index, item in enumerate(batch.get("items", []), start=1):
            task = str(item.get("task", "") or "").strip()
            profile = str(item.get("profile") or "").strip()
            label = f"批次「{batch.get('name', '')}」第{index}项 {task or '（空任务）'}"
            if task not in TASK_MAP:
                problems.append(f"{label}：任务不在任务表里（可能已改名或移除）")
            elif profile and not _has_profile(task, profile):
                problems.append(f"{label}：档案「{profile}」不存在（包内与本机都没有）")
    return problems
