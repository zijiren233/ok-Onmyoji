import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.team_hub import TeamHubNavigator


class SoulZonesTask(TeamHubNavigator, BaseTeamDungeonTask):
    """御魂八岐大蛇（俗称魂土）：组队/单人/队员骨架复用 BaseTeamDungeonTask。

    与觉醒流程的差异通过类属性与钩子覆写表达：锁区域、队友等待 60s、
    建房走「创建队伍」、开战直接点击、首场结算多一步「发现宝藏」弹窗、
    队长结束走 Back_Home、单人结算走 Treasure 双识别。
    队长组队一律走组队大厅（2026-12 定版：组队入口配置删除，能走大厅的全部走大厅）：
    庭院底栏「组队」进大厅左列选御魂+层建队（154-156/164-167 实证交互机制）。
    「自动匹配」身份=大厅选御魂+层后点「智能匹配」（按钮文案），加入别人的队伍、
    以队员身份等房主开打（匹配成功后不再是队长，邀请/等好友 AND 语义整体不适用）。
    庭院加成能力来自 BuffBattleTask 混入的 HomeBuffMixin（不再逐任务显式声明，
    显式声明会与其 MRO 冲突），buff 在任务开头于庭院开（单人场景路进探索后不再碰加成）。
    """
    # 运行小结标题
    SUMMARY_TITLE = "御魂小结"

    # 智能匹配路：匹配进房确认等待（防 auto_match 提前返回时的防御复核）
    MATCH_ROOM_ENTER_TIMEOUT = 30
    # 匹配房间约 5 分钟自动开始（04分52秒后自动开始），留 1 分钟余量
    MATCH_ROOM_AUTO_START_TIMEOUT = 336
    # auto_match 等匹配进房上限（190：点匹配回主页等匹配成功自动进房；
    # 与组件默认 AUTO_MATCH_TIMEOUT、石距/年兽「匹配等待上限」默认 120 同口径）
    MATCH_WAIT_SECONDS = 120

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
御魂八岐大蛇（俗称魂土）：队长组队带好友、自动匹配路人、队员跟随、单人四种模式；战斗中「发现宝藏」弹窗自动点掉，
首场后处理默认队伍确认弹窗；第二场起自动重新上锁（否则会停在准备界面等人工开战）。
## 要点
- 队长模式等全员到位 60 秒，等不齐/邀请失败**记缺席照常开战**（2026-12 定版，
  空位开局游戏侧容忍，缺席者下一轮重新等/重邀）。
- 「挑战层」可选八岐大蛇 13 层中的最高四档：拾层=第10层、悲鸣=第11层、神罚=第12层、
  虚无=第13层；悲鸣/神罚/虚无可配专用队伍名，拾层用通用队伍名。
- 队长组队一律走组队大厅：庭院底栏点「组队」进大厅左列选御魂+层数建队（2026-12
  定版，组队入口不再可选）。任一步失败即结束不回落。
- 身份「自动匹配」=大厅选御魂+层后点「智能匹配」，加入别人的队伍——成功后你是
  **队员**，等房主开打（房间约 5 分钟自动开始）或跟随战斗，**不再邀请好友、不等
  好友到位**，好友配置在匹配身份下被忽略；任一步失败即结束不回落。
- 加成开关：各模式统一在任务开头于**庭院**开（加成面板主页化），进探索后不碰加成。
- 御魂选层页有「队伍预设」选队出战（同时替换御魂和队伍）：单人模式选层后自动按
  队伍名换队（悲鸣/神罚/虚无优先取各自的专用队伍名），失败即结束任务；
  队长/队员/匹配模式暂未接入自动换队（预设开启时任务开始会先在式神录套御魂，
  失败即结束；面板换队未接入时按当前锁定阵容继续）。
- 战斗结束识别两条线：Battle_Finish（模板）与「发现宝藏」（OCR），谁先出现处理谁。
- 配置了第一/第二个队友名字才等待队友。"""
    FLOW_CHART = [
        ("start", "启动：战斗-八岐大蛇"),
        ("dec", "身份（队长/自动匹配/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选御魂+所选层 → 创建队伍"
                 "（不公开默认已勾，复核一遍）"),
                ("step", "邀请好友（第一/第二个队友名字，按寻找队友模式查找）"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "等全部队友到位（AND 语义，各等 60s）", "等不齐 → 记缺席 → 照常开战"),
                    ("step", "锁定阵容（第二场起重新上锁）", "否则停在准备界面等人工点开战"),
                    ("step", "点开战 → 首场检测自动，后续 click_green"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：处理「发现宝藏」与默认队伍确认弹窗"),
                ]),
                ("step", "Back → 确认 → Home_Button → Back_Home"),
            ]),
            ("自动匹配", [
                ("title", "自动匹配流程"),
                ("step", "庭院开加成 → 底栏「组队」进大厅 → 左列选御魂+所选层 → 点「智能匹配」→ 等匹配进房"),
                ("step", "以队员身份等房主开打（约 5 分钟自动开始），跳过邀请",
                 "房主不开打/打完散房 → 退房重新匹配（次数/时限兜底）；匹配本身失败才 return False"),
                ("step", "Member_battle：跟随进战 → Find_finish 等结算", "失败/超时 → Back_Home → return False"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "庭院开加成 → 进探索 → 御魂 → 点所选层（场景路仅单人使用）"),
                ("step", "开启预设时：选层页「队伍预设」面板按队伍名选队出战",
                 "悲鸣/神罚/虚无优先专用队伍名；换队失败 → return False；未开启预设直接走原流程"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "点「挑战」→ Treasure() 等战斗结束", "识别「发现宝藏」（OCR）或 Battle_Finish（模板），先到先处理"),
                    ("step", "宝藏弹窗点左上关闭；Battle_Finish 补点一次"),
                ]),
                ("step", "Home_Button → in_home_and_back"),
            ]),
            ("队员", [
                ("title", "队员流程"),
                ("step", "锁定阵容，Member_battle：跟随队长进战", "首场检测自动；等 Member_Confirm 与队长邀请弹窗"),
                ("step", "Find_finish 失败/超时 → Back_Home → return False"),
                ("step", "循环结束 → Back_Home"),
            ]),
        ]),
        ("end", "结束"),
    ]

    # 八岐大蛇与基类（觉醒流程）默认参数的差异项
    PRESET_PAGE_NAME = "御魂（八岐大蛇）"
    LOCK_BOX = (0.02, 0.87, 0.27, 0.96)
    INVITE_CONFIRM_BOXES = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.1, 0.94, 0.29),
    )
    TEAM_SLOT_BOXES = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.07, 0.94, 0.29),
    )
    TEAM_WAIT_TIMEOUT = 60
    ALONE_INITIAL_LOCK = False
    EXIT_CONFIRM_BOX = (0.32, 0.52, 0.68, 0.67)
    LEADER_EXIT_HOME_AND_BACK = False
    MEMBER_FIRST_ROUND_GREEN = False
    MEMBER_FAIL_BACK_HOME = True
    MEMBER_CONFIRM_TIMEOUT = 30

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-八岐大蛇"
        self._hub_room_ready = False
        self._hub_matched = False
        self.description = ("御魂八岐大蛇（俗称魂土）挂机：可选挑战层 拾层(第10层)/悲鸣(第11层)/"
                            "神罚(第12层)/虚无(第13层)，支持队长组队、自动匹配路人、队员跟随、单人四种模式")
        self.default_config.update({
            "Soul Zones": "悲鸣",
            "Moans Team": "",
            "Judgement Team": "",
            "Nothingness Team": "",
        })
        self.config_description.update({
            "Soul Zones": "选择挑战的八岐大蛇层数：拾层=第10层、悲鸣=第11层、神罚=第12层、"
                          "虚无=第13层；悲鸣/神罚/虚无可配专用队伍名，拾层用通用队伍名",
            "UserStatus": "队伍角色：队长=大厅选御魂+层建队邀请好友；自动匹配=大厅匹配路人队"
                          "（以队员身份等房主开打，好友配置被忽略）；队员=等待好友邀请进队；"
                          "单人=选层页独自挑战",
            "Team Name": "通用队伍预设名称：所选层（悲鸣/神罚/虚无）未配置专用队伍名时使用；"
                         "各层全部留空则跳过换队，按当前阵容战斗",
            "Moans Team": "悲鸣专用队伍预设名称（游戏内「队伍预设」里的名字），留空则使用上方通用队伍名",
            "Judgement Team": "神罚专用队伍预设名称，留空则使用上方通用队伍名",
            "Nothingness Team": "虚无专用队伍预设名称，留空则使用上方通用队伍名",
        })
        self.config_type.update({
            "Soul Zones": {
                "type": "drop_down",
                "options": ["拾层", "悲鸣", "神罚", "虚无"],
                # 只显示当前所选副本的专用队伍行（配置值保留，切换副本不丢）
                "sub_configs": {
                    "悲鸣": ["Moans Team"],
                    "神罚": ["Judgement Team"],
                    "虚无": ["Nothingness Team"],
                },
            },
            "UserStatus": {
                "type": "drop_down",
                "options": ["队长", "自动匹配", "队员", "单人"],
            },
        })

    # ---------- 差异钩子 ----------

    def _dungeon_team_name(self):
        """按所选副本取专用预设队伍名；留空回退通用的 Team Name。"""
        zone_map = {
            "悲鸣": "Moans Team",
            "神罚": "Judgement Team",
            "虚无": "Nothingness Team",
        }
        key = zone_map.get(self.config["Soul Zones"])
        name = str(self.config.get(key) or "").strip() if key else ""
        if name:
            self.log_info(f"{self.config['Soul Zones']} 使用专用队伍「{name}」")
            return name
        return None

    def _enter_team_room(self):
        """八岐大蛇组队页多一步「创建队伍」确认。"""
        self.wait_click_ocr(match=re.compile("创建|队伍"), box=self.box_of_screen(0.75, 0.8, 0.93, 0.94),
                            time_out=6, raise_if_not_found=False)

    def _prepare_and_start_battle(self):
        """八岐大蛇不做准备页扫描，第二场起重新上锁后直接点开战。"""
        if self.count >= 2:
            # 第二场起重新上锁，否则停在准备界面等人工开战
            self._lock_team()
        self.click_relative(0.95, 0.90, after_sleep=0.5)
        self.log_info("进入battle")

    def _leader_first_settle_extra(self):
        """队长模式首场结算后先处理「发现宝藏」弹窗。"""
        if self.wait_ocr(match=re.compile('发现宝藏'), time_out=1, box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
            self.click_relative(0.1, 0.1, after_sleep=1)
        self.sleep(1)

    def _member_first_settle_extra(self):
        """队员模式首场结算后先处理「发现宝藏」弹窗。"""
        if self.wait_ocr(match=re.compile('发现宝藏'), time_out=1, box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
            self.click_relative(0.1, 0.1, after_sleep=0.5)

    def _alone_round(self):
        """单人模式单场：点挑战 → Treasure 双识别等战斗结束。"""
        if self.ocr_and_click(['挑战'], box=self.box_of_screen(0.87, 0.79, 0.98, 0.90)):
            self.log_info('点击挑战')
        result = self.Treasure()  # 每场都等待战斗结束
        if result == 'treasure':
            self.click_relative(0.1, 0.1, after_sleep=0.5)
            self.log_info("战斗结算：发现宝藏")
            return True
        if result == 'finish':
            self.wait_click_feature('Battle_Finish', threshold=0.7,
                                    box=self.B('Battle_Finish'),
                                    raise_if_not_found=False, time_out=5,
                                    after_sleep=1)
            return True
        if res := self.wait_feature('Battle_Finish', threshold=0.7,
                                    box=self.B('Battle_Finish'),
                                    raise_if_not_found=False, time_out=5):
            self.sleep(1)
            self.click(res, after_sleep=1)
        else:
            # Treasure/Battle_Finish 双线都未确认到战斗结束：按失败收队（队长/队员路径同口径），
            # 绝不计为完成——否则循环会拿「未结束的战场」继续点下一场
            self.log_warning("单人战斗：未确认到战斗结束（Treasure/Battle_Finish 双线超时）")
            self.snapshot('御魂单人-战斗结束未确认')
            return False
        return True

    def _alone_exit(self):
        """单人模式结束：Home_Button → 回主页。"""
        self.wait_click_feature("Home_Button", box=self.B("Home_Button"), threshold=0.8,
                                raise_if_not_found=False, time_out=6, after_sleep=2)
        self.in_home_and_back()
        return True

    # ---------- 副本导航与结算识别 ----------

    def SoulZones_page(self):
        # buff 主页化：进探索前此刻仍在主页（庭院），加成在此开启，探索路径不碰加成
        self._open_buff_logged()
        self.into_explore()

        if self.wait_click_feature('Exploration_Soul', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 Soul")
            self.info_set("步骤", "进入御魂页")
        elif self.ocr_and_click(['御魂','御','魂'],1,box=self.box_of_screen(0.02, 0.86, 0.14, 0.99)):
            # 兜底框覆盖底栏「御魂」文字（48 号截图实测 x≈0.055-0.105；旧框 0.18-0.26
            # 罩在「觉醒材料」上，永远兜不住「御魂」）
            self.log_info("已点击「御魂」入口")
        else:
            self.log_warning('找不到探索底栏「御魂」入口', screenshot=True)
            return False

        if not self.wait_ocr(match=re.compile("御魂"),box=self.box_of_screen(0.11,0,0.17,0.1),time_out=6):
            # 29 号截图：御魂标题在左上 (0.11-0.17, 0-0.1)；未确认页面前不盲点八岐大蛇坐标
            self.log_warning("未确认御魂页标题，进入御魂失败", screenshot=True)
            return False
        self.click_relative(0.2,0.5,after_sleep=1)  # 29：八岐大蛇塔卡 x≈0.03-0.29，(0.2,0.5) 在卡内
        self.log_info('点击八岐大蛇')
        self._swipe(0.11,0.69,0.11,0.22,0.5)
        self._swipe(0.11,0.69,0.11,0.22,0.5)
        self.sleep(0.5)
        # 29c：列表到底后 拾层 y≈0.445-0.505、悲鸣 y≈0.605-0.655、神罚 y≈0.745-0.805、
        # 虚无 y≈0.895-0.955（旧框下缘 0.94 裁掉「虚无」下半）；列文字 x≈0.095-0.16。
        # 八岐大蛇列表共 13 项、可视 6 项，到虚无需滚 7 行，惯性不足时补滑重试。
        zone = self.config["Soul Zones"]
        for attempt in range(3):
            if attempt:
                self._swipe(0.11, 0.69, 0.11, 0.22, 0.5)
                self.sleep(0.5)
            if self.ocr_and_click(zone, 1, box=self.box_of_screen(0.06, 0.10, 0.17, 0.97), time_out=2):
                self.log_info(f"寻找{zone}")
                return True
        self.log_warning(f"找不到{zone}", screenshot=True)
        return False

    def Treasure(self):
        """等待战斗结束：先到先处理「发现宝藏」（OCR）与 Battle_Finish（模板）。"""
        def check_battle_end():
            if self.count == 1:
                if self.find_one('Battle_Finish', threshold=0.7,
                                    box=self.B('Battle_Finish')):
                    return 'finish'
            if self.ocr(match=re.compile('发现宝藏'),
                        box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
                return 'treasure'
            else:
                if self.find_one('Battle_Finish', threshold=0.7,
                                    box=self.B('Battle_Finish')):
                    return 'finish'
            return None
        # 战斗常态宝藏弹窗/结算均不存在，post_action 节流轮询（仅未命中轮生效，命中即返）：
        # 框架 wait_condition 无内建间隔，不加则每轮 OCR+双模板满速空转至 BattleTime+15s
        result = self.wait_until(
                lambda: check_battle_end(),
                time_out=self.BattleTime + 15,
                raise_if_not_found=False,
                post_action=lambda: self.sleep(0.3),
            )
        return result

    # ---------- 队长大厅建队 / 自动匹配身份分流 ----------

    def dungeon_page(self):
        """基类 _run_impl 的副本导航钩子：队长=组队大厅建队链（庭院开加成 → 底栏
        「组队」→ 左列选御魂+所选层 → 创建队伍）；自动匹配=大厅选御魂+层后点
        「智能匹配」等进房（以队员身份等房主开打）；单人保持原御魂选层页导航
        （队员实际不走本钩子）。大厅/匹配任一步失败即 False，不回落（失败即败
        口径；此时仍在庭院/大厅/主页，由基类统一收尾）。大厅路建队成功后置
        _hub_room_ready、匹配路置 _hub_matched，由 leader_page/invitation/
        leader_battle 依次消费。
        匹配按钮实测文案=「智能匹配」（166），与其他玩法「自动匹配」（188/189）不同；
        匹配链（选目标→点匹配→等进房）由 TeamHubNavigator.auto_match 全程完成
        （其内部自做 open_hub/select_target，此处不得重复导航）。
        庭院加成走 HomeBuffMixin 场景自适应入口（随 BuffBattleTask 混入）。"""
        status = self.config["UserStatus"]
        if status in ("队长", "自动匹配"):
            self._open_buff_logged()
            zone = self.config["Soul Zones"]
            if status == "队长":
                if not self.open_hub():
                    return False
                if not self.select_target("御魂", zone):
                    return False
                if not self.create_team("御魂", zone):
                    return False
                self._hub_room_ready = True
                return True
            # 自动匹配：auto_match 内部完成 进大厅→选御魂+层→点匹配→等进房（166/190）
            if not self.auto_match("御魂", zone, wait=self.MATCH_WAIT_SECONDS):
                return False
            self._hub_matched = True
            return True
        return self.SoulZones_page()

    def leader_page(self):
        """大厅/匹配路已不在场景页：大厅路在协战房间（dungeon_page 内建队完成），
        跳过场景「组队→创建队伍」链；匹配路以队员身份在房（或正回主页等进房，
        由 leader_battle 的进房确认兜住），同样跳过。场景路原样走基类逻辑。
        匹配标志此处不清空：invitation/leader_battle 还要按队员身份分路，最后
        在 leader_battle 消费复位。"""
        if getattr(self, "_hub_matched", False):
            self.log_info("匹配路为队员身份，跳过场景建队链")
            return True
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("大厅路已在房间，跳过场景建队")
            return True
        return super().leader_page()

    def invitation(self):
        """匹配路是别人队伍的队员：绝无邀请环节（把好友拉进别人的房间是破坏性行为），
        直接跳过；大厅/场景建队路原样走基类邀请。"""
        if getattr(self, "_hub_matched", False):
            self.log_info("匹配路不邀请好友（队员身份）")
            return True
        return super().invitation()

    def leader_battle(self):
        """匹配路=专属连战循环（2026-12 定版：散房/房主不开打退房重配，见
        _matched_member_loop）；大厅/场景建队路保持基类队长循环（等全部好友到位
        才开战的 AND 语义不适用于匹配队）。"""
        if getattr(self, "_hub_matched", False):
            self._hub_matched = False
            return self._matched_member_loop()
        return super().leader_battle()

    def _wait_matched_room_start(self):
        """匹配路等开打两段确认：先确认已进匹配房间（「协战队伍」标题出现——
        auto_match 返回成功时房间应已在，这里只做防御复核），再等标题消失=
        房主已开打（匹配房间约 5 分钟自动开始， 04分52秒后自动开始；
        战斗/准备流程中房间标题不在）。超时（含房主解散房间）留证失败收队。"""
        title_box = self.box_of_screen(*self.ROOM_TITLE_BOX)
        rx = re.compile(self.ROOM_TITLE_PATTERN)
        if not self.wait_until(lambda: self.ocr(match=rx, box=title_box),
                               time_out=self.MATCH_ROOM_ENTER_TIMEOUT, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.5)):
            self.snapshot('智能匹配后未进入房间')
            return False
        if not self.wait_until(lambda: not self.ocr(match=rx, box=title_box),
                               time_out=self.MATCH_ROOM_AUTO_START_TIMEOUT, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.5)):
            self.snapshot('匹配房间等房主开打超时')
            return False
        self.log_info("房主已开打，以队员身份跟随战斗")
        return True

    def _matched_member_loop(self):
        """匹配身份连战（2026-12 人体工学定版）：匹配房间打完一场散房 → 回主页
        重新匹配；房主约 5 分钟不开打 → 退房重新匹配——均不再按失败收场，由
        次数/时限/体力兜底；匹配本身失败（横幅超时/进房复核失败）才 False。
        房间存续（连续多场不散）时直接跟随下一场不重配。收工恒 True。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("御魂匹配跟随")
                break
            if not self._still_in_room() and not self._rejoin_matched_room():
                return False
            if not self._wait_matched_room_start():
                if self._still_in_room():
                    # 房主未开打（标题仍在=未开战，含约 5 分钟自动开始超时）：
                    # 退房重新匹配，不按失败收场（2026-12 定版）
                    self.log_warning("房主未开打（房间仍在），退房重新匹配")
                    self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
                    self.Back_Home()
                    continue
                return False
            if self.count == 1:
                self.log_info("进入检测1")
                self.log_info("检测是否为自动")
                self.change_auto()
            else:
                self.click_green()
            if not self._wait_battle_result():
                return False
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        self.Back_Home()
        return True

    def _rejoin_matched_room(self):
        """（重新）进匹配房：非首轮先回主页再走 auto_match 全链（内部自做
        进大厅/选御魂+层/点匹配/等横幅）。"""
        if self.count > 1:
            self.log_info("战斗结束后已不在房间，回主页重新匹配")
            self.Back_Home()
        return bool(self.auto_match("御魂", self.config["Soul Zones"], wait=self.MATCH_WAIT_SECONDS))
