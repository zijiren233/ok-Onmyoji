import re
import time

from src.tasks.ExplorationTask import ExplorationTask
from src.tasks.RealmRaidTask import RealmRaidTask


class ExploreRaidLoopTask(ExplorationTask, RealmRaidTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
困28（单人探索）与个人+寮突破按突破券存量自动交替的长时循环任务——一条龙挂机：票不足时
开加成连续刷困28攒票，票满 27 自动转突破（个人+寮交替），打完回困28，直到循环总时长到点。
## 语义
- **不是**「打一圈→关加成→回主页再决策」：票不足时开加成**连续**打圈，圈边界顺路读票，
  满 27 才关加成转突破；**突破段必须含寮突破**。
- **加成主页化**：每段探索开始前正处圈次轮换回庭院时机，直接在主页点「加成」灯笼提前
  开加成，再进探索连续打圈（圈间不重复开关）；票满转突破前自动关闭。
- 圈边界读票在困28详情页（右上角 x/30 只有详情页可读，大地图读不到）。
- 探索/突破连续失败各自计数 3 次中止+推送；每日次数上限（探索/突破）→ 干净收尾不算失败。
- 队伍由游戏内「自动轮换」管理：「自动轮换」配置开启（默认）时任务只确保轮换开关已打开
  （首圈白度检测），探索段不做预设换队；选「关」则跳过轮换检测（不会主动关闭轮换）。
- **突破段的个人/寮细节见「日常-战斗-个人、寮突破」任务的流程页**；《寮突破优先》（默认关）
  让突破段每轮先打寮再打个人，先把恢复慢的寮进攻次数用掉。"""
    FLOW_CHART = [
        ("start", "启动：战斗-困28突破循环（总窗 = 循环总时长）"),
        ("note", "语义：票不足开加成连续打圈、圈边界顺路读票，满 27 才关加成转突破；突破段必须含寮"),
        ("loop", "循环轮（直到总窗到点；余量 < 5 分钟收尾）", [
            ("step", "轮边界：作息检查（夜间休息窗/每日活跃上限）→ 归主页 → idle_humanize 摸鱼"),
            ("step", "① 探索阶段：主页开加成（庭院「加成」灯笼）→ 进探索大地图 → Alone_battle 连打困28（真圈数）",
             "圈边界在详情页读票：票满='full' / 时间将尽='time' / 圈数轮换兜底收圈"),
            ("dec", "探索阶段成功?", [
                ("失败", [
                    ("dec", "今日探索次数已达上限?", [
                        ("是", [
                            ("end", "干净收尾 return True（明日恢复，不算失败）"),
                        ]),
                        ("否", [
                            ("step", "连续失败 +1；≥3 → 通知+留证并中止任务"),
                        ]),
                    ]),
                ]),
                ("成功", [
                    ("step", "探索失败计数清零"),
                ]),
            ]),
            ("dec", "停圈原因 = 票满（'full'）?", [
                ("否", [
                    ("step", "跳过突破继续刷困28回票（圈数轮换收圈票未必满）；'time' → 循环自然收尾"),
                ]),
                ("是", [
                    ("step", "② 过渡：此刻在主页且加成已关 → idle_humanize 摸鱼"),
                    ("step", "③ 突破阶段：个人↔寮交替（细节见「个人、寮突破」任务流程页）"),
                    ("dec", "突破阶段结果?", [
                        ("每日上限（'capped'）", [
                            ("end", "突破今日上限 → 整个循环干净收尾"),
                        ]),
                        ("异常（'error'）", [
                            ("step", "连续 error +1；≥3 → 通知+留证并中止任务"),
                        ]),
                        ("正常结束", [
                            ("step", "盘面打空+刷新冷却 → 强制先刷一圈困28消磨冷却"),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("end", "收尾：关加成（自动去重只关一次）→ 当日活跃累计 → 循环小结推送"),
    ]

    # 循环任务由票满/总时长/每日活跃上限控制退出，不启用次数驱动的挑战时限配置
    COUNT_DRIVEN = False
    # 每场突破战斗预估耗时（秒）：剩余时间不足 25 分钟时按它换算个人突破本轮最多打几场
    RAID_FIGHT_SECONDS = 45
    # 剩余时间低于该秒数不再开启新阶段（当前阶段打完自然收尾）
    MIN_PHASE_MARGIN = 300
    # 探索连打单阶段真圈数上限：用于定期回庭院轮换触发主页摸鱼，并作为票数 HUD 读不到时的兜底
    EXPLORE_MAX_LAPS = 12
    # 加成可能处于开启状态的标记：用于突破入口按需防御性关闭加成，避免重复往返加成面板。
    # 运行入口与探索开加成前置 True，close_buff_after_task 成功关闭后置 False。
    _buffs_may_be_on = False
    # 突破「盘面打空且刷新冷却中」待消磨标记：_raid_phase 返回 'cooldown' 时置位，
    # 下一探索阶段的首个圈边界由 _explore_stop_check 消费——先打满一圈困28消磨冷却，暂不读票收圈
    _raid_cooldown_pending = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-困28突破循环"
        self.config_type.update({
            "Loop Minutes": {"min": 1, "max": 1440},
            "Tickets": {"min": 0, "max": 30},   # 突破券上限 30，超过永不满足转突破条件
        })
        self.default_config.update({
            "Loop Minutes": 60,
            "Tickets": 27,  # 覆盖默认门槛：接近满票再转突破
            "RyouToppa": True,  # 突破阶段默认包含寮突破
            "Ryou First": False,  # 突破段先打寮再打个人（寮进攻次数恢复慢，先用掉）
            # 宏观作息配置（默认关闭：夜间休息窗与每日活跃上限）
            "Rest Window": "",
            "Daily Active Hours": 0,
            "Long Rest Minutes": 120,
            "Summary Notify": True,  # 循环结束推送运行小结
            # 继承自探索任务的键，按本任务语义重新归属声明（探索段首圈确保轮换开关已打开）
            "Auto Rotation": "开",
        })
        self.config_type.update({"Daily Active Hours": {"min": 0, "max": 24}, "Long Rest Minutes": {"min": 0, "max": 1440}})
        self.config_description.update({
            "Auto Rotation": "游戏内「自动轮换」开关（困28探索队伍轮换由游戏管理）：开启时任务在探索段首圈确保"
                             "该开关已打开（左下角白度检测，需先在游戏里设置好轮换队伍）；"
                             "选「关」则完全跳过轮换检测点击（不会主动关闭轮换）",
        })
        # 循环任务固定单人连打：隐藏继承自探索任务的多人配置项（humanize_allowed 读不到 UserStatus
        # 时按「单人」缺省，与固定单人语义一致；Friend 1 / FindMode 仅队长邀请流程读取，循环内不触达）
        self._drop_config_keys("UserStatus", "Friend 1", "FindMode", "AttackNumber")
        # 探索继承链已裁掉预设换队（困28不换队）；突破段仍要在突破页「队伍预设」面板按名字换队，按突破语义重新声明
        self.default_config.update({"Preset Enable": False, "Team Name": "", "Group Name": ""})
        self.config_description.update({
            "Loop Minutes": "循环总时长（分钟）：到点后当前阶段打完即收尾",
            "Tickets": "突破券达到该张数才停探索进突破（困28详情页右上角 x/30），否则一直刷困28回票",
            "RyouToppa": "突破段包含寮突破（默认开）：个人票尽后若寮有次数会继续打",
            "Ryou First": "寮突破优先：突破段每轮先打寮突破再打个人突破（默认关=先个人），"
                          "先把恢复慢的寮进攻次数用掉；只改先后顺序，冷却转寮等机制不变",
            "Preset Enable": "突破页换队总开关：开启后进突破页按分组名/队伍名在右下角「队伍预设」面板选队"
                             "（探索困28不换队，队伍由游戏内「自动轮换」管理）",
            "Team Name": "突破队伍预设名字（开启预设换队时在突破页右下角「队伍预设」面板选队并出战；留空跳过换队，按当前阵容战斗）",
            "Group Name": "突破队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Rest Window": "夜间休息窗（默认空=不用）：如 2:00-8:00，处在这个时段内不开新的一轮，原地等到时段结束（可随时停止）",
            "Daily Active Hours": "每日活跃上限（小时，默认 0=不限）：当天累计运行时长达标后长休息一次，再重新累计",
            "Long Rest Minutes": "达到每日活跃上限后的长休息时长（分钟）",
            "Summary Notify": "循环结束时把运行小结（用时/战绩/休息/超时）推送一条到通知渠道（1 推送 0 只记日志）；"
                              "循环因连续失败中止时无论此项如何都会推送",
        })

    # ---------- 编排 ----------

    def run(self):
        # 界面启动直接走 run()，在入口重置摸鱼与休息时钟
        self._humanize_reset()
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()  # 兜底确保退出时不残留加成（已关闭时仅补回主页）
            if not getattr(self, '_in_run_safe', False):
                # 非调度器入口运行时自行计入当日活跃时长，避免与 run_safe 重复累计
                self._record_active(time.time() - t0)
            _sn = self.config.get("Summary Notify", True)
            self.log_summary(t0, "循环小结", notify=_sn if isinstance(_sn, bool) else str(_sn).strip().lower() in ("1", "true"))

    def _run_impl(self):
        self.in_home_and_back()
        self._raid_page_teams = None  # 记录本次运行各突破页已应用的预设，None 表示首次进页需换队
        self._buffs_may_be_on = True  # 运行起点加成状态未知，首个突破入口据此防御性关闭
        self._buff_early_done = False  # 实例跨轮复用，清掉上次运行的「加成已提前开启」标记
        self._raid_cooldown_pending = False  # 实例跨轮复用，清掉上次运行可能残留的冷却消磨标记
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 60)) * 60
        # 探索与突破的连续失败分开计数，各自连续 3 次中止任务，仅由对应阶段成功清零
        explore_fails = raid_fails = 0
        cycles = 0
        while time.time() < deadline:
            cycles += 1
            # 轮边界作息检查：处于夜间休息窗或达到每日活跃上限时原地等待
            self.humanize_schedule_pause()
            self.remember_frame()  # 轮边界留证一帧
            remain = deadline - time.time()
            if remain < self.MIN_PHASE_MARGIN:
                self.log_info(f"剩余时间不足 5 分钟，循环收尾（共 {cycles} 轮）")
                break

            # 轮边界先归主页再执行主页摸鱼（避免上一轮突破异常路径停留在非主页）
            if not self._home_visible():
                self.Back_Home()
            self.idle_humanize()
            remain = deadline - time.time()  # 摸鱼结束后重新计算剩余时间
            if remain < self.MIN_PHASE_MARGIN:
                # 摸鱼后余量不足阈值时直接收尾，不再开启新阶段
                self.log_info(f"摸鱼后余量不足 5 分钟，循环收尾（共 {cycles} 轮）")
                break

            # 1) 探索连打阶段：首圈边界在详情页读票，满票直接收圈转突破，票不足则连续刷圈
            if self._stamina_recent():
                # 体力耗尽：探索段刷不动了，整轮循环收尾（等待自然恢复后由调度再跑；
                # 不设干净收工之外的语义，防「圈数轮换收圈」判定造成空相位快速循环）
                self._stamina_quit("探索突破循环")
                break
            if not self._explore_phase(deadline):
                # 探索命中每日次数上限时按正常收尾处理
                if self._daily_capped('探索'):
                    self.log_info("探索今日次数已达上限，循环任务结束（明天恢复后再跑）")
                    return True
                explore_fails += 1
                self.log_warning(f"探索连打未完成（连续失败 {explore_fails} 次）")
                if explore_fails >= 3:
                    # 连续失败达上限，发通知并导出留证
                    self.log_warning("连续失败 3 次，结束循环任务", notify=True, screenshot=True)
                    self.dump_evidence("循环中止-探索连续失败")
                    return False
                continue
            explore_fails = 0

            # 2) 突破阶段：仅在确认「票满」停圈时进入；圈数轮换收圈跳过突破，时间将尽交由顶部余量检查收尾
            if self._explore_stop_reason != 'full':
                if self._explore_stop_reason != 'time':
                    self.log_info("探索连打未确认票满（圈数轮换收圈），跳过突破继续刷困28回票")
                continue
            remain = deadline - time.time()
            if remain < self.MIN_PHASE_MARGIN:
                self.log_info(f"探索连打用完时间，循环收尾（共 {cycles} 轮）")
                break
            # 突破已达每日上限时不再继续循环，直接正常收尾
            if self._daily_capped('突破'):
                self.log_info("突破今日次数已达上限，循环任务结束（明天恢复后再跑）")
                return True
            # 探索转突破过渡：此刻位于主页且加成已关，执行一次主页摸鱼
            self.idle_humanize()
            res, raid_fails = self._raid_checked(deadline - time.time(), raid_fails)
            if res == 'capped':
                # 突破当场命中每日上限，立即正常收尾
                self.log_info("突破今日次数已达上限，循环任务结束（明天恢复后再跑）")
                return True
            if res:
                return False
        return True

    def _raid_checked(self, remain_s, raid_fails):
        """调度一次突破段并维护连续 error 计数。返回 (应否中止循环/'capped', 新计数)。"""
        res = self._raid_phase(remain_s)
        if res == 'capped':
            return 'capped', raid_fails
        if res == 'error':
            raid_fails += 1
            self.log_warning(f"突破阶段异常（连续 {raid_fails} 次）")
            if raid_fails >= 3:
                self.log_warning("突破阶段连续异常 3 次，结束循环任务", notify=True, screenshot=True)
                self.dump_evidence("循环中止-突破连续异常")
                return True, raid_fails
        else:
            raid_fails = 0
        return False, raid_fails

    # ---------- 探索连打 ----------

    def _explore_phase(self, deadline):
        """探索连打阶段：归主页 → 于主页提前开加成（buff 主页化）→ 进探索大地图连续打困28
        （圈间不关加成），由圈边界 stop_when 在详情页读票并在票满（'full'）或时间将尽
        （'time'）时停止，阶段结束通过 finally 关闭加成。

        返回 True 表示阶段正常结束（含首圈即票满的 0 圈情况），False 表示导航或战斗异常。
        """
        # 先确保位于主页，避免上一阶段异常停留在非主页导致探索入口导航失败
        if not self._home_visible():
            self.Back_Home()
        self._explore_stop_reason = None
        # 开加成前置位标记，由 finally 统一关闭限时加成
        self._buffs_may_be_on = True
        # buff 主页化：此刻正处圈次轮换回庭院时机（轮边界/上一阶段 finally 关加成后均已归主页），
        # 直接在主页点「加成」灯笼提前开加成，再进探索大地图连打——不再走旧「进图后开加成」；
        # 上一段加成已在 finally 关闭，复位提前开启标记后重新开启（已开启行会被 open_buff 复核跳过）
        self._buff_early_done = False
        self._open_buff_early()
        try:
            if not self.Exploration_page(hard=False):
                self.log_warning("Exploration_page 失败")
                return False
            # 点击「困难」仅选中左栏难度页签，画面仍停留在章节详情页，后续由 Alone_battle 点击「探索」进场景
            if not self.select_hard_mode():
                self.log_warning("选中困难难度失败")
                return False
            if not self.Alone_battle(laps=self.EXPLORE_MAX_LAPS,
                                     stop_when=lambda: self._explore_stop_check(deadline)):
                self.log_warning("Alone_battle 未正常结束")
                return False
        finally:
            # 阶段末统一关闭限时加成，由 close_buff_after_task 内部维护 _buffs_may_be_on 状态
            self.close_buff_after_task()
        return True

    def _explore_stop_check(self, deadline):
        """Alone_battle 圈边界停止条件（此刻应在困28详情页/落地页，右上角票数 HUD 可见）：
        时间将尽或票≥Tickets → True 停止连打（同时在 _explore_stop_reason 记录停止原因，
        供主循环门控是否进突破段）；票数读不到 → False 继续打（EXPLORE_MAX_LAPS 圈数兜底）。
        突破段以「盘面打空+刷新冷却」收尾后（_raid_cooldown_pending 置位），首个圈边界
        先打满一圈困28消磨冷却，暂不读票，避免票满时在 5 分钟冷却内反复开关加成空转。"""
        if self._raid_cooldown_pending:
            self._raid_cooldown_pending = False
            self.log_info("个人突破刷新冷却中，先打满一圈困28消磨冷却")
            return False
        if time.time() >= deadline - self.MIN_PHASE_MARGIN:
            self.log_info("探索连打时间将尽，本阶段收圈")
            self._explore_stop_reason = 'time'
            return True
        tickets = self._tickets_ocr_now()
        if tickets is None:
            return False
        threshold = int(self._num_config("Tickets", 27))
        self.log_info(f"圈边界读票：突破券 {tickets}/30，门槛 {threshold}")
        if tickets >= threshold:
            self._explore_stop_reason = 'full'
            return True
        return False

    # ---------- 突破 ----------

    def _raid_phase(self, remain_s):
        """突破阶段：按 _buffs_may_be_on 按需关闭加成 → 复用 _raid_alternation 执行个人与寮突破交替。

        返回 'done'（正常结束）、'cooldown'（盘面打空且刷新冷却中）、'capped'（突破今日上限）或
        'error'（进入结界失败）。
        """
        if self._buffs_may_be_on:
            # 仅在加成可能开启时执行防御性关闭，状态记账由 close_buff_after_task 内部维护
            self.close_buff_after_task()
        cap = None
        if remain_s < 25 * 60:
            cap = max(1, int(remain_s // self.RAID_FIGHT_SECONDS))
            self.log_info(f"时间余量 {remain_s:.0f} 秒，本轮个人突破最多打 {cap} 场")
        # 突破交替标志位初始化（开启 RyouToppa 时个人刷新冷却期间自动转打寮突破）
        self.personal_wait_refresh = False
        self.ryou_may_have_work = bool(self.config["RyouToppa"])
        self.ryou_certainly_done = False
        self.ryou_detoured = False
        # 突破页阵容独立于式神录，首次进页时 _raid_page_teams 为 None 将触发换队
        ok = self._raid_alternation(max_attacks=cap)
        paused = self.personal_wait_refresh
        self.personal_wait_refresh = False
        if self._daily_capped('突破'):
            # 段内命中突破每日上限：让 _raid_checked/_run_impl 的 'capped' 分支生效干净收尾，
            # 不再继续空转刷困28攒票
            return 'capped'
        if not ok:
            return 'error'
        if paused:
            # 盘面打空且刷新冷却中：置位待消磨标记，下一探索阶段先打满一圈困28消磨冷却再读票
            self._raid_cooldown_pending = True
            return 'cooldown'
        return 'done'

    # ---------- 决策/公共 ----------

    def _read_tickets_on_chapter_page(self):
        """仅供验证任务使用：进入困28详情页（不涉及加成），读取右上角突破券「x/30」后返回主页。

        保持在详情页（hard=False）以确保票数 HUD 可见。返回票数整数，导航或读取失败返回 None。
        """
        if not self.Exploration_page(hard=False):
            self.log_warning("进困28详情页失败")
            return None
        tickets = self._tickets_ocr_now()
        self.Back_Home()
        return tickets

    def _tickets_ocr_now(self):
        """当前画面右上角突破券「x/30」直读（困28详情页/圈边界落地页 HUD 常驻）。
        读不到返回 None。"""
        hit = self.wait_ocr(match=re.compile(r'\d{1,2}\s*/\s*30'),
                            box=self.box_of_screen(0.69, 0.0, 0.82, 0.08),
                            threshold=0.7, raise_if_not_found=False, time_out=1.5)
        if not hit:
            return None
        m = re.search(r'(\d{1,2})\s*/\s*30', hit[0].name)
        return int(m.group(1)) if m else None
