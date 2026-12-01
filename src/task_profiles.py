"""任务配置档案：一个任务可保存多份命名配置，随时切换（v147）。

存储布局：``configs/task_profiles/<任务类名>/<档案名>.json``
- 档案名即文件名（去掉 .json），由用户在 GUI 里起名；
- 每份档案只存任务的**用户配置键**（不含框架内部键），应用时逐键写回
  ``task.config[key] = value``——走框架 ``Config.__setitem__`` 的
  校验 + 自动落盘路径（ok/util/config.py:99），与 GUI 编辑行为完全一致；
- ``Config`` 没有从磁盘重载的方法且 UI/任务共享同一对象（框架审计结论），
  因此「应用档案」必须原地写回，绝不能 ``task.config = <新对象>``。
"""

import os
import re

from ok import Logger
from ok.util.file import read_json_file, write_json_file

logger = Logger.get_logger(__name__)

# 档案名允许的字符：中文/字母/数字/空格/_-()（防路径穿越，如 "..\\"）
_PROFILE_NAME_RE = re.compile(r'^[\w\-\(\) ]{1,40}$', re.UNICODE)


def valid_profile_name(name):
    return bool(name) and bool(_PROFILE_NAME_RE.match(name.strip())) and name.strip() not in ('.', '..')


def profiles_root(config_folder='configs'):
    return os.path.join(config_folder, 'task_profiles')


def task_profiles_dir(task_name, config_folder='configs'):
    return os.path.join(profiles_root(config_folder), task_name)


class ConfigProfiles:
    """一个任务的命名配置档案集合（纯数据层，无 GUI 依赖）。"""

    def __init__(self, task_name, config_folder='configs'):
        self.task_name = task_name
        self.config_folder = config_folder
        self.dir = task_profiles_dir(task_name, config_folder)

    def list(self):
        """返回全部档案名（按修改时间倒序，最近用过的在前）。"""
        if not os.path.isdir(self.dir):
            return []
        names = []
        for fn in os.listdir(self.dir):
            if fn.endswith('.json'):
                path = os.path.join(self.dir, fn)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    mtime = 0
                names.append((mtime, fn[:-5]))
        names.sort(reverse=True)
        return [n for _, n in names]

    def _path(self, name):
        return os.path.join(self.dir, f'{name}.json')

    def save(self, name, config, user_keys=None):
        """把当前配置存为一份档案。user_keys=None 时存全部键（含默认值）。"""
        if not valid_profile_name(name):
            raise ValueError(f'档案名不合法：{name!r}（允许中文/字母/数字/空格/_-()，≤40 字符）')
        data = {k: config.get(k) for k in (user_keys if user_keys is not None else config.keys())}
        os.makedirs(self.dir, exist_ok=True)
        write_json_file(self._path(name.strip()), data)
        logger.info(f'配置档案已保存：{self.task_name} / {name.strip()}（{len(data)} 项）')

    def load(self, name):
        """读取一份档案，返回 dict；文件不存在或损坏返回 None。"""
        name = name.strip()
        data = read_json_file(self._path(name)) if valid_profile_name(name) else None
        if data is None:
            logger.warning(f'配置档案读取失败：{self.task_name} / {name}')
        return data

    def delete(self, name):
        name = name.strip()
        path = self._path(name)
        if valid_profile_name(name) and os.path.exists(path):
            os.remove(path)
            logger.info(f'配置档案已删除：{self.task_name} / {name}')
            return True
        return False

    def rename(self, old, new):
        old, new = old.strip(), new.strip()
        if not (valid_profile_name(old) and valid_profile_name(new)):
            return False
        old_path, new_path = self._path(old), self._path(new)
        if not os.path.exists(old_path) or os.path.exists(new_path):
            return False
        os.rename(old_path, new_path)
        return True

    def apply(self, name, config, default_config=None):
        """把档案逐键写回 config（走 __setitem__ 校验+自动落盘）。

        返回 (applied_keys, skipped_keys)：档案里的未知键跳过（任务改版后
        旧档案兼容），值未变化的键由框架 ``__setitem__`` 自动去重不落盘。
        """
        data = self.load(name)
        if data is None:
            return [], []
        applied, skipped = [], []
        for key, value in data.items():
            if default_config is not None and key not in default_config:
                skipped.append(key)
                continue
            try:
                config[key] = value
                applied.append(key)
            except Exception as e:
                logger.warning(f'应用配置档案键失败：{self.task_name} / {key}: {e}')
                skipped.append(key)
        logger.info(f'配置档案已应用：{self.task_name} / {name.strip()}'
                    f'（生效 {len(applied)}，跳过 {len(skipped)}）')
        return applied, skipped
