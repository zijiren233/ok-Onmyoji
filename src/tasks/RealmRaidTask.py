import re
import random
from datetime import datetime, timedelta
from src.tasks.BaseBattleTask import BaseBattleTask
from datetime import datetime, timedelta
class RealmRaidTask(BaseBattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-个人、寮突破"

        self.tickets = 0
        self.forward = True



        self.default_config.update({
            "Tickets": 1,
            "RealmRaid":True,
            "RyouToppa":False,
            "RealmRaid_Team":"1,1",
            "RyouToppa_Team": "1,1",
            "Coop Invite": "接受",
        })
        self.config_description.update({
            "Tickets": "至少有多少张票才去挑战个人突破",
            "AttackNumber":"对于结界突破无需填写",
            "Team Name": "预设队伍名字：队伍编号留空时，按此名字在预设列表中自动搜索切换",
            "Coop Invite": "协助悬赏封印邀请弹窗：自动接受或拒绝（每次点击/滑动前自动检测）",
        })
        self.config_type.update({
            "Coop Invite": {
                "type": "drop_down",
                "options": ["接受", "拒绝"],
            },
        })
    def run(self):
        self.in_home_and_back()

        if not (self.config["RealmRaid"] or self.config["RyouToppa"]):
            self.log_warning("没有选择任何突破")
            self.Back_Home()
            return True

        # 个人/寮交替循环：个人卡在刷新冷却就去打寮突破消耗等待时间，打完回来接着个人；
        # 寮突破「战斗结束」（对手全破）后不再去；只「次数耗尽」则下轮个人等待时再查是否恢复
        #
        # ⚠️ 跨方法共享 flag 生命周期（改循环结构前必读，防 v38 类"陈旧标志"事故）：
        #   personal_wait_refresh  置位=realmraid_battle 整盘无目标且刷新冷却中（break 前）；
        #                          消费=本函数读它决定 personal_pending 是否保留，读后立即清 False
        #   ryou_may_have_work     置位=本函数（每轮寮阶段结束同步 ryou_pending）；消费=realmraid_battle
        #                          的 try_refresh_board 决定冷却时"转寮"还是"原地等"
        #   ryou_detoured          置位/消费都在 try_refresh_board（本轮冷却已转过寮就不再转）；
        #                          刷新成功后由 try_refresh_board 自己清 False
        #   ryou_certainly_done    置位=ryoutoppa_battle 打完（对手全破）；消费=本函数决定 ryou_pending；
        #                          ryoutoppa_battle 每次进入先重置 False（次数耗尽不算全破）
        # 局部: last_team=最近成功换上的预设（防重复换队）；guard<5 防个人↔寮无限交替
        self.personal_wait_refresh = False
        self.ryou_may_have_work = bool(self.config["RyouToppa"])
        self.ryou_certainly_done = False
        self.ryou_detoured = False  # 本轮刷新冷却是否已转过寮突破（防止反复空转）
        personal_pending = bool(self.config["RealmRaid"])
        ryou_pending = bool(self.config["RyouToppa"])
        guard = 0
        last_team = None  # 最近一次成功换上的预设（换队失败不记录，下轮重试）
        while (personal_pending or ryou_pending) and guard < 5:
            guard += 1
            if personal_pending:
                if self.config["Preset Enable"]:
                    team_spec = self._resolve_preset(self.config["RealmRaid_Team"])
                    # 队伍没变过（如原地等冷却后重新进入）就不重复进式神录换队
                    if team_spec != last_team and self.switch_preset_team(team_spec):
                        last_team = team_spec
                if not self.RealmRaid_page():
                    self.log_warning("找不到结界页面")
                    return False
                if not self.realmraid_battle():
                    self.log_warning("个人突破未能完成（票数不足或提前结束）")
                if not self.personal_wait_refresh:
                    personal_pending = False
                self.personal_wait_refresh = False
                self.wait_click_feature("Cancel_Old",time_out=3,
                                        threshold=0.8,
                                        box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                        raise_if_not_found=False)
                self.Back_Home()
                self.sleep(1)
            if ryou_pending:
                # 仅当没开个人、或寮队与个人队配置不同才需要换队；换过的队不重复换
                if self.config["Preset Enable"] and (
                        not self.config["RealmRaid"]
                        or self.config["RyouToppa_Team"] != self.config["RealmRaid_Team"]):
                    ryou_spec = self._resolve_preset(self.config["RyouToppa_Team"])
                    if ryou_spec != last_team and self.switch_preset_team(ryou_spec):
                        last_team = ryou_spec

                if not self.RealmRaid_page():
                    self.log_warning("找不到结界页面")
                    return False
                self.click_relative(0.95,0.6)
                self.sleep(0.5)
                if self.ryoutoppa_battle():
                    self.log_info("寮突破成功")
                else:
                    self.log_warning("寮突破未完成，跳过")
                if self.ryou_certainly_done or not personal_pending:
                    # 确定全破不再来；或个人已彻底结束——不为等寮次数恢复（每5分钟+1次）拖长任务，下次任务继续
                    ryou_pending = False
                self.ryou_may_have_work = ryou_pending
                self.wait_click_feature("Cancel_Old", time_out=3,
                                        threshold=0.8,
                                        box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                        raise_if_not_found=False)
                self.Back_Home()
                self.sleep(1)
        return True
        
    def RealmRaid_page(self):
        self.into_explore()

        if self.wait_click_feature('Exploration_RealmRaid', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 RealmRaid")
            self.info_set("步骤", "进入RealmRaid")
        if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                   box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                   raise_if_not_found=False, time_out=6):
            self.log_info("进入突破页面")
            return True
        else:
            self.log_info('找不到突破')
            return False

    def realmraid_battle(self, max_attacks=None):
        self.personal_wait_refresh = False  # 整盘无目标且刷新冷却时置 True，供 run() 在寮突破后回头再试
        if self.is_sleep:
            self.next_sleep_count = random.randrange(*(self.count_range))
        if text := self.wait_ocr(threshold=0.8,box=self.box_of_screen(0.89,0.02,0.95,0.1),
                                 time_out=6):
            nums = re.findall(r'\d+', text[0].name)
            self.tickets = int(nums[0]) if nums else 0
            self.log_info(f"{self.tickets}")
            if self.tickets >= self.config["Tickets"]:
                self.log_info("开打开打")
            else:
                self.log_info("票数不够")
                return False
        self.log_info("进入battle")
        self.count = 1
        self.trigger_count = 1
        group_rows = {
            1: (0.19, 0.22, 0.35, 0.36),
            2: (0.44, 0.22, 0.60, 0.35),
            3: (0.71, 0.22, 0.86, 0.35),
            4: (0.18, 0.41, 0.35, 0.54),
            5: (0.45, 0.41, 0.61, 0.54),
            6: (0.71, 0.42, 0.87, 0.54),
            7: (0.18, 0.60, 0.35, 0.73),
            8: (0.45, 0.60, 0.61, 0.72),
            9: (0.71, 0.60, 0.87, 0.73),
        }
        group_rows_2 = [
            (0.25, 0.50, 0.35, 0.57),  # (x1, y1, x2, y2) 相对
            (0.51, 0.50, 0.61, 0.57),
            (0.78, 0.50, 0.87, 0.57),

            (0.25, 0.69, 0.35, 0.77),
            (0.51, 0.69, 0.61, 0.77),
            (0.78, 0.69, 0.87, 0.77),

            (0.25, 0.87, 0.35, 0.95),
            (0.51, 0.87, 0.61, 0.95),
            (0.78, 0.87, 0.87, 0.95),]

        res = self.find_feature("Real_Raid_Finish",box=self.box_of_screen(0.11,0.20,0.88,0.73),threshold=0.7)
        lens = len(res)
      # 判断方向：lens=0 默认正着；
        if lens > 0:
            ys = [b.y for b in res]
            self.log_info(f"ys: {ys}")
            self.forward = sum(ys) / len(ys) < self.frame.shape[0] * 0.43  # 偏上=正着，偏下=倒着
        else:
            self.forward = True

        # 留至少1个，lens 永远 ≥ 1
        if  (lens + self.tickets) % 9 != 0:
            attack_num = self.tickets
        else:
            attack_num = self.tickets - 1
        if max_attacks is not None and attack_num > max_attacks:
            # 外层长任务（困28突破循环）按剩余时间截断本轮场数，打完交回外层决策
            self.log_info(f"时间余量限制本轮最多打 {max_attacks} 场（原计划 {attack_num} 场）")
            attack_num = max_attacks
        self.log_info(f"方向={'正' if self.forward else '倒'} lens={lens} tickets={self.tickets} 本轮打{attack_num}次")
        self.count = (lens + 1)
        if self.config["Preset Enable"]:
            # 队伍已在阶段外用式神录预设换好（run() 每轮进阶段前切换），全程保持上锁直进战斗；
            # 这里兜底确保上锁（手动解锁过的首次运行也能被纠正），首战不再进准备面板换队
            self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)
        elif self.config["Lock Team Enable"]:
            #解锁状态 准备换队伍（首战准备面板换队）
            self.Lock_team((0.50, 0.70, 0.70, 0.90),lock=False)
        else:
            #不换
            self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)

        dead_targets = set()   # 重试用尽后标记跳过，整盘无目标随刷新清空
        retry = 0              # 当前目标已连败次数
        retreated = False      # 卡九退四每轮棋盘只做一次
        empty_streak = 0       # 连续无可挑战目标的次数
        refreshed_once = False # 卡盘时是否已尝试过刷新
        team_ready = False     # 首战已选过队伍/检测过自动（重试同一目标不再重复换队）
        relock_once = False    # 首战意外停在准备界面直接开战后，回棋盘补一次上锁

        def try_refresh_board():
            """棋盘上没有可挑战目标时点击「刷新」更换对手；刷新无效则返回 False。
            刷新会冷却（按钮文本形如「刷新 04:56」）：解析倒计时原地等待后再点；
            刷新后整盘换新，等同打完9个自动刷新。"""
            nonlocal refreshed_once, empty_streak, retreated
            if refreshed_once:
                self.log_warning("刷新后仍无可挑战目标，提前结束个人突破")
                return False
            refreshed_once = True
            self.log_warning("棋盘上已无可挑战目标，点击刷新更换对手")
            box = self.box_of_screen(0.70, 0.76, 0.92, 0.95)
            hit = self.wait_ocr(match=re.compile(r'刷新'), box=box, raise_if_not_found=False, time_out=4)
            if not hit:
                return False
            m = re.search(r'刷新\D*(\d{1,2})[:：分]\s*(\d{1,2})?', hit[0].name)
            if m:  # 冷却中：解析剩余 mm:ss（固定5分钟冷却，OCR 误读也不会等超过5分半）
                mm = int(m.group(1))
                ss = int(m.group(2)) if m.group(2) else 0
                if self.ryou_may_have_work and not self.ryou_detoured:
                    # 寮突破还有可打的：转去打寮突破消耗冷却，回头再刷新
                    # （每次冷却只转一次，防止寮没恢复时来回空跑耗尽轮次）
                    self.ryou_detoured = True
                    self.log_info(f"刷新冷却约 {mm}分{ss}秒，先转寮突破，回头再刷新")
                    return False
                wait_s = min(mm * 60 + ss + 15, 320)
                self.log_info(f"刷新冷却中，原地等待 {wait_s} 秒后自动刷新")
                self.sleep(wait_s)
            # 可用（或冷却已结束）：点击刷新
            if not self.wait_click_ocr(match=re.compile(r'刷新(?![\d:])'), box=box,
                                       raise_if_not_found=False, time_out=4, after_sleep=1.2):
                return False
            # 确认弹窗「刷新后攻破记录进度将重置，确定吗？」——正文也含「确定」二字，
            # 搜索框必须收紧到按钮行（取消/确定 y≈0.59~0.65），否则会点到正文文字
            self.ocr_and_click('确定', box=self.box_of_screen(0.35, 0.54, 0.70, 0.72), time_out=5)
            dead_targets.clear()
            empty_streak = 0
            self.count = 1
            self.forward = True
            retreated = False
            self.ryou_detoured = False  # 新盘新冷却，转寮机会重置
            self.sleep(random.uniform(1.0, 1.5))
            return True

        while(self.trigger_count<=attack_num):
            self.handle_coop_invite()

            # 每轮从画面上的「破」角标实时识别已破目标（角标在卡片右缘，按 3x3 网格归位），
            # 命中即秒级跳过，不再点击空等 6 秒超时
            broken_now = set()
            for b in self.find_feature("Real_Raid_Finish",
                                       box=self.box_of_screen(0.11, 0.20, 0.88, 0.73), threshold=0.7):
                bx = (b.x + b.width / 2) / self.frame.shape[1]
                by = (b.y + b.height / 2) / self.frame.shape[0]
                col = 0 if bx < 0.38 else (1 if bx < 0.66 else 2)
                row = 0 if by < 0.39 else (1 if by < 0.575 else 2)
                broken_now.add(row * 3 + col + 1)

            target = self.count if self.forward else (10 - self.count)
            skip_reason = None
            if target in dead_targets:
                skip_reason = "此前挑战失败"
            elif target in broken_now:
                skip_reason = "已破"
            if skip_reason:
                empty_streak += 1
                self.log_info(f"第 {target} 个{skip_reason}，跳过（已连续 {empty_streak} 个目标无法挑战）")
                if empty_streak >= 9:
                    if not try_refresh_board():
                        self.personal_wait_refresh = True
                        break
                    continue  # 刷新成功：整盘换新，从第1个重新开始
                self.count = self.count % 9 + 1
                if self.count == 1:
                    # 绕盘一圈回到 1：翻面换向——对应「打八留一·退四保级」两轮循环的
                    # 「第二轮先打上一轮留下的位置」（上一轮退四在 9 号位，翻面后从 9 号位开打）；
                    # 绕盘不代表棋盘刷新（9/9 才会自动刷新），死亡标记保留，避免每圈白打硬骨头
                    self.forward = (not self.forward)
                    retreated = False
                continue
            x, y = self._rect_random_point(group_rows[target])

            #退四
            if(self.forward and self.count == 9 and not retreated):
                retreated = True
                for i in range(4):
                    if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                         box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                         raise_if_not_found=False, time_out=6):
                        self.click_relative(x, y, after_sleep=1)
                        if not self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                          box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                          raise_if_not_found=False, time_out=6):
                            self.log_info("没有识别到进攻")

                    if  self.wait_click_feature('Battle_Back', threshold=0.7,
                                    box=self.box_of_screen(0,0,0.1,0.1),
                                    raise_if_not_found=False, time_out=5, after_sleep=0.1):
                        # 点完退出立刻抢点确定，拖久了战斗里第一个技能已经放出来，白等动画
                        if res := self.ocr_and_click('确定',box=self.box_of_screen(0.54,0.55,0.62,0.70)):
                            self.info_set("步骤", "点击 确认")
                            if  self.wait_click_feature('Battle_Failure', threshold=0.7,
                                        box=self.B('Battle_Failure'),
                                        raise_if_not_found=False, time_out=10, after_sleep=0.5):
                                self.log_info(f"Battle_Failure found, i={i}")
                                self.info_set("步骤", "返回结界突破")
                            else:
                                self.log_warning("找不到 Battle_Failure")
                            
                        else:
                            self.info_set("确认弹窗", "无")
                            self.log_warning("找不到Battle_Finish")
            if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                 box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                 raise_if_not_found=False, time_out=6):
                if relock_once or (self.config["Lock Team Enable"] and not self.config["Preset Enable"]
                                   and self.trigger_count == 2):
                    self.log_info("锁住阵容")
                    self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)
                    relock_once = False
                self.sleep(0.5)
                self.click_relative(x, y, after_sleep=0.5)
                self.log_info(f"click: {x}, {y}")
                self.log_info("进攻")
            if self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=6):
                empty_streak = 0
                self.log_info(f"点击第 {target} 个")

                if self.trigger_count == 1 and not team_ready:
                    self.log_info("进入检测1")
                    if self.config["Preset Enable"]:
                        # 队伍已在阶段外换好，锁定直进战斗；万一仍停在准备界面（解锁态），
                        # OCR 点右下角「准备」按钮直接开战，不再进面板重复选队
                        if self.wait_click_ocr(match=re.compile(r'准备|挑战'),
                                               box=self.box_of_screen(0.78, 0.68, 1.0, 0.95),
                                               raise_if_not_found=False, time_out=2, after_sleep=1):
                            self.log_info("首战停在准备界面，已点击准备开战")
                            relock_once = True
                    elif self.config["Lock Team Enable"]:
                        self.change_team_by_preset(self.config["RealmRaid_Team"])
                    team_ready = True

                    self.log_info("检测是否为自动")
                    self.change_auto(self.green,self.GreenNum)
                else:
                    self.click_green(self.green,self.GreenNum)

                # 突破战斗失败不消耗挑战券：先重试同一目标，重试用尽才跳过；超时直接跳过
                res = self.Find_finish(self.BattleTime)
                if res == 2:
                    if retry < 1:
                        retry += 1
                        if (self.config["Lock Team Enable"] and not self.config["Preset Enable"]
                                and self.trigger_count == 1):
                            # 解锁状态下点卡片「进攻」会停在准备界面等确认，重试路径没人点
                            # 开战按钮会卡死；先上锁让重试直接开打（已锁时 Lock_team 是无操作）
                            self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)
                        self.log_warning(f"第 {target} 个战斗失败，重试同一目标（第 {retry}/1 次）")
                        continue
                    dead_targets.add(target)
                    retry = 0
                    self.log_warning(f"第 {target} 个重试后仍失败，跳过")
                elif res == 3:
                    dead_targets.add(target)
                    retry = 0
                    self.log_warning(f"第 {target} 个战斗超时，跳过")
                else:
                    retry = 0
                    refreshed_once = False
                if res == 1 and (( self.forward == True and self.count % 3 == 0 ) or (self.forward == False and (self.count) % 3 ==0)):
                    self.log_info(f"方向={'正' if self.forward else '倒'},第 {self.count} 个挑战 ,出现了勾玉结算)")
                    if res := self.wait_feature('Battle_Finish', threshold=0.7,
                                        box=self.box_of_screen(0.39,0.57,0.62,0.88),
                                        raise_if_not_found=False, time_out=5):
                        self.sleep(1)
                        self.click(res,after_sleep=1)
                    else:
                        self.log_warning("找不到Battle_Finish 222")

            else:
                empty_streak += 1
                self.log_warning(f"没找到进攻，跳过该目标（已连续 {empty_streak} 个目标无法挑战）")
                if empty_streak >= 9:
                    if not try_refresh_board():
                        self.personal_wait_refresh = True
                        break
                    continue  # 刷新成功：整盘换新，从第1个重新开始

            self.log_info(f"第 {self.count} 个挑战 总共{self.tickets} 第 {self.trigger_count} 次战斗")
            if self.count == 9:
                # 打完第9个翻面：复刻「打八留一·退四保级」两轮循环——本轮正向在 9 号位退四，
                # 翻面后下一轮正好从 9 号位（上一轮留下的位置）先开打，维持社区验证的保级节奏。
                # 方向不持久化：重启后按「破」角标分布重新判定续打方向。
                # 绕盘≠棋盘刷新，死亡标记保留至真刷新（try_refresh_board）时清除
                self.forward = (not self.forward)
                retreated = False
            self.count = self.count%9 + 1
            self.trigger_count+=1
            if self.is_sleep:
                self.log_info(f"会在第{self.next_sleep_count}次休息")
                if self.trigger_count >= self.next_sleep_count:
                    self.next_sleep_count = self.count + random.randrange(*(self.count_range))
                    a = random.randrange(*(self.time_range))
                    self.log_info(f"第 {self.count} 次战斗结束,休息{a}秒，下次休息{self.next_sleep_count}")
                    self.sleep(a)
        return True

    def ryoutoppa_battle(self):
        self.ryou_certainly_done = False  # 战斗结束（对手全部打完）时置 True；次数耗尽/挑战失败保持 False 以便下轮再查恢复
        self.count = 1
        if self.is_sleep:
            self.next_sleep_count = random.randrange(*(self.count_range))
        group_rows = {
            1: (0.40, 0.20, 0.57, 0.35),
            2: (0.67, 0.21, 0.83, 0.35),
            3: (0.40, 0.40, 0.56, 0.53),
            4: (0.67, 0.39, 0.83, 0.53),
        }
        target = 1
        # 寮突破的阵容锁是左下角木牌按钮（金色挂锁+「阵容」二字，≈0.15~0.24, 0.835~0.885）。
        # 其图标渲染与个人突破的锁模板差异大（旧模板实测匹配度仅0.22/阈值0.8，Lock_team 永远
        # 找不到才打「无法识别开锁解锁」WARN），改用寮版专用模板 RealmRaid_Ryou_Lock 检测状态：
        # 检测到闭锁图标才点按钮解锁；没检测到说明已是解锁态（如手动解锁过的首次运行），不点，
        # 避免反向把已解锁的点成上锁。第二战前用 OCR「阵容」点回上锁（解锁态图标会变，文字恒为「阵容」）
        ryou_lock_box = (0.12, 0.78, 0.30, 0.95)
        unlocked_by_us = False
        if self.config["Preset Enable"]:
            # 队伍已在阶段外用式神录预设换好，全程保持上锁直进战斗；
            # 防御首次运行手动解锁过：检测到闭锁图标=已锁；没检测到则点「阵容」锁上
            self.wait_feature('RealmRaid_Feature', threshold=0.7,
                              box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                              raise_if_not_found=False, time_out=6)
            if self.wait_feature('RealmRaid_Ryou_Lock', threshold=0.8,
                                 box=self.box_of_screen(*ryou_lock_box),
                                 raise_if_not_found=False, time_out=2):
                self.log_info("寮阵容已锁定")
            elif self.wait_click_ocr(match=re.compile(r'阵容'),
                                     box=self.box_of_screen(*ryou_lock_box),
                                     raise_if_not_found=False, time_out=2, after_sleep=0.5):
                self.log_info("寮阵容未锁定，已点击阵容按钮锁住")
        elif (self.config["Lock Team Enable"]
              and (not self.config["RealmRaid"]
                   or self.config["RyouToppa_Team"] != self.config["RealmRaid_Team"])):
            # 不走式神录预设时才在首战准备面板换寮队：先解锁（检测到闭锁才点，防反向误切）
            if self.wait_click_feature('RealmRaid_Ryou_Lock', threshold=0.8,
                                       box=self.box_of_screen(*ryou_lock_box),
                                       raise_if_not_found=False, time_out=3, after_sleep=0.5):
                unlocked_by_us = True
                self.log_info("检测到寮阵容上锁，已点击阵容按钮解锁")
            else:
                self.log_info("寮阵容未检测到闭锁图标，视为已解锁，不重复切换")

        while True:
            self.handle_coop_invite()
            if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                 box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                 raise_if_not_found=False, time_out=6):
                self.log_info("进入突破页面")
            else:
                self.log_info('找不到突破')
            res = self.find_feature("Real_Raid_Finish",
                                    box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                    threshold=0.7)
            lens = len(res)
            self.log_info(f"当前已经检测到{lens}已经击破")
            if target + lens >=9:
                self.log_info("战斗结束")
                self.ryou_certainly_done = True
                return True
            if target > 4:
                self.log_warning("四个对手全部失败")
                return False
            if unlocked_by_us and self.trigger_count == 2:
                # 解锁是我们点的，第二次战斗前点回去锁住（后续战斗直进不再等准备面板）
                if self.wait_click_ocr(match=re.compile(r'阵容'),
                                       box=self.box_of_screen(*ryou_lock_box),
                                       raise_if_not_found=False, time_out=3, after_sleep=0.5):
                    self.log_info("已点击阵容按钮重新锁住阵容")
                unlocked_by_us = False
            x, y = self._rect_random_point(group_rows[target])
            self.sleep(1)
            self.click_relative(x, y, after_sleep=0.5)
            if self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                           box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                           raise_if_not_found=False, time_out=6):
                self.log_info(f"挑战第 {target} 个")
                self.sleep(0.3)
                if datetime.now() < datetime.now().replace(hour=21, minute=0, second=0, microsecond=0) \
                        and self.ocr(match=re.compile("进攻"),
                                     box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                    self.log_info("次数耗尽结束战斗")
                    return True

            else:
                self.click_relative(x, y, after_sleep=0.5)
                if self.wait_click_ocr(match=re.compile("进攻"),
                                       time_out=6,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                    self.log_info(f"挑战第 {target} 个")
                    if datetime.now() < datetime.now().replace(hour=21, minute=0, second=0, microsecond=0) \
                            and self.ocr(match=re.compile("进攻"),
                                         box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                        self.log_info("次数耗尽结束战斗")
                        return True
                else:
                    self.log_warning("找不到进攻")
                    return False
            if self.trigger_count == 1:
                self.log_info("进入检测1")
                if self.config["Preset Enable"]:
                    # 队伍已在阶段外换好，锁定直进战斗；万一停在准备界面则点「准备」直接开战
                    if self.wait_click_ocr(match=re.compile(r'准备|挑战'),
                                           box=self.box_of_screen(0.78, 0.68, 1.0, 0.95),
                                           raise_if_not_found=False, time_out=2, after_sleep=1):
                        self.log_info("首战停在准备界面，已点击准备开战")
                        # 解锁态开战，第二战前由既有 unlocked_by_us 逻辑点「阵容」锁回
                        unlocked_by_us = True
                elif self.config["Lock Team Enable"]:
                    self.change_team_by_preset(self.config["RyouToppa_Team"])

                self.log_info("检测是否为自动")
                self.change_auto(self.green,self.GreenNum)
            else:
                self.click_green(self.green,self.GreenNum)

            res = self.Find_finish(self.BattleTime)
            if res == 1:
                self.log_info(f"第{target}个 挑战成功，继续")
                self.count += 1
                self.trigger_count += 1
                if self.is_sleep:
                    self.log_info(f"下次会在第{self.next_sleep_count}次休息")
                    if self.trigger_count >= self.next_sleep_count:
                        self.next_sleep_count = self.count + random.randrange(*(self.count_range))
                        a = random.randrange(*(self.time_range))
                        self.log_info(f"第 {self.count} 次战斗结束,休息{a}秒，下次休息{self.next_sleep_count}")
                        self.sleep(a)
            elif res == 2:
                self.log_warning(f"第{target}个 挑战失败，换下一个")
                target += 1
                self.trigger_count += 1
            elif res == 3:
                self.log_warning(f"第{target}个 挑战超时，换下一个")
                target += 1
                self.trigger_count += 1