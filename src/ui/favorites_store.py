"""任务收藏存取层：configs/task_favorites.json 的读/写/缓存与收藏语义判定。

纯数据层（无 Qt 控件依赖），由 favorite_patch.py（UI 接入）与测试共用；
文件按实例配置目录分放，多开 configs/instance_N 互不串扰。
"""
import os

from ok import Logger
from ok.util.file import read_json_file, write_json_file

logger = Logger.get_logger(__name__)

FAVORITE_KEY = 'favorite'
try:
    from src.tasks.VerifyTasks import VERIFY_GROUP   # 验证分组名与后端同源
except Exception:                                     # 框架环境未就绪时兜底
    VERIFY_GROUP = '验证'

_fav_cache = {'mtime': None, 'set': frozenset(), 'path': None}



def _favorites_path():
    """收藏文件按实例配置目录分放（多开 configs/instance_N 不串）。"""
    try:
        from ok.util.config import Config
        folder = Config.config_folder or 'configs'
    except Exception:
        folder = 'configs'
    return os.path.join(folder, 'task_favorites.json')


def load_favorites():
    """读取收藏集合（按文件 mtime 缓存——过滤每行都会调用，避免反复读磁盘）。"""
    path = _favorites_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    if (mtime, path) == (_fav_cache['mtime'], _fav_cache['path']):
        return _fav_cache['set']
    data = read_json_file(path) if mtime is not None else None
    _fav_cache['mtime'] = mtime
    _fav_cache['path'] = path
    _fav_cache['set'] = frozenset(data.get('favorites', [])) if isinstance(data, dict) else frozenset()
    return _fav_cache['set']


def save_favorites(favorites):
    path = _favorites_path()
    write_json_file(path, {'favorites': sorted(favorites)})
    try:
        _fav_cache['mtime'] = os.path.getmtime(path)   # 记录真实 mtime，后续读可命中缓存
    except OSError:
        _fav_cache['mtime'] = None
    _fav_cache['path'] = path
    _fav_cache['set'] = frozenset(favorites)


def is_favorite(task):
    return bool(task is not None and getattr(task, 'name', None) in load_favorites())


def toggle_favorite(task):
    if task is None:
        return False
    name = getattr(task, 'name', None)
    if not name:
        return False
    favorites = set(load_favorites())
    if name in favorites:
        favorites.discard(name)
        added = False
    else:
        favorites.add(name)
        added = True
    save_favorites(favorites)
    logger.info(f'任务收藏已{"添加" if added else "移除"}：{name}（共 {len(favorites)} 个）')
    return added


def _countable(task, favorites=None):
    """该任务是否参与收藏 tab / 置顶排序（验证任务只在「验证」tab，永不进收藏）。"""
    if getattr(task, 'group_name', None) == VERIFY_GROUP:
        return False
    if favorites is None:
        favorites = load_favorites()
    return getattr(task, 'name', None) in favorites
