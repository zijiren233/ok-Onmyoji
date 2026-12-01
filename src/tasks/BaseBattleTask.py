import re
import time
import random

from src.tasks.BaseOmjTask import BaseOmjTask


class BaseBattleTask(BaseOmjTask):
    """战斗任务基类：统一管理阵容锁定、预设队伍切换等战斗配置。"""
    # v60t：是否由「挑战次数/挑战时限」驱动战斗循环。次数驱动的任务（探索/御魂/觉醒等 9 个）
    # 在循环条件里调用 _time_up；非次数驱动任务（突破=票数、循环任务、超鬼王/爬塔=活动票、秘闻/阴界之门/
    # 斗川/悬赏/狩猎=各自流程）置 False——__init__ 会移除无效的「挑战时限」选项，UI 不出现空旋钮
    COUNT_DRIVEN = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.green = {
            1: (0.1, 0.75),
            2: (0.3, 0.67),
            3: (0.45, 0.62),
            4: (0.61, 0.71),
            5: (0.79, 0.75),
            6: (0.44, 0.85),
        }
        self.group = 0
        self.team = 0


        self.trigger_count = 1 #想法是 多次启动多次记录
        self.count = 1 #每次启动战斗的次数 每次启动刷新的

        # v59: 上游的按次数休息机制（is_sleep / next_sleep_count / count_range / time_range / _random_sleep）
        # 全部移除——所有战斗任务的休息统一为 Humanize 时间制（_grind_rest），多人模式一律不休息（humanize_allowed）
        self.default_config.update({
            "Humanize": "1,10,25",
            "Lock Team Enable": False,
            "Preset Enable": False,
            "Preset Team": "1,1",
            "Team Name":"",
            "AttackNumber":"1",
            "Time Limit": "0",
            "BattleTime": "180",
            "Green Enable": "0",
        })

        self.config_description.update({
            "Humanize": "伪装人类（时间制）：单人模式下每隔下限~上限分钟在战斗间隙随机休息一次，与战斗快慢无关，如 1,10,25（1开启 0关闭）；队长/队员等多人模式一律不休息",
            "AttackNumber": "挑战次数：打满即收尾；0 或留空=不限次数",
            "Time Limit": "挑战时限（分钟，0=不限）：本轮运行期间计时，到点后不再开新的一场、当前这场打完就收尾——与挑战次数同时生效、谁先到谁停；两项都为 0/留空 = 不限次不限时一直打",
            "Lock Team Enable": "不开启时默认锁定阵容，开启后第一次将切换阵容第二次锁定",
            "Preset Enable": "开启后战斗前自动切换到指定的预设队伍。",
            "Preset Team": "预设队伍编号，格式：组,队  例如 1,5 表示第1组第4个队伍，最大支持8和4。和Team Name二选一填写",
            "Team Name": "此功能暂时没设置好不要使用，预设组，队伍名，理论上可以让队伍选择更多，但是推荐尽量用上面那个，因为更稳定",
            "BattleTime": "通过时间，一般情况下不用修改，但当战斗时长接近或者有可能超过180秒时，应该设置为大致的战斗时间加三十秒即可",
            "Green Enable": "是否绿标，从左到右填写1-6，6为阴阳师，0为不绿标"
        })
        self.config_type.update({
        })
        if not self.COUNT_DRIVEN:
            # v60t：非次数驱动任务没有「挑战时限」的停止点——移除该无效选项（UI 不出现空旋钮）；
            # 已写进配置 JSON 的值会被框架 verify_config 在下次加载时当作未知键丢弃
            self.default_config.pop("Time Limit", None)

    @property
    def AttackNumber(self):
        try:
            return int(self.config["AttackNumber"])
        except (TypeError, ValueError):
            return 0   # 0/留空=不限次数（v60r 描述语义）；此前 int('') 会直接抛 ValueError

    @property
    def BattleTime(self):
        try:
            return int(self.config["BattleTime"])
        except (TypeError, ValueError):
            return 180   # 留空/非法回落默认 180 秒（此前 int('') 会直接抛 ValueError）

    @property
    def GreenNum(self):
        try:
            return int(self.config["Green Enable"])
        except (TypeError, ValueError):
            return 0   # 留空/非法=不绿标

    @property
    def _attack_total_text(self):
        """「总共 N 次战斗」日志里的次数总数文本：0/留空（不限）显示「不限」，避免误导的「总共0」。"""
        n = self.AttackNumber
        return "不限" if n <= 0 else str(n)

    _time_limit_start = None   # 挑战时限的计时起点（类属性默认：__new__ 构造的仿真实例也能安全读）
    _attack_budget = None      # 次数预算（由 _time_up 登记：只有次数驱动的循环才会调用它）
    _rest_skip_logged = False  # 收尾跳过休息的一次性日志标记（每轮运行入口重置）

    def _time_up(self):
        """「挑战时限」到点判断——次数循环的第二个停止条件（v60q：与挑战次数同时生效、谁先到谁停）。
        0/留空=不限；第一次检查时开始计时（各任务战斗循环的入口处都会查一次），到点后返回 True，
        调用方的 while 条件就此收尾——当前这一场总是打完的（检查只在场与场之间）。
        计时起点由每轮运行入口的 _humanize_reset 清空：任务实例跨次复用不会带着上一轮的旧钟。
        v60r：挑战次数同样 0=不限——次数与时限都为 0 = 不限次不限时一直打（开局告警一次，需手动停止）。
        v60s：顺带把次数预算登记到 _attack_budget，供 _endgame_near 判断"剩余次数不多"；突破/超鬼王/爬塔
        等非次数驱动任务从不调用这里，登记保持 None，它们的休息节奏不受影响。
        探索循环任务不走这里（ laps=N 分支不查，它已有票满/时间将尽/每日活跃上限三重时间管理）。"""
        now = time.time()
        minutes = self._num_config("Time Limit", 0)
        self._attack_budget = self.AttackNumber if self.AttackNumber > 0 else None
        if self._time_limit_start is None:
            self._time_limit_start = now
            if minutes > 0:
                self.log_info(f"挑战时限 {minutes:g} 分钟已启用")
            elif self.AttackNumber <= 0:
                self.log_warning("挑战次数与时限都为 0：将不限次不限时一直打，需要手动停止")
            return False
        if minutes <= 0:
            return False
        if now - self._time_limit_start >= minutes * 60:
            self.log_info(f"挑战时限 {minutes:g} 分钟已到，不再开新的一场")
            return True
        return False

    def _endgame_near(self):
        """收尾判断（v60s）：剩余时间 <= 90 秒 或 剩余次数 <= 2 → 尾段不再排期休息
        （一次 20~60 秒的休息会吃掉大半剩余预算）。时间侧只在挑战时限已启用时生效；
        次数侧的预算由 _time_up 在循环条件里登记（_attack_budget）——非次数驱动任务
        （突破/超鬼王/爬塔等）登记保持 None，两类都不满足，休息节奏不变。"""
        if self._time_limit_start is not None:
            minutes = self._num_config("Time Limit", 0)
            if minutes > 0 and self._time_limit_start + minutes * 60 - time.time() <= 90:
                return True
        budget = self._attack_budget
        if budget and budget - self.count + 1 <= 2:
            return True
        return False

    def _parse_preset(self, preset="1,1"):
        """解析 组,队 字符串（如 "1,5"），返回 (group, team)。"""
        parts = preset.split(",")
        if len(parts) == 2:
            return int(parts[0].strip()), int(parts[1].strip())
        if len(parts) == 6:
            return int(parts[0].strip()), int(parts[1].strip()), int(parts[2].strip()),int(parts[3].strip()), int(parts[4].strip()),int(parts[5].strip())
        return 1, 1

    def _grind_rest(self, what="连续作战"):
        """战斗间隙的时间制短休：Humanize 到期时停 20~60 秒（v48 起用于困28/结界突破，v59 起全部战斗任务统一）。
        替代上游按次数休息的 RandomSleep——困28 等内容战斗很快，按次数算休息频率失衡；时间制与战斗快慢无关。
        只在没有队友等待的会话里发生：队长/队员及多人玩法由 humanize_due → humanize_allowed 统一挡掉
        （队友会干等，也是最显眼的异常行为）。加成牌限时，最长白烧 60 秒可接受。
        v60s：临近收尾不再休息（_endgame_near：剩余时间 <= 90 秒或剩余次数 <= 2）——尾段一次
        20~60 秒的休息会吃掉大半剩余预算；每轮只提示一次。"""
        if self._endgame_near():
            if not self._rest_skip_logged:
                self._rest_skip_logged = True
                self.log_info("临近收尾（剩余时间或次数不多），跳过休息")
            return
        if not self.humanize_due():
            return
        rest = random.uniform(20.0, 60.0)
        self.log_info(f"{what}有一会儿了，原地休息 {rest:.0f} 秒")
        self.sleep(rest)
        self.humanize_done()





    def SwitchSoul_by_name(self, team_name: str):
        """按名字切换预设阵容：式神录→预设，在「队伍预设」列表中 OCR 查找名字并应用。
        先搜当前列表，再依次用右栏分组过滤搜索，每组内自动翻页。"""
        if not team_name:
            return False
        if self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                   box=self.B('bottom'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("进入式神录")
        elif not self.ocr_and_click(['式神'], 1, box=self.B('Home_Shikigami_Chronicles')):
            self.log_warning('找不到式神录入口')
            return False

        if not self.wait_click_ocr(match='预设',
                                   box=self.B('Home_Shikigami_Presets'), time_out=6, after_sleep=1):
            self.log_warning('找不到预设页签')
            self.wait_click_feature('Back', threshold=0.7, box=self.B('Back'),
                                    raise_if_not_found=False, time_out=3, after_sleep=1)
            return False
        self.sleep(1)

        name_box = self.box_of_screen(0.39, 0.12, 0.68, 0.92)

        def search_current_view():
            # 手指下滑=回到列表顶部；每次翻页后等惯性停稳再 OCR，否则名单是糊的
            for _ in range(2):
                self._swipe(0.59, 0.30, 0.59, 0.74, 0.4)
                self.sleep(random.uniform(0.9, 1.2))
            last = None
            for _ in range(5):
                res = self.ocr(match=re.compile(team_name), box=name_box)
                if res:
                    return res[0]
                names = [b.name for b in (self.ocr(box=name_box) or [])]
                if names and names == last:
                    return None
                last = names
                # 轻拖约一屏（手指上滑=向后翻页），拖完等列表停稳
                self._swipe(0.59, 0.68, 0.59, 0.34, 0.5)
                self.sleep(random.uniform(1.0, 1.4))
            return None

        target = search_current_view()
        if target is None:
            # 右栏分组逐个过滤后再搜（滚动分组列可露出更多分组）
            for _round in range(3):
                for gy in (0.14, 0.22):
                    self.click_relative(0.91, gy, after_sleep=0.8)
                    target = search_current_view()
                    if target is not None:
                        break
                if target is not None:
                    break
                self._swipe(0.91, 0.68, 0.91, 0.30, 0.4)
                self.sleep(random.uniform(1.0, 1.3))

        found = target is not None
        if found:
            h = self.frame.shape[0]
            self.click_relative(0.77, (target.y + target.height / 2) / h)
            self.sleep(0.5)
            for _ in range(2):  # 确认弹窗可能连弹两次
                if t := self.ocr(match=re.compile('确认'), box=self.box_of_screen(0.50, 0.53, 0.66, 0.63)):
                    self.click(t[0], after_sleep=0.5)
            self.log_info(f"已应用预设队伍「{team_name}」")
        else:
            self.log_warning(f"预设列表中未找到名为「{team_name}」的队伍")

        if self.wait_click_feature('Back', threshold=0.7,
                                   box=self.B('Back'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info('换队完成，回家')
        else:
            self.log_warning('找不到返回按钮')
        self.in_home_and_back()
        return found

    def SwitchSoul_by_num(self,group:int,team:int):
        """按编号切换预设队伍（从 config 读取 Preset Group / Preset Team)。"""

        if self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("Home_Shikigami_Chronicles")
            self.info_set("步骤", "进入Home_Shikigami_Chronicles")
        elif text:=self.ocr_and_click(['式神'],1,box=self.B('Home_Shikigami_Chronicles')):
            self.log_info(f"OCR: {text}")
        else:
            self.log_info('找不到Home_Shikigami_Chronicles')
            return False
    

        switched = False  # v47: 显式成功/失败（此前成功路径隐式 None，switch_preset_team 无法感知失败重试）
        if self.wait_click_ocr(match='预设',
                            box=self.B('Home_Shikigami_Presets'),time_out=6,after_sleep=1):
            switched = True
            self.sleep(1)
            self._swipe(0.91, 0.22, 0.91, 0.77, 0.5)
            self.sleep(0.5)

            group_rows = {
                1: (0.87, 0.12, 0.96, 0.19),
                2: (0.86, 0.22, 0.96, 0.28),
                3: (0.87, 0.32, 0.96, 0.37),
                4: (0.87, 0.41, 0.95, 0.47),
                5: (0.87, 0.51, 0.96, 0.57),
                6: (0.87, 0.6, 0.96, 0.66),
                7: (0.87, 0.69, 0.96, 0.77),
                8: (0.89, 0.82, 0.95, 0.84),
            }
            self.click_rect_random(group_rows[group])
            self.sleep(1)
            team_rows = {
                1: (0.77, 0.2, 0.78, 0.23),
                2: (0.77, 0.42, 0.78, 0.44),
                3: (0.77, 0.63, 0.79, 0.66),
                4: (0.77, 0.84, 0.78, 0.87),
            }
            self.click_rect_random(team_rows[team])
            self.sleep(1)

            self.sleep(1)
            if text := self.ocr('确认',box=self.box_of_screen(0.50,0.53,0.66,0.63)):
                self.click(text[0],after_sleep=0.5)
            if text := self.ocr('确认',box=self.box_of_screen(0.50,0.53,0.66,0.63)):
                self.click(text[0],after_sleep=0.5)
            if self.wait_click_feature('Back', threshold=0.7,
                                            box=self.B('Back'),
                                            raise_if_not_found=False, time_out=6, after_sleep=1):

                self.log_info('回家')
            else:
                self.log_info('找不到Home_Shikigami_Chronicles')
        self.in_home_and_back()
        return switched




# region 预设
    def Lock_team(self, confirm_box: tuple,lock = True):
        LOCK_NAMES = ["Soul_Lock", "Lock", "Areaboss_Lock", "RealmRaid_Lock","Secret_Lock","Challenge_Lock"]
        NOT_LOCK_NAMES = ["Soul_Not_Lock", "Not_Lock", "Areaboss_Not_Lock", "RealmRaid_Not_Lock","Secret_Not_Lock","Challenge_Not_Lock"]
        if res := self.find_one(LOCK_NAMES, threshold=0.8, box=self.box_of_screen(*confirm_box)):
            self.log_info("检查到上锁")
            if lock:
                self.log_info("上锁")
                return True
            else:
                self.click(res)
                self.log_info("解锁")
                return False
        elif res := self.find_one(NOT_LOCK_NAMES, threshold=0.8, box=self.box_of_screen(*confirm_box)):
            if lock:
                self.click(res)
                self.log_info("上锁")
                return True
            else:
                self.log_info("解锁")
                return False
        self.log_warning("无法识别开锁解锁")
    def Change_team(self,group:int,team:int):
        self.log_info("进入检测2")
        if self.wait_click_ocr(match=re.compile("预设"),
                            box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                            raise_if_not_found=False, time_out=120):
            self.sleep(2)
            group_rows = {
                1: (0.04, 0.35, 0.11, 0.4),
                2: (0.04, 0.43, 0.11, 0.49),
                3: (0.04, 0.52, 0.11, 0.57),
                4: (0.04, 0.61, 0.11, 0.66),
                5: (0.04, 0.69, 0.11, 0.75),
                6: (0.04, 0.78, 0.11, 0.83),
                7: (0.04, 0.87, 0.11, 0.93),
                8: (0.04, 0.95, 0.11, 0.96),
            }
            self.click_rect_random(group_rows[group])
            self.sleep(1)
            team_rows = {
                1: (0.36, 0.33, 0.45, 0.43),
                2: (0.36, 0.5, 0.45, 0.63),
                3: (0.35, 0.67, 0.45, 0.78),
                4: (0.35, 0.84, 0.45, 0.87),
            }
            self.click_rect_random(team_rows[team])
            self.sleep(0.5)

            team_rows = {1: 0.36, 2: 0.53, 3: 0.69, 4: 0.85}
            self.click_nth('x', 0.35, team_rows, team, "预设队伍")
            self.sleep(0.5)
            if self.wait_click_ocr(match=re.compile("确定"),
                                   box=self.box_of_screen(0.26, 0.88, 0.40, 0.96),
                                   raise_if_not_found=False, time_out=2):
                self.click_relative(0.33, 0.93, after_sleep=0.5)
                self.log_warning("御魂不一致！！")
                #开战
                self.click_relative(0.91, 0.79)
                return True
            else:
                # 开战
                self.click_relative(0.33,0.93,after_sleep=0.5)
                self.click_relative(0.91, 0.79)
                return True
        else:
            self.click_relative(0.91, 0.79)
            self.log_warning("没有识别到预设")
            return False

    def Change_team_by_name(self, team_name: str):
        """战斗准备面板按名字选择预设队伍（Change_team 的按名字版本，结尾开战语义一致）。
        除出战/开战外所有点击都基于 OCR 实际识别到的文字框，杜绝盲坐标误点关闭面板。"""
        if not team_name or not self.wait_click_ocr(match=re.compile("预设"),
                                                    box=self.box_of_screen(0.02, 0.87, 0.14, 1.0),
                                                    raise_if_not_found=False, time_out=120):
            self.click_relative(0.91, 0.79)
            self.log_warning("没有识别到预设")
            return False
        self.sleep(2.5)
        # 面板实测布局：整体 x0.02~0.55、上边缘 y≈0.30；分组列 x0.03~0.12（默认分组中心 y≈0.36、
        # 分组2 y≈0.45）；队伍卡片列表 x0.145~0.525，名字在卡片左上角 x≈0.20~0.28；出战 (0.29~0.36, 0.885~0.93)
        panel_box = self.box_of_screen(0.0, 0.25, 0.60, 1.0)
        group_box = self.box_of_screen(0.02, 0.30, 0.14, 0.68)
        list_box = self.box_of_screen(0.17, 0.28, 0.52, 0.90)
        found = False
        tried_groups = set()
        deadline = time.time() + 60
        while time.time() < deadline:
            # 当前分组内查找：先整面板 OCR 直接找目标名，找不到则滚动一次列表再找
            for attempt in range(2):
                res = self.ocr(match=re.compile(team_name), box=panel_box)
                if res:
                    self.click(res[0], after_sleep=0.5)
                    found = True
                    self.log_info(f"已按名字选择预设队伍「{team_name}」")
                    break
                if attempt == 0:
                    names = [b.name for b in (self.ocr(box=list_box) or [])]
                    self.log_info(f"预设面板当前可见: {names}")
                    if names:
                        self._swipe(0.33, 0.74, 0.33, 0.40, 0.5)  # 列表内向上划看更多队伍
                        self.sleep(random.uniform(1.0, 1.4))
            if found:
                break
            # 换下一个分组：只点击 OCR 确认过的分组标签，跳过 管理/新建/默认 与已试过的
            groups = self.ocr(match=re.compile('分组'), box=group_box) or []
            target = None
            for b in groups:
                key = b.name.split('_')[0]
                if any(s in key for s in ('管理', '新建', '默认')) or key in tried_groups:
                    continue
                target = b
                break
            if target is None:
                self.log_warning(f"预设面板中没有更多分组可试，未找到「{team_name}」")
                break
            key = target.name.split('_')[0]
            tried_groups.add(key)
            self.log_info(f"切换到分组「{key}」继续查找")
            self.click(target, after_sleep=1)
        if found:
            if self.wait_click_ocr(match=re.compile("确定"),
                                   box=self.box_of_screen(0.26, 0.88, 0.40, 0.96),
                                   raise_if_not_found=False, time_out=2):
                self.click_relative(0.32, 0.91, after_sleep=0.5)
                self.log_warning("御魂不一致！！")
            else:
                self.click_relative(0.32, 0.91, after_sleep=0.5)
        else:
            self.log_warning(f"预设面板中未找到「{team_name}」")
        # 开战
        self.click_relative(0.91, 0.79)
        return found

    def _resolve_preset(self, preset_str: str):
        """解析预设配置 → ('num', 组, 阵容) / ('name', 名字) / None（没有有效配置）。
        数字格式："组,阵容"（如 "3,2"）。数字无效且配置了 Team Name 时走按名字模式。"""
        parts = (preset_str or "").split(",")
        if len(parts) in (2, 6):
            try:
                vals = [int(p.strip()) for p in parts]
                return ('num', vals[0], vals[1])
            except ValueError:
                pass
        name = (self.config.get("Team Name") or "").strip()
        if name:
            return ('name', name)
        return None

    def switch_preset_team(self, preset):
        """在式神录中按解析结果切换预设阵容，返回是否成功。
        v47: num 分支此前无视 SwitchSoul_by_num 结果恒 return True——换队失败也会被
        调用方（_raid_alternation/_switch_preset 的 last_team 去重）记成已换、永不再试。"""
        if preset is None:
            self.log_warning("未配置队伍编号且未配置 Team Name，跳过换队")
            return False
        if preset[0] == 'num':
            return self.SwitchSoul_by_num(preset[1], preset[2])
        if self.SwitchSoul_by_name(preset[1]):
            return True
        self.log_warning(f"按名字换队失败: {preset[1]}")
        return False

    def change_team_by_preset(self, preset_str: str):
        """战斗准备面板按解析结果选择预设队伍（结尾统一开战）。"""
        preset = self._resolve_preset(preset_str)
        if preset and preset[0] == 'num':
            self.Change_team(preset[1], preset[2])
        elif preset and preset[0] == 'name':
            self.Change_team_by_name(preset[1])
        else:
            self.click_relative(0.91, 0.79)
            self.log_warning("未配置队伍编号且未配置 Team Name，直接开战")
# endregion
    def Find_finish(self, battle_time, success_box='Battle_Success'):
        """
        等待战斗结束并处理结算画面。

        Returns:
            1  战斗成功
            2  战斗失败
            3  超时
        """
        result = 1
        tip = re.compile("点击|屏幕|继续")
        tip_box = self.box_of_screen(0.34, 0.87, 0.67, 1)

        def tip_gone():
            """结算面板的「点击屏幕继续」是否已消失。v56：原先是点完再 wait_ocr 等 1 秒看它还在不在——
            点中了（文字已消失）反而每次等满 1 秒（真实日志 328/328 场如此，补点分支 0 次触发）。
            改为等它消失：连续两帧都不在即返回；1 秒后还在才算没点上。"""
            return self.wait_until(lambda: not self.ocr(match=tip, box=tip_box),
                                   time_out=1, settle_time=0.1, raise_if_not_found=False)

        def finish():
            if self.wait_ocr(match=tip, box=tip_box, raise_if_not_found=False, time_out=3):
                self.sleep(0.5)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.68, 0.1, 0.97, 0.19))
                else:
                    self.click_rect_random((0.49, 0.89, 0.97, 0.96))
                if tip_gone():
                    self.log_info("第一次点到Battle_Finish")
                    return True
                self.log_info("第一次没点到")
                self.sleep(0.5)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.68, 0.1, 0.97, 0.19))
                else:
                    self.click_rect_random((0.49, 0.89, 0.97, 0.96))
                return True
            if res := self.wait_feature('Battle_Finish', threshold=0.9,
                                        box=self.B('Battle_Finish'),
                                        raise_if_not_found=False, time_out=6):
                self.sleep(0.5)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.06, 0.3, 0.17, 0.66))
                else:
                    self.click_rect_random((0.87, 0.31, 0.96, 0.62))

                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                          box=self.B('Battle_Finish')):
                    self.click(res1, after_sleep=0.1)
                    self.click(res1, after_sleep=0.1)
                    self.click(res1, after_sleep=0.1)
                    self.log_info("第一次没点到Battle_Finish")
                    return True
                else:
                    self.log_info("第一次点到Battle_Finish")
                    return True
            return False

        def check():
            nonlocal result
            # v56: 战斗结束轮询的节奏。原先是 胜利横幅等满 1 秒 → 「通关|时间」再等满 1 秒，每轮 ~2.1 秒，
            # 而这几样都只在战斗结束时出现：战斗进行中每轮都是空等不说，横幅出现后平均还要再等约半个周期
            # 才被扫到（落在"通关|时间"那 1 秒盲区里时最久）。现在每轮单帧扫一遍全部结局标志，轮与轮之间
            # 由外层 post_action 小睡 0.2 秒——扫描频率与原先持平（不给 CPU 加负担），但盲区从 1 秒缩到 0.35 秒
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('success_box')):
                self.sleep(0.2)
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                if res1 := self.find_one('Battle_Success', threshold=0.9,
                                                          box=self.B('success_box')):
                    self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                    self.sleep(0.5)
                    self.log_info("第一次没点到Battle_Success")
                else:
                    self.log_info("第一次点到Battle_Success")
                if finish():
                    return True
                else:
                    return False
            if res := self.find_one('Battle_Finish', threshold=0.7,
                                        box=self.B('Battle_Finish')):
                self.click_rect_random(res)
                self.sleep(1)
                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                          box=self.B('Battle_Finish')):
                    self.click_rect_random(res1)
                    self.log_info("第一次没点到1")
                    self.sleep(1)
                    return True
                else:
                    self.log_info("第一次点到1")
                    return True
            if self.ocr(match=re.compile("通关|时间"), box=self.box_of_screen(0.1, 0.77, 0.24, 0.86)):  # v56: 常驻文字，单帧识别
                self.sleep(1)
                self.click_rect_random((0.36, 0.07, 0.61, 0.18))
                self.log_info("通关")
                return True
            # if res := self.find_one('Battle_Finish_Soul', threshold=0.7,
            #                             box=self.B('Battle_Finish_Soul')):
            #     self.click(res)
            #     self.sleep(1)
            #     if res1 := self.find_one('Battle_Finish_Soul', threshold=0.7,
            #                               box=self.B('Battle_Finish_Soul')):
            #         self.click(res1)
            #         self.log_info("第一次没点到2")
            #         self.sleep(1)
            #         return True
            #     else:
            #         self.log_info("第一次点到2")
            #         return True
            if res := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                self.click_rect_random(res)
                self.sleep(0.5)
                if res1 := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                    self.click_rect_random(res1)
                    self.log_info("第一次没点到")
                    self.sleep(1)
                    result = 2
                    return True
                else:
                    self.log_info("第一次点到")
                    result = 2
                    return True
            return False

        # post_action 只在 check() 没命中后执行（见框架 wait_condition）：轮间小睡 0.2 秒，
        # 让单帧扫描的频率与原先的"每轮 7 次扫描 / 2.1 秒"持平；sleep 走任务自己的 sleep，停止按钮仍随时生效
        if self.wait_until(check, time_out=battle_time, settle_time=0, raise_if_not_found=False,
                           post_action=lambda: self.sleep(0.2)):
            self._bump('win' if result == 1 else 'lose')  # v60 运行小结（result: 1=胜 2=负）
            return result

        self.log_warning("战斗结束超时")
        self._bump('timeout_fight')
        return 3

    def _open_buff_panel(self, selected):
        """探索大地图上打开加成面板并 OCR 出加成行（v51 从 open_buff 抽出，逻辑不变；验证任务复用）。
        返回 OCR 框列表；不在探索页/找不到加成灯笼 → None；面板里没识别到任何加成文字 → []（已顺手关面板）。"""
        # v50: find_one 对多模板列表命中 ≥2 个会打 WARNING（探索页底栏三个页签同时可见，每次开加成必刷一条，
        # 两天日志 30 条）；这里只需要"是否在探索页"，用 find_feature 判非空即可，语义相同、无噪音
        if not self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"], threshold=0.75,
                                 box=self.B('bottom')):
            self.log_info("不在探索页面，跳过加成")
            return None

        # v60w：删掉这里的固定 sleep(1)——底栏页签刚匹配到即大地图已渲染，加成灯笼由下面的
        # wait_click_feature 自带轮询等待（原先先睡 1 秒再开始找，纯多等）
        if not self.wait_click_feature('Open_Buff', threshold=0.8,
                                       box=self.box_of_screen(0.15, 0.01, 0.47, 0.14),
                                       raise_if_not_found=False, time_out=6):
            self.log_warning("找不到探索 Home_Sign")
            return None

        # 1. 等待加成面板弹出完成再识别（面板有打开动画，点击后立即 OCR 会得到空结果；
        #    下边界取 0.85，覆盖面板底部行（如经验增加50），且不会扫到页面底部导航栏）
        buff_pattern = '|'.join(selected)
        results = self.wait_ocr(
            match=re.compile(buff_pattern),
            box=self.box_of_screen(0.29, 0.18, 0.72, 0.85),
            time_out=5,
        )
        if not results:
            self.log_info("OCR 未检测到任何加成文字")
            self._close_buff_panel(selected)
            return []
        return results

    def _close_buff_panel(self, selected):
        """v72：收起加成面板并**复核真的收了**（此前 sleep(1)+盲点灯笼不验证——用户 2026-12-01
        日志实锤：面板收起点击后仅 0.1 秒就点大地图 Back，点击撞进收起动画被吞，In_Home 3 秒
        超时 → 每次收尾都靠 backhome 兜底再点一次）。点加成灯笼收面板（Open_Buff 开面板时模板
        就命中在 ≈(0.33, 0.08)，同一位置再点=收起）→ OCR 复核面板文字消失（面板开着时行文字
        必在，关了必不在；行文字 on/off 状态都有，只看面板整体开不开）→ 还在再点一次。
        v73：参数从 buff_pattern 改为 selected（正则在方法内自己拼）——v72 曾在 open_buff 尾部
        引用了只有 _open_buff_panel 作用域才有的 buff_pattern → NameError 杀掉开加成模式的
        整个任务（11:23 日志 ERROR 实锤；smoke 字符串断言抓不到运行时作用域错误）。"""
        buff_pattern = '|'.join(selected)
        self.click_relative(0.32, 0.07, after_sleep=0.8)
        if self.wait_ocr(match=re.compile(buff_pattern),
                         box=self.box_of_screen(0.29, 0.18, 0.72, 0.85),
                         raise_if_not_found=False, time_out=1) is None:
            return True   # 面板文字已消失 = 已收起
        self.log_info("加成面板还没收起，再点一次")
        self.click_relative(0.32, 0.07, after_sleep=0.8)
        return self.wait_ocr(match=re.compile(buff_pattern),
                             box=self.box_of_screen(0.29, 0.18, 0.72, 0.85),
                             raise_if_not_found=False, time_out=1) is None

    def _buff_state(self, match):
        """加成行开关状态：看行内「剩余时间牌」颜色（黄牌=生效中，红牌=未激活）。
        牌远大于右侧圆按钮且颜色唯一（红牌rgb≈(190,10,20)、黄牌rgb≈(224,160,0)），比按钮颜色可靠。
        返回 (state, 黄牌比例, 红牌比例, rel_y_top, rel_y_bot)；state True=开 / False=关 /
        None=两种牌色都识别不到（面板动画未完成/遮挡），此时宁可不动也不能误操作。"""
        h = self.frame.shape[0]
        rel_y_top = match.y / h
        rel_y_bot = (match.y + match.height) / h
        pill_box = self.box_of_screen(0.575, max(rel_y_top - 0.008, 0.0),
                                      0.70, min(rel_y_bot + 0.008, 1.0))
        red_ratio = self.calculate_color_percentage(
            {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
        yellow_ratio = self.calculate_color_percentage(
            {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
        if yellow_ratio >= 0.10 and yellow_ratio >= red_ratio:
            state = True
        elif red_ratio < 0.10 and yellow_ratio < 0.10:
            state = None
        else:
            state = False
        return state, yellow_ratio, red_ratio, rel_y_top, rel_y_bot

    def open_buff(self, selected,close = False):
        """根据 selected（buff 名列表），先 OCR 定位加成文字位置，再检查/点击对应开关。
        不同用户加成数量不同，OCR 自适应。"""
        if not selected:
            return True
        results = self._open_buff_panel(selected)
        if results is None:
            return False
        if not results:
            return True

        for name in selected:
            # 找到这个 buff 的 OCR 结果
            match = next((r for r in results if name in r.name), None)
            if match is None:
                self.log_info(f"屏幕上未找到加成文字: {name}")
                continue

            # 2. 开关状态看行内「剩余时间牌」颜色（_buff_state）
            is_on, yellow_ratio, red_ratio, rel_y_top, rel_y_bot = self._buff_state(match)
            pill_box = self.box_of_screen(0.575, max(rel_y_top - 0.008, 0.0),
                                          0.70, min(rel_y_bot + 0.008, 1.0))
            self.log_info(f"{name} 时间牌颜色: 黄牌比例={yellow_ratio:.2f} 红牌比例={red_ratio:.2f}")
            is_on = is_on is True

            if is_on:
                self.log_info(f"{name} 加成已开启")
                if close:
                    self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=0.5)
                    self.log_info(f"{name} 加成已关闭")
                continue
            if yellow_ratio < 0.10 and red_ratio < 0.10:
                # 两种颜色都识别不到（面板动画未完成/遮挡严重），宁可不动也不能误关
                self.log_warning(f"{name} 时间牌颜色无法识别，跳过以免误操作")
                continue
            if close:
                # close 模式只做减法：未开启的加成不碰（否则会把没开的误点成开启）
                self.log_info(f"{name} 加成本就未开启，无需关闭")
                continue

            # 3. 未开启 -> 点击右侧圆按钮开启，点击后复核牌色，失败再点一次
            for attempt in range(2):
                self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=random.uniform(1.0, 1.6))
                red_after = self.calculate_color_percentage(
                    {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
                yellow_after = self.calculate_color_percentage(
                    {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
                if yellow_after >= 0.10 and yellow_after >= red_after:
                    self.log_info(f"{name} 加成已开启")
                    break
                if attempt == 0:
                    self.log_info(f"{name} 点击后未检测到开启，重试一次")
        self._close_buff_panel(selected)   # v72：原来 sleep(1)+盲点灯笼不验证——见 _close_buff_panel 注释
        return True

    def _map_back_home(self):
        """v60v：探索大地图的收尾出口——地图的离开方式是左上角 Back（一键直达庭院），Home_Button
        在地图上匹配得到但点了不导航（2026-11-30 停止任务实测：Back_Home 在地图上白吃两轮 In_Home
        探测超时 ~9 秒，最后靠兜底 Back 才回主页）。只在确认处于大地图（底栏页签可匹配）时动手，
        返回 True=已到主页；别处一律返回 False，交给通用收尾。"""
        try:
            if not self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"],
                                     threshold=0.75, box=self.B('bottom')):
                return False
            if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('探索大地图左上角 Back 直达庭院')
                return self.In_Home()
        except Exception:
            return False
        return False

    def _close_buff_steps(self, selected):
        """关加成的主体：进探索页，把 selected 里开着的加成逐个关掉。
        open_buff 的 close 模式只做减法（只点开着的、关着的跳过）——所以这一串可以安全重试。"""
        # 入口按庭院皮肤分支：home_ui=2 是狐栖归处皮肤（Fox_Home_Explore），经典庭院才是 Home_Explore；
        # 此前写死 Home_Explore，狐皮肤下永远匹配不上→「找不到探索 Home_Sign」→加成没关就返回（v33 修复）
        if not self.click_explore_entrance():
            self.log_warning("找不到探索 Home_Sign")
            return False
        self.info_set("步骤", "进入探索页面")
        if self.open_buff(selected, True):
            self.log_info("任务结束，加成已全部关闭")
        else:
            self.log_warning("关闭加成未完成（不在探索页面）")
        return True

    def _ensure_home_for_buff(self):
        """v60w：加成收尾的回主页——大多调用点此刻已在主页（阶段末 Alone_battle 收尾/上一段
        收尾刚回去），先轻探测（~0.5 秒）确认，免吃一次全套 Back_Home（点击+消弹窗 OCR+主页
        探测 ~3.5 秒）；不在主页照样走 Back_Home，v60k 的停止打断补试契约不变。"""
        if not self._home_visible():
            self.Back_Home()

    def close_buff_after_task(self):
        """任务结束统一关闭加成（与金币/经验妖怪的收尾一致）：
        回家 → 进探索页 → 关闭配置里开启着的加成 → 回家。Buff Enable 未配置则什么都不做。
        v60k：手动停止可能在收尾任意一步打断（2026-11-30 用户实测：加成关了、最后一步回主页没了）——
        框架的停止异常只抛一次，之后交互不再拦，所以被打断就补试一遍（只做减法，重试安全），最后尽力回主页。"""
        selected = self.config.get("Buff Enable", [])
        if not selected:
            return
        self.log_info("关闭加成")
        try:
            self._ensure_home_for_buff()
            self._close_buff_steps(selected)
        except Exception as e:
            self.log_info(f"关加成收尾被打断（{type(e).__name__}，多半是刚点了停止任务），补试一次")
            try:
                self._ensure_home_for_buff()
                self._close_buff_steps(selected)
            except Exception:
                pass
        # v60v：关完加成多半停在探索大地图——先试左上角 Back 直达庭院，不在地图（或没回成）
        # 再走通用收尾（回主页次数 _bump 也不虚增）
        if not self._map_back_home():
            self._back_home_after_task()

    def change_auto(self,green,GreenNum=0,):
        def check():
            if self.wait_ocr(
                    match=re.compile('妖术|普攻|自动'),
                    box=self.box_of_screen(0.02, 0.85, 0.99, 1.0),
                    time_out=1
            ):
                self.log_info("自动")
                self.sleep(0.3)
                if GreenNum != 0:
                    x, y = green[GreenNum]
                    self.click_relative(x, y, after_sleep=1)
                    return True
                return True
            elif res := self.ocr( match=re.compile('手动'),
                                  box=self.box_of_screen(0.02, 0.88, 0.08, 0.96)):
                self.click(res[0])
                self.sleep(0.3)
                self.log_info("点击 切换自动")
                if GreenNum != 0:
                    x, y = green[GreenNum]
                    self.click_relative(x, y, after_sleep=1)
                return False
            return False
        if self.wait_until(check, time_out=5, settle_time=0, raise_if_not_found=False):
            return True
    def click_green(self,green,GreenNum=0):
        self.log_info("进入绿标")
        if GreenNum != 0:
            if self.wait_ocr(
                    match=re.compile('妖术|普攻|自动'),
                    box=self.box_of_screen(0.02, 0.85, 0.99, 1.0),
                    time_out=8
            ):
                self.sleep(0.3)
                x, y = green[GreenNum]
                self.log_info(x,y)
                self.click_relative(x, y, after_sleep=1)
                return True
        return False
    def _invite_tabs(self, base_tabs=None, first=None):
        """返回按优先搜索重排后的标签页列表。"""
        if base_tabs is None:
            base_tabs = ["最近", "好友", "跨区", "寮友"]
        tabs = list(base_tabs)
        if first is None:
            first = tabs[0]
        if first in tabs:
            tabs.remove(first)
            tabs.insert(0, first)
        return tabs
    def _invite_one(self, f: str, invite_xy: tuple, confirm_box: tuple,findmode,base_tabs = None) -> bool:
        """邀请单个好友：invite_xy=(x,y) 邀请按钮位置，confirm_box 确认区域。"""
        for attempt in range(3):
            self.click_relative(*invite_xy, after_sleep=1)
            for tab in self._invite_tabs(base_tabs,findmode):
                if self.wait_click_ocr(match=re.compile(tab), box=self.box_of_screen(0.25, 0.09, 0.62, 0.22),
                                       time_out=6, raise_if_not_found=False):
                    if self.ocr_and_click(f, time_out=3, box=self.box_of_screen(0.26, 0.24, 0.74, 0.75)):
                        self.click_relative(0.60, 0.79, after_sleep=1)
                        self.log_info('寻找到一位')
                        if self.wait_click_ocr(match=re.compile(f),
                                               time_out=20,
                                               box=self.box_of_screen(*confirm_box)):
                            return True
            self.log_warning(f"第 {attempt + 1} 次邀请 {f} 失败")
        return False
