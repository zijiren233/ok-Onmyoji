"""战斗-石距：大厅建队/自动匹配双路组队，战斗循环复用 BaseTeamDungeonTask 骨架。

素材实证（tools/ocr_audit.py 真实引擎 + 像素量测，spec/report 存 agentP）：
- 大厅左列「石距」项选中态（186/192）：右面板石距立绘+暂无队伍哦+消耗x30，底行
  刷新(0.392)/自动匹配(0.541)/创建队伍(0.685)/设置+自动轮换(0.869) 四钮位，
  「创建队伍」可用=石距可主动建队；左列项/标题 OCR conf 全 1.0；
- 「自动轮换」开关（关闭态/开启态像素实测）：旋钮色块 (0.806,0.854)-
  (0.832,0.892) 白/蓝占比签名与探索 56 开(white 0.215)/58 关(white 0.0) 同族——
  _orig 复测 186 关 white 0.0/blue 0.159、192 开 white 0.164/blue 0.280，开判据
  white>0.08 或 blue>0.22（两侧余量≥0.06）；跨皮（周末皮 228）同签名实测吻合
  （洁版 _orig 复测仍 NEEDS LIVE）；
  未配置轮换式神时开启失败不影响流程 → 失败容忍只告警不中断；
- 匹配横幅（190）：顶部横幅带 (0.28,0.01,0.71,0.17)，副行「前方约有0排队」
  conf 0.889、X 取消钮 (0.662,0.075)；点「自动匹配」后游戏自动回主页等横幅
  （229 愤怒的石距横幅同框实测）；
- 石距协战房间（193）：「协战队伍」标题/「+」空位 (0.508,0.352)(0.838,0.352)/
  底部 权限不公开+等级1—60 目标妖气首领石距+右下「挑战」——房间骨架与御魂
  （55）/经验妖怪（114）同族，「挑战」按钮模板 Challenge_Featrue 跨房间实测
  0.965-0.997）；石距=妖气首领。

NEEDS LIVE（如实标注，详见 README）：
- 石距匹配横幅版式（190/229 已实证横幅带几何，X 取消确认弹窗仍 NEEDS LIVE）；
- 房间邀请确认框/成员名牌、准备页「准备/自动准备」按钮（沿用御魂/真蛇同族框）；
- 匹配进房后的队长/成员身份与结算版式（公共 Find_finish 四分支兜底）。
"""
import datetime
import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.team_hub import TeamHubNavigator
from src.tasks.mixins.youkai_card import YoukaiCardMixin


class SekijiTask(YoukaiCardMixin, TeamHubNavigator, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    """石距（妖气首领）组队挂机：身份=队长（大厅建队邀请好友）/自动匹配（匹配路人）。

    与御魂/真蛇流程的差异通过类属性与钩子覆写表达：
    - 身份（UserStatus）：队长=大厅左列选石距建队+邀请好友（186 实证创建可用，
      2026-12 定版组队入口配置删除、建队一律走大厅）；自动匹配=底行「自动匹配」
      → 回主页等匹配横幅（190）→ 进房直接开打（无邀请）——匹配并入身份配置；
    - 自动轮换（Auto Rotation）：大厅石距页「自动轮换」开关（186/192），失败容忍；
    - 石距必须多人（用户机制口径）：单人/队员模式不可用，不提供该选项；
    - 匹配房间战斗循环（_matched_room_battle）：等队友 → 点房间「挑战」（队长位）
      → 等准备页/战斗界面 → 检测自动 → Find_finish 结算。
    """

    # 运行小结标题
    SUMMARY_TITLE = "石距小结"

    # 多人玩法（HumanizeMixin 口径）：休息/摸鱼/等待抖动一律不做——TEAM_SESSION=True
    # 时 humanize_allowed 恒 False（humanize.py:194）；UserStatus 仅 队长/自动匹配，
    # 无「单人」选项本就不会被当单人放行（审计 B-F2 更正旧注）
    TEAM_SESSION = True
    # 创建队伍路等全部队友到位的单个等待上限（README 口径 60 秒；基类默认 30 偏短）
    TEAM_WAIT_TIMEOUT = 60

    # ── 石距页面几何 ──
    ROTATION_BTN_BOX = (0.78, 0.80, 0.97, 0.94)     # 大厅石距页「自动轮换」按钮（186/192 conf 0.99）
    ROTATION_KNOB_PATCH = (0.806, 0.854, 0.832, 0.892)  # 旋钮色块（186 关 white 0.0/blue 0.159 / 192 开
                                                        # white 0.164/blue 0.280；愤怒的石距周末皮 228 实测
                                                        # 开启态 white 0.164/blue 0.278 同签名——跨皮余量坐实）
    # ── 石距大厅创建弹窗（227 实测**两列版式**：队伍公开权限三选+等级，无预选继承行、
    #    无取消钮——与御魂三列 156/159 不同族，Navigator 通用链的继承校验不适用 →
    #    create_team 覆写）──
    SEKIJI_DLG_TITLE_BOX = (0.38, 0.21, 0.62, 0.30)          # 「创建队伍」@(0.499,0.253) conf 0.999
    SEKIJI_PRIVATE_BOX = (0.30, 0.55, 0.55, 0.65)            # 「不公开（仅邀请）」@(0.419,0.594) conf 0.999
    SEKIJI_PRIVATE_CHECK_PATCH = (0.308, 0.572, 0.336, 0.618)  # 蓝勾色块：选中 blue 0.423 / 未选圆点 0.0
    SEKIJI_CREATE_BTN_BOX = (0.42, 0.66, 0.62, 0.78)         # 「45 创建」@(0.510,0.713)（周末体力 45；
                                                             # 周一~周五为石距副本 30 体力，同钮位）
    # 匹配房间战斗链常量（房间挑战/准备页/等队友窗口）见 MatchedRoomBattleMixin

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
石距（妖气首领）：身份「队长」建队邀请好友、「自动匹配」匹配路人两种玩法；
战斗循环/邀请/结算复用组队骨架。石距必须多人挑战，不支持单人/队员模式。
周末（周六/周日，官方介绍 233）石距副本变为愤怒的石距副本：大厅左列项名随之
变为「愤怒的石距」，脚本按子串匹配（石距 ⊂ 愤怒的石距）天然兼容，无需配置
（222/226/227 实拍）；周末消耗 45 体力、次数储存上限 1 次（232/233 官方口径）。
## 要点
- 身份=队长（默认）：组队大厅左列选「石距」→ 点「创建队伍」（227 实测弹窗为
  两列版式：权限三选+等级，无预选行无取消钮，蓝勾像素复核后直接创建）→
  邀请第一/第二个好友 → 全员到位开战循环（等不齐记缺席照常开战）；
  房间内没有换队入口，预设御魂在任务开始时于式神录应用（失败即结束任务）。
- 身份=自动匹配：大厅选中石距 → 点「自动匹配」→ 自动回主页等顶部匹配横幅
  （190；愤怒的石距横幅 229 实测同框）→ 匹配成功自动进房开打；等待超时
  （默认 120 秒）自动点横幅 X 取消收工；好友配置被忽略。
- 石距副本（周一~周五）次数储存上限 2 次、愤怒的石距副本（周六~周日）1 次，每日
  0:00 和 12:00 各恢复 1 次（官方介绍 232/233），默认按当日玩法自动设置打满。
- 入场幂等：周末开局先绕探索页遭遇卡读愤怒的石距「剩余挑战次数」（222 实拍），
  0 次直接收工；周一~周五石距卡无次数行实拍，暂不做卡检。两条身份共用大厅左列
  倒计时角标判据（13-57-19 零态实拍「N时M分」小签，周末=愤怒的石距子串兼容）：
  队长建队路选中后复核、自动匹配路在 on_selected 钩子复核（轮换开关同钩），
  角标可见=今日已打完，按完成收工不空建队/匹配。
- 「自动轮换」（默认关）：大厅石距页点「自动轮换」开关（192），开启失败
  （如未配置轮换式神）只告警不中断流程。
- 队长模式等全员到位 60 秒，等不齐记缺席照常开战（空位开局游戏侧容忍，缺席者
  下轮重新等）；自动匹配等首个队友入房后开打（队长位点「挑战」，成员位跟随），
  房主不开打/打完散房会自动退房重新匹配，直到次数/时限/体力兜底（2026-12 定版）。
- 战斗结束识别两条线：Battle_Finish（模板）与「点击屏幕继续」（OCR），谁先出现
  处理谁；第二场起自动重新上锁。"""
    FLOW_CHART = [
        ("start", "启动：战斗-石距"),
        ("step", "回主页 → 周末：探索遭遇卡读愤怒的石距「剩余挑战次数」（0 次 → 收工）"),
        ("step", "开启预设时式神录套御魂（失败 → return False）"),
        ("dec", "身份?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选「石距」"),
                ("step", "开启「自动轮换」时点大厅开关（失败容忍不中断）"),
                ("step", "左列选「石距」后复核倒计时角标（可见=今日已打完 → 收工）"),
                ("step", "点「创建队伍」→ 复核弹窗不公开已勾（两列版式无预选行）→ 创建进房"),
                ("step", "邀请好友（第一/第二个队友名字，按寻找队友模式查找）"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "等全部队友到位（AND 语义，各等 60s）", "等不齐 → 记缺席 → 照常开战"),
                    ("step", "锁定阵容（第二场起重新上锁）→ 点开战 → 首场检测自动"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：默认队伍确认弹窗"),
                ]),
                ("step", "Back → 确认 → Home_Button → 回主页"),
            ]),
            ("自动匹配", [
                ("title", "自动匹配流程"),
                ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选「石距」"),
                ("step", "选中后复核倒计时角标 + 按需开「自动轮换」（失败容忍不中断）"),
                ("step", "点「自动匹配」→ 自动回主页等匹配横幅（190 排队文案+项名标题）"),
                ("loop", "轮询", [
                    ("step", "「协战队伍」标题出现 → 进房成功"),
                    ("step", "横幅消失未进房（8s 宽限）→ 留证 return False"),
                    ("step", "等待超时（默认 120s）→ 点横幅 X 取消 → return False"),
                ]),
                ("step", "等首个队友入房（60s）→ 点房间「挑战」（队长位）→ 等准备页/战斗界面",
                 "成员位跟随队长开局；房主不开打/散房 → 退房重新匹配（次数/时限兜底）"),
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
        self.description = ("石距（妖气首领）组队挂机：队长大厅建队邀请好友，或以「自动匹配」"
                            "身份匹配路人（周末自动为愤怒的石距），支持自动轮换开关")
        # 石距必须多人：单人/队员模式不可用，UserStatus 仅提供 队长/自动匹配（匹配并入
        # 身份，2026-12 定版）；分组名保留（式神录套御魂按其定位分组）；多人玩法 Humanize
        # 恒禁用（TEAM_SESSION=True 时 humanize_allowed 恒 False，「Humanize Enable」
        # 开关零效果一并裁掉——对齐 HuntTask/GateTask 口径，审计 E-F2）
        self._drop_config_keys("Humanize Min", "Humanize Max", "Humanize Enable")
        # 官方介绍口径（232/233）：石距副本（周一~周五）次数储存上限 2 次、愤怒的石距
        # 副本（周六~周日）1 次，均每日 0:00 和 12:00 各恢复 1 次——默认按当日玩法自动设置
        cap = 1 if self._is_weekend() else 2
        self.default_config.update({
            "Auto Rotation": False,
            "AttackNumber": cap,
        })
        self.config_description.update({
            "UserStatus": "身份：队长=大厅选「石距」建队并邀请好友；自动匹配=大厅点「自动匹配」"
                          "匹配路人队伍（好友配置被忽略）；石距必须多人，无单人/队员模式",
            "AttackNumber": "挑战次数：石距副本（周一~周五）次数储存上限 2 次、愤怒的石距副本"
                            "（周六~周日）1 次，每日 0:00 和 12:00 各恢复 1 次（官方介绍口径）——"
                            "默认按当日玩法自动设置；0 或留空表示不限次数（超出无收益，不推荐）",
            "Auto Rotation": "大厅石距页「自动轮换」开关：选中石距后自动点开（192），"
                             "开启失败（如未配置轮换式神）只告警不中断流程",
            # 无单人模式：基类预设描述里「单人进副本选层页换队」分支不适用，覆写为本任务口径
            "Preset Enable": "预设御魂：任务开始时按「队伍名」于式神录应用御魂"
                             "（组队房间内没有换队入口，只套御魂不换出战式神），应用失败即结束任务",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空跳过御魂应用，按当前配置战斗",
            # A 类口径：分组定位消费在式神录（BaseBattleTask._apply_preset_souls），
            # 覆写基类 B 类「队伍预设分组名」措辞（审计 D-F5）
            "Group Name": "队伍预设分组名（可选）：式神录应用御魂先定位到该分组再找队伍，"
                          "留空在当前分组里直接找",
        })
        self.config_type.update({
            "UserStatus": {
                "type": "drop_down",
                "options": ["队长", "自动匹配"],
            },
        })

    # ---------- 任务入口 ----------

    @staticmethod
    def _is_weekend():
        """周末（周六/周日）=愤怒的石距窗口（官方介绍 232/233：石距副本仅周一~周五、
        愤怒的石距副本仅周六~日）；默认次数与入场幂等检查共用此单源。"""
        return datetime.datetime.now().weekday() >= 5

    def _matched_selected_hook(self):
        """匹配路选中后合并钩子（点「自动匹配」前）：自动轮换（按需，开启失败
        容忍不中断）+ 大厅角标幂等否决（置位标记由 auto_match 复核后中止匹配、
        _matched_room_battle 消费按完成收工，2026-12 幂等定版）。"""
        if self.config.get("Auto Rotation"):
            self._toggle_hub_rotation()
        self._hub_badge_veto("石距")

    def _run_impl(self):
        self.in_home_and_back()
        # 入场幂等：周末愤怒的石距先读遭遇卡「剩余挑战次数」（222 实测行中心
        # (0.524,0.701)），0 次直接收工；周一~周五石距卡无次数行实拍，不检查
        # （NEEDS LIVE）。队长/自动匹配两身份都从主页出发建队/匹配，均做检查。
        if self._is_weekend() and self._daily_attempts_exhausted(
                [("愤怒的石距", self.ANGRY_SEKIJI_ATTEMPTS_BOX)]):
            self.log_warning("愤怒的石距今日次数已用完，收工"
                             "（每日 0:00 和 12:00 各恢复 1 次）", notify=True)
            return True
        # A 类口径：组队房间没有换队入口（55/㉒ 定论），预设=任务开始时在式神录套御魂，
        # 失败即收尾，绝不拿错误御魂进组队流程
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            return False
        if self.config["UserStatus"] == "自动匹配":
            # 匹配身份不走 dungeon_page（无邀请环节）：加成在主页（庭院）提前开启
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")
            # 匹配连战循环归 _matched_room_battle：房主不开打/散房的退房重配由其
            # 内循环处理（2026-12 定版），匹配本身失败才任务失败；on_selected 合并
            # 钩子=自动轮换（按需、失败容忍）+ 大厅角标幂等否决（与建队路同判据）
            return bool(self._matched_room_battle(
                match=lambda: self.auto_match("石距", on_selected=self._matched_selected_hook)))
        # 创建队伍（队长）：建房 → 邀请 → 循环开战
        if not self.dungeon_page():
            if getattr(self, '_attempts_exhausted', False):
                self._attempts_exhausted = False
                # 大厅角标=今日已打完：按完成收工（0:00/12:00 各恢复 1 次）；
                # 统一落点回主页（审计 A-F7：与匹配路收尾口径一致）
                self.log_warning("石距今日次数已用完，收工", notify=True)
                self.Back_Home()
                return True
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
        """基类导航钩子：进石距协战房间并完成建队（2026-12 定版建队一律走大厅）：
        庭院开加成 → 底栏「组队」→ 左列选石距 →（按需）自动轮换 → 创建队伍。
        任一步失败即 False（失败即败口径；此时仍在庭院/大厅，由基类统一收尾）。"""
        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")
        if not self.open_hub():
            return False
        if not self.select_target("石距"):
            return False
        if self._hub_badge_veto("石距"):
            # 大厅左列倒计时角标（13-57-19 零态实拍，周末=愤怒的石距子串兼容）：
            # 置位标记 False，由 _run_impl 消费后按完成收场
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

    def create_team(self, item, sub_item=None):
        """石距大厅建队（周末项名=愤怒的石距，子串匹配天然兼容）。「创建队伍」弹窗为
        **两列版式**（队伍公开权限三选+等级，无预选继承行、无取消钮——227 实测，推翻
        御魂三列 156/159 同族假设），故不走 Navigator 通用链的继承校验：蓝勾像素复核
        「不公开」后直接点「N 创建」→ 等「协战队伍」房间（193/224 同位实测）。
        任一步失败留证返回 False。"""
        if not self.wait_click_ocr(match=re.compile('创建队伍'),
                                   box=self.box_of_screen(*self.CREATE_TEAM_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.snapshot('石距大厅-找不到创建队伍按钮')
            return False
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.SEKIJI_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot('石距大厅-创建队伍弹窗未打开')
            return False
        if not self._private_confirmed(box=self.SEKIJI_PRIVATE_BOX,
                                       patch=self.SEKIJI_PRIVATE_CHECK_PATCH):
            self.log_info('权限未勾「不公开」，补点一次')
            self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.SEKIJI_PRIVATE_BOX),
                               time_out=2, after_sleep=0.6)
            if not self._private_confirmed(box=self.SEKIJI_PRIVATE_BOX,
                                           patch=self.SEKIJI_PRIVATE_CHECK_PATCH):
                self.snapshot('石距大厅-权限设不上不公开')
                return False
        # 创建钮 OCR 读作「45 创建」（体力数字与按钮文字合并成一条，227 实测）：
        # ocr_and_click 的 list 形参合成子串正则命中合并条目（审计 E-F1：曾直传
        # re.Pattern，仓库 helper 只特判 str/list，生产必 TypeError；列表是全仓统一形态）
        if not self.ocr_and_click(['创建'], box=self.box_of_screen(*self.SEKIJI_CREATE_BTN_BOX),
                                  time_out=4, after_sleep=1.5):
            self.snapshot('石距大厅-找不到创建按钮')
            return False
        if not self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                             raise_if_not_found=False, time_out=8):
            self.snapshot('石距大厅-创建后未进房间')
            return False
        self.log_info('已进入协战房间')
        return True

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
        （未配置轮换式神时开启失败不影响流程）。状态判据=旋钮色块白/蓝
        占比（_orig 复测：186 关 white 0.0/blue 0.159、192 开 white 0.164/blue 0.280，
        与探索 56 开/58 关同签名）；跨皮（周末皮 228）同签名实测吻合
        （洁版 _orig 复测仍 NEEDS LIVE）。"""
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
        """旋钮状态像素判定：按钮在位才判定（OCR conf 0.99），开=白>0.08
        或 蓝>0.22（186 关/192 开 _orig 复测，两侧余量≥0.06；56/58 同签名），
        关=两者皆低。"""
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
        return bool(white > 0.08 or blue > 0.22)
