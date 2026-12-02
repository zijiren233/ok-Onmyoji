import json
import os
import re
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from src.tasks.BaseBattleTask import BaseBattleTask

# 寮突破限次时段（左闭右开，单位：小时）：5:00~21:00 按剩余次数限制，21:00~次日 5:00 不限次数
RAID_LIMITED_WINDOW = (5, 21)


def _in_ryou_limited_window(now=None):
    """判断当前是否处于寮突破限次时段（5:00~21:00）。"""
    hour = (now or datetime.now()).hour
    return RAID_LIMITED_WINDOW[0] <= hour < RAID_LIMITED_WINDOW[1]


@dataclass
class _RaidSessionState:
    """个人突破单次会话内的盘面与循环共享状态。"""
    attack_num: int
    dead_targets: set = field(default_factory=set)    # 重试用尽后标记跳过，换盘清空
    page_losses: int = 0                              # 本盘真实战败数（含历史失败标记与退战），用于扣减退四预算
    touched: set = field(default_factory=set)         # 本会话已交手或退战过的卡，不再按失败标记重复计败或延后
    marker_counted: set = field(default_factory=set)  # 已按历史失败标记计过败数的卡，避免每圈重复累计
    unattackable: set = field(default_factory=set)    # 两次点卡均未进入战斗的卡，从可打目标判定中剔除
    retry: int = 0                                    # 当前目标已连败次数
    retreated: bool = False                           # 本盘或本轮是否已执行过退四
    empty_streak: int = 0                             # 连续无可挑战目标的次数
    refreshed_once: bool = False                      # 卡盘时是否已尝试过刷新
    team_ready: bool = False                          # 首战已检测过准备界面与自动战斗
    relock_once: bool = False                         # 首战意外停在准备界面开战后，回棋盘补锁一次
    saw_broken: bool = False                          # 本盘是否已见过破标，用于识别「有破标→无破标」的换新盘过渡
    dg_block: bool = False                            # 本盘已完成判级或暂无法降级，换新盘后重置

    def reset_board(self):
        """确认换新盘后重置盘面级状态。"""
        self.saw_broken = False
        self.dg_block = False
        self.dead_targets.clear()
        self.touched.clear()
        self.marker_counted.clear()
        self.unattackable.clear()
        self.page_losses = 0
        self.retreated = False


class RealmRaidTask(BaseBattleTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
个人突破与寮突破交替进行：个人页先读票，票够就打个人盘；个人刷新冷却时转寮突破；交替守卫 5 轮防死转。
## 核心规则
- **突破券只有打赢（打掉一张卡）才扣 1 张**；战败重试、退四保级、主动退战、降级全部免费。
- **保级**（默认）：打八留一 + 最后一张可打的卡退四——结界等级不变（57=社区黄金等级、部分老区卡 58，勋章基本满、防守练度低）。
  退四预算 = max(0, 4 − 本盘败数)：已败几场就少退几场（退战是省时间+算清历史败数，与票无关）。
- **爬升**：目标等级（默认 58）高于当前且盘面判级可信（众数得票 ≥3 且过半）→ 自动暂停退四打满 9/9 升级，到目标恢复保级；读数存疑一律维持保级。
- **降级**：盘面等级高于目标 → 只在完整新盘开始，未破卡逐张进入即退 + 刷新换盘，每页 -1 级。
- **换队**：突破页右下角「队伍预设」面板按 Team Name 选卡+出战；全程锁定阵容直进战斗。
- **寮突破**：以「击败次数 x/6」为准（约每 5 分钟恢复 1 次，21 点后~次日 5 点不限）；输了重试一次，再输记入当日失败名单按寮名跳过。
- 预设出战可能弹确认弹窗（御魂不一致/更换预设），循环探按钮行「确定」最多两层。"""
    FLOW_CHART = [
        ("start", "启动：个人↔寮突破交替（guard < 5 轮防死转）"),
        ("note", "铁律：突破失败/主动退战不耗突破券，只有打赢扣 1 张"),
        ("title", "个人突破"),
        ("step", "进个人突破页，读右上角票数 HUD", "读不到沿用旧值继续"),
        ("dec", "票 ≥ 配置 Tickets?", [
            ("是", [
                ("step", "换预设队", "「队伍预设」面板按名字选卡+出战；出战弹窗探按钮行「确定」最多两层"),
                ("sub", "进入 realmraid_battle（见下）"),
            ]),
            ("否", [
                ("step", "个人阶段结束", "票不足不开面板；下一阶段转寮突破"),
            ]),
        ]),
        ("title", "realmraid_battle（每盘）"),
        ("step", "换新盘后判级一次", "逐徽章 76px 小方块 OCR，读数按 x 拼接，众数得票 ≥3 且过半才算可信"),
        ("dec", "盘面等级 vs 目标等级（默认 58）?", [
            ("高于目标", [
                ("note", "降级模式：只在完整新盘开始——未破卡逐张进入即退 + 刷新换盘，每页 -1 级；退满 8 次封顶"),
            ]),
            ("低于目标", [
                ("note", "爬升模式：本盘暂停退四打满 9/9 升级，到目标恢复保级（续盘入口也判）"),
            ]),
            ("等于 / 读不到", [
                ("note", "保级模式（默认安全态）：读数存疑一律维持退四保级"),
            ]),
        ]),
        ("loop", "打卡循环：盘上还有可打的卡", [
            ("step", "按「破」角标 3×3 网格归位目标，已破秒级跳过"),
            ("step", "历史失败标记卡先跳过（只剩标记卡时照打）", "标记=先输后赢的真实败数，每处计 2 败抵退四预算"),
            ("step", "点卡 → 等「进攻」→ 上锁直进战斗", "意外停在准备界面也能守卫开战"),
            ("dec", "战斗结果?", [
                ("赢", [
                    ("note", "扣 1 张突破券；count+1；打完 9/9 自动翻面换盘"),
                ]),
                ("败", [
                    ("step", "重试同一目标 ×1", "战败不扣券；再败 → 标死亡跳过；换卡即作废重试额度"),
                ]),
                ("超时", [
                    ("step", "跳过本场", "超时后重扫破标：目标已破按胜利计（结算被遮挡拖到超时不误杀）"),
                ]),
            ]),
            ("step", "打最后一张可打的卡 → 退四保级", "预算 = max(0, 4 − 本盘败数)；退战链点返回→确定→再点卡→OCR 找进攻兜底"),
        ]),
        ("step", "整盘无目标（连续 9 个）→ 刷新换盘", "确认弹窗只点按钮行的「确定」；刷新冷却中原地等 min(解析+15s, 320s)"),
        ("title", "寮突破 ryoutoppa_battle"),
        ("step", "进寮页读「击败次数 x/6」（剩余次数）", "约每 5 分钟恢复 1 次；21 点后~次日 5 点不限；读不到一律照旧走"),
        ("dec", "剩余次数 > 0?", [
            ("是", [
                ("loop", "8 卡循环：按「破」标数卡（无破=六胜全打第 1 张）", [
                    ("step", "点卡 → 等「进攻」2s", "面板没弹出=没点到卡，记 skipped 换下一张"),
                    ("step", "战斗；输了 → 重试一次", "再输记入当日失败名单（按寮名跳过）；重试那一步直通不受名单限制"),
                    ("step", "点了进攻面板还在 → 读剩余次数", "0 或读不到 → 寮阶段结束；>0 → 这张打不了，回寮页关面板后继续"),
                ]),
            ]),
            ("否", [
                ("step", "跳过寮阶段（次数耗尽，下轮冷却再查恢复）"),
            ]),
        ]),
        ("end", "收尾：回主页 → 小结推送"),
    ]
    COUNT_DRIVEN = False  # 票数驱动（不启用按次数/时限截断的「挑战时限」配置）
    # 点击卡片后等待「进攻」按钮出现的超时（秒），个人/寮循环与退战共用
    _ATTACK_WAIT = 2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-个人、寮突破"

        self.tickets = 0
        self.forward = True
        # 跨方法共享状态默认初始化，避免直接调用战斗方法时缺少属性
        self.personal_wait_refresh = False
        self.ryou_may_have_work = False
        self.ryou_detoured = False
        self.ryou_certainly_done = False
        # 突破换队走页面内「队伍预设」面板，移除基类对应的配置项
        self.default_config.pop("Lock Team Enable", None)
        self.default_config.pop("Preset Team", None)


        self.default_config.update({
            "Tickets": 1,
            "Raid Level": 58,
            "RealmRaid":True,
            "RyouToppa":False,
            "Group Name": "",
            "Coop Invite": "接受",
            "Humanize": "1,10,25",
            "Evidence Shots": True,
            "Swipe Mode": "后台消息",
        })
        self.config_description.update({
            "Tickets": "至少有多少张票才去挑战个人突破",
            "Raid Level": "结界等级目标（默认 58，0 或留空表示不检测等级、仅维持保级）。高于目标时自动降级，低于目标时自动打满升级。",
            "AttackNumber":"对于结界突破无需填写",
            "Group Name": "突破队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Team Name": "突破队伍预设名字（开启 Preset Enable 时在突破页右下角「队伍预设」面板选队并出战，留空不换）",
            "Coop Invite": "协助悬赏封印邀请弹窗：自动接受或拒绝（每次点击/滑动前自动检测）",
            "Humanize": "伪装人类（时间制）：每隔下限~上限分钟随机摸鱼/休息一次，与战斗快慢无关，如 1,10,25（1开启 0关闭）",
            "Evidence Shots": "留证截图：在说不清画面长什么样的节点（寮页锁图标没认出、点了进攻没进战斗、次数耗尽、无法回到主页等）自动把当前画面存到 screenshots/evidence/（1 开启 0 关闭）",
            "Swipe Mode": "滑动方式：后台消息（默认）=用窗口消息滑动，不占鼠标；真实鼠标=用光标拖动，会抢占鼠标"
                          "（若某天发现该滑动的地方没动，改回「真实鼠标」）",
        })
        self.config_type.update({
            "Raid Level": {"min": 0, "max": 60},
            "Coop Invite": {
                "type": "drop_down",
                "options": ["接受", "拒绝"],
            },
            "Swipe Mode": {
                "type": "drop_down",
                "options": ["真实鼠标", "后台消息"],
            },
        })
    def run(self):
        self._humanize_reset()  # 每次任务启动在入口重置休息计时
        self.in_home_and_back()

        if not (self.config["RealmRaid"] or self.config["RyouToppa"]):
            self.log_warning("没有选择任何突破")
            self.Back_Home()
            return True

        # 个人/寮交替状态初始化
        self.personal_wait_refresh = False
        self.ryou_may_have_work = bool(self.config["RyouToppa"])
        self.ryou_certainly_done = False
        self.ryou_detoured = False
        # 每次运行清空各页已应用的预设缓存，首次进页重新核对换队
        self._raid_page_teams = None
        started = time.time()
        try:
            ret = self._raid_alternation()
        finally:
            # 正常结束或手动停止时均尽力返回主页
            self._back_home_after_task()
        self.log_summary(started, "突破小结")
        return ret

    def _raid_alternation(self, max_attacks=None):
        """个人与寮突破交替执行：个人进入刷新冷却时转打寮突破消耗等待时间，之后回到个人继续。
        寮突破全破后不再进入；仅次数耗尽则在后续个人冷却时再检查是否恢复。
        进页先核验票数/剩余次数，不足则不换预设直接结束或跳过本轮；最多交替 5 轮防死循环。
        max_attacks 透传给 realmraid_battle；返回 True 表示流程结束，False 表示无法进入结界页面。"""
        personal_pending = bool(self.config["RealmRaid"])
        ryou_pending = bool(self.config["RyouToppa"])
        guard = 0
        applied = getattr(self, '_raid_page_teams', None) or {'personal': None, 'ryou': None}
        self._raid_page_teams = applied
        paused = False  # 最近一次个人阶段是否以「盘面打空且刷新冷却中」收尾

        def enter(page):
            """进突破页；page='ryou' 再切到右侧「阴阳寮」页签。返回是否到位。"""
            if not self.RealmRaid_page():
                self.log_warning("找不到结界页面")
                return False
            if page == 'ryou':
                self.click_relative(0.95, 0.6)
                self.sleep(0.5)
            return True

        def bail():
            self.personal_wait_refresh = paused
            return False

        def apply_team(page, key):
            """把配置的预设应用到该页的锁定阵容上。失败不记录（下次进页重试），按该页当前阵容继续。"""
            if not self.config["Preset Enable"]:
                return True
            spec = self._resolve_preset(self.config.get(key, ""))
            if spec != applied[page] and self._apply_raid_team(spec, page):
                applied[page] = spec
            return True

        while (personal_pending or ryou_pending) and guard < 5:
            guard += 1
            if personal_pending:
                if not enter('personal'):
                    return bail()
                tickets_now = self._personal_tickets()
                if tickets_now is not None and tickets_now < self.config["Tickets"]:
                    # 票数不足时不打开队伍预设面板，直接结束个人阶段
                    self.log_warning(f"票数只剩 {tickets_now} 张（要求 {self.config['Tickets']}），不换预设，结束个人阶段")
                    personal_pending = False
                    paused = False
                else:
                    if not apply_team('personal', 'RealmRaid_Team'):
                        return bail()
                    if not self.realmraid_battle(max_attacks=max_attacks):
                        # 命中每日上限按正常收尾记录，与异常提前结束区分
                        if self._daily_capped('突破'):
                            self.log_info("突破今日次数已达上限，个人阶段结束")
                        else:
                            self.log_warning("个人突破未能完成（票数不足或提前结束）")
                    if not self.personal_wait_refresh:
                        personal_pending = False
                    # 暂存本轮冷却标记并立即清除，函数返回前再写回供外层调用方读取
                    paused = bool(self.personal_wait_refresh)
                    self.personal_wait_refresh = False
                self.wait_click_feature("Cancel_Old",time_out=3,
                                        threshold=0.8,
                                        box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                        raise_if_not_found=False)
                self.Back_Home()
                self.sleep(1)
            if ryou_pending:
                # 寮页的锁定阵容与个人页相互独立：即使两处配置的是同一支队伍，也要在寮页各自应用一次
                if not enter('ryou'):
                    return bail()
                ryou_left = None
                for _ in range(3):        # 刚切到寮页可能还在过渡，读不到就稍等重读
                    ryou_left = self._ryou_attempts()
                    if ryou_left is not None:
                        break
                    self.sleep(0.6)
                if ryou_left == 0 and _in_ryou_limited_window():
                    # 限次时段（5:00~21:00）剩余次数为 0 时不换预设，本轮跳过（个人仍在等冷却时下轮再查）
                    self.log_info("寮突破剩余次数为 0，本轮不换预设直接跳过")
                    if not personal_pending:
                        # 个人已彻底结束就不为等寮次数恢复拖长任务，下次任务继续；否则保留 pending 下轮再查
                        ryou_pending = False
                    self.ryou_may_have_work = ryou_pending
                else:
                    if not apply_team('ryou', 'RyouToppa_Team'):
                        return bail()
                    if self.ryoutoppa_battle():
                        # 命中每日上限与正常完成均返回 True，分开记日志
                        if self._daily_capped('突破'):
                            self.log_info("突破今日次数已达上限，寮阶段结束")
                        else:
                            self.log_info("寮突破成功")
                    else:
                        self.log_warning("寮突破未完成，跳过")
                    if self.ryou_certainly_done or not personal_pending:
                        # 确定全破不再来；或个人已彻底结束——不为等寮次数恢复（每5分钟+1次）拖长任务，下次任务继续
                        ryou_pending = False
                    self.ryou_may_have_work = ryou_pending
                self.wait_click_feature("Cancel_Old", time_out=3,
                                        threshold=0.8,
                                        box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                        raise_if_not_found=False)
                self.Back_Home()
                self.sleep(1)
        self.personal_wait_refresh = paused
        return True

    # ---------- 换队：突破页右下角「队伍预设」面板 ----------
    # 个人页与寮页共用相同布局：入口在右下角，左栏为分组列表，右侧为可滚动预设卡片列，底部为「出战」按钮
    _PRESET_ENTRY_BOX = (0.90, 0.79, 1.00, 0.85)
    _PRESET_GROUP_BOX = (0.49, 0.25, 0.60, 0.46)
    _PRESET_NAME_BOX = (0.605, 0.245, 0.73, 0.705)
    _PRESET_GO_BOX = (0.69, 0.70, 0.80, 0.765)

    def _page_preset_open(self):
        return bool(self.ocr(match=re.compile('^出战$'), box=self.box_of_screen(*self._PRESET_GO_BOX)))

    def _page_preset_close(self):
        """再点一次入口收起面板，并确认「出战」消失。"""
        if self.wait_ocr(match=re.compile('队伍预设'), box=self.box_of_screen(*self._PRESET_ENTRY_BOX),
                         raise_if_not_found=False, time_out=2):
            self.click_relative(0.955, 0.805, after_sleep=0.8)  # 使用有效入口固定坐标，避免 OCR 框偏低导致点击失效
        return bool(self.wait_until(lambda: not self._page_preset_open(), time_out=2, settle_time=0,
                                    raise_if_not_found=False))

    def switch_team_by_page_preset(self, team_name, group_name=""):
        """在突破页右下角「队伍预设」面板中按名称选队并点击「出战」（需停留在个人页或寮页）。
        突破阵容独立锁定，需通过该面板切换；可选先按 group_name 切分组，再滚动查找 team_name。
        返回 True 表示选队出战成功，False 表示未找到目标或面板未响应。"""
        if not team_name:
            return False
        if not self._page_preset_open():
            # OCR 确认入口可见后点击固定有效坐标，若面板未弹出则重试，最多 3 次
            for attempt in range(3):
                if not self.wait_ocr(match=re.compile('队伍预设'), box=self.box_of_screen(*self._PRESET_ENTRY_BOX),
                                     raise_if_not_found=False, time_out=4 if attempt == 0 else 2):
                    self.log_warning("找不到突破页右下角的「队伍预设」入口")
                    return False
                self.click_relative(0.955, 0.805, after_sleep=1)
                if self.wait_until(self._page_preset_open, time_out=2, settle_time=0, raise_if_not_found=False):
                    break
                if attempt < 2:
                    self.log_info("点了「队伍预设」但面板没弹出，再点一次")
            else:
                self.log_warning("「队伍预设」面板没有打开（没看到「出战」按钮）")
                return False
        if not self.wait_ocr(match=re.compile('^出战$'), box=self.box_of_screen(*self._PRESET_GO_BOX),
                             raise_if_not_found=False, time_out=4):
            self.log_warning("「队伍预设」面板没有打开（没看到「出战」按钮）")
            return False
        self.snapshot("队伍预设面板-打开")
        if group_name:
            grp = self.wait_ocr(match=re.compile(re.escape(group_name)),
                                box=self.box_of_screen(*self._PRESET_GROUP_BOX),
                                raise_if_not_found=False, time_out=2)
            if not grp:
                self.log_warning(f"页面「队伍预设」面板里没有找到分组「{group_name}」，按当前阵容继续")
                self._page_preset_close()
                return False
            self.click_box(grp[0], after_sleep=0.8)
        rx = re.compile(re.escape(team_name))
        name_box = self.box_of_screen(*self._PRESET_NAME_BOX)
        target = None
        for page in range(4):
            target = next((b for b in (self.ocr(match=rx, box=name_box) or []) if re.search(rx, b.name)), None)
            if target is not None:
                break
            if page < 3:                       # 卡片列表上翻一页（手指上滑），停稳后再认
                self._swipe(0.80, 0.62, 0.80, 0.32, 0.4)
                self.sleep(0.9)
        if target is None:
            self.log_warning(f"页面「队伍预设」面板里没有找到名为「{team_name}」的队伍，按当前阵容继续")
            self._page_preset_close()
            return False
        self.click_box(target, after_sleep=0.6)
        self.snapshot("队伍预设面板-已点卡片")
        for attempt in range(2):
            if not self.wait_click_ocr(match=re.compile('^出战$'), box=self.box_of_screen(*self._PRESET_GO_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_warning("点中预设卡片后找不到「出战」按钮")
                return False
            # 点「出战」后可能弹出御魂不一致或覆盖预设确认弹窗，限定按钮行区域点击「确定」（最多检测两层）
            for _dlg in range(2):
                if not self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(0.38, 0.52, 0.72, 0.72),
                                           raise_if_not_found=False, time_out=2 if _dlg == 0 else 1,
                                           after_sleep=0.8):
                    break   # 这一层没有弹窗（后面也不会再有）
                self.log_info("预设出战确认弹窗：已点「确定」")
            if self.wait_until(lambda: not self._page_preset_open(), time_out=3, settle_time=0,
                               raise_if_not_found=False):
                self.log_info(f"已在突破页「队伍预设」里选中「{team_name}」并出战")
                return True
            self.log_warning("点了「出战」但面板没有收起，再试一次")
        return False

    def _apply_raid_team(self, spec, page):
        """将解析后的预设应用到指定页面（'personal'/'ryou'）的锁定阵容，返回是否成功。
        仅支持按队伍名称通过突破页「队伍预设」面板切换；编号模式暂不支持，会输出告警并按当前阵容继续。"""
        if spec is None:
            self.log_warning(f"未配置{'寮' if page == 'ryou' else '个人'}突破队伍（队伍编号留空且没填 Team Name），不换队")
            return False
        if spec[0] == 'name':
            group_name = str(self.config.get("Group Name") or "").strip()
            return self.switch_team_by_page_preset(spec[1], group_name=group_name)
        self.log_warning(f"{'寮' if page == 'ryou' else '个人'}突破队伍配置的是编号 {spec[1]},{spec[2]}：突破页「队伍预设」"
                         f"面板暂不支持按编号选队（式神录换队对锁定的突破阵容不生效），按当前阵容继续。"
                         f"请把队伍编号留空、在 Team Name 里填队伍名字")
        return False

    def _personal_tickets(self):
        """读取个人突破页右上角票数 HUD 并更新 self.tickets；读不到返回 None。
        先检测个人页独有的「刷新」按钮确认页签，若不在个人页签则先切换后再读票。"""
        if not self.wait_ocr(match=re.compile(r'刷新'), box=self.box_of_screen(0.70, 0.76, 0.92, 0.95),
                             raise_if_not_found=False, time_out=1.5):
            self.log_info("突破页未见「刷新」按钮，不在个人页签，点击「个人」页签")
            self.click_relative(0.955, 0.43, after_sleep=1)
        text = self.wait_ocr(threshold=0.8, box=self.box_of_screen(0.89, 0.02, 0.95, 0.1),
                             time_out=6)
        if not text:
            return None
        nums = re.findall(r'\d+', text[0].name)
        self.tickets = int(nums[0]) if nums else 0
        self.log_info(f"剩余挑战票数：{self.tickets}")
        return self.tickets

    def RealmRaid_page(self):
        self.into_explore()

        if self.wait_click_feature('Exploration_RealmRaid', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 RealmRaid")
            self.info_set("步骤", "进入RealmRaid")
        if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                   box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                   raise_if_not_found=False, time_out=6):
            self.log_info("进入突破页面")
            return True
        else:
            self.log_info('找不到突破')
            return False

    # 个人突破 9 张卡头像左上角六边形等级徽章中心（纯数字无前缀，等级文本格式以 screenshots/ 素材为准）
    _LEVEL_BADGES = {
        1: (0.140, 0.259), 2: (0.398, 0.259), 3: (0.659, 0.259),
        4: (0.140, 0.447), 5: (0.398, 0.447), 6: (0.659, 0.447),
        7: (0.140, 0.634), 8: (0.398, 0.634), 9: (0.659, 0.634),
    }
    # 每徽章裁剪小正方形（中心偏移, 半宽 0.02）：裁剪过大时 OCR 容易漏检小数字
    _LEVEL_SQUARES = [(0.0, 0.02)]

    def _board_level_majority(self):
        """识别个人突破盘面上各对手的结界等级（头像左上角徽章纯数字，文本格式以 screenshots/ 素材为准）。
        逐徽章小方块裁剪 OCR，返回等级众数；全部读不到时返回 None。读盘期间暂挂协作邀请门禁。"""
        saved_gate = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            frame = self.executor.next_frame()
            if frame is None:
                return None
            levels = []
            for bx, by in self._LEVEL_BADGES.values():
                for off, half in self._LEVEL_SQUARES:
                    hits = self.ocr(match=re.compile(r'\d{1,2}'),
                                    x=bx + off - half, y=by - half,
                                    to_x=bx + off + half, to_y=by + half,
                                    threshold=0.6, frame=frame)
                    parts = []
                    for b in hits or []:
                        text = b.name.strip()
                        if re.fullmatch(r'\d{1,2}', text) and b.confidence >= 0.6:
                            parts.append((b.x + b.width / 2, text))
                    if parts:
                        # 两位数偶发被拆成两个单数字框，按 x 中心排序拼接恢复完整数值
                        parts.sort(key=lambda p: p[0])
                        levels.append(int(''.join(t for _, t in parts)))
                        break
            # 保存各卡读数明细，供爬升判定核验众数置信度
            self._last_level_reads = list(levels)
            if not levels:
                return None
            most = max(set(levels), key=levels.count)
            self.log_info(f"盘面结界等级识别：{sorted(set(levels))}（众数 {most}，{len(levels)}/9 张）")
            return most
        finally:
            self._coop_gate_suspend = saved_gate

    def _raid_retreat_once(self, x, y):
        """进入指定卡片后立即退战（点卡 → 进攻 → 战斗返回 → 确定 → 失败结算），不消耗突破券。
        进攻模板未命中时补点一次并用 OCR 兜底；退战期间暂挂协作邀请门禁以减少退出确认延迟。
        返回 True 表示完成退战并见到失败结算，False 表示未进入战斗或退战未完成。"""
        saved_gate = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            if not self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                     box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                     raise_if_not_found=False, time_out=6):
                return False
            self.click_relative(x, y, after_sleep=1)
            if not self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                self.log_info("没有识别到进攻，再点一次卡后用 OCR 找")
                self.click_relative(x, y, after_sleep=0.5)
                if not self.wait_click_ocr(match=re.compile('进攻'),
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                    return False
            # 点「进攻」后立即检测每日上限提示，命中则置标记并提前结束，避免白等返回键与空转降级
            if self._raid_cap_hit('退战'):
                return False
            if self.wait_click_feature('Battle_Back', threshold=0.7,
                                       box=self.box_of_screen(0, 0, 0.1, 0.1),
                                       raise_if_not_found=False, time_out=8, after_sleep=0.1):
                # 点完返回后尽快点确定，避免进入首回合技能动画
                if self.ocr_and_click('确定', box=self.box_of_screen(0.54, 0.55, 0.62, 0.70),
                                      time_out=3):
                    if self.wait_click_feature('Battle_Failure', threshold=0.7,
                                               box=self.B('Battle_Failure'),
                                               raise_if_not_found=False, time_out=10, after_sleep=0.5):
                        self._bump('retreat')  # 主动退战与战败分开统计
                        return True
            return False
        finally:
            self._coop_gate_suspend = saved_gate

    def _judge_climb_only(self, target):
        """续盘入口的爬升判定：仅设置 self._raid_climb，不触发降级，无返回值。
        盘面众数等级低于 target 且读数可信（读数 ≥3、众数得票 ≥3 且过半）时置 self._raid_climb = True，
        本盘暂停退四打满升级；其余情况置 False 维持退四保级。"""
        lv = self._board_level_majority()
        if lv is None:
            self._raid_climb = False
            self.log_info("续盘判级读不到（画面可能未渲染完），本盘维持退四保级")
            return
        reads = getattr(self, '_last_level_reads', [])
        votes = reads.count(lv)
        confident = len(reads) >= 3 and votes >= 3 and votes * 2 >= len(reads)
        if lv < target and confident:
            self._raid_climb = True
            self.log_info(f"续盘判级 {lv} 低于目标 {target}（{votes}/{len(reads)} 张）→ 本盘不退四，杀完升级")
        else:
            self._raid_climb = False
            if lv < target:
                self.snapshot("等级读数分歧")  # 读数置信度不足时留证备查
            self.log_info(f"续盘判级 {lv}（目标 {target}，{votes}/{len(reads)} 张）→ 维持退四保级")

    def _personal_downgrade(self, target, group_rows, broken_cards, retreat_fn, refresh_fn, max_pages=6):
        """判断盘面结界等级并按目标等级执行降级或设置爬升标记。
        当盘面众数高于 target 时，对未破卡逐张进入即退再刷新换盘（每页 -1 级，刷新冷却中原地等待、
        不绕寮以保持降级连续，退出时恢复原标志）；低于 target 且众数可信（读数 ≥3、众数得票 ≥3 且过半）
        时置 self._raid_climb = True（暂停退四打满升级），其余情况置 False 维持保级。
        返回 'ok'=已达目标/无需降级，'skip'=读不到等级，'stuck'=刷新不可用，'cap'=连降达上限，'capped'=命中每日上限。"""
        saved = self.ryou_may_have_work
        self.ryou_may_have_work = False
        try:
            for page in range(1, max_pages + 1):
                lv = self._board_level_majority()
                if lv is None:
                    self._raid_climb = False   # 读不到：不冒险，维持保级
                    self.log_warning("盘面结界等级读不到（画面可能被遮挡或盘面未渲染完），本盘不再重复判级，换新盘后再试")
                    return 'skip'
                if lv <= target:
                    if lv < target:
                        reads = getattr(self, '_last_level_reads', [])
                        votes = reads.count(lv)
                        # 要求读数 ≥3 且众数得票 ≥3 并过半，兼顾 OCR 偶发杂音与保级安全默认
                        confident = len(reads) >= 3 and votes >= 3 and votes * 2 >= len(reads)
                        self._raid_climb = confident
                        if confident:
                            self.log_info(f"结界等级 {lv} 低于目标 {target}"
                                          f"（{votes}/{len(reads)} 张读数为 {lv}）→ 本盘不退四，打满升级")
                        else:
                            self.snapshot("等级读数分歧")
                            self.log_info(f"结界等级 {lv} 低于目标 {target}，但众数得票不足"
                                          f"（{votes}/{len(reads)} 张：{sorted(set(reads))}）→ 维持退四保级")
                    else:
                        self._raid_climb = False
                        if page > 1:
                            self.log_info(f"结界等级已降到 {lv}（≤ 目标 {target}），恢复保级")
                    return 'ok'
                self._raid_climb = False   # 高于目标走降级流程，保级/爬升语义都退出
                self.log_info(f"盘面结界等级 {lv} 高于目标 {target}，降级第 {page} 页：未破卡逐张进入即退"
                              f"（每人退一次），退完刷新（-1 级/页）")
                retreats = 0
                for card, rect in group_rows.items():
                    if card in broken_cards:
                        continue  # 跳过已破卡，对其余未破卡逐张退战
                    x, y = self._rect_random_point(rect)
                    for _try in range(2):
                        if retreat_fn(x, y):
                            retreats += 1
                            self.log_info(f"降级退战 {retreats}：第 {card} 张")
                            break
                        self.log_info(f"第 {card} 张退战没完成，重试一次")
                        # 退战命中每日上限时立即中止，避免对剩余卡片无效重试
                        if self._daily_capped('突破'):
                            self.log_info("突破今日次数已达上限，降级中止")
                            return 'capped'
                self.log_info(f"本页共退 {retreats} 次，刷新换盘（冷却固定 5 分钟，冷却中原地等待）")
                if self._daily_capped('突破'):
                    # 命中每日上限后无法继续降级，提前中止交由调用方收尾
                    self.log_info("突破今日次数已达上限，降级中止")
                    return 'capped'
                if not refresh_fn():
                    self.log_warning("刷新不可用，提前结束降级")
                    return 'stuck'
            self.log_warning(f"连降 {max_pages} 页仍未到目标等级，停止降级（防等级识别卡死空转）")
            return 'cap'
        finally:
            self.ryou_may_have_work = saved

    # 个人突破 3×3 目标卡片点击区域与「破」角标搜索区域
    _PERSONAL_GROUP_ROWS = {
        1: (0.19, 0.22, 0.35, 0.36),
        2: (0.44, 0.22, 0.60, 0.35),
        3: (0.71, 0.22, 0.86, 0.35),
        4: (0.18, 0.41, 0.35, 0.54),
        5: (0.45, 0.41, 0.61, 0.54),
        6: (0.71, 0.42, 0.87, 0.54),
        7: (0.18, 0.60, 0.35, 0.73),
        8: (0.45, 0.60, 0.61, 0.72),
        9: (0.71, 0.60, 0.87, 0.73),
    }
    _PERSONAL_FINISH_BOX = (0.11, 0.20, 0.88, 0.73)

    def _scan_personal_broken(self):
        """扫描个人突破盘面的「破」角标，返回归位后的卡号集合（1~9）。"""
        hits = self.find_feature(
            "Real_Raid_Finish",
            box=self.box_of_screen(*self._PERSONAL_FINISH_BOX),
            threshold=0.7,
        )
        return {self._personal_card_of(b) for b in hits}

    def _try_refresh_board(self, state, allow_repeat=False):
        """棋盘无目标时点击「刷新」更换对手；刷新无效或转寮消冷却时返回 False。
        冷却中解析倒计时并按寮突破状态决定绕寮或原地等待，刷新成功后重置新盘状态。
        allow_repeat=True 用于降级流程逐页刷新，跳过常规循环的重复刷新护栏。"""
        if allow_repeat:
            state.refreshed_once = False
        if state.refreshed_once:
            self.log_warning("刷新后仍无可挑战目标，提前结束个人突破")
            return False
        state.refreshed_once = True
        self.log_warning("棋盘上已无可挑战目标，点击刷新更换对手")
        box = self.box_of_screen(0.70, 0.76, 0.92, 0.95)
        hit = self.wait_ocr(match=re.compile(r'刷新'), box=box, raise_if_not_found=False, time_out=4)
        if not hit:
            return False
        m = re.search(r'刷新\D*(\d{1,2})[:：分]\s*(\d{1,2})?', hit[0].name)
        if m:  # 冷却中：解析剩余 mm:ss（固定5分钟冷却，OCR 误读也不会等超过5分半）
            mm = int(m.group(1))
            ss = int(m.group(2)) if m.group(2) else 0
            if self.ryou_may_have_work and not self.ryou_detoured:
                # 寮突破还有可打的：转去打寮突破消耗冷却，每次冷却只转一次防空跑
                self.ryou_detoured = True
                self.log_info(f"刷新冷却约 {mm}分{ss}秒，先转寮突破，回头再刷新")
                return False
            wait_s = min(mm * 60 + ss + 15, 320)
            self.log_info(f"刷新冷却中，原地等待 {wait_s} 秒后自动刷新")
            self.sleep(wait_s)
        # 可用（或冷却已结束）：点击刷新
        if not self.wait_click_ocr(match=re.compile(r'刷新(?![\d:])'), box=box,
                                   raise_if_not_found=False, time_out=4, after_sleep=1.2):
            return False
        # 确认弹窗正文也含「确定」，搜索框收紧到按钮行避免误点正文
        self.ocr_and_click('确定', box=self.box_of_screen(0.35, 0.54, 0.70, 0.72), time_out=5)
        state.reset_board()
        state.retry = 0
        state.empty_streak = 0
        self.count = 1
        self.forward = True
        self.ryou_detoured = False  # 新盘新冷却，转寮机会重置
        self.sleep(random.uniform(1.0, 1.5))
        return True

    def _run_personal_level_check(self, state, broken_cards):
        """对完整新盘执行一次结界等级判定与降级，返回 False 表示命中每日上限。"""
        res = self._personal_downgrade(
            self._num_config("Raid Level", 0),
            self._PERSONAL_GROUP_ROWS,
            broken_cards,
            self._raid_retreat_once,
            lambda: self._try_refresh_board(state, allow_repeat=True),
        )
        # 本盘判级结束后锁定不再重复判级，待换新盘后重置
        if res in ('ok', 'stuck', 'cap', 'skip', 'capped'):
            state.dg_block = True
        return res != 'capped'

    def _init_raid_session(self, max_attacks):
        """初始化个人突破会话：校验票数、识别初始盘面与方向、上锁阵容并完成入口判级。
        返回 _RaidSessionState；若票数不足或入口降级命中每日上限则返回 None。"""
        self.personal_wait_refresh = False  # 整盘无目标且刷新冷却时置 True，供外层在寮突破后回头再试
        # 核对个人页签并读取右上角票数 HUD，读不到时沿用上次票数
        tickets_now = self._personal_tickets()
        if tickets_now is None:
            pass  # 读不到票数 HUD 时沿用上次票数继续
        elif tickets_now >= self.config["Tickets"]:
            self.log_info("开打开打")
        else:
            self.log_info("票数不够")
            return None
        self.log_info("进入battle")
        self.count = 1
        self.trigger_count = 1

        res = self.find_feature("Real_Raid_Finish", box=self.box_of_screen(*self._PERSONAL_FINISH_BOX), threshold=0.7)
        lens = len(res)
        if lens == 0:
            # 入口空扫等待 0.8s 复核一次，防止单帧遮挡或结算残留将续盘误判为全新盘
            self.sleep(0.8)
            res = self.find_feature("Real_Raid_Finish", box=self.box_of_screen(*self._PERSONAL_FINISH_BOX), threshold=0.7)
            lens = len(res)
            if lens > 0:
                self.log_info(f"入口空扫复核到 {lens} 个破标——单帧抖动，按续盘恢复")
        # 按已有破标纵向分布判定续打方向，新盘默认正向
        if lens > 0:
            ys = [b.y for b in res]
            self.log_info(f"ys: {ys}")
            self.forward = sum(ys) / len(ys) < self.frame.shape[0] * 0.43  # 偏上=正着，偏下=倒着
        else:
            self.forward = True

        # 若已有破标数与票数之和恰好为 9 的倍数，则少打 1 场，保证盘面至少留 1 个目标
        if (lens + self.tickets) % 9 != 0:
            attack_num = self.tickets
        else:
            attack_num = self.tickets - 1
        if max_attacks is not None and attack_num > max_attacks:
            # 外层长任务（困28突破循环）按剩余时间截断本轮场数，打完交回外层决策
            self.log_info(f"时间余量限制本轮最多打 {max_attacks} 场（原计划 {attack_num} 场）")
            attack_num = max_attacks
        self.log_info(f"方向={'正' if self.forward else '倒'} lens={lens} tickets={self.tickets} 本轮打{attack_num}次")
        # 按当前破标数定位下一目标序号，取模防止 9 破时越界（卡片序号仅含 1~9）
        self.count = lens % 9 + 1
        # 队伍已在阶段外通过「队伍预设」面板切换，进场保持锁定阵容直进战斗
        self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)

        state = _RaidSessionState(attack_num=attack_num, saw_broken=lens > 0)
        # 结界等级调控：完整新盘（无破标）执行判级与降级，续盘仅判爬升；每个新盘只判一次
        self._raid_climb = False
        target_level = self._num_config("Raid Level", 0)
        if target_level > 0:
            if lens == 0:
                if not self._run_personal_level_check(state, {self._personal_card_of(b) for b in res}):
                    return None  # 命中每日上限，直接交由调用方按标记收尾
            else:
                self.log_info(f"本盘已打过 {lens} 张（续盘），只在完整新盘降级——跳过降级，继续正常打")
                # 续盘不降级，仅判断是否需要爬升（暂停退四）
                self._judge_climb_only(target_level)
        return state

    def _sync_board_state(self, state):
        """同步当轮盘面状态：扫描破标、处理换盘重置与新盘判级、统计历史失败标记。
        返回 (broken_now, failed_now)；新盘降级命中每日上限时返回 (None, None)。"""
        broken_now = self._scan_personal_broken()
        if broken_now:
            state.saw_broken = True
        else:
            if state.saw_broken:
                # 由有破标变为无破标时等待 0.8s 复核，排除单帧抖动后确认换新盘并重置盘面状态
                self.sleep(0.8)
                broken_now = self._scan_personal_broken()
                if broken_now:
                    state.saw_broken = True  # 复核看到破标 → 刚才是抖动，不算换新盘
                else:
                    state.reset_board()
            # 新盘执行一次等级判定
            if not state.dg_block and self._num_config("Raid Level", 0) > 0:
                if not self._run_personal_level_check(state, set()):
                    return None, None

        # 换盘判定落定后扫描历史失败标记：未在本会话交手过的标记卡每处按 2 败抵扣退四预算，
        # 且盘上仍有其他未败可打目标时先跳过（只剩标记卡时照打）
        failed_now = self._failed_marks(self._personal_card_of, self._PERSONAL_FAIL_BOX)
        new_marks = sorted(failed_now - state.marker_counted - state.touched)
        for mk in new_marks:
            state.marker_counted.add(mk)
            state.page_losses += 2
            self.log_info(f"第 {mk} 张卡带历史失败标记（此前已败，按 2 败计），本盘败数累计 {state.page_losses}")
        if new_marks and not RealmRaidTask._personal_fail_evidence_done:
            RealmRaidTask._personal_fail_evidence_done = True  # 首次识别到历史失败标记时留证一次
            self.snapshot("个人页-历史失败标记")
        return broken_now, failed_now

    def _pick_target_or_skip(self, state, broken_now, failed_now):
        """定位当前目标并判定是否跳过、刷新或绕盘换向。
        返回 ('fight', target) | ('continue', None) | ('break', None)。"""
        target = self.count if self.forward else (10 - self.count)
        skip_reason = None
        # 统计除当前目标外未破、未败且可点击的其他目标，用于决定是否延后历史失败标记卡
        viable_others = [
            c for c in self._PERSONAL_GROUP_ROWS
            if c != target and c not in broken_now
            and c not in state.dead_targets and c not in failed_now and c not in state.touched
            and c not in state.unattackable
        ]
        if target in state.dead_targets:
            skip_reason = "此前挑战失败"
        elif target in broken_now:
            skip_reason = "已破"
        elif target in failed_now and target not in state.touched and viable_others:
            skip_reason = "历史战败标记（先打没败过的）"
        if not skip_reason:
            return 'fight', target

        deferred_mark = skip_reason.startswith("历史战败标记")
        state.retry = 0  # 切换目标时重置重试计数
        if deferred_mark:
            # 延后的历史标记卡仍可挑战，不计入连续不可挑战计数
            self.log_info(f"第 {target} 个{skip_reason}，稍后再打")
        else:
            state.empty_streak += 1
            self.log_info(f"第 {target} 个{skip_reason}，跳过（已连续 {state.empty_streak} 个目标无法挑战）")
            if state.empty_streak >= 9:
                if not self._try_refresh_board(state):
                    self.personal_wait_refresh = True
                    return 'break', None
                return 'continue', None  # 刷新成功：整盘换新，从第1个重新开始
        self.count = self.count % 9 + 1
        if self.count == 1:
            # 绕盘一圈回到 1：翻面换向，死亡标记保留至刷新时清空，换向后重置连续跳过计数
            self.forward = not self.forward
            state.retreated = False
            state.empty_streak = 0
        return 'continue', None

    def _run_retreat_four(self, state, target, x, y, broken_now):
        """满足最后一张可打目标且非爬升模式时执行退四保级。
        退战不消耗突破券，预算按 max(0, 4 - 本盘已败数) 扣减；命中每日上限返回 False。"""
        others_unbroken = [c for c in self._PERSONAL_GROUP_ROWS if c not in broken_now and c != target]
        if not (all(c in state.dead_targets or c in state.unattackable for c in others_unbroken)
                and not state.retreated and not self._raid_climb):
            return True
        state.retreated = True
        budget = max(0, 4 - state.page_losses)
        if budget:
            for i in range(budget):
                if self._raid_retreat_once(x, y):
                    # 退战计为一场战败并记入 touched，避免后续把退战产生的失败标记当作历史标记重复计败
                    state.touched.add(target)
                    state.page_losses += 1
                    self.log_info(f"保级退战第 {i + 1}/{budget} 次完成（本盘已败 {state.page_losses} 场）")
                else:
                    self.log_warning(f"保级退战第 {i + 1}/{budget} 次没完成（下一次继续尝试）")
                    if self._daily_capped('突破'):
                        return False  # 命中每日上限，中止退战并收尾
        else:
            self.log_info(f"本盘已败 {state.page_losses} 场，退战预算用完，直接击杀")
        return True

    def _enter_raid_target(self, state, target, x, y):
        """点击目标卡片并进攻，处理补锁、每日上限检测及首战准备/自动检查。
        返回 'entered' | 'capped' | 'not_started'。"""
        if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                             box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                             raise_if_not_found=False, time_out=6):
            if state.relock_once:
                self.log_info("锁住阵容")
                self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)
                state.relock_once = False
            self.sleep(0.5)
            self.click_relative(x, y, after_sleep=0.5)
            self.log_info(f"click: {x}, {y}")
            self.log_info("进攻")
        started = self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                          box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                          raise_if_not_found=False, time_out=self._ATTACK_WAIT)
        if not started:
            # 模板未命中「进攻」时补点一次卡片并用 OCR 兜底（处理页面过渡漏点或按钮识别失败）
            self.click_relative(x, y, after_sleep=0.5)
            started = bool(self.wait_click_ocr(match=re.compile("进攻"), time_out=self._ATTACK_WAIT,
                                               box=self.box_of_screen(0.22, 0.42, 0.99, 0.98)))
            if started:
                self.log_info("模板没认出进攻按钮，再点一次卡片后用 OCR 找到了")
        if not started:
            return 'not_started'

        state.empty_streak = 0
        state.touched.add(target)  # 标记本会话已交手，后续不再按失败标记重复计败
        self.log_info(f"点击第 {target} 个")
        # 点「进攻」后立即检测每日上限提示，命中则直接结束个人阶段
        if self._raid_cap_hit('个人阶段'):
            return 'capped'

        if self.trigger_count == 1 and not state.team_ready:
            self.log_info("进入检测1")
            # 队伍已在阶段外换好，锁定直进战斗；若意外停在准备界面，点击「准备」直接开战
            if self.wait_click_ocr(match=re.compile(r'准备|挑战'),
                                   box=self.box_of_screen(0.78, 0.68, 1.0, 0.95),
                                   raise_if_not_found=False, time_out=2, after_sleep=1):
                self.log_info("首战停在准备界面，已点击准备开战")
                state.relock_once = True
            state.team_ready = True

            self.log_info("检测是否为自动")
            self.change_auto(self.green, self.GreenNum)
        else:
            self.click_green(self.green, self.GreenNum)
        return 'entered'

    def _handle_unattackable_target(self, state, target):
        """记录无法进入战斗的目标，连续满 9 个时尝试刷新换盘。
        返回 'advance' | 'continue' | 'break'。"""
        state.empty_streak += 1
        state.unattackable.add(target)  # 两次尝试均未找到进攻按钮，从可打目标判定中剔除
        state.retry = 0
        self.log_warning(f"第 {target} 个目标没找到进攻，跳过（已连续 {state.empty_streak} 个目标无法挑战）")
        if state.empty_streak >= 9:
            if not self._try_refresh_board(state):
                self.personal_wait_refresh = True
                return 'break'
            return 'continue'  # 刷新成功：整盘换新，从第1个重新开始
        return 'advance'

    def _settle_raid_battle(self, state, target):
        """等待战斗结算并更新失败标记、重试计数与退四预算。
        返回 'retry'（战败需重试同一目标）或 'done'（本场结算完成）。"""
        # 突破战斗失败不消耗挑战券：先重试同一目标，重试用尽才跳过；超时重扫破标判胜负
        res = self.Find_finish(self.BattleTime)
        if res == 2:
            state.page_losses += 1  # 每战败一场计入本盘败数
            if state.retry < 1:
                state.retry += 1
                self.log_warning(f"第 {target} 个战斗失败，重试同一目标（第 {state.retry}/1 次）")
                return 'retry'
            state.dead_targets.add(target)
            state.retry = 0
            self.log_warning(f"第 {target} 个重试后仍失败，跳过")
        elif res == 3:
            # 战斗超时时重扫破标：目标已破说明实际获胜（如结算遮挡导致超时），按胜利计
            broken_rescan = self._scan_personal_broken()
            if target in broken_rescan:
                res = 1
                self.log_info(f"第 {target} 个战斗超时但目标已破（结算被遮挡拖到超时），按胜利计")
            else:
                state.page_losses += 1  # 超时且未破按 1 场战败计入本盘败数
                state.dead_targets.add(target)
                state.retry = 0
                self.log_warning(f"第 {target} 个战斗超时，跳过")
        if res == 1:
            state.retry = 0
            state.refreshed_once = False
            if self.count % 3 == 0:
                # 每 3 胜单帧检测可能出现的勾玉结算界面，命中则点击关闭
                self.log_info(f"方向={'正' if self.forward else '倒'}，第 {self.count} 个挑战，出现了勾玉结算")
                if hit := self.find_one('Battle_Finish', threshold=0.7,
                                        box=self.box_of_screen(0.39, 0.57, 0.62, 0.88)):
                    self.sleep(1)
                    self.click(hit, after_sleep=1)
        return 'done'

    def _advance_raid_turn(self, state):
        """推进单轮挑战计数、第 9 格翻面换向并触发战间短休。"""
        self.log_info(f"第 {self.count} 个挑战 总共{self.tickets} 第 {self.trigger_count} 次战斗")
        if self.count == 9:
            # 打完第 9 个目标后翻面换向并重置本轮退四与连续跳过计数；死亡标记保留至刷新时清空
            self.forward = not self.forward
            state.retreated = False
            state.empty_streak = 0
        self.count = self.count % 9 + 1
        self.trigger_count += 1
        self._grind_rest("结界突破")

    def realmraid_battle(self, max_attacks=None):
        state = self._init_raid_session(max_attacks)
        if state is None:
            return False

        while self.trigger_count <= state.attack_num:
            self.handle_coop_invite()
            self.remember_frame()  # 缓存当前帧供异常留证

            broken_now, failed_now = self._sync_board_state(state)
            if broken_now is None:
                return False

            action, target = self._pick_target_or_skip(state, broken_now, failed_now)
            if action == 'break':
                break
            if action == 'continue':
                continue

            x, y = self._rect_random_point(self._PERSONAL_GROUP_ROWS[target])
            if not self._run_retreat_four(state, target, x, y, broken_now):
                return False

            enter_status = self._enter_raid_target(state, target, x, y)
            if enter_status == 'capped':
                return False
            if enter_status == 'entered':
                if self._settle_raid_battle(state, target) == 'retry':
                    continue
            else:
                miss_action = self._handle_unattackable_target(state, target)
                if miss_action == 'break':
                    break
                if miss_action == 'continue':
                    continue

            self._advance_raid_turn(state)
        return True

    # 寮页左下「阵容」木牌按钮（金色挂锁图标 ≈0.17,0.86；搜索框覆盖整个按钮）
    _RYOU_LOCK_BOX = (0.12, 0.78, 0.30, 0.95)

    @staticmethod
    def _ryou_lock_mask(mat):
        """生成寮页阵容锁图标的菱形掩码，仅保留菱形内部挂锁区域参与模板匹配，
        屏蔽外围会随界面主题变化的面板底色。"""
        h, w = mat.shape[:2]
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        keep = (np.abs(xs - w / 2) / (w * 0.4375) + np.abs(ys - h / 2) / (h * 0.4444)) <= 0.97
        out = np.zeros((h, w), np.uint8)
        out[keep] = 255
        return out

    def _ryou_lock_state(self, time_out=2.0):
        """识别寮页阵容锁状态，返回 ('locked' | 'unlocked' | None, 命中框)。
        使用已锁/未锁成对模板配合菱形掩码匹配（阈值 0.8）；两者均未命中时返回 (None, None)。"""
        def scan():
            hits = self.find_feature(['RealmRaid_Ryou_Lock', 'RealmRaid_Ryou_Not_Lock'], threshold=0.8,
                                     box=self.box_of_screen(*self._RYOU_LOCK_BOX),
                                     mask_function=self._ryou_lock_mask)
            return max(hits, key=lambda b: b.confidence) if hits else None

        hit = self.wait_until(scan, time_out=time_out, settle_time=0, raise_if_not_found=False)
        if hit is None:
            return None, None
        return ('locked' if hit.name == 'RealmRaid_Ryou_Lock' else 'unlocked'), hit

    _RYOU_COUNT_BOX = (0.10, 0.775, 0.18, 0.055)   # 寮页左下角「击败次数：x/6」：x, y, 宽, 高（相对坐标）

    def _ryou_attempts(self):
        """识别寮页左下角「击败次数：x/6」中的剩余可进攻次数，返回 int；读不到返回 None。
        调用 box_of_screen 时宽高需通过关键字参数 width/height 传入。"""
        try:
            x, y, w, h = self._RYOU_COUNT_BOX
            hits = self.ocr(match=re.compile(r'击败次数[:：]\s*\d\s*/\s*\d'),
                            box=self.box_of_screen(x, y, width=w, height=h)) or []
            for b in hits:
                m = re.search(r'(\d)\s*/\s*(\d)', b.name or '')
                if m:
                    return int(m.group(1))
        except Exception as e:
            self.log_warning(f"读取寮突破剩余次数失败: {e}")
        return None

    def _ryou_reenter(self):
        """卡片面板滞留时通过回主页再重进寮页来关闭面板。"""
        self.log_info("回主页后重新进入寮突破页（关掉卡片面板）")
        self.Back_Home()
        if self.RealmRaid_page():
            self.click_relative(0.95, 0.6)  # 右侧「阴阳寮」页签
            self.sleep(0.5)

    # ---------- 失败标记识别与寮突破失败名单 ----------
    # 寮突破结合当日失败名单（<配置目录>/ryou_failed.json，按 05:00 换日）与画面失败标记跳过打输过的目标；
    # 个人突破复用同一失败标记模板统计重启前的历史败数，并优先跳过历史失败卡。
    _RYOU_FAIL_FEATURE = 'RealmRaid_Ryou_Fail'
    _RYOU_FAIL_BOX = (0.32, 0.16, 0.87, 0.92)       # 寮页失败标记搜索区域
    _PERSONAL_FAIL_BOX = (0.11, 0.15, 0.92, 0.76)   # 个人页失败标记搜索区域（右界留足余量以覆盖第 3 列）
    _personal_fail_evidence_done = False             # 进程内首次识别到历史失败标记时留证一次
    _RYOU_NAME_X = (0.395, 0.655)                    # 寮页两列卡片寮名区域 x 起点
    _RYOU_NAME_Y = (0.215, 0.405, 0.595, 0.78)       # 寮页四行卡片寮名区域 y 起点
    _RYOU_NAME_W, _RYOU_NAME_H = (0.135, 0.15), 0.07 # 寮名区域宽高（右列略宽以容纳长寮名）

    def _failed_marks(self, card_of, box):
        """画面上带失败标记的卡号集合。card_of(命中框) → 卡号；box = (x1, y1, x2, y2)。模板不在资产目录 → 空集。"""
        if not self.feature_exists(self._RYOU_FAIL_FEATURE):
            return set()
        return {card_of(b) for b in self.find_feature(self._RYOU_FAIL_FEATURE,
                                                      box=self.box_of_screen(*box), threshold=0.8)}

    def _personal_card_of(self, b):
        """个人突破页：把卡片右缘的标记命中（「破」标/失败标记，同一位置体系）按中心位置归到 3x3 网格的 1~9 号。"""
        bx = (b.x + b.width / 2) / self.frame.shape[1]
        by = (b.y + b.height / 2) / self.frame.shape[0]
        col = 0 if bx < 0.38 else (1 if bx < 0.66 else 2)
        row = 0 if by < 0.39 else (1 if by < 0.575 else 2)
        return row * 3 + col + 1

    def _ryou_card_of(self, b):
        """把卡片右上角的一个标记命中（「破」/失败）按中心位置归到 1~8 号卡（2 列 × 4 行）。"""
        bx = (b.x + b.width / 2) / self.frame.shape[1]
        by = (b.y + b.height / 2) / self.frame.shape[0]
        col = 0 if bx < 0.66 else 1
        row = 0 if by < 0.34 else (1 if by < 0.53 else (2 if by < 0.72 else 3))
        return row * 2 + col + 1

    def _ryou_card_name(self, card):
        """读第 card 张卡上的寮名（OCR，去掉空白）；读不到返回 ''。"""
        row, col = (card - 1) // 2, (card - 1) % 2
        try:
            # 宽高必须用关键字传（框架 box_of_screen 的第 3、4 个位置参数是终点坐标）
            hits = self.ocr(box=self.box_of_screen(self._RYOU_NAME_X[col], self._RYOU_NAME_Y[row],
                                                   width=self._RYOU_NAME_W[col], height=self._RYOU_NAME_H), threshold=0.6) or []
        except Exception:
            return ''
        if not hits:
            return ''
        return re.sub(r'\s+', '', max(hits, key=lambda b: b.confidence).name or '')

    @staticmethod
    def _ryou_game_day(now=None):
        """返回寮突破按 05:00 换日口径的游戏日字符串（YYYY-MM-DD）。
        与基类 _game_day 语义相同，在此保留独立实现以贴合寮突破 05:00 换日的寮作息判定。"""
        d = (now or datetime.now()) - timedelta(hours=5)
        return f'{d.year:04d}-{d.month:02d}-{d.day:02d}'

    @staticmethod
    def _ryou_failed_path():
        from ok.util.config import Config
        return os.path.join(Config.config_folder, 'ryou_failed.json')

    def _ryou_failed_today(self):
        """今天（按 05:00 换日）打输过的寮名；文件缺失/是别的日子的/损坏 → 空集。"""
        try:
            with open(self._ryou_failed_path(), encoding='utf-8') as f:
                data = json.load(f)
            if data.get('day') == self._ryou_game_day():
                return {str(n) for n in data.get('names') or []}
        except Exception:
            pass
        return set()

    def _ryou_failed_add(self, name):
        """把打输的寮名记进今日名单（名字为空就不记）。"""
        if not name:
            return
        try:
            names = self._ryou_failed_today()
            if name in names:
                return
            names.add(name)
            path = self._ryou_failed_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'day': self._ryou_game_day(), 'names': sorted(names)}, f, ensure_ascii=False, indent=2)
            self.log_info(f"已记入今日寮突破失败名单：{name}")
        except Exception as e:
            self.log_warning(f"写入寮突破失败名单失败: {e}")

    def ryoutoppa_battle(self):
        self.ryou_certainly_done = False  # 战斗结束（对手全部打完）时置 True；次数耗尽/挑战失败保持 False 以便下轮再查恢复
        self.count = 1
        # 重置本阶段战斗计数，确保首战检测与补锁时机独立于个人阶段
        self.trigger_count = 1
        # 8 张寮卡按 2 列 × 4 行排列
        group_rows = {
            1: (0.40, 0.20, 0.57, 0.35),
            2: (0.67, 0.21, 0.83, 0.35),
            3: (0.40, 0.40, 0.56, 0.53),
            4: (0.67, 0.39, 0.83, 0.53),
            5: (0.40, 0.59, 0.56, 0.72),
            6: (0.67, 0.59, 0.83, 0.72),
            7: (0.40, 0.775, 0.56, 0.895),
            8: (0.67, 0.775, 0.83, 0.895),
        }
        unlocked_by_us = False
        if self.config["Preset Enable"]:
            # 队伍已在阶段外通过「队伍预设」切换，这里兜底确保寮阵容已锁定；
            # 仅识别到「未锁」时点击上锁，识别不到则不动，若停在准备界面由首战检测开战并补锁
            self.wait_feature('RealmRaid_Feature', threshold=0.7,
                              box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                              raise_if_not_found=False, time_out=6)
            state, box = self._ryou_lock_state()
            if state == 'locked':
                self.log_info("寮阵容已锁定")
            elif state == 'unlocked':
                self.click(box, after_sleep=0.8)
                if self._ryou_lock_state(time_out=3)[0] == 'locked':
                    self.log_info("寮阵容原本未锁，已点击「阵容」上锁")
                else:
                    self.log_warning("点击「阵容」后未确认上锁图标；若停在准备界面会由「进入检测1」开战并补锁")
            else:
                self.log_info("寮阵容锁图标未识别（两种图标都没到 0.8），不动；若实际未锁会走准备界面自动开战并补锁")
                self.snapshot("寮页-锁图标未识别")

        # 寮突破策略：按破标归位 8 卡，跳过带失败标记或当日失败名单的寮；
        # 打赢继续打同一张，打输/超时重试一次（重试不受标记与名单限制），再输则本轮跳过并记入今日失败名单；
        # 点进攻未进入战斗时，有剩余次数则跳过该卡并重进关面板，无次数则结束寮阶段。
        skipped = set()
        retried = set()        # 本次会话里已经重试过一次的卡
        retry_target = 0       # 刚打输、正等着重试一次的卡号
        failed_today = self._ryou_failed_today()   # 之前别的会话里打输过的寮名：进页面就不再试
        while True:
            self.handle_coop_invite()
            self.remember_frame()
            if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                 box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                 raise_if_not_found=False, time_out=6):
                self.log_info("进入突破页面")
            else:
                self.log_info('找不到突破')
            stamps = self.find_feature("Real_Raid_Finish",
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                       threshold=0.7)
            lens = len(stamps)
            self.log_info(f"当前已经检测到{lens}已经击破")
            if lens >= 8:
                self.log_info("战斗结束")
                self.ryou_certainly_done = True
                self.snapshot("寮页-全破")
                return True
            broken = {self._ryou_card_of(b) for b in stamps}  # 按「破」标中心位置归到 2 列 × 4 行
            # 限次时段每轮先查剩余次数，为 0 直接结束；读不到则由点进攻后的面板检查兜底
            if _in_ryou_limited_window():
                left_now = self._ryou_attempts()
                if left_now == 0:
                    self.log_info("次数耗尽结束战斗")
                    self.snapshot("寮页-次数耗尽")
                    return True
            if retry_target:
                # 上一场刚打输的那张卡：重试一次，不受失败标记/名单限制
                target, name = retry_target, self._ryou_card_name(retry_target)
                retry_target = 0
                self.log_info(f"重试第 {target} 个")
            else:
                failed_marks = self._failed_marks(self._ryou_card_of, self._RYOU_FAIL_BOX)  # 之前打输过的卡
                if failed_marks:
                    self.log_info(f"画面上带失败标记的卡：{sorted(failed_marks)}，不打")
                todo = [c for c in group_rows if c not in broken and c not in skipped and c not in failed_marks]
                if not todo:
                    self.log_warning(f"没有可挑战的寮突破对手（已破 {lens} 张，其余不可挑战）")
                    self.snapshot("寮页-无可挑战对手")
                    return False
                # 之前打输过的寮按名字跳过，不点（寮名读不出的卡照常打）
                target, name = 0, ''
                for c in todo:
                    n = self._ryou_card_name(c)
                    if n and n in failed_today:
                        self.log_info(f"第 {c} 个「{n}」今天已打输过，跳过")
                        skipped.add(c)
                        continue
                    target, name = c, n
                    break
                if not target:
                    self.log_warning(f"没有可挑战的寮突破对手（已破 {lens} 张，其余今天都打输过）")
                    self.snapshot("寮页-无可挑战对手")
                    return False
            if unlocked_by_us and self.trigger_count == 2:
                # 第二次战斗前重新点击「阵容」锁回阵容，后续战斗直进
                if self.wait_click_ocr(match=re.compile(r'阵容'),
                                       box=self.box_of_screen(*self._RYOU_LOCK_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=0.5):
                    self.log_info("已点击阵容按钮重新锁住阵容")
                unlocked_by_us = False
            x, y = self._rect_random_point(group_rows[target])
            self.sleep(1)
            self.click_relative(x, y, after_sleep=0.5)
            started = False
            if self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                       raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                self.log_info(f"挑战第 {target} 个")
                self.sleep(0.3)
                started = True
            else:
                self.click_relative(x, y, after_sleep=0.5)
                if self.wait_click_ocr(match=re.compile("进攻"),
                                       time_out=self._ATTACK_WAIT,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                    self.log_info(f"挑战第 {target} 个")
                    started = True
            if not started:
                # 「进攻」按钮始终在卡片面板里——找不到说明未弹出面板，跳过该卡
                self.log_info(f"点了第 {target} 张卡没有弹出进攻面板，换下一张")
                self.snapshot(f"寮页-第{target}个未弹面板")
                skipped.add(target)
                continue
            # 点「进攻」后先检测每日上限提示（不限时段），命中即干净收尾
            if self._raid_cap_hit('寮阶段'):
                return True
            if _in_ryou_limited_window() \
                    and self.ocr(match=re.compile("进攻"),
                                 box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                # 点进攻后面板仍存在表示未进入战斗，根据剩余次数区分单卡不可挑战与次数耗尽
                left = self._ryou_attempts()
                if left:
                    self.log_warning(f"第 {target} 个点了进攻没进战斗（剩余次数 {left}），这张卡不可挑战，换下一张")
                    self.snapshot(f"寮页-第{target}个未开战")
                    skipped.add(target)
                    self._ryou_reenter()  # 面板还开着：回主页再进寮页把它关掉
                    continue
                self.log_info("次数耗尽结束战斗")
                self.snapshot("寮页-次数耗尽")
                return True

            if self.trigger_count == 1:
                self.log_info("进入检测1")
                # 队伍已在阶段外换好（「队伍预设」面板），锁定直进战斗；万一停在准备界面则点「准备」直接开战
                if self.wait_click_ocr(match=re.compile(r'准备|挑战'),
                                       box=self.box_of_screen(0.78, 0.68, 1.0, 0.95),
                                       raise_if_not_found=False, time_out=2, after_sleep=1):
                    self.log_info("首战停在准备界面，已点击准备开战")
                    # 解锁态开战，第二战前点「阵容」锁回
                    unlocked_by_us = True

                self.log_info("检测是否为自动")
                self.change_auto(self.green, self.GreenNum)
            else:
                self.click_green(self.green, self.GreenNum)

            res = self.Find_finish(self.BattleTime)
            if res == 1:
                self.log_info(f"第{target}个 挑战成功，继续")
                self.count += 1
                self.trigger_count += 1
                self._grind_rest("寮突破")
            elif res in (2, 3):
                # 战败或超时的卡重试一次，再败则本轮跳过并记入今日失败名单
                why = "挑战失败" if res == 2 else "挑战超时"
                self.trigger_count += 1
                if target not in retried:
                    retried.add(target)
                    retry_target = target
                    self.log_warning(f"第{target}个 {why}，重试一次")
                    continue
                skipped.add(target)
                self.snapshot(f"寮页-第{target}个失败")
                self.log_warning(f"第{target}个 重试仍{why}，本轮不再打" + (
                    f"，记入今日失败名单「{name}」" if name else "（寮名没读出，下次进页面没法按名字跳过）"))
                self._ryou_failed_add(name)
