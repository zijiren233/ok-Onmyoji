import re
import time

from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.feature_mask import apply_feature_masks

_TITLE_RE = re.compile('罪狱试炼')
_REMAIN_RE = re.compile(r'剩余\d+次')


class GameEventsBattleTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 场数由剩余次数与最多场数取小值驱动，移除无效的「挑战时限」配置项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
最新活动爬塔「罪狱试炼」（体验服锚点）：庭院蓝鸟活动入口（动态图标，单模板+圆内蒙版
跨动画相位匹配）→ 活动主界面 → 罪狱试炼 → 锁定阵容连打，打赢一场消耗 1 张每日票
（战斗失败不消耗票，自动重试，连败 3 场放弃），打到剩余次数为 0 收工。
每日首次进入会自动领取归席补给（获得奖励弹窗自动点掉、补给页自动关闭），无需手动领票。
**牌中幻境不支持**。请消除活动弹窗。
## 要点
- **队伍预设**：「预设换队」开启且配置「队伍名」时才进页内「队伍预设」面板按名选队
  （点卡片即出战，面板无独立出战按钮；「分组名」可选，留空用面板当前选中分组）；
  开关关闭或未配置队伍名则不替换队伍，直接锁定当前阵容开打。
- **次数判定**：奖励预览「剩余N次」优先、顶部票药丸数字兜底；「最多场数」配置
  与剩余次数取小值。两处都读不到且未配置次数时留证结束任务，不盲目硬打。
- **体力不足**：挑战被游戏体力不足提示挡下时，门禁自动关弹窗并按已胜场数干净
  收工（不算失败，体力恢复后可再跑）。
- 单场约 3 分钟，战斗超时已放宽到 300 秒；锚点来自体验服，正式服若改版需更新素材。"""
    FLOW_CHART = [
        ("start", "启动：活动-战斗-当期爬塔"),
        ("step", "回主页 → 庭院蓝鸟活动入口图标（动态图标，单模板+圆内蒙版跨相位匹配）"),
        ("step", "每日首进自动领票：获得奖励弹窗点掉 → 归席补给页关 X（平日零动作）"),
        ("step", "活动主界面 → 点「罪狱试炼」卡片进试炼页"),
        ("dec", "「预设换队」开且配置了「队伍名」?", [
            ("是", [("step", "「队伍预设」面板选分组、按队伍名选队（点卡片即出战）",
                     "失败直接结束任务")]),
            ("否", [("step", "不替换队伍，锁定当前阵容开打")]),
        ]),
        ("step", "读剩余次数（奖励预览行优先，票药丸兜底）→ 每轮重锁阵容"),
        ("loop", "战斗循环（剩余次数与最多场数取小值）", [
            ("step", "点「挑战」→ 进战确认（未生效补点）→ 首场检测自动，后续绿标"),
            ("step", "Find_finish 等结算 + 追加屏兜底", "失败不耗票自动重试；连败 3 场放弃收工"),
            ("step", "体力不足弹窗被门禁拦截 → 关弹窗按已胜场数干净收工（恢复后可再跑）"),
            ("step", "_grind_rest 场间短休（末场跳过）"),
        ]),
        ("step", "Back_Home（收尾守卫：挤下线跳过/停止补试）"),
        ("end", "结束"),
    ]

    # 锚点均实测自体验服 1920x1080 截图
    ENTRY_ICON_BOX = (0.30, 0.20, 0.80, 0.55)      # 庭院蓝鸟活动入口。图标是循环动画（金环光效、
                                                   # 鸟的火焰尾持续变化）：模板按 ok_tasks「fox版本
                                                   # 活动入口」构图重切——月盘本体撑满 80x80@(680,277)，
                                                   # coco segmentation 蒙版=内切圆（撑满模板的圆），
                                                   # 阈值 0.55 覆盖相位差：跨相位实测 0.611-1.000、
                                                   # 非目标页背景 ≤0.36
    EVENT_MAIN_BOX = (0.13, 0.26, 0.27, 0.78)      # 活动主界面确认（左缘竖排卡名：牌中幻境
                                                   # x≈0.20-0.24 / 罪狱试炼 x≈0.16-0.20，实测）
    ENTRY_SETTLE_SECONDS = 10                      # 入场检测预算：主界面/领票锚点任一出现的
                                                   # 等待上限（单次联合 OCR 后每轮仅 1 次探测
                                                   # +1s 节拍，10s≈5 轮）；确认/关闭动作单独计（下）
    POPUP_SETTLE_SECONDS = 8                       # 领票收尾动作预算：点确认+关补给页独立计，
                                                   # 不挤占入场检测预算（预算区分定版）
    ENTRY_ANCHORS_BOX = (0.06, 0.17, 0.72, 0.78)   # 入场锚点联合框：罩住主界面左缘竖排卡名
                                                   # (0.13-0.27,0.26-0.78)、「获得奖励」弹窗标题
                                                   # (高卷轴 0.499,0.217/矮面板 0.5,0.345)、归席补给
                                                   # 标题 (0.06-0.44,0.24-0.48)——单次 OCR 三锚点
                                                   # 同时探测（逐锚点各扫一次纯属浪费）
    TRIAL_CARD_BOX = (0.14, 0.52, 0.22, 0.78)      # 主界面「罪狱试炼（战斗）」竖排卡名（实测）
    TITLE_BOX = (0.10, 0.01, 0.24, 0.09)           # 试炼页标题「罪狱试炼」
    TICKET_PILL_BOX = (0.545, 0.02, 0.67, 0.09)    # 顶部每日票药丸数字（兜底计数）
    REMAIN_BOX = (0.0, 0.83, 0.60, 0.90)           # 奖励预览「剩余N次」行（主计数）
    CHALLENGE_BOX = (0.85, 0.81, 0.97, 0.95)       # 右下「挑战」按钮
    LOCK_BOX = (0.60, 0.88, 0.66, 0.99)            # 底部「阵容」锁（菱形锁为全局通用 UI，
                                                   # 复用 Soul_Lock/Soul_Not_Lock 判态，实测
                                                   # 已锁 0.897 / 未锁 0.954、异态 <0.31）
    PRESET_ENTRY_BOX = (0.656, 0.77, 0.726, 0.88)  # 底部「队伍预设」图标+标签（两侧紧贴加成/协战）
    PRESET_ENTRY_POINT = (0.685, 0.802)            # 入口徽章图标本体中心（实测，
                                                   # OCR 框含下方标签整体偏低，固定点防点空）
    PRESET_GROUP_BOX = (0.395, 0.19, 0.49, 0.68)   # 预设面板左列分组
    PRESET_NAME_BOX = (0.49, 0.19, 0.83, 0.68)     # 预设面板队伍卡片区
    PRESET_NOTE_BOX = (0.50, 0.68, 0.82, 0.76)     # 面板「必须满5人才能出战」提示（开面板判据）
    # ── 每日首进自动领票（归席补给，实测）──
    CLAIM_REWARD_CLICK = (0.42, 0.57, 0.58, 0.63)  # 「获得奖励」弹窗内下方空白条（避开奖励图标列，
                                                   # 点击确认领取；弹窗无按钮，判据走基类单源）
    SUPPLY_TITLE_BOX = (0.06, 0.24, 0.44, 0.48)    # 「归席补给」页大标题（conf 0.999，领完奖励停在该页）
    SUPPLY_CLOSE_RECT = (0.82, 0.15, 0.88, 0.24)   # 该页右上角紫粉光 X（粉光主簇 center 0.856,0.197，
                                                   # 与购买体力弹窗 X 同素材系，勿混用两套坐标）
    MAX_LOSE_STREAK = 3                            # 连败熔断（ExploreRaidLoopTask 连续失败 3 次中止）：
                                                   # 失败不消耗票只耗时间，熔断防阵容过弱时无限空转

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-当期爬塔"
        self.description = "最新活动爬塔（罪狱试炼），每日首进自动领归席补给票；牌中幻境不支持"
        # 场数上限：与奖励预览「剩余N次」取小值；0=不限制，按剩余次数打满
        self.default_config["AttackNumber"] = 0
        self.config_description["AttackNumber"] = (
            "本次最多场数，与剩余次数取小值；0=不限制，按剩余次数打满")
        # 单场实测约 3 分钟，超时放宽避免误判
        self.default_config["BattleTime"] = 300
        self.config_description["BattleTime"] = (
            "单场战斗的超时时间，默认 300 秒；打得更慢可调大，超时按该场超时记账并结束任务")
        self.default_config.update({
            "Preset Enable": True,
            "Group Name": "",
            "Team Name": "",
        })
        self.config_description.update({
            "Preset Enable": "预设换队总开关：开启且填了「队伍名」时，进试炼页在底部「队伍预设」面板按队伍名"
                             "选队（点卡片即出战，同时替换御魂和队伍），换队失败结束任务；关闭或未填队伍名"
                             "则始终用当前锁定阵容开打。默认开启（历史行为：填了队伍名即换队）",
            "Group Name": "队伍预设面板的分组名（如「默认分组」），留空用面板当前选中的分组",
            "Team Name": "队伍预设的队伍名；留空或关闭「预设换队」则不替换队伍，直接锁定当前阵容开打",
        })
        # 旧版两段式（古迹演武/刹那试炼）配置由 globals 迁移清单统一清除

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        entered_battle = False
        try:
            self.in_home_and_back()
            if not self.event_page():
                return False
            if not self.trial_page():
                return False
            entered_battle = True
            return self.battle()
        finally:
            # 入口/试炼页段的任何退出（含停止的 TaskDisabledException 从原语穿透）统一回主页；
            # battle 段有自己的 try/finally 收尾，置位后跳过避免二次回主页
            # 
            if not entered_battle:
                self._back_home_after_task()
            self.log_summary(t0, "活动小结")

    def event_page(self):
        """庭院 → 蓝鸟活动入口图标 → 活动主界面。点击后有约 4s 转场动画：
        以「入口图标消失或主界面文案出现」判转场生效（ExplorationTask._boss_entry_gone），
        未生效补点一次，再失败留证快速失败交调度重试。"""
        self.info_set("步骤", "进活动入口")
        apply_feature_masks(self, ("GameEvents_Entry",))
        entry_box = self.box_of_screen(*self.ENTRY_ICON_BOX)
        main_box = self.box_of_screen(*self.EVENT_MAIN_BOX)
        if not self.wait_click_feature("GameEvents_Entry", threshold=0.55, box=entry_box,
                                       raise_if_not_found=False, time_out=6, after_sleep=2):
            self.log_warning("找不到活动入口图标（活动可能已结束）", screenshot=True)
            return False

        def transition_done():
            # 主界面文案先出现即提前收口（防止转场暗化帧造成模板假消失误判）
            if self.ocr(match=re.compile("罪狱试炼|牌中幻境"), box=main_box):
                return True
            return not self.find_one("GameEvents_Entry", threshold=0.55, box=entry_box)

        for attempt in range(2):
            if self.wait_until(transition_done, time_out=5, settle_time=0,
                               raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3)):
                break
            if attempt == 0:
                self.log_warning("点击后入口图标仍在（点击未生效），补点一次")
                if not self.wait_click_feature("GameEvents_Entry", threshold=0.55, box=entry_box,
                                               raise_if_not_found=False, time_out=3, after_sleep=2):
                    # 补点找不到入口多为转场刚生效（图标已消失），复核主界面防误判早退
                    if self.wait_ocr(match=re.compile("罪狱试炼|牌中幻境"), box=main_box,
                                     raise_if_not_found=False, time_out=2):
                        break
                    self.log_warning("补点时找不到活动入口图标", screenshot=True)
                    return False
            else:
                self.log_warning("补点后入口图标仍未消失，快速失败", screenshot=True)
                return False
        # 每日首次进活动会自动领票（归席补给）：获得奖励弹窗 → 归席补给页顶在活动首页前，
        # 收掉才见主界面；平日锚点零命中零点击。领票弹窗何时浮现跟随转场动画长度（当期
        # 爬塔入场动画偏长，旧的一次性收尾在动画里全空转、弹窗晚到没人收，实机 15:05
        # 复盘）。定版=单次联合 OCR 同时探测（ENTRY_ANCHORS_BOX 罩三锚点，一次 ocr 全拿
        # 到再按命中分发，不做逐锚点轮询）：主界面→成功；获得奖励→点确认；归席补给→关 X。
        # 预算区分：检测预算 ENTRY_SETTLE_SECONDS（15s）只花在联合探测；确认/关闭动作在
        # _dismiss_daily_entry_claim 内另有 POPUP_SETTLE_SECONDS（8s）独立预算。超期快速
        # 失败交调度重试
        deadline = time.time() + self.ENTRY_SETTLE_SECONDS
        while True:
            names = self._entry_anchor_names()
            if names & {"罪狱试炼", "牌中幻境"}:
                self.log_info("进入活动主界面")
                return True
            self._dismiss_daily_entry_claim(names)
            if time.time() >= deadline:
                break
            self.sleep(1)   # 轮间节拍：弹窗晚到期间不忙轮询
        self.log_warning("点了活动入口但没等到活动主界面", screenshot=True)
        return False

    def _entry_anchor_names(self):
        """入场锚点单次联合 OCR（ENTRY_ANCHORS_BOX 罩三锚点）：主界面竖排卡名/获得奖励
        弹窗标题/归席补给标题同时探测，返回命中名集合（无命中空集）。"""
        hits = self.ocr(match=re.compile("罪狱试炼|牌中幻境|获得奖励|归席补给"),
                        box=self.box_of_screen(*self.ENTRY_ANCHORS_BOX))
        return {b.name for b in (hits or [])}

    def _dismiss_daily_entry_claim(self, names=None):
        """每日首进活动的自动领票收尾：获得奖励弹窗→点掉（基类 dismiss_reward_scroll
        单源；本活动点弹窗内下方空白条确认领取）→ 归席补给页→关右上 X 回活动首页。
        names=调用方联合探测已得的锚点命中集（缺省自查一次，直呼场景用）；确认/关闭
        动作有独立预算（POPUP_SETTLE_SECONDS，不挤占调用方的入场检测预算——预算区分
        定版）。只在对应锚点出现时动作；归席补给页的关闭是本活动入场的副作用，职责
        留在本任务（navigation 的 _dismiss_stamp_popup 是同款"OCR 门+关闭动作"模式，
        但那是印记弹窗）。失败不抛——调用方主界面确认会兜底留证，调度重试一次（领票态
        当日只出现一次，重试即常态路径）。"""
        if names is None:
            names = self._entry_anchor_names()
        if "获得奖励" in names:
            if self.dismiss_reward_scroll(time_out=1, tap_rect=self.CLAIM_REWARD_CLICK) is not None:
                self.log_info("每日首次进活动，领取归席补给奖励")
        if "归席补给" not in names:
            return
        self.log_info("关闭归席补给页回活动首页")
        deadline = time.time() + self.POPUP_SETTLE_SECONDS
        while time.time() < deadline:
            self.click_rect_random(self.SUPPLY_CLOSE_RECT, after_sleep=1)
            if not self.ocr(match=re.compile('归席补给'),
                            box=self.box_of_screen(*self.SUPPLY_TITLE_BOX)):
                return
        self.log_warning("归席补给页关闭预算内仍未关闭", screenshot=True)

    def trial_page(self):
        """活动主界面 → 点「罪狱试炼」卡片 → 试炼页（标题确认）。
        标题没等到时分两种情形处置（00:39 实测偶发：主界面确认通过后 0.8s 就点了
        卡片，游戏侧忙于领票后的首日加载，7.7s 未完成转场）：
        卡片仍在=首帧点击未生效，补点一次（event_page 转场补点）；
        卡片已消失=转场渲染慢，加等一轮标题。"""
        self.info_set("步骤", "进罪狱试炼")
        # 转场正常仅 1.5s；确认命中发生在页面刚渲染的帧（领票流程刚结束
        # 更甚），立即点击偶发被吞（00:39 实测），隔一拍再点
        self.sleep(1)
        card_box = self.box_of_screen(*self.TRIAL_CARD_BOX)
        if not self.wait_click_ocr(match=re.compile("罪狱试炼"), box=card_box,
                                   raise_if_not_found=False, time_out=5, after_sleep=1.5):
            self.log_warning("找不到「罪狱试炼」入口卡片", screenshot=True)
            return False

        def _title_seen(time_out):
            return self.wait_ocr(match=_TITLE_RE, box=self.box_of_screen(*self.TITLE_BOX),
                                 raise_if_not_found=False, time_out=time_out)

        if _title_seen(6):
            self.log_info("进入罪狱试炼")
            return True
        if self.ocr(match=re.compile("罪狱试炼"), box=card_box):
            self.log_warning("点罪狱试炼后卡片仍在（点击未生效），补点一次")
            if not self.wait_click_ocr(match=re.compile("罪狱试炼"), box=card_box,
                                       raise_if_not_found=False, time_out=2, after_sleep=1.5):
                self.log_warning("补点时找不到「罪狱试炼」入口卡片", screenshot=True)
                return False
        else:
            self.log_info("卡片已消失（转场渲染中），加等页面标题")
        if _title_seen(6):
            self.log_info("进入罪狱试炼")
            return True
        self.log_warning("点了罪狱试炼但没等到页面标题", screenshot=True)
        return False

    def battle(self):
        """读剩余次数 → （可选）队伍预设 → 锁阵容循环连打。
        所有退出路径统一回主页收尾（提前收工/票读不到/预设失败/停止均不留页）。
        注意暂停是框架级冻结：暂停期间 run() 原地挂起、收尾不执行，恢复后流程
        继续并在退出时走本收尾。用 _back_home_after_task 而非裸 Back_Home：
        含被挤下线守卫 + 停止打断导航补试（RealmRaidTask）。"""
        try:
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
            # 开关+空名双门（None=不换队按当前阵容；空名时 helper 已打 info，此处静默）
            if team_name := self._preset_swap_team():
                self.info_set("步骤", "队伍预设")
                # 本面板点卡片即出战（无独立出战按钮）：go_box=None + 面板提示文案作开启判据；
                # 入口标签这页游戏字体 OCR 读作「人伍预设」（0.99），正则容忍队/人两读
                if not self.switch_team_by_page_panel(
                        team_name, str(self.config.get("Group Name") or "").strip(),
                        entry_box=self.PRESET_ENTRY_BOX, entry_point=self.PRESET_ENTRY_POINT,
                        group_box=self.PRESET_GROUP_BOX, name_box=self.PRESET_NAME_BOX,
                        go_box=None, open_re=re.compile("才能出战"), open_box=self.PRESET_NOTE_BOX,
                        entry_text="队?伍预设"):
                    self.log_warning("队伍预设替换失败，结束活动爬塔")
                    return False

            cleared = 0
            lose_streak = 0
            first_battle = True
            while cleared < limit and lose_streak < self.MAX_LOSE_STREAK and self.enabled:
                if self._stamina_recent():
                    # 爬塔挑战同样耗体力（0 体力点挑战弹体力补给商城）：
                    # 门禁已关弹窗，这里按胜场收工（cleared 即今日已胜场数）
                    self._stamina_quit("爬塔")
                    break
                # 游戏每场战斗后把锁重置回未锁态（实测），每轮确认重锁；
                # confirm=3 等真翻到已锁态，防止帧滞后把同一次锁定连点两次
                if not self.Lock_team(self.LOCK_BOX, lock=True, confirm=3):
                    self.log_warning("未能确认阵容已锁定（锁图标识别不到或点击未翻转），本轮按原状继续")
                if not self.wait_click_ocr(match=re.compile("挑战"),
                                           box=self.box_of_screen(*self.CHALLENGE_BOX),
                                           raise_if_not_found=False, time_out=6, after_sleep=1):
                    self.log_warning("找不到「挑战」按钮（入口异常或识别抖动）", screenshot=True)
                    return cleared > 0

                def challenge_gone(time_out):
                    # 进战确认（ExplorationTask 点怪/Boss 后入口消失校验）：按钮消失=已进战
                    return self.wait_until(
                        lambda: not self.ocr(match=re.compile("挑战"),
                                             box=self.box_of_screen(*self.CHALLENGE_BOX)),
                        time_out=time_out, settle_time=0, raise_if_not_found=False,
                        post_action=lambda: self.sleep(0.3))

                if not challenge_gone(3):
                    self.log_warning("点挑战后按钮未消失（点击未生效），补点一次")
                    if self.wait_click_ocr(match=re.compile("挑战"),
                                           box=self.box_of_screen(*self.CHALLENGE_BOX),
                                           raise_if_not_found=False, time_out=1, after_sleep=1):
                        if not challenge_gone(3):
                            self.log_warning("补点后挑战按钮仍未消失（点击未生效或识别异常）", screenshot=True)
                            return cleared > 0
                    # 补点时按钮已不在 = 首次点击生效只是转场慢，继续
                if first_battle:
                    self.log_info("首场检测自动")
                    self.change_auto()
                    first_battle = False
                else:
                    self.click_green()
                res = self.Find_finish(self.BattleTime)
                if res == 3:
                    if self._stamina_recent():
                        # 体力不足拦截：Find_finish 快败到这里（战斗根本没开始，
                        # 弹窗已被门禁关闭），按已胜场数干净收工（超鬼王
                        # 零胜场 _stamina_quit），不算失败——体力恢复后可再跑
                        self._stamina_quit("爬塔")
                        break
                    # Find_finish 超时已通用留证（snapshot「战斗结束超时」），这里只补
                    # 任务口径日志，不重复留证
                    self.log_warning(f"战斗结算等待超时（战斗耗时上限 {self.BattleTime:g} 秒）")
                    return False
                # 战斗失败不消耗票（阴阳师通用口径）：失败场不计入上限，自动重试；连败熔断防阵容过弱空转
                if res == 2:
                    lose_streak += 1
                    self.log_warning(f"战斗失败（不消耗票，自动重试），连败 {lose_streak}/{self.MAX_LOSE_STREAK}")
                else:
                    cleared += 1
                    lose_streak = 0
                    self.log_info(f"第 {cleared} 场战斗胜利，本次上限 {limit} 场")
                # 结算追加屏兜底（RealmRaidTask 胜利后逐屏点掉「点击屏幕继续」，
                # 防泄漏的追加屏把下一轮挑战检测拖死、以假成功收尾）
                self._dismiss_continue_screens(what="罪狱试炼奖励弹窗", probe_time_out=0.7)
                if cleared < limit:   # 末场不休息（ExplorationTask 收尾跳过场间停顿）
                    self._grind_rest("爬塔")
            if lose_streak >= self.MAX_LOSE_STREAK:
                self.log_warning(f"连败 {lose_streak} 场放弃本次爬塔（失败不消耗票，剩余次数未动，"
                                 f"已胜 {cleared} 场）", screenshot=True)
                return False
            return True
        finally:
            self._back_home_after_task()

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
