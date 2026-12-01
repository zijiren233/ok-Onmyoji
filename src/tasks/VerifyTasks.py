"""验证任务族（v51 建立，v52 推广到整个项目）：把每个正式任务拆成可独立运行、可单独判定通过/失败的最小单元。

每个验证项都是一个普通的一次性任务：任务页里各自有启动按钮 / 日志 / 停止 / 配置，走的完全是
正式任务的代码路径（同一套方法，不是另一份实现）。全部声明 group_name="验证" → 任务页自动出现
「验证」分组过滤标签；命名「<emoji> 验证-<类别>-<功能>」。

  用法：把游戏停在任务描述要求的位置 → 任务页「验证」分组里点对应项的启动 → 看日志里的 ✓/✗。
  收藏：⭐「收藏夹」任务的配置里多选常用验证项（框架持久化），之后一键按顺序跑完出汇总表。
  全量：「全量自检」按固定顺序跑所有 SAFE 且 IN_ALL 的项——不消耗体力/突破券/勾玉/卡片，也不含
        纯等待类（采集器/停止响应）和会改变账号状态的步骤（重新挂结界卡/寄养）。
  截图：每项默认把「验证时刻」的画面存到 verify_shots/（重启不清空）；「📸 连续变化采集器」可在你
        手动操作时自动存图——需要素材时点一下即可，不必再手工截图。

架构
  VerifyMixin —— 与任意正式任务类混入：VerifyX(VerifyMixin, OwnerTask)。混入的 __init__ 先跑，
                 super().__init__() 链条跑完正式任务全部配置后，再覆盖 name/group/description。
  三张声明表（新增正式任务时只加一行；类名 = 配置文件名，必须稳定）：
    PAGE_ITEMS —— 调 OwnerTask.xxx_page() 导航 → 核对页标题文字（v55：只认 OCR，入口页签特征不算到达证据）
                  → 截图 → 回主页（结束时统一走 close_buff_after_task）
    STEP_ITEMS —— 调 OwnerTask 的某个步骤方法（可带前置页面）→ 核对返回 → 回主页
    ONCE_ITEMS —— 原样跑一遍 OwnerTask.run()（本次 AttackNumber=1、单人）→ 统一收尾与 ✓/✗
  手写项：循环任务相关、加成、摸鱼、主页入口、通用诊断（都依赖具体流程，无法表驱动）。
"""
import os
import random
import re
import sys
import time
from datetime import datetime

import cv2
import numpy as np

from ok import TaskDisabledException, communicate, get_path_relative_to_exe

from src.tasks.AreaBossTask import AreaBossTask
from src.tasks.AwakeTask import AwakeTask
from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.DailyTask import DailyTask
from src.tasks.DelegationTask import DelegationTask
from src.tasks.DuelTask import DuelTask
from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
from src.tasks.GoldYoukaiTask import GoldYoukaiTask
from src.tasks.GoryouRealmTask import GoryouRealmTask
from src.tasks.HeroTask import HeroTask
from src.tasks.HuntTask import HuntTask
from src.tasks.OrchidsTask import OrchidsTask
from src.tasks.SecretTask import SecretTask
from src.tasks.SoulZonesTask import SoulZonesTask
from src.tasks.UtilizeTask import UtilizeTask
from src.tasks.WantedQuestsTask import WantedQuestsTask

VERIFY_GROUP = "验证"
SHOT_FOLDER = "verify_shots"
# 声明表里用名字引用正式任务类；显式映射，缺了就在导入时报 KeyError（绝不静默少一项）
OWNERS = {c.__name__: c for c in (
    AreaBossTask, AwakeTask, BaseOmjTask, DailyTask, DelegationTask, DuelTask, ExperienceYoukaiTask,
    GoldYoukaiTask, GoryouRealmTask, HeroTask, HuntTask, OrchidsTask, SecretTask, SoulZonesTask,
    UtilizeTask, WantedQuestsTask)}
# 收藏夹/全量自检运行子项时，把这些配置从运行器同步给子项（在运行器里配一次即可）
SHARED_KEYS = ("Buff Enable", "Preset Enable", "Preset Team", "Team Name", "RealmRaid_Team",
               "RyouToppa_Team", "Lock Team Enable", "Humanize")
# 主页底栏一排入口特征：都不见了 = 已离开主页
HOME_BOTTOM = ['Home_Shikigami_Chronicles', 'Home_Team', 'Home_Friend', 'Home_Store', 'YinYang_Lodge',
               'Home_Collection', 'Home_Email']


class VerifyMixin:
    """验证任务混入（不继承任何任务类；方法 check/run/snapshot… 通过 MRO 叠在正式任务之上）。"""
    ICON, SECTION, TITLE, DESC = "🧪", "其它", "验证", ""
    SAFE = True      # 不消耗体力/突破券/勾玉/卡片。False → 必须有 ALERT（首次运行确认提示）
    IN_ALL = True    # 是否进「全量自检」。SAFE 之外的独立维度：纯等待类（采集器/停止响应）不进；
                     # 会改变账号状态但不动资源的步骤（如重新挂结界卡）也不进，只在你点名时跑
    ALERT = ""       # 非空 → 首次运行确认提示

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = f"{self.ICON} {VERIFY_GROUP}-{self.SECTION}-{self.TITLE}"
        self.group_name = VERIFY_GROUP
        self.description = self.DESC
        self.default_config.update({"到达后截图": True})
        self.config_description.update({
            "到达后截图": "把验证时刻的画面存到 verify_shots/ 目录（重启不清空），方便发给维护者分析"})
        if self.ALERT:
            self.add_first_run_alert(self.ALERT)
        self._results = []

    # ---------- 结果记录 ----------
    def check(self, item, cond, detail=""):
        cond = bool(cond)
        self._results.append((item, cond))
        self.log_info(f"{'✓' if cond else '✗'} {item}" + (f"：{detail}" if detail else ""))
        return cond

    @property
    def passed(self):
        return bool(self._results) and all(ok for _, ok in self._results)

    def run(self):
        self._humanize_reset()
        self._results = []
        ok = False
        try:
            ok = bool(self.verify())
        except TaskDisabledException:
            self.log_info("验证被手动停止")
            raise
        except Exception as e:
            self.log_error(f"验证异常: {type(e).__name__}: {e}")
        failed = [item for item, ok_ in self._results if not ok_]
        summary = f"【{'通过' if ok else '失败'}】{self.TITLE}：{len(self._results) - len(failed)}/{len(self._results)} 项通过"
        if failed:
            summary += "；未通过: " + "、".join(failed)
        self.log_info(summary, notify=not getattr(self, "_quiet", False))
        return ok

    def verify(self):
        raise NotImplementedError

    def _run_owner(self):
        """原样跑一遍正式任务的 run()（本次运行 AttackNumber=1、单人），不写回配置文件。
        这里的 super() 是 MRO 中排在混入类后面的那个正式任务。"""
        for k, v in (("AttackNumber", 1), ("UserStatus", "单人")):
            if k in self.config:
                dict.__setitem__(self.config, k, v)
        ret = super().run()
        self.check("正式任务 run() 正常返回", ret is not False, f"返回 {ret!r}")
        return ret

    # ---------- 截图 / 识别辅助 ----------
    @staticmethod
    def shot_folder():
        """<应用目录>/verify_shots（与框架同基准：sys.argv[0] 即 main.py 所在目录 = working）。
        不用 get_path_relative_to_exe：它在路径不存在时回退到当前工作目录，首次创建前落点不确定。"""
        base = os.path.dirname(os.path.abspath(sys.argv[0])) or os.getcwd()
        folder = os.path.join(base, SHOT_FOLDER)
        os.makedirs(folder, exist_ok=True)
        return folder

    def snapshot(self, label=""):
        """把当前画面存到 verify_shots/（配置「到达后截图」可关）。返回路径或 None。"""
        if not self.config.get("到达后截图", True):
            return None
        frame = self.next_frame()
        if frame is None:
            self.log_warning("截图失败：取不到画面")
            return None
        return self.save_frame(frame, label or self.TITLE)

    def save_frame(self, frame, label):
        stem = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{label}")
        folder = self.shot_folder()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{datetime.now():%m%d_%H%M%S}_{stem}.png")
        cv2.imencode(".png", frame)[1].tofile(path)
        self.log_info(f"📸 已保存截图: {path}")
        return path

    def report_ocr(self, limit=30):
        boxes = self.ocr(threshold=0.6) or []
        self.log_info(f"  当前画面 OCR({len(boxes)} 框): {[b.name for b in boxes][:limit]}")
        return boxes

    def arrived(self, features=(), ocr=None, box=(0, 0, 1, 0.35)):
        """到达判据。给了 OCR 正则就**只认文字**：页面表里的特征（Exploration_Awake 等）是探索大地图
        底部的入口页签，子页面没打开时也照样可见，不能当到达证据（v55：此前"特征或文字任一命中即
        通过"，页面根本没打开也报 ✓）。没给正则才退回特征匹配。命中情况写进日志。"""
        hits = [f for f in features if self.find_one(f, threshold=0.7)]
        text = None
        if ocr:
            text = self.wait_ocr(match=re.compile(ocr), box=self.box_of_screen(*box), time_out=3,
                                 raise_if_not_found=False)
        self.log_info(f"  到达判据: 特征命中 {hits or '无'}；文字「{ocr or '-'}」→ "
                     f"{[b.name for b in text] if text else '无'}")
        return bool(text) if ocr else bool(hits)

    def back_home_checked(self, why="收尾"):
        if not self._home_visible():
            self.Back_Home()
        return self.check(f"{why}回到主页", self._home_visible())


# ═══════════════════ 声明表：页面导航 ═══════════════════
# (类名, 正式任务类, 页面方法, 标题, 到达特征列表, 到达 OCR 正则, OCR 框, 说明)
PAGE_ITEMS = [
    ("VerifyPageAwake", "AwakeTask", "awake_page", "觉醒材料页", ["Exploration_Awake"], "觉醒|之塔",
     (0, 0, 1, 0.35), "主页→探索→觉醒材料：核对觉醒入口与页标题。"),
    ("VerifyPageGoryou", "GoryouRealmTask", "GoryouRealm_page", "御灵页", ["Exploration_GoryouRealm"], "御灵|之境",
     (0, 0, 1, 0.35), "主页→探索→御灵（按配置 GoryouRealm）：核对入口与页标题。"),
    ("VerifyPageHero", "HeroTask", "hero_page", "英杰试炼页", ["Exploration_Hero"], "英杰|试炼",
     (0, 0, 1, 0.35), "主页→探索→英杰试炼：核对入口与页标题。"),
    ("VerifyPageSecret", "SecretTask", "secret_page", "秘闻副本页", ["Exploration_Secret"], "秘闻|副本",
     (0, 0, 1, 0.35), "主页→探索→秘闻副本：核对入口与页标题。"),
    ("VerifyPageSoulZones", "SoulZonesTask", "SoulZones_page", "御魂副本页", ["Exploration_Soul"], "御魂",
     (0, 0, 1, 0.35), "主页→探索→御魂（按配置 Soul Zones）：核对入口与页标题。"),
    ("VerifyPageYoukai", "GoldYoukaiTask", "goldyoukai_page", "妖气探索页", [], "妖气|探索",
     (0.05, 0, 0.25, 0.12), "主页→探索→妖气探索（金币/经验妖怪共用入口）：核对左上角页标题。"),
    ("VerifyPageAreaBoss", "AreaBossTask", "AreaBoss_page", "地域鬼王页", ["Exploration_AreaBoss"], "地域|鬼王",
     (0, 0, 1, 0.35), "主页→探索→地域鬼王：核对入口与页标题。"),
    ("VerifyPageWanted", "WantedQuestsTask", "wanted_page", "悬赏封印页", ["WantedQuests_Feature"], None,
     (0, 0, 1, 0.35), "主页→悬赏封印：核对页面特征。"),
    ("VerifyPageDuel", "DuelTask", "duel_page", "斗技页", ["Duel"], "斗技",
     (0, 0, 0.25, 0.25), "主页→町中→斗技：核对左上角「斗技」。"),
    ("VerifyPageHunt", "HuntTask", "hunt_page", "狩猎战页", [], "狩猎",
     (0.04, 0, 0.3, 0.14), "主页→阴阳寮→狩猎战：核对左上角「狩猎」。"),
    ("VerifyPageDelegation", "DelegationTask", "Delegation_page", "式神委派页", ["Exploration_Delegation"], "委派",
     (0, 0, 1, 0.35), "主页→探索→式神委派：核对入口与页标题。"),
    ("VerifyPageKekkai", "UtilizeTask", "Utilize_page", "结界卡（寄养）页", ["Utilize_Kekkai"], "结界",
     (0.4, 0, 0.7, 0.2), "主页→阴阳寮→结界卡：核对入口与「结界」标题。"),
]

# ═══════════════════ 声明表：步骤 ═══════════════════
# (类名, 正式任务类, 前置方法列表, 步骤方法, 标题, SAFE, 首次提示, 说明, 进全量自检)
STEP_ITEMS = [
    ("VerifyStepDailySign", "DailyTask", [], "Sign", "签到", True, "",
     "主页→签到入口→一键完成→回主页。每日一次，重复运行无副作用。", True),
    ("VerifyStepDailyGift", "DailyTask", [], "Gift_Shop_Sign", "礼包屋签到", True, "",
     "主页→商店→礼包→每日礼包→回主页。每日一次。", True),
    ("VerifyStepKekkaiCollect", "UtilizeTask", ["Utilize_page"], "KekkaiActivation", "结界卡：收取并重新挂卡", True, "",
     "进结界卡页→收取奖励→重新挂卡。会改变当前挂着的卡。", False),
    ("VerifyStepKekkaiPlace", "UtilizeTask", ["Utilize_page"], "KekkaiUtilize", "结界卡：寄养放置", True, "",
     "进结界卡页→按配置搜索并放置寄养。会改变当前寄养状态。", False),
    ("VerifyStepDelegationFinish", "DelegationTask", ["Delegation_page"], "Finish_delegation", "式神委派：收取已完成", True, "",
     "进委派页→收取已完成的委派。", True),
    ("VerifyStepDelegationPost", "DelegationTask", ["Delegation_page"], "Delegation_selet", "式神委派：发布委派", False,
     "此项会实际发布一条式神委派（消耗对应物品/卡片），确认继续？",
     "进委派页→按配置发布新委派。消耗物品。", False),
    ("VerifyStepOrchids", "OrchidsTask", [], "Orchids", "赠送同心之兰", False,
     "此项会实际赠送同心之兰（消耗 30 勾玉），确认继续？",
     "主页→好友→最近→配置的 Friend 1→赠兰。需先配置 Friend 1。", False),
]

# ═══════════════════ 声明表：完整跑一次（战斗类）═══════════════════
# (类名, 正式任务类, 标题, 说明)
ONCE_ITEMS = [
    ("VerifyOnceAwake", "AwakeTask", "觉醒材料打一场", "按正式「觉醒材料」任务单人模式打 1 场（AttackNumber=1）。消耗体力。"),
    ("VerifyOnceGoryou", "GoryouRealmTask", "御灵打一场", "按正式「御灵」任务单人模式打 1 场。消耗体力。"),
    ("VerifyOnceHero", "HeroTask", "英杰试炼打一场", "按正式「英杰试炼」任务单人模式打 1 场。消耗体力。"),
    # v55 更正：SecretTask.run 不看 AttackNumber，secret_battle 逐个打「未通关」章节直到打完（最多 10 场）
    ("VerifyOnceSecret", "SecretTask", "秘闻副本：跑一遍未通关章节",
     "按正式「秘闻副本」任务跑一遍：正式任务不看 AttackNumber，会逐个打未通关章节直到打完（最多 10 场），消耗体力较多。"),
    ("VerifyOnceSoulZones", "SoulZonesTask", "御魂副本打一场", "按正式「御魂」任务单人模式打 1 场。消耗体力。"),
    ("VerifyOnceGold", "GoldYoukaiTask", "金币妖怪打一场", "按正式「金币妖怪」任务单人模式打 1 场。消耗体力/挑战券。"),
    ("VerifyOnceExp", "ExperienceYoukaiTask", "经验妖怪打一场", "按正式「经验妖怪」任务单人模式打 1 场。消耗体力/挑战券。"),
    ("VerifyOnceDuel", "DuelTask", "斗技打一场", "按正式「斗技」任务打 1 场（AttackNumber=1）。消耗斗技券。"),
    ("VerifyOnceHunt", "HuntTask", "狩猎战打一轮", "按正式「狩猎战」任务跑一轮。"),
    ("VerifyOnceAreaBoss", "AreaBossTask", "地域鬼王打一只", "按正式「地域鬼王」任务打 1 只（AttackNumber=1）。消耗体力。"),
]

# ═══════════════════ 声明表：主页各入口 ═══════════════════
# (类名, 入口特征, 标题)
HOME_ITEMS = [
    ("VerifyHomeShikigami", "Home_Shikigami_Chronicles", "式神录"),
    ("VerifyHomeLodge", "YinYang_Lodge", "阴阳寮"),
    ("VerifyHomeFriend", "Home_Friend", "好友"),
    ("VerifyHomeTeam", "Home_Team", "组队"),
    ("VerifyHomeStore", "Home_Store", "商店"),
    ("VerifyHomeEmail", "Home_Email", "邮件"),
    ("VerifyHomeCollection", "Home_Collection", "图鉴"),
]


def _page_verify(item):
    cls_name, owner, method, title, features, ocr, box, desc = item

    def verify(self):
        self.in_home_and_back()
        try:
            ret = getattr(self, method)()
            self.check(f"{method}() 执行", ret is not False, f"返回 {ret!r}")
            self.check("到达页面（页标题文字可见）", self.arrived(features, ocr, box))
            self.report_ocr()
            self.snapshot()
        finally:
            # v55: 觉醒/英杰/御魂/御灵/金币妖怪的页面方法内部走 Exploration_page(open_buff=True)，
            # 会把配置里的限时加成打开；此前只 Back_Home 不关——批量运行/收藏把 Buff Enable 复制给
            # 每个子项后，第一个这类项就把加成全开了，之后无人关，白烧时长。委派/结界卡不是战斗任务，没有该方法
            closer = getattr(self, "close_buff_after_task", None)
            if closer is not None:
                closer()
        self.back_home_checked()
        return self.passed
    return cls_name, owner, title, desc, verify, True, "", True


def _step_verify(item):
    cls_name, owner, pre, method, title, safe, alert, desc, in_all = item

    def verify(self):
        self.in_home_and_back()
        for m in pre:
            # v55: 前置页面没进去就别在错误画面上执行步骤（收取/发布委派开头是无条件滑动）
            if getattr(self, m)() is False:
                return self.check(f"前置页面 {m}() 失败，跳过步骤", False)
        ret = getattr(self, method)()
        self.check(f"{method}() 执行", ret is not False, f"返回 {ret!r}")
        self.snapshot()
        self.back_home_checked()
        return self.passed
    return cls_name, owner, title, desc, verify, safe, alert, in_all


def _once_verify(item):
    cls_name, owner, title, desc = item

    def verify(self):
        self.in_home_and_back()
        ret = self._run_owner()
        self.back_home_checked()
        return ret is not False and self.passed
    return cls_name, owner, title, desc, verify, False, f"此项会实际运行「{title}」（消耗资源），确认继续？", False


def _home_verify(item):
    cls_name, feature, title = item

    def verify(self):
        self.in_home_and_back()
        self.check(f"点中主页「{title}」入口", self.wait_click_feature(
            feature, threshold=0.7, box=self.B(feature), raise_if_not_found=False, time_out=6, after_sleep=1))
        self.sleep(1.5)
        still_home = self.find_feature(HOME_BOTTOM, threshold=0.75, box=self.B('bottom'))
        self.check(f"离开主页进入了「{title}」", not still_home, "底栏入口仍全部可见，可能没点中")
        self.report_ocr()
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed
    return cls_name, "BaseOmjTask", title, f"从主页点「{title}」入口，确认离开主页并记录页面内容，再回主页。", verify, True, "", True


def _build(spec, section, icon):
    cls_name, owner_name, title, desc, verify, safe, alert, in_all = spec
    owner = OWNERS[owner_name]
    return type(cls_name, (VerifyMixin, owner), {
        "ICON": icon, "SECTION": section, "TITLE": title, "DESC": desc, "SAFE": safe, "ALERT": alert,
        "IN_ALL": safe and in_all, "verify": verify, "__module__": __name__})


# ═══════════════════ 手写项：循环任务基类 ═══════════════════
class VerifyTask(VerifyMixin, ExploreRaidLoopTask):
    """循环任务相关验证的基类：同时拥有探索侧与突破侧的全部成品方法与配置项。"""
    ICON, SECTION, TITLE = "🔁", "循环片段", "循环任务"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Loop Minutes": 10})   # 验证默认 10 分钟（循环任务默认 60）

    # ---------- 加成读态（验证专用，不改任何开关）----------
    def _read_buffs(self):
        """在探索大地图上打开加成面板读各加成开关状态后关面板。
        返回 {加成名: True/False/None/('row_not_found')}；面板打不开 → None。"""
        selected = self.config.get("Buff Enable", [])
        rows = self._open_buff_panel(selected)
        if rows is None:
            return None
        states = {}
        for name in selected:
            match = next((r for r in rows if name in r.name), None)
            states[name] = self._buff_state(match)[0] if match is not None else "row_not_found"
        if rows:
            self.snapshot("加成面板")
            self.click_relative(0.32, 0.07)  # 只关面板，不动任何开关
            self.sleep(1)
        return states

    def _check_buffs(self, label, expected):
        """从主页进探索大地图核对所有已配置加成是否处于 expected 状态，然后回主页。"""
        if not self.click_explore_entrance(time_out=6):
            return self.check(f"{label}：进入探索大地图", False)
        states = self._read_buffs()
        ok = states is not None and bool(states) and all(v is expected for v in states.values())
        self.check(f"{label}：全部加成{'已开启' if expected else '已关闭'}", ok, str(states))
        self.Back_Home()
        return ok

    def _need_buffs(self):
        selected = self.config.get("Buff Enable", [])
        self.check("已配置至少一个加成（任务配置里的 Buff Enable）", bool(selected),
                   "" if selected else "请先在本任务配置里勾选要验证的加成")
        return bool(selected)


# ═══════════════════ 🧭 导航（探索/突破/循环）═══════════════════
class VerifyBackHome(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "回主页（从当前位置）"
    DESC = "先手动切到任意页面（章节场景/突破页/式神录/弹窗…）再运行。走与正式任务完全相同的 Back_Home 恢复流程。"

    def verify(self):
        self.log_info(f"运行前主页探测: {self._home_visible()}")
        self.check("Back_Home 返回成功", self.Back_Home())
        self.check("轻量主页探测通过", self._home_visible())
        self.check("In_Home 完整探测通过（底栏可用）", self.In_Home())
        return self.passed


class VerifyEnterExplore(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进探索大地图（从主页）"
    DESC = "从主页点探索入口（含狐栖归处/经典庭院双皮肤兜底），核对底栏页签、加成灯笼与右上角突破券。"

    def verify(self):
        self.in_home_and_back()
        self.check("点中探索入口", self.click_explore_entrance(time_out=6))
        self.check("探索页底栏页签可见", self.find_feature(
            ["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"], threshold=0.75, box=self.B('bottom')))
        self.check("加成灯笼 Open_Buff 可见", self.find_one(
            'Open_Buff', threshold=0.8, box=self.box_of_screen(0.15, 0.01, 0.47, 0.14)))
        t = self._tickets_ocr_now()
        self.log_info(f"探索大地图右上角突破券: {t if t is not None else '不可见'}")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyChapterDetail(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28详情页并读票（从主页）"
    DESC = "主页→探索大地图→点「第二十八章」停在详情页：核对右下角「探索」按钮与右上角突破券 x/30。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入探索大地图", self.into_explore()):
            return False
        hit = self.ocr_and_click(['二十八'], 1, box=self.box_of_screen(0.82, 0.62, 0.92, 0.68))
        self.check("OCR 点中「第二十八章」", hit, str(hit))
        self.check("详情页右下角「探索」按钮", self.wait_ocr(
            match=re.compile("探索"), time_out=6, box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
            raise_if_not_found=False))
        t = self._tickets_ocr_now()
        self.check("右上角突破券 x/30 可读", t is not None, f"读到 {t}")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyEnterScene(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28章节场景再退出（从主页）"
    DESC = "主页→探索→详情页→点右下角「探索」进章节场景，核对左下角「轮换」，再走退出确认弹窗回主页。"

    def verify(self):
        self.in_home_and_back()
        # ⚠️ Exploration_page 结束在章节详情页（「困难」只是难度页签）；进场景=点右下角「探索」（v55 更正）
        if not self.check("进入困28章节详情页", self.Exploration_page(open_buff=False)):
            return False
        if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
            return False
        self.check("左下角「轮换」可见", self.wait_ocr(
            match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
            raise_if_not_found=False))
        self.snapshot()
        self.Back_Home()
        self.back_home_checked("退出场景后")
        return self.passed


class VerifyRaidPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进个人突破页并读票（从主页）"
    DESC = "主页→探索→结界突破：核对突破页特征、右上角票数与「已破」角标数量，然后回主页。"

    def verify(self):
        self.in_home_and_back()
        self.check("进入突破页", self.RealmRaid_page())
        self.check("RealmRaid_Feature 模板", self.find_one(
            'RealmRaid_Feature', threshold=0.7, box=self.box_of_screen(0.40, 0, 0.65, 0.25)))
        self.log_info(f"  突破页右上角票数区域 OCR: {[b.name for b in (self.wait_ocr(
            threshold=0.8, box=self.box_of_screen(0.89, 0.02, 0.95, 0.1), time_out=3, raise_if_not_found=False) or [])]}")
        broken = self.find_feature('Real_Raid_Finish', threshold=0.7, box=self.box_of_screen(0.32, 0.18, 0.87, 0.92))
        self.check("「已破」角标可识别（0~9 个均正常）", True, f"当前 {len(broken)} 个已破")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyRyouPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进寮突破页（从主页）"
    DESC = "主页→探索→结界突破→右侧切到寮突破：核对寮页「阵容」文字与阵容锁模板，截图后回主页。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        lock_box = self.box_of_screen(0.12, 0.78, 0.30, 0.95)
        self.check("寮页左下角「阵容」文字", self.wait_ocr(
            match=re.compile("阵容"), box=lock_box, time_out=6, raise_if_not_found=False))
        # v55: 成对模板判定（已锁=蓝菱形闭合挂锁 / 未锁=深色菱形敞开挂锁，阈值 0.8，真实截图同状态 1.00）
        state, box = self._ryou_lock_state()
        self.log_info(f"  阵容锁状态: {state}" + (f"（置信度 {box.confidence:.2f}）" if box else "（两种图标都没到 0.8）"))
        self.check("阵容锁图标可识别（已锁或未锁）", state is not None, f"state={state}")
        self.report_ocr()
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifySwitchPreset(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "式神录预设换队（从主页）"
    DESC = "按本任务配置的 Preset Team / Team Name 进式神录换预设队伍，核对换队成功并回到主页。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # v77: 循环任务已 pop 掉 Preset Team（探索困28不换队）；本项验证的是其它战斗任务
        # 仍在用的通用式神录换队流程，把键在本项配置里加回
        self.default_config.setdefault("Preset Team", "1,1")
        self.config_description.setdefault(
            "Preset Team", "预设队伍编号，格式：组,队（如 1,1）；留空则按 Team Name 名字搜索")

    def verify(self):
        self.in_home_and_back()
        preset = self._resolve_preset(self.config["Preset Team"])
        if not self.check("预设配置可解析（Preset Team 或 Team Name）", preset is not None, str(preset)):
            return False
        self.check("式神录换队成功", self.switch_preset_team(preset))
        self.back_home_checked("换队后")
        return self.passed


class VerifyRaidPreset(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "突破页队伍预设换队（不打）"
    DESC = ("主页→探索→结界突破：在个人页右下角「队伍预设」面板里按名字（RealmRaid_Team 留空则 Team Name）选队并出战，"
            "切到阴阳寮页签后按 RyouToppa_Team 再做一遍，然后回主页。只换队不打，会改变突破的锁定阵容。"
            "面板打开后、点中卡片后会自动截图留档。只覆盖名字模式（编号模式仍走式神录）。")

    def verify(self):
        self.in_home_and_back()
        spec = self._resolve_preset(self.config["RealmRaid_Team"])
        ryou = self._resolve_preset(self.config["RyouToppa_Team"])
        if not self.check("队伍配置可解析（RealmRaid_Team / RyouToppa_Team 留空时用 Team Name）",
                          spec is not None and ryou is not None, f"个人={spec} 寮={ryou}"):
            return False
        if not self.check("名字模式（本验证项只覆盖按名字选队；编号模式见「式神录预设换队」）",
                          spec[0] == 'name' and ryou[0] == 'name', f"个人={spec} 寮={ryou}"):
            return False
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.snapshot("突破页-个人")
        self.check(f"个人页：在「队伍预设」里选中「{spec[1]}」并出战", self.switch_team_by_page_preset(spec[1]))
        self.click_relative(0.95, 0.6)
        self.sleep(0.8)
        self.snapshot("突破页-阴阳寮")
        self.check(f"寮页：在「队伍预设」里选中「{ryou[1]}」并出战", self.switch_team_by_page_preset(ryou[1]))
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        return self.passed


# ═══════════════════ 👁 识别（只看不点）═══════════════════
class VerifyHomeProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "主页模板与皮肤识别（只看不点）"
    DESC = "停在主页运行。逐个报告主页相关模板的匹配度，以及皮肤判定 home_ui（1=经典庭院 2=狐栖归处）。"

    def verify(self):
        # v55: 主判据=狐皮左上静态装饰 Fox_Home_Feature（主页 0.97~0.98/非主页 ≤0.70，阈值 0.85）；
        # 探索灯笼 Fox_Home_Explore 是飘动动画，主页也只有 0.52~0.79，仅作后备
        for f in ("Fox_Home_Feature", "Fox_Home_Explore", "Home_Town", "Home_Explore", "Home_Shikigami_Chronicles",
                  "Home_Team", "Home_Friend", "Home_Email", "Home_Collection", "YinYang_Lodge", "Home_Store"):
            box = self.find_one(f, threshold=0.3)
            self.log_info(f"  {f:28} {'匹配 %.2f' % box.confidence if box else '无'}")
        hits = self._find_home_features()
        self.log_info(f"  合并探测 _find_home_features: {[(b.name, round(b.confidence, 2)) for b in hits]}")
        self.check("轻量主页探测通过", self._home_visible())
        self.check("In_Home 完整探测通过", self.In_Home(), f"home_ui={self.home_ui}")
        return self.passed


class VerifySceneProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "困28场景元素识别（只看不点）"
    DESC = "进章节场景后只做识别：自动轮换状态、宝箱、普通怪/Boss 入口模板各自命中情况，然后退出。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入困28章节详情页", self.Exploration_page(open_buff=False)):
            return False
        if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):  # v55: 此前停在详情页找「轮换」
            return False
        if not self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
                raise_if_not_found=False)):
            self.Back_Home()
            return False
        white = self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                               box=self.box_of_screen(0.09, 0.92, 0.11, 0.95))
        self.log_info(f"  自动轮换按钮白度={white:.2f}（Alone_battle 判定阈值 0.2，>0.2 视为已开启）")
        chest = self.wait_ocr(match=re.compile("宝箱"), box=self.box_of_screen(0.0, 0.60, 0.30, 1.0),
                              time_out=1, raise_if_not_found=False)
        self.log_info(f"  探索宝箱入口: {'可见 ' + str([b.name for b in chest]) if chest else '无'}")
        hits = self.find_feature(["Exploration_Final_Battle", "Exploration_Battle"], threshold=0.5,
                                 box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        for b in hits[:8]:
            self.log_info(f"  入口模板 {b.name}: 置信度 {b.confidence:.2f} @ ({b.x},{b.y})")
        self.check("找到至少一个怪物/Boss 入口（阈值 0.7）", any(b.confidence >= 0.7 for b in hits),
                   f"共 {len(hits)} 个候选")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked("退出场景后")
        return self.passed


# ═══════════════════ ⚡ 加成 ═══════════════════
class VerifyBuffState(VerifyTask):
    ICON, SECTION, TITLE = "⚡", "加成", "加成面板状态（只看不改）"
    DESC = "从主页进探索大地图打开加成面板，逐项报告黄牌/红牌比例与开关判定并截图，然后关面板回主页。不点任何开关。"

    def verify(self):
        self.in_home_and_back()
        if not self._need_buffs():
            return False
        if not self.check("进入探索大地图", self.click_explore_entrance(time_out=6)):
            return False
        rows = self._open_buff_panel(self.config["Buff Enable"])
        if not self.check("打开加成面板并识别到加成行", rows, "" if rows is None else f"{len(rows)} 行"):
            self.Back_Home()
            return False
        self.snapshot("加成面板")
        for name in self.config["Buff Enable"]:
            match = next((r for r in rows if name in r.name), None)
            if not self.check(f"面板里有「{name}」", match is not None):
                continue
            state, yellow, red, _, _ = self._buff_state(match)
            self.log_info(f"  「{name}」黄牌比例={yellow:.2f} 红牌比例={red:.2f} → "
                          f"{'开启中' if state is True else ('未开启' if state is False else '无法识别')}")
        self.click_relative(0.32, 0.07)
        self.sleep(1)
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyBuffOpen(VerifyTask):
    ICON, SECTION, TITLE = "⚡", "加成", "开启加成（从主页）"
    DESC = "进探索大地图打开配置里勾选的加成，再重读面板核对确实全部开启。会实际开启限时加成。"

    def verify(self):
        self.in_home_and_back()
        if not self._need_buffs() or not self.check("进入探索大地图", self.click_explore_entrance(time_out=6)):
            return False
        self.check("open_buff 执行完成", self.open_buff(self.config["Buff Enable"]))
        self.Back_Home()
        self._check_buffs("开启后复查", True)
        return self.passed


class _VerifyBuffCloseBase(VerifyTask):
    def _close_and_check(self):
        if not self._need_buffs():
            return False
        self.close_buff_after_task()
        self._check_buffs("关闭后复查", False)
        return self.passed


class VerifyBuffClose(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "关闭加成（从主页）"
    DESC = "与正式任务收尾完全相同的 close_buff_after_task 流程，之后重读面板核对确实全部关闭。"

    def verify(self):
        self.in_home_and_back()
        return self._close_and_check()


class VerifyBuffCloseHere(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "关闭加成（从当前位置，不先回主页）"
    DESC = ("先手动切到任意位置再运行（章节场景 / 突破页 / 式神录 / 加成面板开着 / 探索大地图…）："
            "验证 close_buff_after_task 自带的 Back_Home 能否从那里恢复并把加成关掉。")
    IN_ALL = False    # v55: 全量自检里它紧跟「关闭加成（从主页）」执行，此刻必在主页，纯属重复；需手动切到非主页后单独跑

    def verify(self):
        self.log_info("运行前主页探测: %s（False 是预期的：本项专门验证从非主页恢复）" % self._home_visible())
        return self._close_and_check()


class VerifyBuffToggle(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "加成开启→关闭往返"
    DESC = "循环 N 轮：开加成→复查全部开启→关加成→复查全部关闭。默认 2 轮，用来压测开关判定是否稳定。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"往返次数": 2})
        self.config_description.update({"往返次数": "开启→关闭 往返几轮"})

    def verify(self):
        if not self._need_buffs():
            return False
        rounds = max(1, int(self.config.get("往返次数", "2") or 2))
        for i in range(rounds):
            self.in_home_and_back()
            if not self.check(f"第{i + 1}轮：进入探索大地图", self.click_explore_entrance(time_out=6)):
                return False
            self.open_buff(self.config["Buff Enable"])
            self.Back_Home()
            self._check_buffs(f"第{i + 1}轮开启后", True)
            self.close_buff_after_task()
            self._check_buffs(f"第{i + 1}轮关闭后", False)
        return self.passed


# ═══════════════════ 🐟 摸鱼 ═══════════════════
class _VerifyIdleBase(VerifyTask):
    ACTION = ""
    CHAT_OK = ("ok", "closed_by_collapse")

    def verify(self):
        self.in_home_and_back()
        t0 = time.time()
        action, status = self.idle_humanize(force=self.ACTION or True)
        self.check("动作被执行", action is not None, f"action={action} status={status}")
        if action == "chat":
            self.check("聊天面板打开并成功关闭", status in self.CHAT_OK,
                       {"not_opened": "点了气泡但没识别到频道标签列——气泡坐标 (0.943,0.045) 需校准，看 verify_shots/ 里的截图",
                        "left_open": "气泡和「◀」都没关上面板——看 verify_shots/ 里的截图"}.get(status, status))
            self.check("收尾后面板确实是关着的", not self.chat_panel_open(1.0))
        elif action == "shikigami":
            self.check("式神录进入后返回", status == "entered", status)
        self.back_home_checked("动作后")
        self.log_info(f"耗时 {time.time() - t0:.1f} 秒")
        return self.passed


class VerifyIdleChat(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "开聊天围观", "chat"
    DESC = "停在主页运行。点右上角聊天气泡→OCR 确认面板→围观→收起→确认已关。面板打开时会自动截图。"


class VerifyIdleWander(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "庭院闲逛", "wander"
    DESC = "停在主页运行。在角色右侧空地点 1~2 下让角色走动。"


class VerifyIdleShikigami(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "瞄一眼式神录", "shikigami"
    DESC = "停在主页运行。从底栏进式神录看一眼再 Back 退出。"


class VerifyIdleStare(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "原地发呆", "stare"
    DESC = "停在主页运行。原地等待 12~40 秒（验证只是确认这段时间里停止按钮仍然有效）。"
    IN_ALL = False    # v55: 纯等待 12~40 秒，按模块约定（纯等待类不进全量自检）排除


class VerifyIdleRandom(_VerifyIdleBase):
    ICON, SECTION, TITLE = "🐟", "摸鱼", "随机摸鱼一个（真实概率）"
    DESC = "停在主页运行。按正式任务同样的概率随机挑一种摸鱼动作立即执行（不看时间间隔）。"


# ═══════════════════ 🔁 循环任务片段 ═══════════════════
# ═══════════════════ ⌨ 输入 ═══════════════════
class VerifySwipeMode(VerifyTask):
    """滑动方式对照（v60）：在主页空地各做一次「真实鼠标」和「后台消息」的水平拖动，用画面位移判断后台消息滑动
    是否被游戏接受。真实鼠标那一次同时校准测量方法——它一定有效；若连它都测不出位移，说明这个场景不能用来判断。
    判据：两次位移方向一致，且后台消息的位移 ≥ 真实鼠标位移的 30%（并 ≥ 40 像素）。
    背景：点击本来就是 PostMessage 后台消息，只有滑动还在用真实光标拖动（两天日志 142 次，约每小时 7~15 次，
    每次都把用户的鼠标拽走半秒）。OAS 桌面端的后台滑动做法见 BaseOmjTask._swipe_via_messages。"""
    ICON, SECTION, TITLE = "⌨", "输入", "滑动方式对照（主页空地拖动）"
    DESC = ("在主页空地上各做一次真实鼠标拖动和后台消息拖动，比较画面位移，判断「后台消息」滑动是否有效。"
            "结论为有效时，可把任务配置里的「Swipe Mode」改成「后台消息」，之后滑动不再占用鼠标。")
    IN_ALL = False    # 会拖动主页画面，且结论需要用户自己读；不进全量自检

    _DRAG = (0.66, 0.60, 0.46, 0.60)   # 主页角色右侧空地（与摸鱼闲逛同一片区域），向左拖 0.2 屏

    def _scene_shift(self, a, b):
        """画面主体（去掉四周固定 UI）从 a 到 b 的位移：相位相关，返回 (dx, dy)。"""
        h, w = a.shape[:2]
        y0, y1, x0, x1 = int(h * 0.16), int(h * 0.80), int(w * 0.10), int(w * 0.90)
        g1 = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        g2 = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        win = cv2.createHanningWindow((g1.shape[1], g1.shape[0]), cv2.CV_32F)
        dx, dy = cv2.phaseCorrelate(g1, g2, win)
        return dx, dy

    def _drag_and_measure(self, mode):
        dict.__setitem__(self.config, "Swipe Mode", mode)   # 只在本次运行内切换，不写回配置文件
        base = self.next_frame()
        self.snapshot(f"滑动对照-{mode}-拖动前")
        self.swipe(*self._DRAG, duration=0.5)
        self.sleep(1.5)                                     # 等镜头跟稳
        after = self.next_frame()
        self.snapshot(f"滑动对照-{mode}-拖动后")
        return self._scene_shift(base, after)

    def verify(self):
        self.in_home_and_back()
        if not self.check("当前在主页", self._home_visible()):
            return self.passed
        original = self.config.get("Swipe Mode", "真实鼠标")
        try:
            real = self._drag_and_measure("真实鼠标")
            msg = self._drag_and_measure("后台消息")
        finally:
            dict.__setitem__(self.config, "Swipe Mode", original)
        self.log_info(f"真实鼠标拖动：画面位移 ({real[0]:.0f}, {real[1]:.0f}) 像素；"
                      f"后台消息拖动：({msg[0]:.0f}, {msg[1]:.0f}) 像素")
        baseline = abs(real[0]) >= 40
        self.check("真实鼠标拖动让画面位移（校准测量方法）", baseline,
                   "" if baseline else "主页空地拖不动画面，此场景无法判断；verify_shots 里有两次拖动前后的图")
        if baseline:
            ok = abs(msg[0]) >= max(40, abs(real[0]) * 0.3) and msg[0] * real[0] > 0
            self.check("后台消息拖动有效（位移 ≥ 真实鼠标的 30% 且方向一致）", ok,
                       "→ 可以把「Swipe Mode」改成「后台消息」" if ok else "→ 请保持「真实鼠标」")
        return self.passed


class VerifyLoopReadTickets(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "开局读票"
    DESC = "循环任务第一步：进困28详情页读右上角突破券再回主页。读到数字即通过。"

    def verify(self):
        self.in_home_and_back()
        t = self._read_tickets_on_chapter_page()
        self.check("详情页读到突破券", t is not None, f"读到 {t}/30，门槛 {self.config['Tickets']}")
        self.back_home_checked("读完")
        return self.passed


class VerifyLoopConfig(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "循环任务配置自检（只读）"
    DESC = "按「战斗-困28突破循环」的配置默认值检查各项是否自洽（票门槛/时长/预设能否解析/伪装人类格式）。不操作游戏。"

    def verify(self):
        c = self.config
        problems, notes = [], []
        try:
            tickets = int(c["Tickets"] or 27)
            if not 1 <= tickets <= 30:
                problems.append(f"Tickets={tickets} 应在 1~30")
            if int(c["Loop Minutes"] or 60) < 5:
                problems.append("Loop Minutes < 5：不够跑完一个阶段")
        except (TypeError, ValueError):
            problems.append("Tickets / Loop Minutes 不是整数")
        if not c.get("Buff Enable"):
            notes.append("未勾选 Buff Enable：探索阶段不开任何加成")
        if self._humanize_gap_minutes() is None:
            notes.append("Humanize 关闭或格式非法（正确示例 1,10,25）")
        if c.get("Preset Enable"):
            # v77: 困28 不再预设换队（游戏内自动轮换），只审计突破页两个队伍配置
            for label, key, required in (("个人突破预设", "RealmRaid_Team", True),
                                         ("寮突破预设", "RyouToppa_Team", bool(c.get("RyouToppa")))):
                spec = self._resolve_preset(c.get(key, ""))
                if spec is None:
                    msg = f"{label}（{key}='{c.get(key)}'）无法解析：既不是 组,队 数字，也没有填 Team Name"
                    (problems if required else notes).append(msg)
                else:
                    self.log_info(f"  {label}: {'编号 ' + str(spec[1:]) if spec[0] == 'num' else '按名字「' + spec[1] + '」'}")
        else:
            notes.append("Preset Enable 未开启：突破页不换队，用当前锁定阵容（探索困28用游戏内自动轮换）")
        for n in notes:
            self.log_info(f"  ℹ {n}")
        self.check("配置无硬性问题", not problems, "；".join(problems))
        return self.passed


class VerifyLoopExplore(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "探索阶段（限时连打）"
    SAFE = False
    ALERT = "此项会实际连续打困28（消耗体力），确认继续？"
    DESC = "只跑循环任务的探索阶段：开加成→连续打圈→圈边界读票，票满或到时间（Loop Minutes，默认 10 分钟）收尾并关加成。"

    def verify(self):
        self.in_home_and_back()
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 10)) * 60
        # v82: _explore_phase 自己 try/finally 全出口关加成（含失败路径），这里不再兜底关
        # （此前 v55 的兜底会把失败路径关两次）
        ok = self._explore_phase(deadline)
        self.check("探索阶段正常结束", ok, f"停止原因: {self._explore_stop_reason}")
        self.back_home_checked()
        return self.passed


class VerifyLoopRaid(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "突破阶段（个人+寮）"
    SAFE = False
    ALERT = "此项会实际打个人/寮突破（消耗突破券与寮突破次数），确认继续？"
    DESC = "只跑循环任务的突破阶段：个人+寮交替打到票尽/盘面冷却。剩余时间按 Loop Minutes（默认 10 分钟）。消耗突破券。"

    def verify(self):
        self.in_home_and_back()
        res = self._raid_phase(max(1, int(self.config["Loop Minutes"] or 10)) * 60)
        self.check("突破阶段结束", res != "error", f"结果: {res}（done=打完 cooldown=盘面冷却 error=进不了突破页）")
        self.back_home_checked()
        return self.passed


# ═══════════════════ ⚔️ 战斗（消耗资源）═══════════════════
class VerifyOneFight(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一场普通怪"
    SAFE = False
    ALERT = "此项会实际进入困28 打一场普通怪（消耗体力），确认继续？"
    DESC = "进章节场景只打 1 场普通怪就退出（不开 Boss）。会消耗体力；结束按配置关闭加成。"

    def verify(self):
        self.in_home_and_back()
        self.count = 1
        try:
            # Exploration_page 结束在章节详情页（「困难」只是难度页签）；进场景=点右下角「探索」
            # （v55 更正：此前以为已在场景里，直接找「轮换」必然 10 秒超时后判 ✗ 且打不了）
            if not self.check("进入困28章节详情页", self.Exploration_page(open_buff=True)):
                return False
            if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
                return False
            self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
                raise_if_not_found=False))
            if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                               box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
                self.log_info("自动轮换已经开启")
            else:
                self.click_relative(0.1, 0.93, after_sleep=0.5)
                self.log_info("打开自动轮换")
            self._explore_battle_once(0.4)
            self.check("打了一场普通怪", self.count >= 2, f"count={self.count}")
        finally:
            self.close_buff_after_task()
        self.back_home_checked()
        return self.passed


class VerifyOneLap(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一圈（含Boss）"
    SAFE = False
    ALERT = "此项会实际打一圈困28（消耗体力），确认继续？"
    DESC = "走正式任务同样的 Alone_battle(laps=1)：3 场普通怪+Boss，报告前后突破券数量。消耗体力。"

    def verify(self):
        self.in_home_and_back()
        # v77: 不再换预设——与正式任务一致，队伍由游戏内「自动轮换」管理
        before = after = None
        try:
            if not self.check("进入困28详情页", self.Exploration_page(open_buff=True, hard=False)):
                return False
            before = self._tickets_ocr_now()
            self.check("选中困难难度页签（画面仍在详情页）", self.select_hard_mode())
            # Alone_battle 每圈开头自己点右下角「探索」进场景，必须从详情页出发
            self.check("一圈打完并回到主页", self.Alone_battle(laps=1))
        finally:
            self.close_buff_after_task()
        self.in_home_and_back()
        if self.Exploration_page(open_buff=False, hard=False):
            after = self._tickets_ocr_now()
            self.Back_Home()
        self.log_info(f"突破券 {before} → {after}")
        return self.passed


class VerifyRaidLevel(VerifyTask):
    ICON, SECTION, TITLE = "🔍", "战斗", "突破盘等级识别（降级校准）"
    SAFE = True
    DESC = ("进个人突破盘，逐徽章小方框识别纯数字等级（两位数按 x 序拼接，头像左上角深色六边形徽章），报告众数与读数明细并截图。"
            "这是「结界等级目标」自动降级功能的校准项：这里读不到或读错，降级功能不会生效（正式流程会告警跳过）。"
            "只看盘面不点卡，零消耗。")

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        lv = self._board_level_majority()
        hits = self.wait_ocr(match=re.compile(r'\d{1,2}'),
                             box=self.box_of_screen(0.08, 0.14, 0.92, 0.76),
                             raise_if_not_found=False, time_out=2)
        raw = [b.name.strip() for b in (hits or []) if b.name.strip()]
        self.check("盘面结界等级读到", lv is not None, f"众数 {lv}，全盘数字原文 {raw}")
        self.snapshot("突破盘等级识别")
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyBondlingPage(VerifyTask):
    ICON, SECTION, TITLE = "🔮", "战斗", "契灵之境页面导航（移植校准）"
    SAFE = True
    DESC = ("主页→探索大地图→右缘「契灵之境」入口→主界面标题→地域按钮→探查界面→留证截图，"
            "全程只导航不打仗不消耗。这是契灵任务（v93）的校准项：每一步的识别框都标了来源"
            "（实证/OAS换算/待校准），哪一步 check 失败就说明那类锚点要按这张留证截图修正。")

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入契灵之境（入口+标题）", self.Bondling_page()):
            self.snapshot("契灵-入口失败")
            self.Back_Home()
            self.back_home_checked()
            return False
        self.snapshot("契灵-主界面")
        ok_area = self.check("地域选择→探查界面", self._goto_area())
        self.snapshot("契灵-探查界面")
        plate = self._plate_left()
        self.check("盘子计数读到", plate is not None, f"{self.config['Bondling Mode']} 余量={plate}")
        stone = self._stone_count()
        self.check("鸣契石计数读到", stone is not None, f"鸣契石={stone}")
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyRaidOne(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "个人突破打一个目标"
    SAFE = False
    ALERT = "此项会实际打 1 场个人突破（消耗 1 张突破券），确认继续？"
    DESC = "进个人突破页只打 1 个目标（realmraid_battle(max_attacks=1)）。消耗 1 张突破券。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Tickets": 1})     # 门槛降到 1：有票就打
        self.config_description.update({"Tickets": "（本验证项固定门槛 1：有票就打）"})

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        if self.config["Preset Enable"]:
            # v58: 与正式流程一致——进页后在右下角「队伍预设」里换队（不再是式神录）
            self.check("突破页「队伍预设」应用队伍",
                       self._apply_raid_team(self._resolve_preset(self.config["RealmRaid_Team"]), 'personal'),
                       f"spec={self._resolve_preset(self.config['RealmRaid_Team'])}（None=未配置队伍）")
        self.personal_wait_refresh = False
        ok = self.realmraid_battle(max_attacks=1)
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        self.check("打完一个目标", ok, f"personal_wait_refresh={self.personal_wait_refresh}")
        return self.passed


class VerifyRyouRaid(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "寮突破（打完所有次数）"
    SAFE = False
    ALERT = "此项会实际打寮突破（消耗寮突破次数），确认继续？"
    DESC = "进寮突破页按正式流程打完：全破或次数耗尽结束。寮突破次数每 5 分钟恢复 1 次。"

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        if self.config["Preset Enable"]:
            # v58: 与正式流程一致——进页后在右下角「队伍预设」里换队（不再是式神录）
            self.check("寮页「队伍预设」应用队伍",
                       self._apply_raid_team(self._resolve_preset(self.config["RyouToppa_Team"]), 'ryou'),
                       f"spec={self._resolve_preset(self.config['RyouToppa_Team'])}（None=未配置队伍）")
        ok = self.ryoutoppa_battle()
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        self.check("寮突破流程正常结束（全破或次数耗尽）", ok is True,
                   f"返回 {ok!r}；对手全破={self.ryou_certainly_done}（False 且返回 False = 四个对手都打不了/找不到进攻）")
        return self.passed


# ═══════════════════ 通用诊断（不依赖具体任务）═══════════════════
class VerifyCaptureLink(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🖥", "诊断", "截图链路（取帧耗时/尺寸/是否为空）"
    DESC = "连取 10 帧报告耗时与尺寸。窗口被遮挡/最小化时这里会先暴露出来。"

    def verify(self):
        times, none, last = [], 0, None
        for _ in range(10):
            t0 = time.time()
            last = self.next_frame()
            times.append(time.time() - t0)
            none += last is None
        shape = tuple(last.shape[:2]) if last is not None else None
        self.log_info(f"  截图链路: 10 帧，平均 {sum(times) / 10 * 1000:.0f}ms/帧，None {none} 次，尺寸(高,宽) {shape}")
        self.check("每一帧都取到了", none == 0, f"{none}/10 帧为 None（窗口被遮挡/最小化？）")
        self.check("画面是 16:9", shape is not None and abs(shape[1] / shape[0] - 16 / 9) < 0.02, str(shape))
        return self.passed


class VerifyOcr(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🔍", "诊断", "OCR 引擎自检（当前画面）"
    DESC = "对当前画面识别 5 次：报告框数、平均置信度、单次耗时与识别到的文字。停在文字多的页面更有意义。"

    def verify(self):
        times, boxes = [], []
        for _ in range(5):
            t0 = time.time()
            boxes = self.ocr(threshold=0.5) or []
            times.append(time.time() - t0)
        conf = sum(b.confidence for b in boxes) / len(boxes) if boxes else 0.0
        self.log_info(f"  OCR: {len(boxes)} 框，平均置信度 {conf:.3f}，单次耗时 {sum(times) / len(times):.2f}s")
        self.log_info(f"  识别文本: {[b.name for b in boxes][:40]}")
        self.check("OCR 引擎能识别出文字", len(boxes) > 0, "一个字都没识别到（纯场景画面？或引擎异常）")
        return self.passed


class VerifyNotify(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🔔", "诊断", "通知链路（桌面通知）"
    DESC = "发一条带桌面通知的日志。看到弹窗即链路正常；在通知设置里配了 PushPlus/Bark 的话手机也应收到。"

    def verify(self):
        self.log_info("🔔 通知链路测试：看到这条桌面通知即正常（配置了 PushPlus/Bark 则手机也应收到）", notify=True)
        self.check("已发送通知（请目视确认）", True)
        return self.passed


class VerifyStop(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🛑", "诊断", "停止响应（运行后请按停止）"
    DESC = "运行后只倒计时 30 秒。请在倒计时内点「停止」：日志出现「验证被手动停止」即说明停止指令在 1 秒内传达到任务。"
    IN_ALL = False    # 没人按停止就必然判失败，不进全量自检

    def verify(self):
        self.log_info("请在 30 秒内点击停止按钮", notify=True)
        for left in range(30, 0, -5):
            self.log_info(f"剩余 {left} 秒…")
            self.sleep(5)
        self.check("30 秒内被停止", False, "没有收到停止指令（如果你点了停止却看到这条，说明停止没传达到任务）")
        return False


class VerifyScheduleConfig(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🗓", "诊断", "调度与编排配置自检（只读）"
    DESC = "读调度面板与「一键多任务」的已保存配置：启用的调度行是否都对应存在的任务、时间能否解析；不操作游戏。"

    def verify(self):
        from src.globals import TASK_MAP
        from src.tasks.AutoScheduleRunner import CONFIG_FILE, parse_interval, parse_time
        from ok.util.config import Config
        from ok.util.file import read_json_file
        import json
        bad = []
        try:
            cfg = json.load(open(CONFIG_FILE, encoding="utf-8"))
        except (OSError, ValueError):
            cfg = {"schedules": {}}
        schedules = cfg.get("schedules", {})
        enabled = {n: s for n, s in schedules.items() if s.get("enabled")}
        self.log_info(f"  调度配置共 {len(schedules)} 行，启用 {len(enabled)} 行")
        for n, s in enabled.items():
            nr, iv = parse_time(s.get("next_run", "")), parse_interval(s.get("interval", "6:0"))
            self.log_info(f"  {'✓' if n in TASK_MAP and nr else '✗'} {n}: 下次 {s.get('next_run')}  间隔 {s.get('interval')}（{iv} 分钟）")
            if n not in TASK_MAP:
                bad.append(f"{n}: 不在任务表里")
            if nr is None:
                bad.append(f"{n}: 下次运行时间无法解析")
        multi = (read_json_file(get_path_relative_to_exe(os.path.join(Config.config_folder, "TaskScheduler.json"))) or {})
        chosen = [t for t in (multi.get("任务列表") or []) if t not in TASK_MAP]
        for t in chosen:
            bad.append(f"一键多任务勾选了不存在的任务: {t}")
        self.check("启用的调度行/编排项全部有效", not bad, "；".join(bad))
        return self.passed


class VerifyCapture(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "📸", "采集", "连续变化采集器（手动操作时自动存图）"
    DESC = ("不点任何东西。运行后你手动把游戏切到想截图的状态（打开聊天、寮突破页、各种弹窗、结算页…），"
            "画面一变化就自动存一张到 verify_shots/ 并附 OCR 文字。")
    IN_ALL = False    # 纯等待，不进全量自检

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"采集秒数": 60, "变化灵敏度": 3})
        self.config_description.update({"采集秒数": "采集多长时间", "变化灵敏度": "画面平均变化超过多少（0~255）算一帧新的，越小越灵敏"})

    def verify(self):
        secs = max(5, int(self.config.get("采集秒数", "60") or 60))
        thr = max(0.5, float(self.config.get("变化灵敏度", "3") or 3))
        folder = self.shot_folder()
        self.log_info(f"开始采集 {secs} 秒：请现在手动切到想截图的画面 → {folder}", notify=True)
        last, saved, end = None, 0, time.time() + secs
        while time.time() < end:
            frame = self.next_frame()
            if frame is None:
                self.sleep(0.5)
                continue
            small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90)).astype("float32")
            if last is not None and float(cv2.absdiff(small, last).mean()) <= thr:
                self.sleep(0.5)
                continue
            path = self.save_frame(frame, f"{saved + 1:02d}")
            last, saved = small, saved + 1
            self.log_info(f"  第 {saved} 张 {os.path.basename(path)}  OCR: {[b.name for b in (self.ocr(threshold=0.6) or [])][:12]}")
            self.sleep(0.5)
        self.check("至少保存了 1 张", saved >= 1, f"共 {saved} 张 → {folder}")
        return self.passed


# ═══════════════════ 📦 汇总运行器 ═══════════════════
class VerifyRunner(VerifyTask):
    """在进程内按顺序运行一组验证任务并汇总（收藏夹 / 全量自检共用）。
    子项直接调 run()（不走 run_safe）：单项失败不污染 fail_count，由本任务统一汇总成败。
    停止指令经子项的 sleep 向上抛 TaskDisabledException，这里原样继续上抛。"""
    SECTION = "汇总"

    def _run_list(self, classes, stop_on_fail=None):
        if stop_on_fail is None:
            stop_on_fail = not self.config.get("遇失败继续", True)
        results = []
        for cls in classes:
            if not self.enabled:
                self.log_info("任务已停止，不再开始后续验证")
                break
            self.log_info(f"━━━━━ 开始：{cls.TITLE} ━━━━━")
            self.info_set("步骤", f"验证 {cls.TITLE}")
            t = cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            for k in SHARED_KEYS:
                if k in self.config and k in t.config:
                    dict.__setitem__(t.config, k, self.config[k])   # 只影响本次运行，不写回子项配置文件
            t._quiet = True      # 子项不单独弹桌面通知
            t._enabled = True
            ok = False
            # v55: 与 TaskScheduler 一致——子项运行期间把执行器的当前任务指向子项并广播，子项的
            # 日志/步骤/Error 行才会进它自己的任务卡片（此前全挂在运行器名下，卡片里看不到细节）
            prev_task = self.executor.current_task
            self.executor.current_task = t
            communicate.task.emit(t)
            try:
                ok = bool(t.run())
            except TaskDisabledException:
                self.log_info("收到停止指令，中止后续验证")
                raise
            except Exception as e:
                self.log_error(f"{cls.TITLE} 异常: {type(e).__name__}: {e}")
            finally:
                self.executor.current_task = prev_task
                communicate.task.emit(self)
            results.append((cls.TITLE, ok, [item for item, passed in getattr(t, "_results", []) if not passed]))
            if not ok and stop_on_fail:
                self.log_warning(f"{cls.TITLE} 未通过，按配置遇失败即停")
                break
        failed = [r for r in results if not r[1]]
        self.log_info("━━━━━ 验证汇总 ━━━━━")
        for title, ok, items in results:
            self.log_info(f"  {'✓' if ok else '✗'} {title}" + (f"   未通过: {'、'.join(items)}" if items else ""))
        self.check("全部验证项通过", bool(results) and not failed,
                   f"共 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}")
        return bool(results) and not failed


class VerifyFavorites(VerifyRunner):
    ICON, TITLE = "⭐", "收藏夹（按顺序运行勾选的验证项）"
    DESC = ("把常用/正在排查的验证项勾进「收藏的验证项」（框架会记住），以后一键按顺序跑完并给汇总。"
            "加成/预设等配置在本任务里配一次即可，会同步给每个子项。")
    SAFE = False
    # v55: 子项的首次确认提示在批量运行时不会弹出——收藏夹自己必须有提示，否则勾了战斗项就无确认直接消耗资源
    ALERT = "收藏夹会按顺序实际运行你勾选的验证项——其中可能包含消耗体力/突破券/勾玉/卡片的战斗类项，确认继续？"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "收藏的验证项": ["回主页（从当前位置）", "加成面板状态（只看不改）", "开聊天围观", "开局读票"],
            "遇失败继续": True,
        })
        self.config_description.update({
            "收藏的验证项": "勾选要收藏的验证项（按列表顺序运行）",
            "遇失败继续": "某一项失败时是否继续跑后面的",
        })
        self.config_type.update({
            "收藏的验证项": {"type": "multi_selection", "options": [c.TITLE for c in RUNNABLE]},
        })

    def verify(self):
        titles = [t for t in self.config.get("收藏的验证项", []) if t in BY_TITLE]
        self.check("收藏夹非空", bool(titles), "请在配置里勾选验证项")
        return self._run_list([BY_TITLE[t] for t in titles]) if titles else False


class VerifyAll(VerifyRunner):
    ICON, TITLE = "📦", "全量自检（所有安全项，不含战斗）"
    DESC = "按固定顺序跑全部安全项（诊断→主页入口→各页面导航→识别→加成→摸鱼→循环→签到类步骤），给汇总表。不含战斗、消耗资源的步骤、纯等待项和会改变寄养状态的步骤。"
    SAFE = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"遇失败继续": True})
        self.config_description.update({"遇失败继续": "某一项失败时是否继续跑后面的（默认继续，拿完整汇总）"})

    def verify(self):
        # v55: 此前写死 stop_on_fail=False，「遇失败继续」配置形同虚设；改为读取配置（默认继续）
        return self._run_list([c for c in RUNNABLE if c.SAFE and c.IN_ALL])


# ═══════════════════ 组装注册表 ═══════════════════
GENERATED = [_build(_home_verify(i), "主页入口", "🏠") for i in HOME_ITEMS] + \
            [_build(_page_verify(i), "页面导航", "🧭") for i in PAGE_ITEMS] + \
            [_build(_step_verify(i), "日常步骤", "📋") for i in STEP_ITEMS] + \
            [_build(_once_verify(i), "战斗", "⚔️") for i in ONCE_ITEMS]
# 框架按 [模块路径, 类名] 用 getattr(module, 类名, None) 加载任务（ok/core/task_manager.py）——
# type() 动态生成的类必须绑定为模块属性，否则会被静默跳过
for _cls in GENERATED:
    globals()[_cls.__name__] = _cls
del _cls

RUNNABLE = [VerifyCaptureLink, VerifyOcr, VerifyNotify, VerifyScheduleConfig] + \
           [c for c in GENERATED if c.SECTION in ("主页入口", "页面导航")] + \
           [VerifyBackHome, VerifyEnterExplore, VerifyChapterDetail, VerifyEnterScene, VerifySceneProbe,
            VerifyRaidPage, VerifyRaidLevel, VerifyRyouPage, VerifySwitchPreset, VerifyRaidPreset,
            VerifyBondlingPage,
            VerifyBuffState, VerifyBuffOpen, VerifyBuffToggle, VerifyBuffClose, VerifyBuffCloseHere,
            VerifyIdleChat, VerifyIdleWander, VerifyIdleShikigami, VerifyIdleStare, VerifyIdleRandom,
            VerifySwipeMode,
            VerifyLoopReadTickets, VerifyLoopConfig] + \
           [c for c in GENERATED if c.SECTION == "日常步骤"] + \
           [VerifyCapture, VerifyStop,
            VerifyOneFight, VerifyOneLap, VerifyRaidOne, VerifyRyouRaid, VerifyLoopExplore, VerifyLoopRaid] + \
           [c for c in GENERATED if c.SECTION == "战斗"]
BY_TITLE = {c.TITLE: c for c in RUNNABLE}
assert len(BY_TITLE) == len(RUNNABLE), "验证项 TITLE 重复: " + str([t for t, c in BY_TITLE.items() if [x.TITLE for x in RUNNABLE].count(t) > 1])
assert len({c.__name__ for c in RUNNABLE}) == len(RUNNABLE), "验证项类名重复"
VERIFY_CLASSES = RUNNABLE + [VerifyFavorites, VerifyAll]
