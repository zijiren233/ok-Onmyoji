import os

from PySide6.QtCore import QObject

from ok import Logger, get_path_relative_to_exe

logger = Logger.get_logger(__name__)

# ── 可编排任务注册表 ──
# TASK_MAP 驱动三处编排入口：一键多任务（TaskScheduler）、调度面板（ScheduleTab）、
# 后台调度（AutoScheduleRunner）。键名必须与任务的 self.name 完全一致，否则按名查表落空。
# 注意：并非所有 onetime 任务都收录于此——需要手动前置的任务（如斗技需先手动设置
# 上阵顺序）、工具型任务（重启游戏）有意排除；新增可编排任务在下方同时补 import 与表项。
from src.tasks.DailyTask import DailyTask
from src.tasks.ExplorationTask import ExplorationTask
from src.tasks.DelegationTask import DelegationTask
from src.tasks.SoulZonesTask import SoulZonesTask
from src.tasks.AreaBossTask import AreaBossTask
from src.tasks.RealmRaidTask import RealmRaidTask
from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
from src.tasks.GameEventsBattleTask import GameEventsBattleTask
from src.tasks.UtilizeTask import UtilizeTask
from src.tasks.OrchidsTask import OrchidsTask
from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
from src.tasks.GoldYoukaiTask import GoldYoukaiTask
from src.tasks.SecretTask import SecretTask
from src.tasks.UberBossTask import UberBossTask
from src.tasks.HuntTask import HuntTask
from src.tasks.GoryouRealmTask import GoryouRealmTask
from src.tasks.BondlingTask import BondlingTask

TASK_MAP = {
    "日常-签到": DailyTask,
    "日常-同心之兰": OrchidsTask,
    "日常-式神委派": DelegationTask,
    "日常-寄养": UtilizeTask,
    "日常-战斗-地域鬼王": AreaBossTask,
    "日常-战斗-个人、寮突破": RealmRaidTask,
    "日常-战斗-经验妖怪": ExperienceYoukaiTask,
    "日常-战斗-金币妖怪": GoldYoukaiTask,
    "日常-寮内-狩猎战": HuntTask,
    "战斗-魂土": SoulZonesTask,
    "战斗-困难二十八": ExplorationTask,
    "战斗-困28突破循环": ExploreRaidLoopTask,
    "战斗-御灵": GoryouRealmTask,
    "战斗-契灵之境": BondlingTask,
    "周常-秘闻竞速": SecretTask,
    "活动-战斗-当期爬塔": GameEventsBattleTask,
    "活动-战斗-超鬼王": UberBossTask,
}

ALL_TASK_NAMES = list(TASK_MAP.keys())

# 旧键兼容：用户已存的调度/一键多任务配置里引用过旧名「日常-战斗-个人突破」。
# 别名保证 TASK_MAP.get(name) 新旧两键都能解析到 RealmRaidTask；别名不进
# ALL_TASK_NAMES，调度下拉只显示规范键，落盘由 migrate_legacy_task_names 统一改写。
_LEGACY_TASK_NAME = "日常-战斗-个人突破"
_NEW_TASK_NAME = "日常-战斗-个人、寮突破"
# 已移除的任务名：迁移时从配置数据里剔除，避免调度面板残留无法执行的行
_REMOVED_TASK_NAMES = ("日常-逢魔之时",)
TASK_MAP.setdefault(_LEGACY_TASK_NAME, RealmRaidTask)


def migrate_legacy_task_names(value):
    """递归清理配置数据里的任务名：旧任务名改写为规范名、已移除的任务名剔除。

    返回新对象，不改传入值。TASK_MAP 别名只保证运行时可查；调度面板的行列表
    与保存文件都按 ALL_TASK_NAMES 物化，不迁移的话旧键行会在下一次保存时
    被静默丢掉，已移除任务的残留行则会因查表落空而无法执行。
    """
    if value in _REMOVED_TASK_NAMES:
        return None
    if value == _LEGACY_TASK_NAME:
        return _NEW_TASK_NAME
    if isinstance(value, dict):
        cleaned = {}
        for k, v in value.items():
            if k in _REMOVED_TASK_NAMES:
                continue
            # 新旧键共存时以新键为准，直接丢弃旧键避免覆盖新键值
            if k == _LEGACY_TASK_NAME and _NEW_TASK_NAME in value:
                continue
            nk = _NEW_TASK_NAME if k == _LEGACY_TASK_NAME else k
            cleaned[nk] = migrate_legacy_task_names(v)
        return cleaned
    if isinstance(value, list):
        # 迁移结果保序去重（兼顾不可哈希元素，并区分 bool 与 int）
        result = []
        seen = set()
        for v in value:
            migrated = migrate_legacy_task_names(v)
            if migrated is None:
                continue
            try:
                key = (type(migrated), migrated)
                if key in seen:
                    continue
                seen.add(key)
            except TypeError:
                if migrated in result:
                    continue
            result.append(migrated)
        return result
    return value


class Globals(QObject):

    def __init__(self, exit_event):
        super().__init__()
        self.logged_in = False       # 是否已进入游戏
        self.onetime_failed = False  # 手动任务运行失败（备用恢复标记，恢复任务当前未启用）
        self.schedule_failed = False # 调度触发的任务失败（备用恢复标记，恢复任务当前未启用）
        self.failed_task = ""        # 最近失败的任务名
        self.fail_count = {}         # {任务名: 连续失败次数}
        self.pending_tasks = []      # 待续跑的任务列表（备用，配合恢复任务使用）
        self.home_ui = 2             # 庭院皮肤：1=旧皮肤，2=新皮肤（默认）

        from src.state import StateManager
        from ok import Config as OkConfig
        state_path = os.path.join(
            getattr(OkConfig, "config_folder", "configs"), "daily_state.json"
        )
        self.state = StateManager(get_path_relative_to_exe(state_path))
