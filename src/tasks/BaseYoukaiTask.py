import re
import time

from src.tasks.BuffBattleTask import BuffBattleTask


class BaseYoukaiTask(BuffBattleTask):
    """妖气探索组队副本基类（金币妖怪与经验妖怪共用）。

    open_buff 位置自适应（buff 主页化：庭院走「加成」灯笼、探索大地图透传原路径）
    经 BuffBattleTask 混入的 HomeBuffMixin 提供；基类内既有开加成调用点保持原位不动。
    """

    # 子类必须覆盖的抽象类属性
    DUNGEON_LABEL: str = ""
    ENTRY_RECT: tuple[float, float, float, float] | None = None
    # 运行小结标题：子类可覆盖
    SUMMARY_TITLE = "妖气小结"

    # 独立结算画面识别区域与子类可覆盖的差异参数
    SUCCESS_BOX: tuple[float, float, float, float] = (0.2, 0, 0.5, 0.43)
    LEADER_SETTLE_RECT: tuple[float, float, float, float] | None = None
    ALONE_SETTLE_RECT: tuple[float, float, float, float] | None = None
    ALONE_ENTRY_DELAY: float = 0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "UserStatus": "队长",
            "Friend 1": "",
            "Friend 2": "",
            "FindMode": "最近",
            "Preset Enable": False,
            "Team Name": "",
        })
        self.config_description.update({
            "UserStatus": "队伍角色：队长创建的队伍，队员加入队伍，单人独自挑战。",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "FindMode": "邀请好友时优先搜索的页签，未找到则依次搜索其余页签（最近/好友/跨区/寮友）",
            "Preset Enable": "预设御魂：妖气组队页面没有「队伍预设」面板，协战准备界面的预设也不会替换御魂；"
                             "开启后进战斗前在式神录按「队伍名」应用对应御魂配置（不换出战式神），"
                             "应用失败时直接结束任务，不拿错误御魂硬打",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字），留空不应用",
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

    def _click_dungeon_entry(self):
        """点击妖气探索页中当前副本对应的入口区域。"""
        if self.ENTRY_RECT is None:
            raise NotImplementedError(f"{type(self).__name__} 必须定义 ENTRY_RECT")
        self.click_rect_random(self.ENTRY_RECT)

    def _wait_and_click_settle(
        self,
        settle_rect: tuple[float, float, float, float] | None = None,
    ) -> bool:
        """等待独立的 Youkai_Success 结算画面并点击关闭，未生效时补点一次。
        settle_rect 仅由子类覆写实现使用，本实现不读取该参数。"""
        success_box = self.box_of_screen(*self.SUCCESS_BOX)
        if not self.wait_click_feature(
            'Youkai_Success',
            threshold=0.7,
            box=success_box,
            raise_if_not_found=False,
            time_out=self.BattleTime,
            after_sleep=0.5,
            # 结算画面整场战斗都不会出现，post_action 节流轮询（仅未命中轮生效，命中即返）
            post_action=lambda: self.sleep(0.3),
        ):
            return False
        self.sleep(2)
        if self.wait_click_feature(
            'Youkai_Success',
            threshold=0.7,
            box=success_box,
            raise_if_not_found=False,
            time_out=2,
            after_sleep=0.5,
        ):
            self.log_info("首次结算点击未生效，补点一次")
        return True

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            # 无论正常完成还是中途失败退出，统一关闭加成
            self.close_buff_after_task()
            self.log_summary(t0, self.SUMMARY_TITLE)

    def _run_impl(self):
        self.in_home_and_back()
        self.count = 1
        # 妖气组队没有页面「队伍预设」面板，协战准备界面的预设也不会替换御魂：进战斗前先在式神录套御魂；
        # 套用失败（含未填队伍名）按失败收尾，不拿错误御魂带队友开打
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            self.log_warning("预设御魂应用失败，结束妖气组队")
            return False

        status = self.config["UserStatus"]
        if status == "队长":
            if not self.youkai_page():
                self.log_warning("未能进入妖气探索页面")
                return False
            if not self.Leader_battle():
                self.log_warning("队长模式战斗失败")
                return False
        elif status == "单人":
            if not self.youkai_page():
                self.log_warning("未能进入妖气探索页面")
                return False
            if not self.Alone_battle():
                return False
        else:
            if self.config["Buff Enable"] and self.count == 1:
                # 使用跨皮肤探索入口，开启加成后返回主页等待队长邀请
                if not self.click_explore_entrance(time_out=6):
                    self.log_warning("未找到探索入口")
                self.info_set("步骤", "进入探索页面")
                if self.open_buff(self.config.get("Buff Enable", [])):
                    self.log_info("已开启加成")
                    self.Back_Home()
            else:
                self.log_info("未开启加成")

            if not self.Member_battle():
                self.log_warning("队员模式战斗失败")
                return False
        return True

    def youkai_page(self):
        """进入探索页，按需开启加成，再点击底栏进入妖气探索。"""
        self.into_explore()
        if self.config["Buff Enable"] and self.count == 1:
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("已开启加成")
            else:
                self.log_info("未开启加成")
        if self.wait_click_feature(
            'Exploration_Youkai',
            threshold=0.7,
            box=self.B('bottom'),
            raise_if_not_found=False,
            time_out=6,
            after_sleep=1,
        ):
            self.log_info("进入妖气探索")
            return True
        return False

    def _invite_targets(self) -> list[str]:
        """返回已填写的非空好友名，避免空字符串被正则误匹配。"""
        return [f for f in (self.config["Friend 1"], self.config["Friend 2"]) if f]

    def Invitation(self):
        """依次邀请已配置的好友进入协战队伍。"""
        targets = self._invite_targets()
        find_mode = self.config.get("FindMode")
        for i, friend in enumerate(targets):
            if i == 0:
                ok = self._invite_one(friend, (0.33, 0.4), (0.22, 0.14, 0.42, 0.28), findmode=find_mode)
            else:
                ok = self._invite_one(friend, (0.52, 0.43), (0.42, 0.17, 0.61, 0.32), findmode=find_mode)
            if not ok:
                return False
        return True

    def _create_team_room(self, entry_delay: float = 0) -> bool:
        """从妖气探索页点选副本入口并创建不公开协战队伍。"""
        if self.wait_ocr(match=re.compile("妖气|探索"), box=self.box_of_screen(0.11, 0, 0.17, 0.1), time_out=6):
            self.log_info("进入妖气探索页面")
            if entry_delay > 0:
                self.sleep(entry_delay)
            self._click_dungeon_entry()
        # 显式 time_out：省略时框架按 0 处理＝无限等待；弹窗式样不符（54 大厅式）时也不能卡死在这里
        if self.wait_click_ocr(
            match=re.compile("不公开|仅邀请"),
            threshold=0.7,
            box=self.box_of_screen(0.3457, 0.5653, 0.5074, 0.6243),
            raise_if_not_found=False, time_out=6,
        ):
            self.sleep(0.5)
            self.click_relative(0.51, 0.71, after_sleep=1)
            self.log_info("创建队伍")
        if self.wait_ocr(match=re.compile("协战|队伍"), box=self.box_of_screen(0, 0, 0.2, 0.1), time_out=6):
            self.log_info("进入协战队伍")
            return True
        self.log_info("未成功进入协战队伍")
        return False

    def Leader_battle(self):
        """队长模式循环：建队、邀请并确认好友全部到位后开战。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if not self._create_team_room():
                return False
            if not self.Invitation():
                self.log_warning("邀请好友失败")
                return False

            # OCR 命中并点击队友栏位以确认到位，全部命中后才点击开战
            targets = self._invite_targets()
            all_ready = True
            for i, friend in enumerate(targets):
                slot_box = (
                    self.box_of_screen(0.22, 0.14, 0.42, 0.28)
                    if i == 0
                    else self.box_of_screen(0.42, 0.17, 0.61, 0.32)
                )
                if not self.ocr_and_click(friend, time_out=30, box=slot_box):
                    all_ready = False
                    break

            if not all_ready:
                self.log_info("等待队友到位超时，返回主页")
                self.Back_Home()
                return False

            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("点击开战，进入战斗")
            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=60,
            ):
                self.sleep(2)
                self.click_relative(0.91, 0.79)
            self.log_info("检测是否为自动")
            self.change_auto(self.green, self.GreenNum)

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return False
        return True

    def Alone_battle(self):
        """单人模式循环：建队后直接开战，直至达到次数或时限。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if not self._create_team_room(entry_delay=self.ALONE_ENTRY_DELAY):
                return False
            self.sleep(1)
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=60,
            ):
                self.sleep(2)
                self.log_info("检测到预设")
                self.click_rect_random((0.89, 0.79, 0.95, 0.85))
                self.log_info("检测是否为自动")
                self.change_auto(self.green, self.GreenNum)

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.ALONE_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return False
        return True

    def Member_battle(self):
        """队员模式循环：首场等待邀请入队，随后持续跟随开战与结算。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            # 仅第一场战斗前需要接受队长邀请
            if self.count == 1:
                self.log_info("等待邀请")
                if not self.wait_click_feature(
                    'Invitation_Confirm',
                    threshold=0.7,
                    box=self.B('Invitation_Confirm'),
                    raise_if_not_found=False,
                    time_out=300,
                    after_sleep=1,
                ):
                    self.log_warning("等待邀请超时")
                    return False
                self.log_info("进入队伍")

            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=120,
            ):
                self.log_info("开始战斗")
            else:
                self.log_warning("未检测到战斗准备页面")
                return False

            self.sleep(1)
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("检测是否为自动")
            self.change_auto(self.green, self.GreenNum)

            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self.wait_click_feature(
                'Youkai_Success',
                threshold=0.7,
                box=self.box_of_screen(*self.SUCCESS_BOX),
                raise_if_not_found=False,
                time_out=self.BattleTime,
                after_sleep=0.5,
                # 结算画面整场战斗都不会出现，post_action 节流轮询（仅未命中轮生效，命中即返）
                post_action=lambda: self.sleep(0.3),
            ):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning("队员结算等待超时")
                return False
        return True
