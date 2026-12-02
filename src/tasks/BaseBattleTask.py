import re
import time
import random

from ok import TaskDisabledException

from src.tasks.BaseOmjTask import BaseOmjTask


class BaseBattleTask(BaseOmjTask):
    """战斗任务基类：统一管理阵容锁定、预设队伍切换等战斗配置。"""
    # 是否由「挑战次数/挑战时限」驱动战斗循环；非次数驱动任务置 False，初始化时移除无效的 Time Limit 配置项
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

        self.trigger_count = 1  # 累计启动次数
        self.count = 1  # 本轮战斗次数

        self.default_config.update({
            "Humanize": "1,10,25",
            "Lock Team Enable": False,
            "Preset Enable": False,
            "Group Name": "",
            "Team Name": "",
            "Preset Team": "1,1",
            "AttackNumber":1,
            "Time Limit": 0,
            "BattleTime": 180,
            "Green Enable": 0,
        })

        self.config_description.update({
            "Humanize": "伪装人类（时间制）：单人模式下每隔下限~上限分钟在战斗间隙随机休息一次，与战斗快慢无关，格式为 开关,下限,上限（如 1,10,25，1 开启、0 关闭）；队长/队员等多人模式不休息",
            "AttackNumber": "挑战次数：打满即结束；0 或留空表示不限次数",
            "Time Limit": "挑战时限（分钟，0 为不限）：从本轮开始计时，到点后打完当前场次即结束，与挑战次数谁先到谁停；两项均为 0 或留空表示一直运行",
            "Lock Team Enable": "关闭时默认锁定阵容；开启后首场切换阵容，次场起锁定阵容",
            "Preset Enable": "开启后战斗前自动切换到指定的预设队伍",
            "Group Name": "队伍预设分组名，留空则直接在当前分组中查找队伍",
            "Team Name": "队伍预设名称，开启切换预设队伍时按名称选队，留空不切换",
            "Preset Team": "预设队伍编号，格式为 组,队，例如 1,5 表示第 1 组第 5 个队伍（突破/契灵不使用编号模式）",
            "BattleTime": "单场战斗的超时时间，一般无需修改；若战斗时长接近或可能超过 180 秒，可设为预计战斗时长加 30 秒",
            "Green Enable": "是否绿标（协战时标记集火目标的绿色序号）：从左到右填写 1-6，6 为阴阳师，0 为不绿标"
        })
        self.config_type.update({
            "AttackNumber": {"min": 0, "max": 99999},
            "Time Limit": {"min": 0, "max": 1440},
            "BattleTime": {"min": 10, "max": 1800},
            "Green Enable": {"min": 0, "max": 6},
        })
        if not self.COUNT_DRIVEN:
            # 非次数驱动任务不使用挑战时限，移除该配置项避免界面出现无效选项
            self.default_config.pop("Time Limit", None)

    @property
    def AttackNumber(self):
        try:
            return int(self.config["AttackNumber"])
        except (TypeError, ValueError):
            return 0  # 0 或留空表示不限次数

    @property
    def BattleTime(self):
        try:
            return int(self.config["BattleTime"])
        except (TypeError, ValueError):
            return 180  # 留空或非法值回退默认 180 秒

    @property
    def GreenNum(self):
        try:
            return int(self.config["Green Enable"])
        except (TypeError, ValueError):
            return 0  # 留空或非法值视为不绿标

    @property
    def _attack_total_text(self):
        """返回战斗次数日志的总数文本：0 或留空显示「不限」。"""
        n = self.AttackNumber
        return "不限" if n <= 0 else str(n)

    _time_limit_start = None   # 挑战时限计时起点
    _attack_budget = None      # 本轮次数预算，由 _time_up 登记
    _rest_skip_logged = False  # 临近收尾跳过休息的一次性日志标记

    def _time_up(self):
        """判断挑战时限是否到期（0 或留空表示不限）。
        首次调用时记录起点并登记次数预算 _attack_budget，供 _endgame_near 判断收尾；
        每轮入口由 _humanize_reset 重置起点。超时返回 True，否则返回 False。"""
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
        """判断是否临近收尾（剩余时间 <= 90 秒或剩余次数 <= 2）。
        满足时尾段跳过休息，避免单次短休消耗过多剩余预算。"""
        if self._time_limit_start is not None:
            minutes = self._num_config("Time Limit", 0)
            if minutes > 0 and self._time_limit_start + minutes * 60 - time.time() <= 90:
                return True
        budget = self._attack_budget
        if budget and budget - self.count + 1 <= 2:
            return True
        return False

    def _parse_preset(self, preset="1,1"):
        """解析逗号分隔的整数配置：2 段返回 (group, team)，6 段返回 6 元组，其余回退 (1, 1)。"""
        parts = preset.split(",")
        if len(parts) == 2:
            return int(parts[0].strip()), int(parts[1].strip())
        if len(parts) == 6:
            return int(parts[0].strip()), int(parts[1].strip()), int(parts[2].strip()),int(parts[3].strip()), int(parts[4].strip()),int(parts[5].strip())
        return 1, 1

    def _grind_rest(self, what="连续作战"):
        """战斗间隙的时间制短休：Humanize 到期时原地休息 20~60 秒。
        多人会话由 humanize_due 拦截不休息；临近收尾时跳过休息并提示一次。"""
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
            # 下滑回到列表顶部，待滚动惯性停止后再 OCR
            for _ in range(2):
                self._swipe(0.59, 0.30, 0.59, 0.74, 0.4)
                self.sleep(random.uniform(0.9, 1.2))
            last = None
            for _ in range(5):
                res = self.ocr(match=re.compile(re.escape(team_name)), box=name_box)
                if res:
                    return res[0]
                names = [b.name for b in (self.ocr(box=name_box) or [])]
                if names and names == last:
                    return None
                last = names
                # 上滑向后翻页，等待列表停稳
                self._swipe(0.59, 0.68, 0.59, 0.34, 0.5)
                self.sleep(random.uniform(1.0, 1.4))
            return None

        target = search_current_view()
        if target is None:
            # 按右栏分组依次过滤搜索，每轮滚动分组列以露出更多分组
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
            for _ in range(2):  # 确认弹窗可能连续弹出两次
                if t := self.ocr(match=re.compile('确认'), box=self.box_of_screen(0.50, 0.53, 0.66, 0.63)):
                    self.click(t[0], after_sleep=0.5)
            self.log_info(f"已应用预设队伍「{team_name}」")
        else:
            self.log_warning(f"预设列表中未找到名为「{team_name}」的队伍")

        if self.wait_click_feature('Back', threshold=0.7,
                                   box=self.B('Back'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info('换队完成，返回主页')
        else:
            self.log_warning('找不到返回按钮')
        self.in_home_and_back()
        return found

    def SwitchSoul_by_num(self,group:int,team:int):
        """按组号与队号在式神录中切换预设队伍，返回是否成功进入预设并完成切换。"""

        if self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("进入式神录")
            self.info_set("步骤", "进入式神录")
        elif text:=self.ocr_and_click(['式神'],1,box=self.B('Home_Shikigami_Chronicles')):
            self.log_info(f"OCR 识别式神录入口: {text}")
        else:
            self.log_warning('找不到式神录入口')
            return False

        switched = False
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
                self.log_info('换队完成，返回主页')
            else:
                self.log_warning('找不到返回按钮')
        self.in_home_and_back()
        return switched

    def Lock_team(self, confirm_box: tuple,lock = True):
        LOCK_NAMES = ["Soul_Lock", "Lock", "Areaboss_Lock", "RealmRaid_Lock","Secret_Lock","Challenge_Lock"]
        NOT_LOCK_NAMES = ["Soul_Not_Lock", "Not_Lock", "Areaboss_Not_Lock", "RealmRaid_Not_Lock","Secret_Not_Lock","Challenge_Not_Lock"]
        if res := self.find_one(LOCK_NAMES, threshold=0.8, box=self.box_of_screen(*confirm_box)):
            self.log_info("检测到阵容已锁定")
            if lock:
                self.log_info("保持锁定阵容")
                return True
            else:
                self.click(res)
                self.log_info("已解锁阵容")
                return False
        elif res := self.find_one(NOT_LOCK_NAMES, threshold=0.8, box=self.box_of_screen(*confirm_box)):
            if lock:
                self.click(res)
                self.log_info("已锁定阵容")
                return True
            else:
                self.log_info("保持解锁阵容")
                return False
        self.log_warning("无法识别阵容锁定状态")

    def Change_team(self,group:int,team:int):
        self.log_info("等待战斗准备界面的预设按钮")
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
                self.log_warning("御魂不一致，已确认切换")
                # 开战
                self.click_relative(0.91, 0.79)
                return True
            else:
                # 开战
                self.click_relative(0.33,0.93,after_sleep=0.5)
                self.click_relative(0.91, 0.79)
                return True
        else:
            self.click_relative(0.91, 0.79)
            self.log_warning("未识别到预设按钮，直接点击准备")
            return False

    def _resolve_preset(self, preset_str: str):
        """解析预设配置，返回 ('num', 组, 阵容)、('name', 名字) 或 None。
        数字格式为 "组,阵容"（如 "3,2"）；数字无效且配置了 Team Name 时走按名字模式。"""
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
        """在式神录中按 _resolve_preset 的解析结果切换预设阵容，返回是否切换成功。"""
        if preset is None:
            self.log_warning("未配置队伍编号且未配置 Team Name，跳过换队")
            return False
        if preset[0] == 'num':
            return self.SwitchSoul_by_num(preset[1], preset[2])
        if self.SwitchSoul_by_name(preset[1]):
            return True
        self.log_warning(f"按名字换队失败: {preset[1]}")
        return False

    def Find_finish(self, battle_time, success_box='Battle_Success'):
        """等待战斗结束并处理结算画面。

        Returns:
            1  战斗成功
            2  战斗失败
            3  超时
        """
        result = 1
        tip = re.compile("点击|屏幕|继续")
        tip_box = self.box_of_screen(0.34, 0.87, 0.67, 1)

        def tip_gone():
            """等待结算面板的「点击屏幕继续」提示消失，连续稳定不可见即返回真值。"""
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
                    self.log_info("已点击结算继续提示")
                    return True
                self.log_info("首次未点中结算继续提示，补点一次")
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
                    self.log_info("首次未点中结算画面，补点完成")
                    return True
                else:
                    self.log_info("已点击结算画面")
                    return True
            return False

        def check():
            nonlocal result
            # 每轮单帧扫描全部结算标志，未命中时由外层 post_action 间隔 0.2 秒轮询
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('Battle_Success')):
                self.sleep(0.2)
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                if res1 := self.find_one('Battle_Success', threshold=0.9,
                                                          box=self.B('Battle_Success')):
                    self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                    self.sleep(0.5)
                    self.log_info("首次未点中胜利横幅，补点一次")
                else:
                    self.log_info("已点击胜利横幅")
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
                    self.log_info("首次未点中结算画面，补点一次")
                    self.sleep(1)
                    return True
                else:
                    self.log_info("已点击结算画面")
                    return True
            if self.ocr(match=re.compile("通关|时间"), box=self.box_of_screen(0.1, 0.77, 0.24, 0.86)):  # 结算常驻文字，单帧识别
                self.sleep(1)
                self.click_rect_random((0.36, 0.07, 0.61, 0.18))
                self.log_info("检测到通关结算")
                return True
            if res := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                self.click_rect_random(res)
                self.sleep(0.5)
                if res1 := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                    self.click_rect_random(res1)
                    self.log_info("首次未点中战斗失败画面，补点一次")
                    self.sleep(1)
                    result = 2
                    return True
                else:
                    self.log_info("已点击战斗失败画面")
                    result = 2
                    return True
            return False

        # 未命中时通过 post_action 间隔 0.2 秒轮询，使用 self.sleep 确保停止按钮随时生效
        if self.wait_until(check, time_out=battle_time, settle_time=0, raise_if_not_found=False,
                           post_action=lambda: self.sleep(0.2)):
            self._bump('win' if result == 1 else 'lose')  # 统计胜负（1=胜，2=负）
            return result

        self.log_warning("战斗结束超时")
        self._bump('timeout_fight')
        return 3

    def _open_buff_panel(self, selected):
        """在探索大地图打开加成面板并 OCR 识别目标加成行。
        返回 OCR 框列表；不在探索页或找不到加成入口返回 None；未识别到文字时关闭面板并返回 []。"""
        # 用 find_feature 判定底栏任一页签存在，避免 find_one 多模板同时命中产生警告日志
        if not self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"], threshold=0.75,
                                 box=self.B('bottom')):
            self.log_info("不在探索页面，跳过加成")
            return None

        if not self.wait_click_feature('Open_Buff', threshold=0.8,
                                       box=self.box_of_screen(0.15, 0.01, 0.47, 0.14),
                                       raise_if_not_found=False, time_out=6):
            self.log_warning("找不到加成入口图标")
            return None

        # 等待加成面板展开后 OCR；下边界取 0.85 以覆盖底部加成行并避开底栏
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
        """点击加成灯笼收起加成面板，并通过 OCR 复核目标加成文字已消失；未收起时补点一次。
        返回 True 表示面板已收起，False 表示仍检测到加成文字。"""
        buff_pattern = '|'.join(selected)
        self.click_relative(0.32, 0.07, after_sleep=0.8)
        if self.wait_ocr(match=re.compile(buff_pattern),
                         box=self.box_of_screen(0.29, 0.18, 0.72, 0.85),
                         raise_if_not_found=False, time_out=1) is None:
            return True  # 面板文字消失即确认已收起
        self.log_info("加成面板还没收起，再点一次")
        self.click_relative(0.32, 0.07, after_sleep=0.8)
        return self.wait_ocr(match=re.compile(buff_pattern),
                             box=self.box_of_screen(0.29, 0.18, 0.72, 0.85),
                             raise_if_not_found=False, time_out=1) is None

    def _buff_state(self, match):
        """根据加成行内「剩余时间牌」颜色判断开关状态（黄牌=已开启，红牌=未开启）。
        返回 (state, 黄牌比例, 红牌比例, rel_y_top, rel_y_bot)；state 为 True/False，
        两种颜色占比均过低时返回 None，避免动画未完成或遮挡时误操作。"""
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
        """按 selected 中的加成名称开启或关闭对应加成，操作后收起面板。
        未配置加成或未识别到文字时返回 True；不在探索页或无法打开面板时返回 False。"""
        if not selected:
            return True
        results = self._open_buff_panel(selected)
        if results is None:
            return False
        if not results:
            return True

        for name in selected:
            match = next((r for r in results if name in r.name), None)
            if match is None:
                self.log_info(f"屏幕上未找到加成文字: {name}")
                continue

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
                self.log_warning(f"{name} 时间牌颜色无法识别，跳过以免误操作")
                continue
            if close:
                # 关闭模式只处理已开启项，避免误开启未激活加成
                self.log_info(f"{name} 加成本就未开启，无需关闭")
                continue

            # 未开启时点击右侧开关并复核时间牌颜色，失败重试一次
            for attempt in range(2):
                self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=random.uniform(1.0, 1.6))
                red_after = self.calculate_color_percentage(
                    {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
                yellow_after = self.calculate_color_percentage(
                    {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
                if yellow_after >= 0.10 and yellow_after >= red_after:
                    self.log_info(f"{name} 加成已开启")
                    # 确认开启后置位，确保收尾阶段不会跳过关闭加成
                    if hasattr(self, '_buffs_may_be_on'):
                        self._buffs_may_be_on = True
                    break
                if attempt == 0:
                    self.log_info(f"{name} 点击后未检测到开启，重试一次")
        self._close_buff_panel(selected)
        return True

    def _map_back_home(self):
        """处于探索大地图时点击左上角返回按钮直达庭院，返回是否已回到主页；不在大地图返回 False。"""
        try:
            if not self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"],
                                     threshold=0.75, box=self.B('bottom')):
                return False
            if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('探索大地图点击返回直达庭院')
                return self.In_Home()
        except TaskDisabledException:
            # 停止异常必须上抛，避免任务执行器漏发停止状态
            raise
        except Exception:
            return False
        return False

    def _close_buff_steps(self, selected):
        """进入探索页并关闭 selected 中已开启的加成，返回是否成功完成关闭。"""
        if not self.click_explore_entrance():
            self.log_warning("找不到探索入口")
            return False
        self.info_set("步骤", "进入探索页面")
        # 按实际关闭结果返回，面板未打开时不计为已关闭
        ok = bool(self.open_buff(selected, True))
        if ok:
            self.log_info("任务结束，加成已全部关闭")
        else:
            self.log_warning("关闭加成未完成（不在探索页面）")
        return ok

    def _ensure_home_for_buff(self):
        """关加成前确保位于主页：先轻量检测主页是否可见，不可见再执行 Back_Home。"""
        if not self._home_visible():
            self.Back_Home()

    def close_buff_after_task(self):
        """任务结束统一关闭配置中已开启的加成并返回主页；未配置 Buff Enable 时跳过。
        通过 _buffs_may_be_on 去重，仅在确认关闭或停止异常穿透时置 False，失败则留待外层兜底重试。
        已检测被挤下线时直接跳过，避免在失效窗口上误操作。"""
        selected = self.config.get("Buff Enable", [])
        if not selected:
            return
        if getattr(BaseOmjTask, '_kicked_offline', False):
            # 须在 _buffs_may_be_on 守卫前检查，避免在失效窗口上执行回主页
            self.log_info("已检测到被挤下线，跳过关加成收尾")
            return
        if not getattr(self, '_buffs_may_be_on', True):
            if not self._map_back_home():
                self._back_home_after_task()
            return
        self.log_info("关闭加成")
        closed = False
        try:
            self._ensure_home_for_buff()
            closed = self._close_buff_steps(selected) is not False
        except TaskDisabledException:
            # 停止异常仅抛一次：先置 False 防外层重跑，补关加成并回主页后原样上抛
            if hasattr(self, '_buffs_may_be_on'):
                self._buffs_may_be_on = False
            self.log_info("关加成收尾被停止打断，补试一遍后停止")
            try:
                self._ensure_home_for_buff()
                self._close_buff_steps(selected)
            except Exception:
                pass
            try:
                if not self._map_back_home():
                    self._back_home_after_task()
            except Exception:
                pass
            raise
        except Exception as e:
            self.log_info(f"关加成收尾被打断（{type(e).__name__}），补试一次")
            # 收尾期新检出被挤下线直接上抛，不继续重试
            if getattr(BaseOmjTask, '_kicked_offline', False):
                raise
            try:
                self._ensure_home_for_buff()
                closed = self._close_buff_steps(selected) is not False
            except Exception:
                pass
        if closed and hasattr(self, '_buffs_may_be_on'):
            self._buffs_may_be_on = False
        # 优先从探索大地图直接点返回回庭院，失败再走通用回主页
        if not self._map_back_home():
            self._back_home_after_task()

    def change_auto(self,green,GreenNum=0,):
        def check():
            if self.wait_ocr(
                    match=re.compile('妖术|普攻|自动'),
                    box=self.box_of_screen(0.02, 0.85, 0.99, 1.0),
                    time_out=1
            ):
                self.log_info("当前已为自动战斗")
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
                self.log_info("切换为自动战斗")
                if GreenNum != 0:
                    x, y = green[GreenNum]
                    self.click_relative(x, y, after_sleep=1)
                return False
            return False
        if self.wait_until(check, time_out=5, settle_time=0, raise_if_not_found=False):
            return True

    def click_green(self,green,GreenNum=0):
        self.log_info("准备标记绿标")
        if GreenNum != 0:
            if self.wait_ocr(
                    match=re.compile('妖术|普攻|自动'),
                    box=self.box_of_screen(0.02, 0.85, 0.99, 1.0),
                    time_out=8
            ):
                self.sleep(0.3)
                x, y = green[GreenNum]
                self.log_info(f"点击绿标 ({x}, {y})")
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
                        self.log_info('已选择受邀好友')
                        if self.wait_click_ocr(match=re.compile(f),
                                               time_out=20,
                                               box=self.box_of_screen(*confirm_box)):
                            return True
            self.log_warning(f"第 {attempt + 1} 次邀请 {f} 失败")
        return False
