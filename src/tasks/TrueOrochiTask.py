import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask


class TrueOrochiTask(BaseTeamDungeonTask):
    """真·八岐大蛇（俗称真蛇，周常）：队长/队员/单人骨架复用 BaseTeamDungeonTask。

    与御魂/觉醒流程的差异通过类属性与钩子覆写表达：
    - 入口在探索大地图左上「真八岐大蛇」图标，详情页点「挑战」经确认弹窗、创建队伍
      弹窗（不公开→创建）进协战房间，房间/邀请 UI 与魂土同版式（复用公共链）；
    - 真蛇不锁阵容（上游口径：锁阵容会跳过「准备」页导致流程错位）；
    - 开战链：房间「挑战」→ 准备页「准备」→「自动准备」→ 检测自动（十层连战一次结算）；
    - 换御魂统一走式神录预设（A 类）：真蛇详情页没有页面级「队伍预设」面板，
      队长/队员/单人三种身份同口径，失败即结束任务；
    - 每周一场，默认挑战次数 1；十层连战耗时长，单场超时默认放宽到 30 分钟。
    """

    # 非次数驱动：不出现「挑战时限」选项；「挑战次数」保留（默认 1，失败后可在
    # 同一房间内重试，重试场依赖首场点过的「自动准备」续场——NEEDS LIVE）
    COUNT_DRIVEN = False

    # 运行小结标题
    SUMMARY_TITLE = "真蛇小结"

    # ── 真蛇页面几何（上游移植模板 + 现有组队实测素材锚定；NEEDS LIVE 项见 README） ──
    ENTRY_ICON_BOX = (0.01, 0.13, 0.11, 0.34)     # 探索大地图左上「真八岐大蛇」入口图标搜索框（上游同框）
    ENTRY_OCR_BOX = (0.00, 0.13, 0.14, 0.36)      # 入口 OCR 兜底窄框（真八岐|八岐|大蛇，命中才点）
    DETAIL_ATTACK_BOX = (0.74, 0.64, 0.85, 0.86)  # 真蛇详情页右下「挑战」模板搜索框（兼详情页落点确认）
    # 进入确认弹窗「确定」按钮行窄框（全游戏确认弹窗同版式，按钮行 y 0.55-0.66 承重窄框勿扩）
    ENTER_CONFIRM_BOX = (0.53, 0.55, 0.66, 0.66)
    CREATE_DIALOG_BOX = (0.61, 0.67, 0.78, 0.74)  # 创建队伍弹窗「不公开（仅邀请）」选项（54/159 号实测）
    CREATE_CLICK = (0.68, 0.80)                   # 创建队伍弹窗「创建」按钮（54/159 号实测）
    ROOM_CHALLENGE_BOX = (0.89, 0.78, 1, 1)       # 协战房间右下「挑战」（55 号房间同位）
    READY_BOX = (0.84, 0.71, 0.99, 0.97)          # 准备页「准备」按钮（右下，上游同框）
    AUTO_READY_BOX = (0.83, 0.57, 0.99, 0.72)     # 准备页「自动准备」按钮（「准备」上方，上游同框）
    # 战斗界面左下技能条（妖术/普攻仅战斗内存在；房间底栏「自动挑战」含自动二字必须避开）
    BATTLE_UI_BOX = (0.02, 0.85, 0.99, 1.0)

    MEMBER_READY_WAIT = 300   # 队员等队长点「挑战」后准备页/战斗界面出现的等待上限（与邀请等待同量级）
    LEADER_READY_WAIT = 10    # 队长/单人点完房间「挑战」后准备页出现的等待

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
真·八岐大蛇（俗称真蛇，周常）：队长组队带好友、队员跟随、单人三种模式；十层连战一次结算，
默认打一场即收工。失败可手动重跑，或调高挑战次数在同一房间内重试（重试场依赖首场点过的
「自动准备」续场，NEEDS LIVE）。
## 要点
- 入口：探索大地图左上「真八岐大蛇」图标（上游移植模板），模板未命中用入口旁窄框 OCR
  兜底（真八岐|八岐|大蛇，命中才点，宁可报失败不误点）；NEEDS LIVE：入口图标随版本改版。
- 详情页「挑战」→ 确认弹窗「确定」（弹窗不一定出现）→ 创建队伍弹窗「不公开（仅邀请）」
  →「创建」进协战房间（弹窗几何复用魂土实测）；NEEDS LIVE：真蛇确认弹窗版式。
- 队长模式全员到位才开战（AND 语义，等不齐 60 秒记缺席收队）；邀请确认框沿用组队公共链，
  NEEDS LIVE：真蛇房间队友头像/邀请确认框是否与魂土完全一致。
- 真蛇不锁阵容（锁阵容会跳过「准备」页）：开战链 = 房间「挑战」→ 准备页「准备」→
  「自动准备」→ 检测自动；若游戏侧阵容已锁直接开战则按战斗界面识别接管。
  NEEDS LIVE：「准备/自动准备」按钮实测位置与「自动准备」续场语义。
- 绿标 7 个单位位（6 式神 + 阴阳师）：「绿标」从左到右填写 1-7，7 为阴阳师，0 为不绿标；
  号位坐标为上游移植起点，NEEDS LIVE 实机校准。
- 结算等待用公共 Find_finish（胜利横幅/结算画面/通关时间 OCR/失败横幅四分支）；
  NEEDS LIVE：真蛇结算版式（御魂结算页/出蛇确认框等）若公共识别不覆盖会按超时收场，
  实测后需扩展公共结算识别（已交主会话）。
- 预设换御魂：三种身份统一在任务开始时于式神录按「队伍名」应用御魂配置
  （真蛇没有页面级「队伍预设」面板），未填队伍名或应用失败即结束任务。
- 十层连战耗时长：单场超时默认 1800 秒，可按队伍强度在「单场超时」里调整。"""
    FLOW_CHART = [
        ("start", "启动：周常-战斗-真八岐大蛇"),
        ("step", "回主页"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "开启预设时：式神录按「队伍名」套御魂（三种身份同口径）",
                 "未填队伍名/应用失败 → return False"),
                ("step", "进探索 → 开加成 → 左上「真八岐大蛇」入口（模板+窄框OCR兜底）→ 详情页「挑战」"),
                ("step", "确认弹窗「确定」→ 创建队伍弹窗「不公开（仅邀请）」→「创建」"),
                ("step", "邀请好友（第一/第二个队友名字，按寻找队友模式查找）", "任一位失败 → return False"),
                ("loop", "战斗循环（挑战次数）", [
                    ("step", "等全部队友到位（AND 语义，各等 60s）", "等不齐 → 记缺席 → Back_Home → return False"),
                    ("step", "房间「挑战」→ 等准备页点「准备」→「自动准备」",
                     "游戏侧已锁阵容直进时按战斗界面识别接管；战斗未开启 → 本轮按失败处理"),
                    ("step", "首场检测自动（含绿标 1-7），后续场靠「自动准备」续场+补绿标"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False；真蛇结算版式 NEEDS LIVE"),
                    ("step", "首场后：默认队伍确认弹窗"),
                ]),
                ("step", "Back → 确认 → Home_Button → in_home_and_back"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "进探索 → 真蛇入口 → 详情页「挑战」→ 确认 → 创建队伍弹窗（同队长建房）"),
                ("loop", "战斗循环（挑战次数）", [
                    ("step", "房间「挑战」→ 首场「准备/自动准备/检测自动」，后续场自动续场"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                ]),
                ("step", "Back → 确认 → Home_Button → in_home_and_back"),
            ]),
            ("队员", [
                ("title", "队员流程"),
                ("step", "进探索 → 开加成 → 等队长邀请（Invitation_Confirm，300s）", "超时 → return False"),
                ("step", "等队长开战：准备页出现后点「准备/自动准备」→ 检测自动",
                 "等不到（300s）→ 本轮按失败处理；游戏侧直进开战按战斗界面识别接管"),
                ("step", "Find_finish 等结算", "失败 → Back_Home → return False"),
                ("step", "循环结束 → Back_Home"),
            ]),
        ]),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "周常-战斗-真八岐大蛇"
        self.description = ("真·八岐大蛇（真蛇）周常挑战：队长组队带好友、队员跟随、单人三种模式；"
                            "十层连战一次结算，打完一场即收工")
        # 真蛇为十层连战长战斗，基类默认 180 秒必超时，任务默认改 30 分钟（配置上限值）
        self.default_config["BattleTime"] = 1800
        # 真蛇换御魂走式神录预设（无分组过滤），裁掉继承来的「分组名」配置
        self._drop_config_keys("Group Name")
        self.config_description.pop("Group Name", None)
        self.config_description.update({
            "BattleTime": "单场（十层连战）的超时时间：真蛇整场耗时较长，默认 1800 秒；"
                          "队伍强度高可调低，超时会按战斗超时结束任务",
            "Green Enable": "是否绿标（战斗内标记集火/支援目标的绿色序号）：真蛇从左到右填写 1-7，"
                            "7 为阴阳师，0 为不绿标；号位坐标以上游移植为起点，以实机校准为准",
            "Preset Enable": "预设换御魂：任务开始时按「队伍名」在式神录应用对应御魂配置"
                             "（只套御魂不换出战式神）；真蛇没有页面级「队伍预设」面板，"
                             "队长/队员/单人三种身份同口径，未填队伍名或应用失败即结束任务",
            "Team Name": "要应用的队伍预设名称（游戏内式神录「预设」列表里的名字）",
        })
        self.config_type.update({
            "Green Enable": {"min": 0, "max": 7},
        })
        # 战斗内 7 个单位位（6 式神 + 阴阳师）：上游坐标仅作起点，NEEDS LIVE 校准
        self.green = {
            1: (0.19, 0.62),
            2: (0.26, 0.77),
            3: (0.39, 0.62),
            4: (0.56, 0.63),
            5: (0.67, 0.71),
            6: (0.75, 0.54),
            7: (0.48, 0.84),   # 7 = 阴阳师
        }
        # 本轮战斗链路是否已开启（点中房间「挑战」或准备页「准备」或识别到战斗界面）：
        # 未开启时按失败快速收场，不空等单场超时
        self._round_entered = False

    # ---------- 副本导航 ----------

    def dungeon_page(self):
        """进入真蛇页面：探索大地图 → 左上「真八岐大蛇」入口 → 详情页落点确认
        （右下「挑战」模板可见才算到位）。入口模板未命中时用入口旁窄框 OCR 兜底
        （真八岐|八岐|大蛇，命中才点），宁可报失败不误点。"""
        self.into_explore()
        self.info_set("步骤", "进入探索页面")

        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")

        if not self.wait_click_feature('Trueorochi', threshold=0.7,
                                       box=self.box_of_screen(*self.ENTRY_ICON_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            if not self.wait_click_ocr(match=re.compile('真八岐|八岐|大蛇'),
                                       box=self.box_of_screen(*self.ENTRY_OCR_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=1.5):
                self.snapshot("真蛇-找不到入口")
                self.log_warning("探索大地图找不到真八岐大蛇入口")
                return False
            self.log_info("已通过 OCR 兜底点击真蛇入口")
        else:
            self.log_info("已点击真蛇入口")

        # 详情页确认：右下「挑战」按钮模板可见才算到位，未确认前不盲点弹窗按钮
        if not self.wait_feature('Trueorochi_Attack_Ocr', threshold=0.7,
                                 box=self.box_of_screen(*self.DETAIL_ATTACK_BOX),
                                 raise_if_not_found=False, time_out=6):
            self.snapshot("真蛇-详情页未确认")
            self.log_warning("未确认进入真蛇详情页（右下「挑战」不可见）")
            return False
        self.info_set("步骤", "进入真蛇页面")
        return True

    def leader_page(self):
        """从真蛇详情页创建不公开协战队伍：点「挑战」→ 确认弹窗「确定」（不一定出现，
        全游戏确认弹窗同版式按钮行窄框）→ 创建队伍弹窗「不公开（仅邀请）」→「创建」
        （弹窗几何复用魂土实测）。任一必需步失败返回 False。"""
        if not self.wait_click_feature('Trueorochi_Attack_Ocr', threshold=0.7,
                                       box=self.box_of_screen(*self.DETAIL_ATTACK_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("真蛇详情页找不到「挑战」按钮")
            return False
        self.log_info("点击挑战")
        if self.wait_click_ocr(match=re.compile('确定|确认'),
                               box=self.box_of_screen(*self.ENTER_CONFIRM_BOX),
                               raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_info("已确认进入弹窗")
        if not self.ocr_and_click(['不公开', '仅邀请'],
                                  box=self.box_of_screen(*self.CREATE_DIALOG_BOX)):
            self.log_warning("创建队伍弹窗未找到「不公开/仅邀请」选项")
            return False
        self.log_info("已选择「不公开/仅邀请」")
        self.click_relative(*self.CREATE_CLICK, after_sleep=1)
        return True

    # ---------- 开战链（挑战 → 准备 → 自动准备） ----------

    def _lock_team(self, lock: bool = True):
        """真蛇不锁阵容：沿用上游口径，锁阵容会跳过「准备」页导致挑战/准备流程错位。
        基类队长/队员/单人各循环里的锁定调用在此统一置空（若游戏侧自带锁定则由
        _true_orochi_ready_up 的战斗界面识别接管）。"""
        # 有意置空：真蛇开战链 = 房间「挑战」→ 准备页「准备」→「自动准备」（NEEDS LIVE 复核）

    def _true_orochi_ready_up(self, wait):
        """等待准备页出现并点「准备」→「自动准备」，返回是否进入战斗链路。
        两路信号任一成立即可：准备页「准备」可点（点了）；战斗界面已亮（妖术|普攻，
        阵容被游戏侧锁定时挑战会跳过准备页直接开战，无准备页）。
        「自动准备」可选：十层连战自动续场靠它，识别失败只告警不失败（NEEDS LIVE）。"""
        def _entered():
            if self.wait_click_feature('Ready_Ocr', threshold=0.7,
                                       box=self.box_of_screen(*self.READY_BOX),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.5):
                self.log_info("已点击「准备」")
                return True
            if self.wait_click_ocr(match=re.compile('准备'), box=self.box_of_screen(*self.READY_BOX),
                                   raise_if_not_found=False, time_out=0.8, after_sleep=0.5):
                self.log_info("已点击「准备」（模板未命中，OCR 兜底）")
                return True
            if self.ocr(match=re.compile('妖术|普攻'), box=self.box_of_screen(*self.BATTLE_UI_BOX)):
                self.log_info("未见准备页，战斗已直接开启")
                return True
            return False

        if not self.wait_until(_entered, time_out=wait, settle_time=0, raise_if_not_found=False,
                               # 准备页/战斗界面整段时间不会出现，post_action 节流轮询
                               post_action=lambda: self.sleep(0.3)):
            self.log_warning(f"{wait:g} 秒内未等到准备页/战斗界面")
            return False
        if self.wait_click_feature('Trueorochi_Auto_Ready', threshold=0.7,
                                   box=self.box_of_screen(*self.AUTO_READY_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.5):
            self.log_info("已点击「自动准备」")
        else:
            self.log_info("未找到「自动准备」（可能已开启或直接开战）")
        return True

    def _click_room_challenge(self):
        """协战房间点右下「挑战」；点中即视为本轮战斗链路开启。"""
        if self.wait_click_feature('Challenge_Featrue', threshold=0.7,
                                   box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击挑战")
            self._round_entered = True
            return True
        self.log_warning("协战房间找不到「挑战」按钮")
        return False

    def _prepare_and_start_battle(self):
        """队长模式：协战房间全员到位后点右下「挑战」进入准备阶段。
        真蛇不扫准备页 OCR、不重新上锁，「准备/自动准备」在首场检测钩子里统一处理；
        每轮入口重置战斗链路标记（挑战点不中时本轮快速失败，不空等单场超时）。"""
        self._round_entered = False
        if not self._click_room_challenge():
            return
        self.log_info("进入battle")

    def _first_round_switch(self):
        """首场战斗准备：准备页点「准备」→「自动准备」→ 检测自动战斗（含绿标）。
        队员身份的准备页要等队长点「挑战」后才出现，等待窗口放宽到 MEMBER_READY_WAIT；
        点「准备」只补置战斗链路标记，不清除（挑战已点中但被锁阵容直进的场次不能误杀）。"""
        self.log_info("进入检测1")
        wait = self.MEMBER_READY_WAIT if self.config["UserStatus"] == "队员" else self.LEADER_READY_WAIT
        if self._true_orochi_ready_up(wait):
            self._round_entered = True
        self.log_info("检测是否为自动")
        # 等其他玩家就绪的间隙战斗界面可能还没亮，自动检测未确认时补一次
        if not self.change_auto(self.green, self.GreenNum):
            self.change_auto(self.green, self.GreenNum)

    def _wait_battle_result(self):
        """等待单场战斗结算；战斗链路未开启（挑战/准备都没点到）时不空等单场超时。"""
        if not self._round_entered:
            self.log_warning("真蛇战斗未开启（未点到挑战/准备），本轮按失败处理")
            return False
        return super()._wait_battle_result()

    # ---------- 单人模式 ----------

    def _apply_alone_page_preset(self):
        """真蛇详情页没有页面级「队伍预设」面板：单人模式与队长/队员同口径（A 类），
        回主页在式神录按「队伍名」应用御魂，失败即结束任务；应用后重新导航回真蛇页面。
        未开启预设直接放行，完全走原流程。"""
        if not self.config.get("Preset Enable"):
            return True
        self.in_home_and_back()
        if not self._apply_preset_souls():
            return False
        return self.dungeon_page()

    def _alone_round(self):
        """单人模式单场：首场先进真蛇房间（详情页「挑战」→ 确认 → 创建队伍弹窗），
        再点房间「挑战」→ 首场准备/自动准备/检测自动，后续场靠「自动准备」续场。"""
        if self.count == 1 and not self.leader_page():
            return False
        self._round_entered = False
        if not self._click_room_challenge():
            return False
        if self.count == 1:
            self._first_round_switch()
        else:
            self.click_green(self.green, self.GreenNum)
        if not self._wait_battle_result():
            return False
        if self.count == 1:
            self._alone_first_settle()
        return True

    def _alone_first_settle(self):
        """真蛇单人没有队友，首场结算后没有队长邀请弹窗，无需处理。"""
