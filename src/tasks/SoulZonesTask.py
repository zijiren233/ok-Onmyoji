import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask


class SoulZonesTask(BaseTeamDungeonTask):
    """魂土（悲鸣之底）：组队/单人/队员骨架复用 BaseTeamDungeonTask。

    与觉醒流程的差异通过类属性与钩子覆写表达：锁区域、队友等待 60s、
    建房走「创建队伍」、开战直接点击、首场结算多一步「发现宝藏」弹窗、
    队长结束走 Back_Home、单人结算走 Treasure 双识别。
    """
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
魂土（悲鸣之底）：队长组队带好友、队员跟随、单人三种模式；战斗中「发现宝藏」弹窗自动点掉，
首场后处理默认队伍确认弹窗；首场解锁换预设队伍（准备界面「预设」弹窗），第二场起自动重新上锁
（否则会停在准备界面等人工开战）。
## 要点
- 队长模式**全员到位才开战**（缺席的队友会被丢下）；
  等不齐 60 秒记缺席收队返回。
- 「Soul Zones」可选悲鸣/神罚/虚无/拾层，拾层使用默认预设队伍。
- 战斗结束识别两条线：Battle_Finish（模板）与「发现宝藏」（OCR），谁先出现处理谁。
- 配置了第一/第二个队友名字才等待队友。"""
    FLOW_CHART = [
        ("start", "启动：战斗-魂土"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "进探索 → 开加成 → 底栏「御魂」→ 御魂页点八岐大蛇"),
                ("step", "下滑两屏 → 点所选层（悲鸣/神罚/虚无/拾层）"),
                ("step", "组队：点「组队」→ 创建队伍 → 不公开/仅邀请"),
                ("step", "邀请好友（第一/第二个队友名字，按寻找队友模式查找）"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "等全部队友到位（AND 语义，各等 60s）", "等不齐 → 记缺席 → Back_Home → return False"),
                    ("step", "锁定阵容（首场开启预设换队则先解锁；第二场起重新上锁）", "否则停在准备界面等人工点开战"),
                    ("step", "点开战 →（换队场：准备界面「预设」弹窗按名字应用队伍后重新锁定）→ 首场检测自动，后续 click_green"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：处理「发现宝藏」与默认队伍确认弹窗"),
                ]),
                ("step", "Back → 确认 → Home_Button → Back_Home"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "进探索 → 开加成 → 御魂 → 点所选层（同队长导航）"),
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

    # 魂土与基类（觉醒流程）默认参数的差异项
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
        self.name = "战斗-魂土"
        self.default_config.update({
            "Soul Zones": "悲鸣",
            "Moans Team": "",
            "Judgement Team": "",
            "Nothingness Team": "",
        })
        self.config_description.update({
            "Soul Zones": "选择要挑战的御魂副本，拾层使用游戏内自动轮换阵容",
            "Team Name": "通用队伍预设名称：所选副本（悲鸣/神罚/虚无）未配置专用队伍名时使用，留空不换队",
            "Moans Team": "悲鸣专用预设队伍名称（游戏内「队伍预设」里的名字），留空则使用上方通用 Team Name",
            "Judgement Team": "神罚专用预设队伍名称，留空则使用上方通用 Team Name",
            "Nothingness Team": "虚无专用预设队伍名称，留空则使用上方通用 Team Name",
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
        """魂土组队页多一步「创建队伍」确认。"""
        self.wait_click_ocr(match=re.compile("创建|队伍"), box=self.box_of_screen(0.75, 0.8, 0.93, 0.94),
                            time_out=6, raise_if_not_found=False)

    def _prepare_and_start_battle(self):
        """魂土不做准备页扫描，首场换预设、第二场起重新上锁后直接点开战。"""
        preset_name = self._preset_name_for_dungeon()
        if self.count == 1 and preset_name:
            # 准备界面「预设」弹窗按名字应用队伍并重新锁定；不代点出战，下方统一点开战
            self.apply_preset_on_prep(lock_box=self.LOCK_BOX, team_name=preset_name, start_battle=False)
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
        preset_name = self._preset_name_for_dungeon()
        if self.count == 1 and preset_name:
            # 准备界面「预设」弹窗按名字应用队伍 → 出战 → 重新锁定，之后场次直打
            self.apply_preset_on_prep(lock_box=self.LOCK_BOX, team_name=preset_name, start_battle=True)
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
        elif self.ocr_and_click(['御魂','御','魂'],1,box=self.box_of_screen(0.18, 0.86, 0.26, 0.99)):
            self.log_info("已点击「御魂」入口")
        else:
            self.log_info('找不到Soul')
            return False

        if text:=self.wait_ocr(match=re.compile("御魂"),box=self.box_of_screen(0.11,0,0.17,0.1),time_out=6):

            self.click_relative(0.2,0.5,after_sleep=1)
            self.log_info('点击八岐大蛇')
        else:
            self.log_info('没点击到御魂')
        self._swipe(0.11,0.69,0.11,0.22,0.5)
        self._swipe(0.11,0.69,0.11,0.22,0.5)
        self.sleep(0.5)
        if text:=self.ocr_and_click(self.config["Soul Zones"],1,box=self.box_of_screen(0.06,0.43,0.16,0.94),time_out=6):
                self.log_info(f"寻找{self.config['Soul Zones']}")
                return True
        else:
            self.log_info(f"找不到{self.config['Soul Zones']}")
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
        result = self.wait_until(
                lambda: check_battle_end(),
                time_out=self.BattleTime + 15,
                raise_if_not_found=False,
            )
        return result

    # 基类 _run_impl 调用的副本导航钩子
    dungeon_page = SoulZones_page
