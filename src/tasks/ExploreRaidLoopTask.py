import re
import time

from src.tasks.ExplorationTask import ExplorationTask
from src.tasks.RealmRaidTask import RealmRaidTask


class ExploreRaidLoopTask(ExplorationTask, RealmRaidTask):
    """困难28突破循环：困28（单人）与个人突破按突破券存量自动交替的长时循环任务。

    循环体（按用户描述）：
      1. 进困28章节详情页，OCR 右上角突破券「x/30」；
      2. 票 >= 「Tickets」(默认27) → 关加成进个人突破，打到票尽（或时间余量上限）；
      3. 票不足 → 探索大地图开加成，单人打一圈困28，圈末关加成回主页；
      4. 回到 1，直到「Loop Minutes」到点，当前阶段打完收尾退出。
    替代原来「探索/突破两个任务按时间错峰调度」的用法，一个任务按需自动交替。

    实现说明（避免屎山）：探索侧（Exploration_page/Alone_battle/共享寻怪宝箱流程）与
    突破侧（RealmRaid_page/realmraid_battle 含 v14 战败重试/刷新冷却/打八留一保级全套）
    逻辑全部复用两个既有任务的成品方法，本类只写编排与决策，不复制任何流程细节。
    两个父类均为协作式 super 链（→BuffBattleTask→BaseBattleTask→…），C3 MRO 顺利合并，
    配置项与描述自动并集；本 __init__ 在链条跑完后覆盖循环专属默认值。

    加成（Buff Enable）按圈生效：探索大地图开、圈末 close_buff_after_task 关
    （加成牌是限时剩余时间制，突破不吃经验加成，挂着会白烧时长）。
    突破券计数在困28详情页右上角「x/30」直读（实测 OCR 置信度 100）。
    """

    # 每场突破战斗预估耗时（秒）：剩余时间不足 25 分钟时按它换算本轮最多打几场
    RAID_FIGHT_SECONDS = 45
    # 剩余时间低于该秒数不再开启新阶段（当前阶段打完自然收尾）
    MIN_PHASE_MARGIN = 300

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-困28突破循环"
        self.default_config.update({
            "Loop Minutes": 60,
            "Tickets": 27,  # 覆盖 RealmRaidTask 默认 1：接近满票才进突破循环
            "UserStatus": "单人",
        })
        self.config_description.update({
            "Loop Minutes": "循环总时长（分钟）：到点后当前阶段打完即收尾，一个任务替代两个任务的错峰调度",
            "Tickets": "突破券达到该张数才进突破循环（困28详情页右上角 x/30），否则刷一圈困28回票",
            "UserStatus": "（循环任务固定单人刷困28，忽略此开关）",
            "AttackNumber": "（循环任务忽略此项：打多少由突破券存量与 Loop Minutes 决定）",
            "Preset Team": "困28预设队伍：\"组,阵容\"（如 1,1）；留空则按 Team Name 名字搜索",
            "RealmRaid_Team": "突破预设队伍：留空则按 Team Name 名字搜索（如 挖土）",
            "RyouToppa": "（循环任务暂只做个人突破，此开关忽略）",
        })

    # ---------- 编排 ----------

    def run(self):
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()  # 兜底：任何退出路径不带加成（异常/手动停止同理）

    def _run_impl(self):
        self.in_home_and_back()
        self._last_preset = None  # 最近一次成功换上的预设（跨阶段去重，式神录换队一次 ~15-20s）
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 60)) * 60
        raid_paused_on_cooldown = False  # 盘面打空且刷新冷却中（票没花完）：先刷困28消磨 5 分钟冷却
        unknown_reads = 0  # 章节页票数连读失败计数：连续 2 次失败改走突破页票数门槛兜底（门槛代决策后清零）
        refused_streak = 0  # 突破入场门槛连续拒绝计数：≥2 强制刷一圈困28回票破环（章节页 OCR 偏高时会发生）
        failures = 0
        cycles = 0
        while time.time() < deadline:
            cycles += 1
            remain = deadline - time.time()
            if remain < self.MIN_PHASE_MARGIN:
                self.log_info(f"剩余时间不足 5 分钟，循环收尾（共 {cycles} 轮）")
                break
            if raid_paused_on_cooldown:
                raid_paused_on_cooldown = False
                phase = 'explore'
            elif refused_streak >= 2:
                self.log_warning("突破入场门槛连续拒绝（真实票数低于门槛），强制先刷一圈困28回票")
                refused_streak = 0
                phase = 'explore'
            else:
                tickets = self._read_tickets_on_chapter_page()
                if tickets is None:
                    unknown_reads += 1
                    # 连续读不到票数才去突破页兜底（realmraid_battle 自带票数门槛），否则先刷图
                    phase = 'raid' if unknown_reads >= 2 else 'explore'
                    if phase == 'raid':
                        self.log_warning("章节页连读票数失败，改走突破页票数门槛兜底")
                else:
                    unknown_reads = 0
                    threshold = int(self.config["Tickets"] or 27)
                    self.log_info(f"突破券 {tickets}/30，门槛 {threshold}")
                    phase = 'raid' if tickets >= threshold else 'explore'
            if phase == 'raid':
                res = self._raid_phase(remain)
                unknown_reads = 0  # 门槛已代为决策，重新计数（v44：防永久 raid 模式死循环）
                if res == 'cooldown':
                    raid_paused_on_cooldown = True
                    failures = 0
                elif res == 'refused':
                    # 门槛拒绝是健康决策不计失败；靠 refused_streak 强制刷图破环
                    refused_streak += 1
                elif res == 'error':
                    failures += 1
                else:  # fought
                    failures = 0
            else:
                if self._explore_phase():
                    failures = 0
                    refused_streak = 0  # 刷完一圈票数只增，之前的偏高读数已无意义
                else:
                    failures += 1
                    self.log_warning(f"困28一圈未完成（连续失败 {failures} 次）")
            if failures >= 3:
                self.log_warning("连续失败 3 次，结束循环任务")
                return False
        return True

    # ---------- 决策 ----------

    def _read_tickets_on_chapter_page(self):
        """进困28详情页读右上角突破券「x/30」。返回票数 / None（读不到）。
        决策导航不加 buff（open_buff 的底栏守卫只在探索大地图成立，加成由 _explore_phase 按圈开关）；
        读完结 Back_Home——两个阶段都从主页出发。"""
        if not self.Exploration_page(open_buff=False):
            self.log_warning("进困28详情页失败")
            return None
        hit = self.wait_ocr(match=re.compile(r'\d{1,2}\s*/\s*30'),
                            box=self.box_of_screen(0.69, 0.0, 0.82, 0.08),
                            threshold=0.7, raise_if_not_found=False, time_out=2)
        tickets = None
        if hit:
            m = re.search(r'(\d{1,2})\s*/\s*30', hit[0].name)
            if m:
                tickets = int(m.group(1))
        self.Back_Home()
        return tickets

    # ---------- 阶段 ----------

    def _explore_phase(self):
        """一圈困28（单人）：主页 → 探索大地图开加成 → 章节打一圈 → 圈末关加成回主页。
        全程复用 ExplorationTask 的 v32-v42 成品流程（导航/寻怪/宝箱/退出），此处只做编排。"""
        self._switch_preset(self._resolve_preset(self.config["Preset Team"]))
        if not self.Exploration_page():
            self.log_warning("Exploration_page 失败")
            return False
        if not self.Alone_battle(laps=1):
            self.log_warning("Alone_battle 未完成一圈")
            return False
        self.close_buff_after_task()  # 用户要求圈末关加成
        return True

    def _raid_phase(self, remain_s):
        """一次个人突破会话：票尽 / 时间上限 / 盘面冷却，三者先到为止。
        返回 'fought'=正常打完（含被时间上限截断）；
        'cooldown'=盘面打空且刷新冷却中（票没花完，主循环先去刷困28）；
        'refused'=入场票数门槛拒绝（realmraid_battle 唯一 False 出口=tickets<Tickets，
        属健康决策非失败：不计失败，连续拒绝由主循环 refused_streak 强制刷图破环）；
        'error'=进不了突破页。"""
        self._switch_preset(self._resolve_preset(self.config["RealmRaid_Team"]))
        # 防御残留加成（正常流程困28圈末已关）：突破不吃经验加成，限时牌挂着白烧
        self.close_buff_after_task()
        cap = None
        if remain_s < 25 * 60:
            cap = max(1, int(remain_s // self.RAID_FIGHT_SECONDS))
            self.log_info(f"时间余量 {remain_s:.0f} 秒，本轮突破最多打 {cap} 场")
        # flag 生命周期见 RealmRaidTask.run 注释；循环任务不等刷新冷却（回困28消磨），
        # 故 ryou_may_have_work 恒 False，冷却中断经 personal_wait_refresh 转成 'cooldown' 返回
        self.personal_wait_refresh = False
        self.ryou_may_have_work = False
        self.ryou_certainly_done = False
        self.ryou_detoured = False
        if not self.RealmRaid_page():
            self.log_warning("找不到结界页面")
            return 'error'
        ok = self.realmraid_battle(max_attacks=cap)
        paused = self.personal_wait_refresh
        self.personal_wait_refresh = False
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                raise_if_not_found=False)
        self.Back_Home()
        self.sleep(1)
        if not ok:
            return 'refused'
        return 'cooldown' if paused else 'fought'

    # ---------- 公共 ----------

    def _switch_preset(self, preset):
        """跨阶段换队去重：同一预设不重复进式神录。"""
        if not self.config["Preset Enable"] or preset is None:
            return
        if preset != self._last_preset and self.switch_preset_team(preset):
            self._last_preset = preset
