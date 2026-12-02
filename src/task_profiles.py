"""任务配置档案：一个任务可保存多份命名配置，随时切换。

存储布局：``configs/task_profiles/<任务名>/<档案名>.json``
- 档案名即文件名（去掉 .json），由用户在 GUI 里起名；
- 每份档案只存任务的用户配置键，应用时逐键写回 ``task.config[key] = value``，
  走框架 ``Config.__setitem__`` 的校验与自动落盘路径，与 GUI 手动编辑一致；
- 框架 ``Config`` 不支持整体从磁盘重载，且 UI 与任务共享同一配置对象，
  因此应用档案必须原地逐键写回，不能整体替换 ``task.config``。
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
    """档案目录名 = 清洗后的任务显示名（统一在此清洗，调用方一律传原始显示名）。

    名字里可能有路径非法字符（个别验证项名带 `/`），清洗防止拼出多级目录；
    所有读写都经过这里，GUI/引擎/备份不会因各自清洗口径不同而互看不到。
    """
    safe = re.sub(r'[\\/:*?"<>|]', '_', str(task_name))
    return os.path.join(profiles_root(config_folder), safe)


class ConfigProfiles:
    """一个任务的命名配置档案集合（纯数据层，无 GUI 依赖）。

    ``task_key`` 优先用任务的显示名（self.name，与 configs/<name>.json 一致），
    传类名时调用方自行决定；两套 key 不能混用，否则档案会存到两个目录。
    """

    def __init__(self, task_key, config_folder='configs'):
        self.task_key = task_key
        self.config_folder = config_folder
        self.dir = task_profiles_dir(task_key, config_folder)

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
        logger.info(f'配置档案已保存：{self.task_key} / {name.strip()}（{len(data)} 项）')

    def load(self, name):
        """读取一份档案，返回 dict；文件不存在/损坏/不是 JSON 对象返回 None。"""
        name = name.strip()
        data = read_json_file(self._path(name)) if valid_profile_name(name) else None
        if data is not None and not isinstance(data, dict):
            logger.warning(f'配置档案内容不是 JSON 对象：{self.task_key} / {name}')
            data = None
        if data is None:
            logger.warning(f'配置档案读取失败：{self.task_key} / {name}')
        return data

    def delete(self, name):
        name = name.strip()
        path = self._path(name)
        if not (valid_profile_name(name) and os.path.exists(path)):
            return False
        try:
            os.remove(path)
        except OSError as e:
            logger.warning(f'配置档案删除失败：{self.task_key} / {name}: {e}')
            return False
        logger.info(f'配置档案已删除：{self.task_key} / {name}')
        return True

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
        旧档案兼容）；validator 拒绝的键框架 ``__setitem__`` 静默不写——
        所以写完要回读比对，真正生效才算 applied。
        """
        data = self.load(name)
        if data is None:
            return [], []
        # 迁移旧档案中的任务名键、列表项与字符串值，防止旧名或已移除任务名写回配置
        from src.globals import migrate_legacy_task_names
        data = migrate_legacy_task_names(data)
        applied, skipped = [], []
        for key, value in data.items():
            if default_config is not None and key not in default_config:
                skipped.append(key)
                continue
            dv = (default_config or {}).get(key)
            if value is None and dv is not None:
                skipped.append(key)
                continue
            # bool 是 int 的子类：开关字段（True/False）不能被旧档案里的 0/1/字符串绕过类型
            if isinstance(dv, bool) != isinstance(value, bool):
                skipped.append(key)
                continue
            try:
                config[key] = value
                if config.get(key) == value:
                    applied.append(key)
                else:
                    logger.warning(f'应用配置档案键被 validator 拒绝：{self.task_key} / {key}')
                    skipped.append(key)
            except Exception as e:
                logger.warning(f'应用配置档案键失败：{self.task_key} / {key}: {e}')
                skipped.append(key)
        logger.info(f'配置档案已应用：{self.task_key} / {name.strip()}'
                    f'（生效 {len(applied)}，跳过 {len(skipped)}）')
        return applied, skipped
