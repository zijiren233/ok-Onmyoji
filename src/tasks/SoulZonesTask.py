import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.home_buff import HomeBuffMixin
from src.tasks.mixins.team_hub import TeamHubNavigator


class SoulZonesTask(TeamHubNavigator, HomeBuffMixin, BaseTeamDungeonTask):
    """御魂八岐大蛇（俗称魂土）：组队/单人/队员骨架复用 BaseTeamDungeonTask。

    与觉醒流程的差异通过类属性与钩子覆写表达：锁区域、队友等待 60s、
    建房走「创建队伍」、开战直接点击、首场结算多一步「发现宝藏」弹窗、
    队长结束走 Back_Home、单人结算走 Treasure 双识别。
    队长组队入口双路（试点）：场景=御魂选层页点「组队」（默认，进大厅自动预选
    目标，157/158/159 实证）；大厅=庭院底栏「组队」进大厅左列选目标（154-156/
    164-167 实证交互机制，走 TeamHubNavigator，默认值保守取场景待实机验证）。
    """
    # 运行小结标题
    SUMMARY_TITLE = "御魂小结"

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
御魂八岐大蛇（俗称魂土）：队长组队带好友、队员跟随、单人三种模式；战斗中「发现宝藏」弹窗自动点掉，
首场后处理默认队伍确认弹窗；第二场起自动重新上锁（否则会停在准备界面等人工开战）。
## 要点
- 队长模式**全员到位才开战**（缺席的队友会被丢下）；
  等不齐 60 秒记缺席收队返回。
- 「挑战层」可选八岐大蛇 13 层中的最高四档：拾层=第10层、悲鸣=第11层、神罚=第12层、
  虚无=第13层；悲鸣/神罚/虚无可配专用队伍名，拾层用通用队伍名。
- 队长「组队入口」可选：场景（默认）=御魂选层页点「组队」，进大厅自动预选目标；
  大厅=回庭院底栏点「组队」进组队大厅左列选御魂+层数建队（操作路径更短，
  仍处试点，任一步失败即结束不回落，遇到问题请改回场景）。
- 御魂选层页有「队伍预设」选队出战（同时替换御魂和队伍）：单人模式选层后自动按
  队伍名换队（悲鸣/神罚/虚无优先取各自的专用队伍名），失败即结束任务；
  队长/队员模式暂未接入自动换队（按当前锁定阵容继续）。
- 战斗结束识别两条线：Battle_Finish（模板）与「发现宝藏」（OCR），谁先出现处理谁。
- 配置了第一/第二个队友名字才等待队友。"""
    FLOW_CHART = [
        ("start", "启动：战斗-八岐大蛇"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "进探索 → 开加成 → 底栏「御魂」→ 御魂页点八岐大蛇"),
                ("step", "下滑两屏 → 点所选层（拾层/悲鸣/神罚/虚无）"),
                ("step", "组队：场景路 点「组队」→ 创建队伍 → 不公开/仅邀请",
                 "「组队入口」选大厅则改走：庭院底栏「组队」→ 大厅左列选御魂+所选层 → 创建队伍（不公开默认已勾，复核一遍）"),
                ("step", "邀请好友（第一/第二个队友名字，按寻找队友模式查找）"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "等全部队友到位（AND 语义，各等 60s）", "等不齐 → 记缺席 → Back_Home → return False"),
                    ("step", "锁定阵容（第二场起重新上锁）", "否则停在准备界面等人工点开战"),
                    ("step", "点开战 → 首场检测自动，后续 click_green"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：处理「发现宝藏」与默认队伍确认弹窗"),
                ]),
                ("step", "Back → 确认 → Home_Button → Back_Home"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "进探索 → 开加成 → 御魂 → 点所选层（同队长导航）"),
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
        self.description = ("御魂八岐大蛇（俗称魂土）挂机：可选挑战层 拾层(第10层)/悲鸣(第11层)/"
                            "神罚(第12层)/虚无(第13层)，支持队长组队、队员跟随、单人三种模式")
        self.default_config.update({
            "Soul Zones": "悲鸣",
            "Team Entry": "场景",
            "Moans Team": "",
            "Judgement Team": "",
            "Nothingness Team": "",
        })
        self.config_description.update({
            "Soul Zones": "选择挑战的八岐大蛇层数：拾层=第10层、悲鸣=第11层、神罚=第12层、"
                          "虚无=第13层；悲鸣/神罚/虚无可配专用队伍名，拾层用通用队伍名",
            "Team Entry": "队长模式组队入口：场景（默认）=御魂选层页点「组队」，进大厅自动预选"
                          "目标、创建队伍弹窗直接带好参数（实测最稳）；大厅=回庭院底栏点「组队」"
                          "进组队大厅左列选御魂+所选层建队（路径更短，仍处试点，任一步失败即"
                          "结束不回落）；仅队长模式生效，单人/队员模式不受影响",
            "Team Name": "通用队伍预设名称：所选层（悲鸣/神罚/虚无）未配置专用队伍名时使用",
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
            "Team Entry": {
                "type": "drop_down",
                "options": ["场景", "大厅"],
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
            self.log_warning("单人战斗：未找到结算按钮 Battle_Finish")
        return True

    def _alone_exit(self):
        """单人模式结束：Home_Button → 回主页。"""
        self.wait_click_feature("Home_Button", box=self.B("Home_Button"), threshold=0.8,
                                raise_if_not_found=False, time_out=6, after_sleep=2)
        self.in_home_and_back()
        return True

    # ---------- 副本导航与结算识别 ----------

    def SoulZones_page(self):
        self.into_explore()

        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")

        if self.wait_click_feature('Exploration_Soul', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 Soul")
            self.info_set("步骤", "进入Soul")
        elif self.ocr_and_click(['御魂','御','魂'],1,box=self.box_of_screen(0.02, 0.86, 0.14, 0.99)):
            # 兜底框覆盖底栏「御魂」文字（48 号截图实测 x≈0.055-0.105；旧框 0.18-0.26
            # 罩在「觉醒材料」上，永远兜不住「御魂」）
            self.log_info("已点击「御魂」入口")
        else:
            self.log_info('找不到Soul')
            return False

        if not self.wait_ocr(match=re.compile("御魂"),box=self.box_of_screen(0.11,0,0.17,0.1),time_out=6):
            # 29 号截图：御魂标题在左上 (0.11-0.17, 0-0.1)；未确认页面前不盲点八岐大蛇坐标
            self.log_warning("未确认御魂页标题，进入御魂失败")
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
        self.log_warning(f"找不到{zone}")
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

    # ---------- 队长组队入口双路（场景默认 / 大厅试点） ----------

    def dungeon_page(self):
        """基类 _run_impl 的副本导航钩子：队长+「大厅」入口走组队大厅建队链
        （开加成 → 底栏「组队」→ 左列选御魂+所选层 → 创建队伍），其余（场景入口、
        单人、队员）保持原御魂选层页导航。大厅路任一步失败即 False，不回落场景路
        （失败即败口径；此时仍在大厅/庭院，由基类统一收尾）。大厅路建队成功后置
        _hub_room_ready，leader_page 据此跳过场景建队链直接交给 invitation()。
        大厅路不进探索地图，加成改在庭院开（HomeBuffMixin 场景自适应入口）。"""
        if self.config["UserStatus"] == "队长" and self.config.get("Team Entry") == "大厅":
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")
            zone = self.config["Soul Zones"]
            if not self.open_hub():
                return False
            if not self.select_target("御魂", zone):
                return False
            if not self.create_team("御魂", zone):
                return False
            self._hub_room_ready = True
            return True
        return self.SoulZones_page()

    def leader_page(self):
        """大厅路已在协战房间（dungeon_page 内建队完成）：跳过场景「组队→创建队伍」
        链，直接进入邀请阶段；场景路原样走基类逻辑。"""
        if getattr(self, "_hub_room_ready", False):
            self._hub_room_ready = False
            self.log_info("大厅路已在房间，跳过场景建队")
            return True
        return super().leader_page()
