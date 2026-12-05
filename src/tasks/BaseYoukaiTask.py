import re

from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.invite import FriendInviterMixin
from src.tasks.mixins.team_hub import TeamHubNavigator


class BaseYoukaiTask(TeamHubNavigator, FriendInviterMixin, BuffBattleTask):
    """妖气探索组队副本基类（金币妖怪与经验妖怪共用）。

    open_buff 庭院「加成」灯笼入口（buff 主页化：加成只在主页开/关，探索大地图加成入口已下岗）
    经 BuffBattleTask 混入的 HomeBuffMixin 提供；基类内既有开加成调用点保持原位不动。

    队长「组队入口」三路（场景默认 / 大厅 / 智能匹配）骨架在本基类统一表达，
    子类只声明 HUB_ITEM（组队大厅左列目标项名）：
    - 场景=妖气探索页点副本位创建队伍（原链最稳）；
    - 大厅=庭院底栏「组队」进大厅左列选 HUB_ITEM 建队（163 两列弹窗实测：
      无副本/难度列、无「取消」钮，与御魂三列 156/159 不同版式）；
    - 智能匹配=大厅选 HUB_ITEM 后点「自动匹配」，加入别人的
      队伍以队员身份等房主开打（约 5 分钟自动开始），绝不邀请好友。
    大厅/匹配路任一步失败即结束不回落；仅队长模式生效，单人/队员不受影响。
    """

    # 子类必须覆盖的抽象类属性
    DUNGEON_LABEL: str = ""
    ENTRY_RECT: tuple[float, float, float, float] | None = None
    # 组队大厅左列目标项名（金币/经验妖怪均为无二级菜单项，
    # 选中标题 y 0.214 与御魂/觉醒同位）
    HUB_ITEM: str = ""
    # 运行小结标题：子类可覆盖
    SUMMARY_TITLE = "妖气小结"

    # 独立结算画面识别区域与子类可覆盖的差异参数
    SUCCESS_BOX: tuple[float, float, float, float] = (0.2, 0, 0.5, 0.43)
    LEADER_SETTLE_RECT: tuple[float, float, float, float] | None = None
    ALONE_SETTLE_RECT: tuple[float, float, float, float] | None = None
    ALONE_ENTRY_DELAY: float = 0

    # ── 组队大厅路（163 两列创建弹窗实测，与御魂三列 156/159 不同版式）──
    # 标题下移 (0.499,0.254) conf 0.993；「✅不公开（仅邀请）」(0.424,0.593) conf 0.992
    # （勾图标本体 OCR 读不出 ✅ 前缀 → 蓝勾像素主判据：色块选中占比 0.363 / 未选圆点 0.0）；
    # 「创建」(0.533,0.714) conf 1.0（框内同框的消耗 x12 图标不扰正则）；无「取消」钮
    # （163 负样本实测），参数不对时没有可取消的退路，直接失败。
    HUB_DLG_TITLE_BOX = (0.38, 0.21, 0.62, 0.31)
    HUB_PRIVATE_BOX = (0.28, 0.55, 0.56, 0.65)
    HUB_PRIVATE_CHECK_PATCH = (0.322, 0.570, 0.350, 0.612)
    HUB_CREATE_BTN_BOX = (0.40, 0.66, 0.62, 0.78)
    # auto_match 等匹配进房上限（190：点匹配回主页等匹配成功自动进房；
    # 与组件默认 AUTO_MATCH_TIMEOUT、石距/年兽「匹配等待上限」默认 120 同口径）
    MATCH_WAIT_SECONDS = 120
    # 匹配房间约 5 分钟自动开始（04分52秒后自动开始），留 1 分钟余量
    MATCH_ROOM_AUTO_START_TIMEOUT = 336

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
            "Team Entry": "场景",
        })
        self.config_description.update({
            "UserStatus": "队伍角色：队长创建的队伍，队员加入队伍，单人独自挑战。",
            "Friend 1": "邀请几位就填几位，不邀请请不要填写",
            "Friend 2": "第二位邀请的好友昵称（只邀请一位请留空）",
            "FindMode": "邀请好友时优先搜索的页签，未找到则依次搜索其余页签（最近/好友/跨区/寮友）；"
                        "邀请面板无「最近」页签，选「最近」时直接按列表顺序搜",
            "Preset Enable": "预设御魂：妖气组队页面没有「队伍预设」面板，协战准备界面的预设也不会替换御魂；"
                             "开启后进战斗前在式神录按「队伍名」应用对应御魂配置（不换出战式神），"
                             "应用失败时直接结束任务，不拿错误御魂硬打",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空跳过御魂应用，按当前配置战斗",
            "Group Name": "队伍预设分组名（可选）：式神录应用御魂先定位到该分组再找队伍，"
                          "留空在当前分组里直接找",
            "Team Entry": "队长模式建队入口：场景（默认）=妖气探索页点副本位创建队伍（实测"
                          "最稳）；大厅=回庭院底栏点「组队」进组队大厅左列选目标建队"
                          "（弹窗不公开默认已勾）；智能匹配=大厅选目标后点「自动匹配」"
                          "加入别人的队伍，以队员身份等房主开打（好友配置被忽略）；大厅/匹配路"
                          "任一步失败即结束不回落；仅队长模式生效，单人/队员模式不受影响",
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
            "Team Entry": {
                "type": "drop_down",
                "options": ["场景", "大厅", "智能匹配"],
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
        settle_rect=结算点击区域，仅子类覆写实现使用（如经验妖怪区分队长/单人结算区）；
        基类实现由 wait_click_feature 直接点击命中框，不读取该参数。"""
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

    def _run_impl(self):
        self.in_home_and_back()
        self.count = 1
        # 妖气组队没有页面「队伍预设」面板，协战准备界面的预设也不会替换御魂：进战斗前先在式神录套御魂；
        # 套用失败按失败收尾，不拿错误御魂带队友开打（未填队伍名=不套直接打）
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
            if self.config["Buff Enable"]:
                # buff 主页化：此刻仍在主页（庭院），加成在此开启；面板没开成也回主页
                # 保持已知状态，再走跨皮肤探索入口进妖气探索页等待队长邀请
                self._open_buff_logged()
                self.Back_Home()
                if not self.click_explore_entrance(time_out=6):
                    self.log_warning("未找到探索入口")
                    self.snapshot('妖气队员-找不到探索入口')
                self.info_set("步骤", "进入探索页面")
            else:
                self.log_info("未开启加成")

            if not self.Member_battle():
                self.log_warning("队员模式战斗失败")
                return False
        return True

    def youkai_page(self):
        """队长/单人的入口导航：加成改在任务开头于庭院开（HomeBuffMixin 场景自适应，
        妖气路径不再碰加成）。队长+大厅/智能匹配入口不进妖气页——首轮建队由
        Leader_battle 循环内的 _create_team_room 分流在庭院/大厅完成；其余身份保持
        场景导航（进探索 → 底栏「妖气探索」）。"""
        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("已开启加成")
        else:
            self.log_info("未开启加成")
        if self.config["UserStatus"] == "队长" and self.config.get("Team Entry") in ("大厅", "智能匹配"):
            return True
        self.into_explore()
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
        """队长首轮建队入口分流（场景/大厅/智能匹配，见类文档）。

        - 大厅路第二轮起游戏已回妖气探索页，建队沿用场景路；
        - 匹配路第二轮起队伍仍在（别人队伍，绝不可再点创建——会把匹配到的队伍换成
          自己的新队），直接返回 True 交由战斗循环等房主开打下一场；
        - 首轮失败即 False，不回落场景路。
        单人模式不受入口配置影响，恒走场景路。"""
        entry = self.config.get("Team Entry")
        if self.count == 1 and self.config["UserStatus"] == "队长":
            if entry == "大厅":
                return self._hub_create_room()
            if entry == "智能匹配":
                return self._hub_match_room()
        elif entry == "智能匹配" and self.config["UserStatus"] == "队长":
            return True
        return self._create_team_room_scene(entry_delay)

    def _create_team_room_scene(self, entry_delay: float = 0) -> bool:
        """场景路：从妖气探索页点选副本入口并创建不公开协战队伍。"""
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
        self.snapshot('妖气-建队后未进协战房间')
        self.log_warning("未成功进入协战队伍")
        return False

    def Leader_battle(self):
        """队长模式循环分流：智能匹配路=队员语义（等房主开打，绝不邀请/等好友）；
        场景/大厅建队路=邀请并确认好友全部到位后开战（AND 语义）。"""
        if self.config["UserStatus"] == "队长" and self.config.get("Team Entry") == "智能匹配":
            return self._matched_battle_loop()
        return self._leader_battle_invite_loop()

    def _leader_battle_invite_loop(self):
        """建队路队长循环：建队、邀请并确认好友全部到位后开战。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                return self._stamina_quit("妖怪队长连战")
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
                if not self.ocr_and_click(friend, time_out=30, box=slot_box,
                                          post_action=lambda: self.sleep(0.4)):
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
                post_action=lambda: self.sleep(0.3),
            ):
                self.sleep(2)
                self.click_relative(0.91, 0.79)
            self.log_info("检测是否为自动")
            self.change_auto()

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
            if self._stamina_recent():
                return self._stamina_quit("妖怪单人连战")
            if not self._create_team_room(entry_delay=self.ALONE_ENTRY_DELAY):
                return False
            self.sleep(1)
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=60,
                post_action=lambda: self.sleep(0.3),
            ):
                self.sleep(2)
                self.log_info("检测到预设")
                self.click_rect_random((0.89, 0.79, 0.95, 0.85))
                self.log_info("检测是否为自动")
                self.change_auto()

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
            if self._stamina_recent() and self.count > 1:
                return self._stamina_quit("妖怪队员跟随")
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
                    post_action=lambda: self.sleep(0.5),
                ):
                    self.log_warning("等待邀请超时")
                    return False
                self.log_info("进入队伍")

            if self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=120,
                post_action=lambda: self.sleep(0.3),
            ):
                self.log_info("开始战斗")
            else:
                self.log_warning("未检测到战斗准备页面")
                return False

            self.sleep(1)
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("检测是否为自动")
            self.change_auto()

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

    # ---------- 队长组队入口大厅/匹配路（场景路见 _create_team_room_scene） ----------

    def _hub_create_room(self) -> bool:
        """大厅路：庭院底栏「组队」进大厅 → 左列选 HUB_ITEM（初始列不可见时
        select_target 自动收二级+滚动）→ 创建队伍弹窗（163 两列版式）。"""
        if not self.open_hub():
            return False
        if not self.select_target(self.HUB_ITEM):
            return False
        return self._hub_create_dialog()

    def _hub_create_dialog(self) -> bool:
        """两列创建弹窗（无副本/难度列、标题 y0.254、创建钮 (0.533,0.714)、
        无取消钮），TeamHubNavigator.create_team 的三列继承校验覆盖不了 → 本基类
        自实现：权限「不公开(仅邀请)」默认已勾（勾图标本体读不出 ✅ 前缀，蓝勾像素
        主判据），未勾补点一次并复核；点创建后等「协战队伍」房间落位（191 房间同位）。
        任一步失败留证返回 False（无取消钮，参数不可复核，失败即败）。"""
        if not self.wait_ocr(match=re.compile('创建队伍'),
                             box=self.box_of_screen(*self.HUB_DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot(f'{self.HUB_ITEM}-创建队伍弹窗未打开')
            return False
        if not self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
            self.log_info('权限未勾「不公开」，补点一次')
            self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(*self.HUB_PRIVATE_BOX),
                               time_out=2, after_sleep=0.6)
            if not self._private_confirmed(box=self.HUB_PRIVATE_BOX, patch=self.HUB_PRIVATE_CHECK_PATCH):
                self.snapshot(f'{self.HUB_ITEM}-权限设不上不公开')
                return False
        if not self.ocr_and_click(['创建'], box=self.box_of_screen(*self.HUB_CREATE_BTN_BOX),
                                  time_out=4, after_sleep=1.5):
            self.snapshot(f'{self.HUB_ITEM}-找不到创建按钮')
            return False
        if not self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                             raise_if_not_found=False, time_out=8):
            self.snapshot(f'{self.HUB_ITEM}-创建后未进房间')
            return False
        self.log_info('已进入协战房间')
        return True

    def _hub_match_room(self) -> bool:
        """智能匹配路：点「自动匹配」（按钮 (0.617,0.869)）→ 回主页等匹配
        成功自动进房（190 匹配横幅），进房即别人队伍的队员。
        匹配链由 TeamHubNavigator.auto_match 全程完成（内部自做 open_hub/select_target，
        此处不得重复导航），返回 True=已进房间。"""
        return bool(self.auto_match(self.HUB_ITEM, None, wait=self.MATCH_WAIT_SECONDS))

    def _matched_battle_loop(self) -> bool:
        """匹配路队长循环（实为队员语义）：首轮经大厅匹配进房，之后每场等房主开打
        （匹配房间约 5 分钟自动开始， 04分52秒后自动开始；准备页「预设|加成」
        竖签出现=开打）→ 点准备跟随 → 等独立结算。与建队路的「邀请好友+确认到位 AND」
        语义完全不同。收队 Back_Home 退出别人的房间。"""
        self.count = 1
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent() and self.count > 1:
                # 匹配路正常耗尽的唯一出口是 Back_Home 退出别人的房间（下方循环后），
                # 体力收工必须走同款出口，否则停在陌生人房间
                self._stamina_quit("妖怪匹配跟随")
                break
            if self.count == 1 and not self._create_team_room():
                return False
            if not self.wait_ocr(
                match=re.compile("预设|加成"),
                box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                raise_if_not_found=False,
                time_out=self.MATCH_ROOM_AUTO_START_TIMEOUT,
                post_action=lambda: self.sleep(0.3),   # 5 分钟级等待必须节流（同 Member_battle 口径）
            ):
                self.log_warning("等待房主开打超时")
                self.snapshot(f'{self.HUB_ITEM}-匹配房间未开打')
                return False
            self.sleep(1)
            self.click_rect_random((0.93, 0.85, 0.98, 0.94))
            self.log_info("检测是否为自动")
            self.change_auto()
            # 妖气副本结算画面独立，超时后返回 False 结束任务
            if self._wait_and_click_settle(self.LEADER_SETTLE_RECT):
                self.log_info(f"第 {self.count} 次战斗结束，总计 {self._attack_total_text} 次战斗")
                self.count += 1
            else:
                self.log_warning(f"{self.DUNGEON_LABEL}结算等待超时")
                return False
        return bool(self.Back_Home())
