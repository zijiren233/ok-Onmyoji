import re

from src.tasks.BuffBattleTask import BuffBattleTask


class BaseTeamDungeonTask(BuffBattleTask):
    """组队副本基类（觉醒之塔与魂土共用）：队长/单人/队员三分支与战斗循环骨架。

    差异通过类属性与钩子方法参数化：
    - LOCK_BOX：准备页阵容锁识别区域（相对坐标元组）
    - INVITE_CONFIRM_BOXES：邀请好友确认框区域（第 1/2 位队友各一个）
    - TEAM_SLOT_BOXES / TEAM_WAIT_TIMEOUT：队长模式队友就位检测区域与单个等待上限
    - ALONE_INITIAL_LOCK：单人模式开始前是否先锁定阵容
    - EXIT_CONFIRM_BOX / LEADER_EXIT_HOME_AND_BACK：队长模式结束确认框与回主页方式
    - MEMBER_FIRST_ROUND_GREEN / MEMBER_FAIL_BACK_HOME / MEMBER_CONFIRM_TIMEOUT：队员模式差异
    - dungeon_page：进入副本导航；_dungeon_team_name：进入前按副本选择预设队伍名
    - _enter_team_room / _prepare_and_start_battle / _leader_first_settle_extra /
      _member_first_settle_extra / _alone_round / _alone_exit：流程差异钩子
    """

    # 子类按副本覆盖的差异参数
    LOCK_BOX: tuple[float, float, float, float] = (0.01, 0.88, 0.05, 0.95)
    INVITE_CONFIRM_BOXES: tuple[tuple[float, float, float, float], ...] = (
        (0.43, 0.15, 0.53, 0.19),
        (0.77, 0.14, 0.88, 0.19),
    )
    TEAM_SLOT_BOXES: tuple[tuple[float, float, float, float], ...] = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.1, 0.94, 0.29),
    )
    TEAM_WAIT_TIMEOUT: int = 30
    ALONE_INITIAL_LOCK: bool = True
    EXIT_CONFIRM_BOX: tuple[float, float, float, float] = (0.54, 0.57, 0.63, 0.62)
    LEADER_EXIT_HOME_AND_BACK: bool = True
    MEMBER_FIRST_ROUND_GREEN: bool = True
    MEMBER_FAIL_BACK_HOME: bool = False
    MEMBER_CONFIRM_TIMEOUT: int = 10

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "UserStatus": "队长",
            "Friend 1": "",
            "Friend 2": "",
            "FindMode": "最近",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "UserStatus": "队伍角色：队长创建的队伍，队员加入队伍，单人独自挑战。",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "FindMode": "邀请好友时优先搜索的页签，未找到则依次搜索其余页签（最近/好友/跨区/寮友）",
            "Preset Enable": "预设换队：开启后首场挑战前解锁阵容，在准备界面点「预设」按「队伍名」应用队伍后重新锁定；第二场起重新上锁直打",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字），留空不换队",
            "Group Name": "队伍预设分组名（可选）：填写后先在预设弹窗左列定位到该分组再找队伍，留空则逐个分组搜索",
        })
        self.config_type.update({
            "UserStatus": {
                "type": "drop_down",
                "options": ["队长", "队员", "单人"],
            },
            "FindMode": {
                "type": "drop_down",
                "options": ["最近", "好友", "跨区", "寮友"],
            },
        })

    # ---------- 任务入口 ----------

    def run(self):
        self._humanize_reset()
        try:
            return self._run_impl()
        finally:
            # 无论正常完成还是中途失败退出，统一关闭加成
            self.close_buff_after_task()

    def _run_impl(self):
        self.in_home_and_back()

        status = self.config["UserStatus"]
        if status == "队长":
            if not self.dungeon_page():
                self.log_warning("进入副本页面失败")
                return False
            if not self.leader_page():
                self.log_warning("Leader_page 失败")
                return False
            if not self.invitation():
                self.log_warning("Invitation 失败")
                return False
            self.log_info("进入battle")
            return bool(self.leader_battle())

        elif status == "单人":
            if not self.dungeon_page():
                self.log_warning("进入副本页面失败")
                return False
            return bool(self.Alone_battle())

        else:  # 队员
            if not self.click_explore_entrance(time_out=6):  # 部分皮肤下 Home_Explore 模板匹配不到，统一走探索入口点击
                self.log_warning("找不到探索入口（Home_Explore/Fox_Home_Explore）")
            self.info_set("步骤", "进入探索页面")

            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("open buff")
            else:
                self.log_info("not open buff")

            self.log_info("等待邀请")
            if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                       box=self.B('Invitation_Confirm'),
                                       raise_if_not_found=False, time_out=300, after_sleep=1):
                return bool(self.Member_battle())
            self.log_warning("等待邀请超时")
            return False

    # ---------- 差异钩子 ----------

    def _dungeon_team_name(self):
        """进入副本前使用的预设队伍名；返回 None 则回退通用的 Team Name。"""
        return None

    def dungeon_page(self):
        """进入副本页面（探索 → 开加成 → 副本导航），失败返回 False。"""
        raise NotImplementedError(f"{type(self).__name__} 必须实现 dungeon_page")

    def _enter_team_room(self):
        """点击「组队」后进入组队房间，子类按页面差异覆写。"""
        self.click_relative(0.84, 0.87, after_sleep=1)  # 组队

    def _preset_name_for_dungeon(self):
        """本副本首场要应用的预设队伍名：专用名优先，留空回退通用 Team Name；None=不换队。"""
        if not self.config.get("Preset Enable"):
            return None
        return self._dungeon_team_name() or self._preset_team_name()

    def _prepare_and_start_battle(self):
        """队长模式确认准备页后点击开战；首场换预设、第二场起先重新上锁。"""
        if self.wait_ocr(match=re.compile("协战|队伍"), box=self.box_of_screen(0.03, 0.02, 0.22, 0.14),
                         raise_if_not_found=False, time_out=6):
            self.log_info("进入战斗准备页面")
            self.sleep(1)
            preset_name = self._preset_name_for_dungeon()
            if self.count == 1 and preset_name:
                # 准备界面「预设」弹窗按名字应用队伍并重新锁定；不代点出战，下方统一点开战
                self.apply_preset_on_prep(lock_box=self.LOCK_BOX, team_name=preset_name, start_battle=False)
            if self.count >= 2:
                # 第二场起重新上锁，否则停在准备界面等人工开战
                self._lock_team()
            self.click_rect_random((0.92, 0.85, 0.98, 0.95))

    def _leader_first_settle_extra(self):
        """队长模式首场结算后的额外弹窗处理，默认无。"""

    def _member_first_settle_extra(self):
        """队员模式首场结算后的额外弹窗处理，默认无。"""

    def _alone_round(self):
        """单人模式单场战斗：点挑战 → 战斗 → 结算，失败返回 False。"""
        if self.count >= 2:
            # 第二场起重新上锁，否则停在准备界面等人工开战
            self._lock_team()
        if self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.88, 0.8, 0.98, 0.96),
                               raise_if_not_found=False, time_out=6):
            self.log_info("进入挑战")

        if self.count == 1:
            preset_name = self._preset_name_for_dungeon()
            if preset_name:
                # 准备界面「预设」弹窗按名字应用队伍 → 出战 → 重新锁定，之后场次直打
                self.apply_preset_on_prep(lock_box=self.LOCK_BOX, team_name=preset_name, start_battle=True)
            self._first_round_switch()
        else:
            self.click_green(self.green, self.GreenNum)

        if not self._wait_battle_result():
            return False
        if self.count == 1:
            self._alone_first_settle()
        return True

    def _alone_first_settle(self):
        """单人模式首场结算后的弹窗处理：队长邀请弹窗。"""
        if self.wait_click_feature('Leader_Invitation', threshold=0.7,
                                   box=self.B('Leader_Invitation'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.51, 0.53, 0.67, 0.63)):
                self.log_warning("找不到确定")
        else:
            self.log_warning("找不到Leader_Invitation")

    def _alone_exit(self):
        """单人模式结束：Back → 确定 → Home_Button → 回主页。"""
        self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        return bool(self.in_home_and_back())

    # ---------- 公共步骤 ----------

    def _first_round_switch(self):
        """首场战斗准备：检测自动战斗。"""
        self.log_info("进入检测1")
        self.log_info("检测是否为自动")
        self.change_auto(self.green, self.GreenNum)

    def _lock_team(self, lock: bool = True):
        """锁定（或解锁）准备页阵容锁；解锁用于首场进准备界面换预设队伍。"""
        self.Lock_team(self.LOCK_BOX, lock=lock)

    def _wait_battle_result(self):
        """等待单场战斗结算，失败或超时返回 False。"""
        res = self.Find_finish(self.BattleTime)
        if res != 1:
            self.log_warning("战斗失败！！" if res == 2 else "战斗超时！！")
            return False
        return True

    def _exit_with_back_confirm(self, confirm_box):
        """点 Back → 确认弹窗「确定」→ Home_Button 回主页。"""
        if not self.wait_click_feature('Back', threshold=0.7,
                                       box=self.B('Back'),
                                       raise_if_not_found=False, time_out=5, after_sleep=1):
            self.log_warning("找不到返回按钮")
        if self.ocr_and_click("确定", box=confirm_box):
            self.wait_click_feature("Home_Button", box=self.B("Home_Button"), threshold=0.8,
                                    raise_if_not_found=False, time_out=6, after_sleep=2)

    def _invite_targets(self):
        """返回已填写的非空好友名，避免空字符串误匹配任意好友。"""
        return [f for f in (self.config["Friend 1"], self.config["Friend 2"]) if f]

    # ---------- 队长流程 ----------

    def leader_page(self):
        """从副本页面创建不公开协战队伍。"""
        if self.ocr_and_click(['组队'], box=self.box_of_screen(0.74, 0.82, 0.83, 0.92)):
            self.log_info('点击组队')
        self.sleep(0.5)
        self._enter_team_room()

        if self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(0.61, 0.67, 0.78, 0.74)):
            self.log_info("已点击「不公开/仅邀请」")
            self.click_relative(0.68, 0.80, after_sleep=1)
            return True
        self.log_warning("未找到「不公开/仅邀请」选项")
        return False

    def invitation(self):
        """进入协战队伍后依次邀请已配置好友。"""
        if text := self.wait_ocr(match=re.compile('协战|队伍'),
                                 box=self.box_of_screen(0, 0, 0.17, 0.1), time_out=6):
            self.log_info(f"OCR: {text}")

        for i, friend in enumerate(self._invite_targets()):
            ok = self._invite_one(friend, (0.50, 0.34), self.INVITE_CONFIRM_BOXES[i],
                                  findmode=self.config["FindMode"])
            if not ok:
                return False
        return True

    def _wait_teammates_ready(self, targets):
        """逐个等待好友进入队伍（AND 语义），全部到位返回 True。"""
        for i, _ in enumerate(targets):
            self.log_info(f"等待队友{i + 1}")
            box = self.box_of_screen(*self.TEAM_SLOT_BOXES[i])
            if not self.wait_ocr(box=box, time_out=self.TEAM_WAIT_TIMEOUT, raise_if_not_found=False):
                self.log_info(f"队友{i + 1}不在了")
                return False
            self.log_info(f"队友{i + 1}进入队伍")
        return True

    def leader_battle(self):
        """队长模式循环：等全部队友到位才开战，直至次数/时限用完。"""
        targets = self._invite_targets()
        if self._preset_name_for_dungeon():
            self._lock_team(lock=False)  # 解锁才会出现准备界面与「预设」按钮
        else:
            self._lock_team()
        self.count = 1

        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            # 全员到位才开战，任一队友缺席则收队
            if not self._wait_teammates_ready(targets):
                self.Back_Home()
                return False
            self._prepare_and_start_battle()

            if self.count == 1:
                self._first_round_switch()
            else:
                self.click_green(self.green, self.GreenNum)

            if not self._wait_battle_result():
                return False

            if self.count == 1:
                self._leader_first_settle_extra()
                # 首场后处理默认队伍确认弹窗
                if self.wait_click_ocr(match=re.compile("默认"), box=self.box_of_screen(0.43, 0.45, 0.6, 0.56),
                                       raise_if_not_found=False, time_out=6):
                    if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.31, 0.5, 0.69, 0.79)):
                        self.log_warning("找不到确定")
                else:
                    self.log_info("无默认队伍确认弹窗")

            # 多人玩法循环期间不休息，避免队友干等
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1

        self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        if self.LEADER_EXIT_HOME_AND_BACK:
            return bool(self.in_home_and_back())
        return bool(self.Back_Home())

    # ---------- 单人 / 队员流程 ----------

    def Alone_battle(self):
        """单人模式循环：点挑战 → 战斗 → 结算，直至次数/时限用完。"""
        if self._preset_name_for_dungeon():
            self._lock_team(lock=False)  # 解锁才会出现准备界面与「预设」按钮
        elif self.ALONE_INITIAL_LOCK:
            self._lock_team()
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if not self._alone_round():
                return False
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        return self._alone_exit()

    def Member_battle(self):
        """队员模式循环：跟随队长进战与结算，直至次数/时限用完。"""
        self.count = 1
        self._lock_team()
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self.count == 1:
                self._first_round_switch()
            if self.MEMBER_FIRST_ROUND_GREEN or self.count >= 2:
                self.click_green(self.green, self.GreenNum)

            if not self._wait_battle_result():
                if self.MEMBER_FAIL_BACK_HOME:
                    self.Back_Home()
                return False

            if self.count == 1:
                self._member_first_settle_extra()
                if not self.wait_click_feature('Member_Confirm', threshold=0.7,
                                               box=self.B('Member_Confirm'),
                                               raise_if_not_found=False,
                                               time_out=self.MEMBER_CONFIRM_TIMEOUT, after_sleep=1):
                    self.log_warning("找不到Member_Confirm")
                if self.wait_click_feature('Leader_Invitation', threshold=0.7,
                                           box=self.B('Leader_Invitation'),
                                           raise_if_not_found=False, time_out=6, after_sleep=1):
                    if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.45, 0.45, 0.70, 0.70)):
                        self.log_warning("找不到确认")

            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1

        return bool(self.Back_Home())
