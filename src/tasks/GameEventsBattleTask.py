import re
import random
import time

from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.feature_mask import apply_feature_masks

_TITLE_RE = re.compile('罪狱试炼')
_REMAIN_RE = re.compile(r'剩余\d+次')


class GameEventsBattleTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 场数由剩余次数与挑战次数取小值驱动，移除无效的「挑战时限」配置项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
最新活动爬塔「罪狱试炼」（体验服实拍锚点）：庭院蓝鸟活动入口（多庭院皮肤模板联合查找）
→ 活动主界面 → 罪狱试炼 → 锁定阵容连打，每场消耗 1 张每日票，打到剩余次数为 0 收工。
**牌中幻境不支持**。请每日手动领取活动票、消除活动弹窗。
## 要点
- **队伍预设**：配置「队伍名」后才进页内「队伍预设」面板按名选队（点卡片即出战，
  面板无独立出战按钮；「分组名」可选，留空用面板当前选中分组）；不配置队伍名则
  不替换队伍，直接锁定当前阵容开打。
- **次数判定**：奖励预览「剩余N次」优先、顶部票药丸数字兜底；「挑战次数」配置
  与剩余次数取小值。两处都读不到且未配置次数时留证结束任务，不盲目硬打。
- 单场约 3 分钟，战斗超时已放宽到 300 秒；锚点来自体验服实拍，正式服若改版需更新素材。"""
    FLOW_CHART = [
        ("start", "启动：活动-战斗-当期爬塔"),
        ("step", "回主页 → 庭院蓝鸟活动入口图标（多庭院皮肤模板联合查找）"),
        ("step", "活动主界面 → 点「罪狱试炼」卡片进试炼页"),
        ("dec", "配置了「队伍名」?", [
            ("是", [("step", "「队伍预设」面板选分组、按队伍名选队（点卡片即出战）",
                     "失败直接结束任务")]),
            ("否", [("step", "不替换队伍")]),
        ]),
        ("step", "锁定阵容 → 读剩余次数（奖励预览行优先，票药丸兜底）"),
        ("loop", "战斗循环（剩余次数与挑战次数取小值）", [
            ("step", "点「挑战」→ 首场检测自动，后续绿标"),
            ("step", "等 Battle_Finish → 随机上/下结算点击（两次保险）"),
            ("step", "_grind_rest 场间短休"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    # 锚点均实测自体验服 1920x1080 截图
    ENTRY_ICON_BOX = (0.30, 0.20, 0.80, 0.55)      # 庭院蓝鸟活动入口（位置随庭院皮肤漂移，
                                                   # GameEvents_Entry/Entry2/Entry3 联合查找）
    EVENT_MAIN_BOX = (0.28, 0.26, 0.44, 0.78)      # 活动主界面确认（牌中幻境/罪狱试炼竖排卡名）
    TRIAL_CARD_BOX = (0.30, 0.50, 0.44, 0.82)      # 主界面「罪狱试炼（战斗）」卡片
    TITLE_BOX = (0.10, 0.01, 0.24, 0.09)           # 试炼页标题「罪狱试炼」
    TICKET_PILL_BOX = (0.545, 0.02, 0.67, 0.09)    # 顶部每日票药丸数字（兜底计数）
    REMAIN_BOX = (0.0, 0.83, 0.60, 0.90)           # 奖励预览「剩余N次」行（主计数）
    CHALLENGE_BOX = (0.85, 0.81, 0.97, 0.95)       # 右下「挑战」按钮
    LOCK_BOX = (0.60, 0.88, 0.66, 0.99)            # 底部「阵容」锁（GameEvents_Lock/Not_Lock 判态）
    PRESET_ENTRY_BOX = (0.656, 0.77, 0.726, 0.88)  # 底部「队伍预设」图标+标签（两侧紧贴加成/协战）
    PRESET_GROUP_BOX = (0.395, 0.19, 0.49, 0.68)   # 预设面板左列分组
    PRESET_NAME_BOX = (0.49, 0.19, 0.83, 0.68)     # 预设面板队伍卡片区
    PRESET_NOTE_BOX = (0.50, 0.68, 0.82, 0.76)     # 面板「必须满5人才能出战」提示（开面板判据）

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-当期爬塔"
        self.description = "最新活动爬塔（罪狱试炼），请每日手动领取活动票并消除弹窗；牌中幻境不支持"
        # 场数上限：与奖励预览「剩余N次」取小值；0=不限制，按剩余次数打满
        self.default_config["AttackNumber"] = 0
        self.config_description["AttackNumber"] = (
            "本次最多打多少场，与剩余次数取小值；0=不限制，按剩余次数打满")
        # 单场实测约 3 分钟，超时放宽避免误判
        self.default_config["BattleTime"] = 300
        self.config_description["BattleTime"] = (
            "单场战斗的超时时间，默认 300 秒；打得更慢可调大，超时按该场失败记账并结束任务")
        self.default_config.update({
            "Group Name": "",
            "Team Name": "",
        })
        self.config_description.update({
            "Group Name": "队伍预设面板的分组名（如「默认分组」），留空用面板当前选中的分组",
            "Team Name": "队伍预设的队伍名；留空则不替换队伍，直接锁定当前阵容开打",
        })
        # 旧版两段式（古迹演武/刹那试炼）配置由 globals 迁移清单统一清除

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            if not self.event_page():
                self.Back_Home()
                return False
            if not self.trial_page():
                self.Back_Home()
                return False
            if not self.battle():
                return False
            return True
        finally:
            self.log_summary(t0, "活动小结")

    def event_page(self):
        """庭院 → 蓝鸟活动入口图标（多皮肤模板联合查找）→ 活动主界面。"""
        self.info_set("步骤", "进活动入口")
        apply_feature_masks(self, ("GameEvents_Entry", "GameEvents_Entry2", "GameEvents_Entry3"))
        if not self.wait_click_feature(("GameEvents_Entry", "GameEvents_Entry2", "GameEvents_Entry3"),
                                       threshold=0.8, box=self.box_of_screen(*self.ENTRY_ICON_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到活动入口图标（活动可能已结束或庭院皮肤未覆盖）", screenshot=True)
            return False
        if self.wait_ocr(match=re.compile("罪狱试炼|牌中幻境"),
                         box=self.box_of_screen(*self.EVENT_MAIN_BOX),
                         raise_if_not_found=False, time_out=5):
            self.log_info("进入活动主界面")
            return True
        self.log_warning("点了活动入口但没等到活动主界面", screenshot=True)
        return False

    def trial_page(self):
        """活动主界面 → 点「罪狱试炼」卡片 → 试炼页（标题确认）。"""
        self.info_set("步骤", "进罪狱试炼")
        if not self.wait_click_ocr(match=re.compile("罪狱试炼"),
                                   box=self.box_of_screen(*self.TRIAL_CARD_BOX),
                                   raise_if_not_found=False, time_out=5, after_sleep=1.5):
            self.log_warning("找不到「罪狱试炼」入口卡片", screenshot=True)
            return False
        if not self.wait_ocr(match=_TITLE_RE, box=self.box_of_screen(*self.TITLE_BOX),
                             raise_if_not_found=False, time_out=6):
            self.log_warning("点了罪狱试炼但没等到页面标题", screenshot=True)
            return False
        self.log_info("进入罪狱试炼")
        return True

    def battle(self):
        """读剩余次数 → （可选）队伍预设 → 锁阵容循环连打。"""
        tickets = self._read_remaining()
        cap = self.AttackNumber
        if tickets < 0 and cap <= 0:
            self.log_warning("剩余次数没读到且未配置挑战次数，结束任务", screenshot=True)
            return False
        if tickets == 0:
            self.log_info("剩余次数为 0，今日已完成")
            return True
        limit = min(x for x in (tickets, cap) if x > 0)
        self.log_info(f"剩余次数 {tickets if tickets >= 0 else '未知'}，本次最多打 {limit} 场")

        self.info_set("步骤", "罪狱试炼准备")
        team_name = str(self.config.get("Team Name") or "").strip()
        if team_name:
            if not self._apply_team_preset(str(self.config.get("Group Name") or "").strip(), team_name):
                self.log_warning("队伍预设替换失败，结束活动爬塔")
                return False
        else:
            self.log_info("未配置队伍名，不替换队伍，直接锁定阵容")
        self.Lock_team(self.LOCK_BOX, lock=True)

        cleared = 0
        while cleared < limit and self.enabled:
            # 每场重新确认锁：页面回位后锁可能被游戏重置，已锁时为空操作
            self.Lock_team(self.LOCK_BOX, lock=True)
            if not self.wait_click_ocr(match=re.compile("挑战"),
                                       box=self.box_of_screen(*self.CHALLENGE_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_warning("找不到「挑战」按钮（票打完或入口异常）", screenshot=True)
                return cleared > 0
            if cleared == 0:
                self.log_info("首场检测自动")
                self.change_auto()
            else:
                self.click_green()
            if not self._wait_settlement():
                self.log_warning(f"战斗结算等待超时（BattleTime={self.BattleTime:g}s）")
                self.snapshot('罪狱试炼-结算等待超时')
                self.Back_Home()
                return False
            cleared += 1
            self._grind_rest("爬塔")
            self.log_info(f"第 {cleared} 场战斗结束，本次上限 {limit} 场")
        self.Back_Home()
        return True

    def _read_remaining(self):
        """剩余次数：奖励预览「剩余N次」优先，票药丸数字兜底；读不到返回 -1。"""
        line = self.wait_ocr(match=_REMAIN_RE, box=self.box_of_screen(*self.REMAIN_BOX),
                             raise_if_not_found=False, time_out=3)
        if line:
            m = re.search(r"剩余(\d+)次", line[0].name)
            if m:
                return int(m.group(1))
        hits = self.ocr(match=re.compile(r"^\d+$"), box=self.box_of_screen(*self.TICKET_PILL_BOX))
        if hits:
            return int(hits[0].name)
        self.log_warning("「剩余N次」与票药丸数字都读不到", screenshot=True)
        return -1

    def _apply_team_preset(self, group_name, team_name):
        """「队伍预设」面板选分组、按队伍名选队（点卡片直接出战，面板无独立出战按钮）。"""
        self.info_set("步骤", "队伍预设")
        if not self.wait_click_ocr(match=re.compile("队伍预设"),
                                   box=self.box_of_screen(*self.PRESET_ENTRY_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_warning("找不到「队伍预设」入口")
            return False
        note_box = self.box_of_screen(*self.PRESET_NOTE_BOX)
        if not self.wait_ocr(match=re.compile("才能出战"), box=note_box,
                             raise_if_not_found=False, time_out=4):
            self.log_warning("队伍预设面板没有打开")
            return False
        if group_name:
            grp = self.wait_ocr(match=re.compile(re.escape(group_name)),
                                box=self.box_of_screen(*self.PRESET_GROUP_BOX),
                                raise_if_not_found=False, time_out=2)
            if not grp:
                self.log_warning(f"预设面板里没有找到分组「{group_name}」")
                return False
            self.click_box(grp[0], after_sleep=0.8)
        name_region = self.box_of_screen(*self.PRESET_NAME_BOX)
        rx = re.compile(re.escape(team_name))
        target = None
        for page in range(4):
            cands = [b for b in (self.ocr(match=rx, box=name_region) or []) if rx.search(b.name)]
            if cands:
                # 精确同名优先：搜「葛叶土」不应先命中前缀相似的「葛叶土单」
                target = next((b for b in cands if b.name.strip() == team_name), cands[0])
                break
            if page < 3:
                mid_x = (self.PRESET_NAME_BOX[0] + self.PRESET_NAME_BOX[2]) / 2
                self._swipe(mid_x, self.PRESET_NAME_BOX[3] - 0.08, mid_x,
                            self.PRESET_NAME_BOX[1] + 0.06, 0.4)
                self.sleep(0.9)
        if target is None:
            self.log_warning(f"预设面板里没有找到队伍「{team_name}」", screenshot=True)
            self._close_team_preset()
            return False
        self.click_box(target, after_sleep=1)
        if self.wait_until(lambda: not self.ocr(match=re.compile("才能出战"), box=note_box),
                           time_out=3, settle_time=0, raise_if_not_found=False):
            self.log_info(f"已在队伍预设里选中「{team_name}」")
            return True
        self.log_warning("点了队伍卡片但面板没有收起")
        self._close_team_preset()
        return False

    def _close_team_preset(self):
        """收起队伍预设面板（入口图标为开关键，点一次即收）。"""
        self.wait_click_ocr(match=re.compile("队伍预设"),
                            box=self.box_of_screen(*self.PRESET_ENTRY_BOX),
                            raise_if_not_found=False, time_out=2, after_sleep=0.8)

    def _wait_settlement(self):
        """等结算（Battle_Finish 图章），随机上/下点击并二次保险。"""
        if not self.wait_feature("Battle_Finish", threshold=0.7,
                                 box=self.box_of_screen(0.41, 0.55, 0.62, 0.88),
                                 raise_if_not_found=False, time_out=self.BattleTime,
                                 post_action=lambda: self.sleep(0.3)):
            return False
        self.sleep(2)
        rect = random.choice(((0.34, 0.06, 0.63, 0.19), (0.24, 0.67, 0.75, 0.88)))
        self.click_rect_random(rect)
        self.sleep(2)
        # 二次保险复用首次框：模板图章记录位在下半屏，窄框罩不住留位时永远查不到
        if self.find_one("Battle_Finish", threshold=0.7,
                         box=self.box_of_screen(0.41, 0.55, 0.62, 0.88)):
            self.sleep(2)
            self.click_rect_random(rect)
            self.sleep(0.5)
            self.log_info("结算第一次没点到，补点一次")
        else:
            self.log_info("结算已点到")
        return True
