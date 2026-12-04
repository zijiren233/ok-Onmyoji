"""战斗-石距：大厅建队/智能匹配双路组队，战斗循环复用 BaseTeamDungeonTask 骨架。

素材实证（tools/ocr_audit.py 真实引擎 + 像素量测，spec/report 存 agentP）：
- 大厅左列「石距」项选中态（186/192）：右面板石距立绘+暂无队伍哦+消耗x30，底行
  刷新(0.392)/自动匹配(0.541)/创建队伍(0.685)/设置+自动轮换(0.869) 四钮位，
  「创建队伍」可用=石距可主动建队；左列项/标题 OCR conf 全 1.0；
- 「自动轮换」开关（186 关闭态 / 192 开启态像素实拍）：旋钮色块 (0.806,0.854)-
  (0.832,0.892) 白/蓝占比签名与探索 56 开(white 0.215)/58 关(white 0.0) 同族——
  开启态 white>0.15 或 blue>0.27，关闭态两者皆低；用户实测：未配置轮换式神时
  开启失败不影响流程 → 失败容忍只告警不中断；
- 匹配横幅（190 主页实拍）：顶部横幅带 (0.28,0.01,0.71,0.17)，副行「前方约有0排队」
  conf 0.889、X 取消钮 (0.662,0.075)；点「自动匹配」后游戏自动回主页等横幅；
- 石距协战房间（193）：「协战队伍」标题/「+」空位 (0.508,0.352)(0.838,0.352)/
  底部 权限不公开+等级1—60 目标妖气首领石距+右下「挑战」——房间骨架与御魂
  （55）/经验妖怪（114）同族，「挑战」按钮模板 Challenge_Featrue 跨房间实测
  0.965-0.997（193/191/114）；石距=妖气首领（193 底部目标行实拍）。

NEEDS LIVE（无实拍、如实标注，详见 README）：
- 石距创建队伍弹窗（大厅路）三列预选版式（156/159 同族假设，判据=选中行文字）；
- 石距匹配横幅版式（190 只实证经验妖怪横幅，判据复用排队文案框）；
- 房间邀请确认框/成员名牌、准备页「准备/自动准备」按钮（沿用御魂/真蛇同族框）；
- 匹配进房后的队长/成员身份与结算版式（公共 Find_finish 四分支兜底）。
"""
import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.team_hub import TeamHubNavigator


class SekijiTask(TeamHubNavigator, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    """石距（妖气首领）组队挂机：组队方式=创建队伍/自动匹配，大厅/场景双入口。

    与御魂/真蛇流程的差异通过类属性与钩子覆写表达：
    - 组队方式（Team Mode）：创建队伍（默认）=大厅左列选石距建队+邀请好友
      （186 实证创建可用）；自动匹配=底行「自动匹配」→ 回主页等匹配横幅（190）
      → 进房直接开打（无邀请）；
    - 组队入口（Team Entry，键名与御魂「组队入口」同键）：大厅（默认，TeamHubNavigator
      全链实证）/场景（石距=妖气首领走妖气探索遭遇，112/113 同族，
      遭遇无实拍 NEEDS LIVE）；自动匹配是大厅页机制，两种入口配置下都走大厅路；
    - 自动轮换（Auto Rotation）：大厅石距页「自动轮换」开关（186/192），失败容忍；
    - 石距必须多人（用户机制口径）：单人模式不可用，不提供该选项；
    - 匹配房间战斗循环（_matched_room_battle）：等队友 → 点房间「挑战」（队长位）
      → 等准备页/战斗界面 → 检测自动 → Find_finish 结算。
    """

    # 运行小结标题
    SUMMARY_TITLE = "石距小结"

    # 多人玩法（HumanizeMixin 口径）：休息/摸鱼/等待抖动一律不做。已裁掉 UserStatus，
    # 不置位会被 humanize_allowed 当「单人」放行
    TEAM_SESSION = True
    # 创建队伍路等全部队友到位的单个等待上限（README 口径 60 秒；基类默认 30 偏短）
    TEAM_WAIT_TIMEOUT = 60

    # ── 石距页面几何（186/187/190/192/193 实测） ──
    ROTATION_BTN_BOX = (0.78, 0.80, 0.97, 0.94)     # 大厅石距页「自动轮换」按钮（186/192 conf 0.99）
    ROTATION_KNOB_PATCH = (0.806, 0.854, 0.832, 0.892)  # 旋钮色块（186 关 white 0.0 / 192 开 white 0.217）
    SCENE_TITLE_BOX = (0.11, 0.0, 0.17, 0.1)        # 妖气探索页标题（BaseYoukaiTask 同框）
    SCENE_ENTRY_BOX = (0.02, 0.15, 0.72, 0.97)      # 妖气探索页遭遇项搜索区（112 实拍 石距副本
                                                    # c(0.527,0.245)/愤怒的石距 c(0.534,0.612) 均在框内；
                                                    # 仅「点卡→弹窗」后段为 113 同族推断）
    # 113 实测勾章中心 (0.327,0.593)：旧 x0=0.3457 切掉勾章 → OCR 无 ✅ 前缀 → 复核恒 False，
    # 场景路建队必败（2026-12 真实素材复核修复）；x0 放宽 + 蓝勾像素兜底双保险
    SCENE_PRIVATE_BOX = (0.30, 0.5653, 0.5074, 0.6243)  # 创建队伍弹窗「不公开(仅邀请)」（113 同族）
    SCENE_PRIVATE_CHECK_PATCH = (0.318, 0.575, 0.345, 0.615)  # 113 蓝勾色块（实测 blue 0.508>0.30 阈）
    SCENE_CREATE_CLICK = (0.51, 0.71)               # 弹窗「创建」按钮（113：12 创建钮中心）
    # 匹配房间战斗链常量（房间挑战/准备页/等队友窗口）见 MatchedRoomBattleMixin

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
石距（妖气首领）：「创建队伍」邀请好友组队或「自动匹配」匹配路人两种组队方式；
战斗循环/邀请/结算复用组队骨架。石距必须多人挑战，不支持单人模式。
周五至周日游戏自动变为疯狂石距（同一页面，无需配置，正常挂机即可）。
## 要点
- 组队方式=创建队伍（默认）：组队大厅左列选「石距」→ 点「创建队伍」（186 实证
  可用）→ 邀请第一/第二个好友 → 全员到位开战循环；房间内没有换队入口，预设御魂
  在任务开始时于式神录应用（失败即结束任务）。
- 组队方式=自动匹配：大厅选中石距 → 点「自动匹配」→ 自动回主页等顶部匹配横幅
  （190）→ 匹配成功自动进房开打；等待超时（默认 120 秒）自动点横幅 X 取消收工。
- 组队入口可选 大厅（默认，实证最稳）/场景：场景路走妖气探索页找石距
  遭遇项建队（遭遇项无实拍，未遭遇时按失败结束）；自动匹配只在大厅页有按钮，
  该配置仅对创建队伍路生效。
- 「自动轮换」（默认关）：大厅石距页点「自动轮换」开关（192），开启失败
  （如未配置轮换式神）只告警不中断流程；仅大厅路生效。
- 创建队伍模式全员到位才开战（等不齐 60 秒记缺席收队）；匹配模式等首个队友入房
  后开打（队长位点「挑战」，成员位跟随）。
- 战斗结束识别两条线：Battle_Finish（模板）与「点击屏幕继续」（OCR），谁先出现
  处理谁；第二场起自动重新上锁。"""
    FLOW_CHART = [
        ("start", "启动：战斗-石距"),
        ("step", "回主页 → 开启预设时式神录套御魂（失败 → return False）"),
        ("dec", "组队方式?", [
            ("创建队伍", [
                ("title", "创建队伍流程"),
                ("step", "组队入口?", [
                    ("大厅", [
                        ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选「石距」"),
                        ("step", "开启「自动轮换」时点大厅开关（失败容忍不中断）"),
                        ("step", "点「创建队伍」→ 复核弹窗预选继承+不公开已勾 → 创建进房"),
                    ]),
                    ("场景", [
                        ("step", "进探索 → 开加成 → 底栏「妖气探索」→ OCR 找石距遭遇项"),
                        ("step", "创建队伍弹窗（113 同族）复核不公开 → 创建进房",
                         "未遭遇石距 → 留证 return False"),
                    ]),
                ]),
                ("step", "邀请好友（第一/第二个队友名字，按寻找队友模式查找）"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "等全部队友到位（AND 语义，各等 60s）", "等不齐 → 记缺席 → Back_Home → return False"),
                    ("step", "锁定阵容（第二场起重新上锁）→ 点开战 → 首场检测自动"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：默认队伍确认弹窗"),
                ]),
                ("step", "Back → 确认 → Home_Button → 回主页"),
            ]),
            ("自动匹配", [
                ("title", "自动匹配流程"),
                ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选「石距」"),
                ("step", "开启「自动轮换」时点大厅开关（失败容忍不中断）"),
                ("step", "点「自动匹配」→ 自动回主页等匹配横幅（190 排队文案+项名标题）"),
                ("loop", "轮询", [
                    ("step", "「协战队伍」标题出现 → 进房成功"),
                    ("step", "横幅消失未进房（8s 宽限）→ 留证 return False"),
                    ("step", "等待超时（默认 120s）→ 点横幅 X 取消 → return False"),
                ]),
                ("step", "等首个队友入房（60s）→ 点房间「挑战」（队长位）→ 等准备页/战斗界面",
                 "成员位跟随队长开局；等不到（120s）→ 本轮按失败处理"),
                ("step", "检测自动 → Find_finish 等结算", "失败/超时 → return False"),
                ("step", "打完回主页（房间已散 → 直接收工）"),
            ]),
        ]),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-石距"
        self._hub_room_ready = False
        self.description = ("石距（妖气首领）组队挂机：创建队伍邀请好友或自动匹配路人，"
                            "大厅/场景双入口，支持自动轮换开关（周五-周日自动为疯狂石距）")
        # 石距必须多人：单人模式不可用，用「组队方式」替代基类「队伍角色」；也没有
        # 单人模式的「队伍预设」面板换队，分组名键无消费者一并裁掉；多人玩法 Humanize
        # 恒禁用（humanize_allowed），间隔旋钮一并裁掉（对齐 HuntTask 口径）
        self._drop_config_keys("UserStatus", "Group Name", "Humanize Min", "Humanize Max")
        self.default_config.update({
            "Team Mode": "创建队伍",
            "Team Entry": "大厅",
            "Auto Rotation": False,
        })
        self.config_description.update({
            "Team Mode": "组队方式：创建队伍（默认）=组队大厅选石距建队并邀请好友；"
                         "自动匹配=大厅点「自动匹配」等系统匹配路人进房（无邀请环节）",
            "Team Entry": "组队入口（仅创建队伍路生效）：大厅（默认）=组队大厅左列选石距建队"
                         "（实证最稳）；场景=妖气探索页找石距遭遇项建队，未遭遇时"
                         "按失败结束；自动匹配是大厅页按钮，不受此项影响",
            "Auto Rotation": "大厅石距页「自动轮换」开关：选中石距后自动点开（192），"
                             "开启失败（如未配置轮换式神）只告警不中断流程；仅大厅路生效",
            # 无单人模式：基类预设描述里「单人进副本选层页换队」分支不适用，覆写为本任务口径
            "Preset Enable": "预设御魂：任务开始时按「队伍名」于式神录应用御魂"
                             "（组队房间内没有换队入口，只套御魂不换出战式神），应用失败即结束任务",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空且开启预设时任务按失败结束",
        })
        self.config_type.update({
            "Team Mode": {
                "type": "drop_down",
                "options": ["创建队伍", "自动匹配"],
            },
            "Team Entry": {
                "type": "drop_down",
                "options": ["大厅", "场景"],
            },
        })

    # ---------- 任务入口 ----------

    def _run_impl(self):
        self.in_home_and_back()
        # A 类口径：组队房间没有换队入口（55/㉒ 定论），预设=任务开始时在式神录套御魂，
        # 失败即收尾，绝不拿错误御魂进组队流程
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            return False
        if self.config["Team Mode"] == "自动匹配":
            # 匹配路不走 dungeon_page：加成在主页（庭院）提前开启
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")
            if not self.auto_match("石距",
                                   on_selected=self._toggle_hub_rotation if self.config.get("Auto Rotation") else None):
                return False
            return bool(self._matched_room_battle())
        # 创建队伍（队长）：建房 → 邀请 → 循环开战
        if not self.dungeon_page():
            self.log_warning("进入石距组队房间失败")
            return False
        if not self.leader_page():
            self.log_warning("石距建队后置位异常")
            return False
        if not self.invitation():
            self.log_warning("邀请好友失败")
            return False
        return bool(self.leader_battle())

    # ---------- 差异钩子 ----------

    def dungeon_page(self):
        """基类导航钩子：进石距协战房间并完成建队。大厅路（默认）=庭院开加成 →
        底栏「组队」→ 左列选石距 →（按需）自动轮换 → 创建队伍；场景路=探索 →
        妖气探索遭遇项建队（113 同族弹窗）。任一步失败即 False，不回落另一条路
        （失败即败口径；此时仍在庭院/大厅，由基类统一收尾）。"""
        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")
        if self.config["Team Entry"] == "场景":
            return self._sekiji_scene_room()
        if not self.open_hub():
            return False
        if not self.select_target("石距"):
            return False
        if self.config.get("Auto Rotation"):
            self._toggle_hub_rotation()
        if not self.create_team("石距"):
            return False
        self._hub_room_ready = True
        return True

    def leader_page(self):
        """石距两条建队路都在 dungeon_page 内完成进房（_hub_room_ready 置位）：
        跳过基类场景「组队→创建队伍」链，直接进入邀请阶段。"""
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("石距已在协战房间，跳过场景建队链")
            return True
        return super().leader_page()

    def _prepare_and_start_battle(self):
        """创建队伍模式：全员到位后点房间右下「挑战」（193 与御魂同位实测）。
        石距房间无御魂那套准备页扫描，第二场起重新上锁后直接点开战。
        每轮入口重置战斗链路标记（挑战点不中时本轮快速失败，不空等单场超时）。"""
        self._round_entered = False
        if self.count >= 2:
            # 第二场起重新上锁，否则停在准备界面等人工开战
            self._lock_team()
        if self.wait_click_feature('Challenge_Featrue', threshold=0.7,
                                   box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击挑战")
            self._round_entered = True
        else:
            self.log_warning("石距房间找不到「挑战」按钮")

    def _first_round_switch(self):
        """首场战斗准备：检测自动战斗（含绿标）。"""
        self.log_info("进入检测1")
        self.log_info("检测是否为自动")
        self.change_auto()

    # ---------- 大厅「自动轮换」开关（186/192） ----------

    def _toggle_hub_rotation(self):
        """大厅石距页「自动轮换」开关：未开启时点一次并复核。开启失败只告警不中断
        （用户实测：未配置轮换式神时开启失败不影响流程）。状态判据=旋钮色块白/蓝
        占比（186 关闭态 white 0.0 / 192 开启态 white 0.217 blue 0.348，与探索
        56 开/58 关同签名）；跨皮余量未复核 NEEDS LIVE。"""
        if self._hub_rotation_on():
            self.log_info("石距自动轮换已开启")
            return True
        if not self.ocr_and_click(['自动轮换'], box=self.box_of_screen(*self.ROTATION_BTN_BOX),
                                  time_out=3, after_sleep=1):
            self.log_info("未找到「自动轮换」按钮（页面异常），按原状继续")
            return False
        if self._hub_rotation_on():
            self.log_info("已开启石距自动轮换")
            return True
        self.log_warning("「自动轮换」开启未生效（可能未配置轮换式神），不影响流程继续")
        return False

    def _hub_rotation_on(self):
        """旋钮状态像素判定：按钮在位才判定（OCR conf 0.99 实测位），开=白>0.15
        或 蓝>0.27（186/192/56/58 四帧量测），关=两者皆低。"""
        if not self.ocr(match=re.compile('自动轮换'), box=self.box_of_screen(*self.ROTATION_BTN_BOX)):
            return False
        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = self.ROTATION_KNOB_PATCH
        patch = frame[int(y1 * fh):int(y2 * fh), int(x1 * fw):int(x2 * fw)].astype(int)
        if patch.size == 0:
            return False
        b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
        white = ((b > 200) & (g > 200) & (r > 200)).mean()
        blue = ((b > r + 40) & (b > 90)).mean()
        return bool(white > 0.15 or blue > 0.27)

    # ---------- 场景路：妖气探索遭遇建队 ----------

    def _sekiji_scene_room(self):
        """场景路：进探索 → 妖气探索 → OCR 找石距遭遇项 → 创建队伍弹窗（113 同族）
        → 进房。112 实拍有 石距副本/愤怒的石距 两张遭遇卡且正则命中；「点卡→弹窗→
        进房」后段为 113 同族推断（NEEDS LIVE）：入口以 OCR 命中为准、命中不了按
        失败结束（宁缺毋滥，绝不盲点）。"""
        self.into_explore()
        self.info_set("步骤", "进入探索页面")
        if not self.wait_click_feature('Exploration_Youkai', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到妖气探索入口")
            return False
        if not self.wait_ocr(match=re.compile('妖气|探索'), box=self.box_of_screen(*self.SCENE_TITLE_BOX),
                             raise_if_not_found=False, time_out=6):
            self.log_warning("未确认妖气探索页标题")
            return False
        self.info_set("步骤", "进入妖气探索页面")
        if not self.ocr_and_click(['石距'], box=self.box_of_screen(*self.SCENE_ENTRY_BOX),
                                  time_out=4, after_sleep=1.5):
            self.snapshot('石距-妖气探索页未见遭遇')
            self.log_warning("妖气探索页未见石距遭遇（可能尚未遭遇）")
            return False
        # 创建队伍弹窗（113 同族）：「不公开(仅邀请)」默认已勾（113 实拍蓝勾），
        # 未勾才补点，防已勾时误点反选
        if not self._scene_private_confirmed():
            self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.SCENE_PRIVATE_BOX),
                               time_out=4, after_sleep=0.6)
            if not self._scene_private_confirmed():
                self.snapshot('石距-场景弹窗权限设不上不公开')
                return False
        self.click_relative(*self.SCENE_CREATE_CLICK, after_sleep=1)
        if not self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                             raise_if_not_found=False, time_out=8):
            self.snapshot('石距-场景路建队后未进房间')
            return False
        self._hub_room_ready = True
        self.log_info("场景路已进入石距协战房间")
        return True

    def _scene_private_confirmed(self):
        """113 弹窗「不公开(仅邀请)」已勾复核：OCR ✅/☑/√ 前缀（与大厅弹窗同判据，
        156/159 实测 ✅ conf 0.982 同族）+ 蓝勾像素兜底——113 勾章在文字行左缘外侧，
        窄框 OCR 读不出 ✅ 前缀（2026-12 实拍复核）。"""
        hits = self.ocr(match=re.compile('不公开|仅邀请'),
                        box=self.box_of_screen(*self.SCENE_PRIVATE_BOX)) or []
        if any('✅' in (b.name or '') or '☑' in (b.name or '') or '√' in (b.name or '') for b in hits):
            return True
        return self._blue_patch_checked(self.SCENE_PRIVATE_CHECK_PATCH)
