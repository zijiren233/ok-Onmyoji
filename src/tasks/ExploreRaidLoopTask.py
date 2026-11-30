import re
import time

from src.tasks.ExplorationTask import ExplorationTask
from src.tasks.RealmRaidTask import RealmRaidTask


class ExploreRaidLoopTask(ExplorationTask, RealmRaidTask):
    """困难28突破循环：困28（单人）与个人+寮突破按突破券存量自动交替的长时循环任务。

    循环体（按用户语义，v45 修正）：
      ① 开局换队 → 探索大地图开加成 → 进困28详情页 OCR 右上角突破券「x/30」：票 ≥ Tickets(默认27)
        → 直接进突破（刚开的几秒加成牌由突破段开头的防御关加成关掉）；票不足 → 已在详情页直接进入 ②。
        v60v 重排：旧流程读完票先回主页再原路重进一遍，实测白费 ~15 秒。
      ② 探索连打：探索大地图开加成 → 连续打困28圈（不逐圈关加成）；每圈结束回到
        详情页/落地页时顺路 OCR 票数（Alone_battle 的 stop_when 圈边界钩子），
        票 ≥ Tickets('full') 或时间将尽('time')即停。圈数另有 EXPLORE_MAX_LAPS 兜底上限。
      ③ 关加成 → 个人+寮突破交替（RealmRaidTask._raid_alternation 整段复用）打到票尽/
        盘面冷却；个人刷新冷却时转打寮突破消耗等待（ryou_may_have_work）。
        v47 门控：仅确认「票满」停圈才进突破——圈数轮换/票读不到而收圈时跳过，
        防个人被门槛拒收还白烧寮突破次数；'time' 由循环顶部余量检查自然收尾。
      ④ 回到 ②，直到「Loop Minutes」到点，当前阶段打完收尾退出。
    替代原来「探索/突破两个任务按时间错峰调度」的用法，一个任务按需自动交替。

    实现说明（避免屎山）：探索侧（Exploration_page/Alone_battle/共享寻怪宝箱流程）与
    突破侧（_raid_alternation：个人 v14 战败重试/刷新冷却/打八留一保级 + 寮全套）逻辑
    全部复用两个既有任务的成品方法，本类只写编排与决策，不复制任何流程细节。
    两个父类均为协作式 super 链（→BuffBattleTask→BaseBattleTask→…），C3 MRO 顺利合并，
    配置项与描述自动并集；本 __init__ 在链条跑完后覆盖循环专属默认值。

    加成（Buff Enable）按探索连打阶段生效：进探索大地图开、阶段末关（票满停圈后）；
    突破不吃经验加成且加成牌是限时剩余时间制，挂着白烧时长。

    伪装人类（v48 时间制 / v49 双时钟）：Humanize 配置控制每隔 10~25 分钟一次人类行为，与战斗
    快慢无关——主页摸鱼（开聊天围观/庭院闲逛/瞄式神录/发呆）与战斗间隙短休 20~60 秒各用
    独立时钟；主页时机 = 循环轮边界 + 探索→突破过渡（每 ~26 分钟的章节轮换也回到这里）。
    按场数的 RandomSleep 在本任务线已废弃。
    """

    # v60t：循环任务不接「挑战时限」（已有票满停圈/时间将尽/每日活跃上限三重停止条件）——
    # 显式置 False 覆盖 MRO（两个父类一个是次数驱动），BaseBattleTask 会移除该无效选项
    COUNT_DRIVEN = False
    # 每场突破战斗预估耗时（秒）：剩余时间不足 25 分钟时按它换算个人突破本轮最多打几场
    RAID_FIGHT_SECONDS = 45
    # 剩余时间低于该秒数不再开启新阶段（当前阶段打完自然收尾）
    MIN_PHASE_MARGIN = 300
    # 探索连打单阶段圈数上限（v47 起是真圈数）。双重身份（v49 明确）：
    #   ① 刻意的「章节轮换」：实测一圈 ~2.2 分钟，12 圈 ≈ 26 分钟后关加成回庭院一段再回来
    #      （每 ~26 分钟一次的主页时机，摸鱼时钟才有机会触发；加成牌只是开关，不额外耗时）
    #   ② 票数 HUD 长期读不到时的兜底（此时同样回主页重新导航）
    EXPLORE_MAX_LAPS = 12

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-困28突破循环"
        self.default_config.update({
            "Loop Minutes": 60,
            "Tickets": 27,  # 覆盖 RealmRaidTask 默认 1：接近满票才进突破循环
            "RyouToppa": True,  # 覆盖 RealmRaidTask 默认 False：突破段包含寮突破（用户要求）
            "UserStatus": "单人",
            # v57 宏观作息（默认关闭；借鉴同类项目 OAS 的夜间休息窗 + 每日活跃上限）
            "Rest Window": "",
            "Daily Active Hours": "0",
            "Long Rest Minutes": "120",
            "Summary Notify": "1",  # v60：循环结束推送运行小结
        })
        # v55: 探索阶段换队去重记录。此前只在 _run_impl 里初始化——验证任务直接调 _explore_phase 时
        # Preset Enable 开着会 AttributeError（_switch_preset 读它）
        self._last_preset = None
        self.config_description.update({
            "Loop Minutes": "循环总时长（分钟）：到点后当前阶段打完即收尾，一个任务替代两个任务的错峰调度",
            "Tickets": "突破券达到该张数才停探索进突破（困28详情页右上角 x/30），否则一直刷困28回票",
            "RyouToppa": "突破段包含寮突破（默认开）：个人票尽后若寮有次数会继续打",
            "RyouToppa_Team": "寮突破队伍：留空，按 Team Name 的名字在寮突破页右下角「队伍预设」里选（按编号暂不支持）",
            "RealmRaid_Team": "个人突破队伍：留空，按 Team Name 的名字在个人突破页右下角「队伍预设」里选（如 挖土；按编号暂不支持）",
            "Preset Team": "困28预设队伍：\"组,阵容\"（如 1,1）；留空则按 Team Name 名字搜索",
            "UserStatus": "（循环任务固定单人刷困28，忽略此开关）",
            "AttackNumber": "（循环任务忽略此项：打多少由突破券存量与 Loop Minutes 决定）",
            "Rest Window": "夜间休息窗（默认空=不用）：如 2:00-8:00，处在这个时段内不开新的一轮，原地等到时段结束（可随时停止）",
            "Daily Active Hours": "每日活跃上限（小时，默认 0=不限）：当天累计运行时长达标后长休息一次，再重新累计",
            "Long Rest Minutes": "达到每日活跃上限后的长休息时长（分钟）",
            "Summary Notify": "循环结束时把运行小结（用时/战绩/休息/超时）推送一条到通知渠道（1 推送 0 只记日志）；"
                              "循环因连续失败中止时无论此项如何都会推送",
        })

    # ---------- 编排 ----------

    def run(self):
        # v55: 摸鱼/休息时钟在 run 入口重置。界面点「启动」走框架 TaskExecutor.execute → task.run()，
        # 根本不经过 run_safe（那只是三个调度器的入口）——v49 把重置放在 run_safe 里，界面启动这条
        # 主路径上从未生效：任务实例被复用，上一轮的到期时间早已过去，一开局就摸鱼、第一圈末就休息
        self._humanize_reset()
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()  # 兜底：任何退出路径不带加成（异常/手动停止同理）
            self._record_active(time.time() - t0)   # v57: 记入当日活跃累计（供「每日活跃上限」使用）
            # v60 运行小结：长循环无人值守，结束时往手机上推一条（用时/战绩/休息/超时）
            self.log_summary(t0, "循环小结", notify=str(self.config.get("Summary Notify", "1")) == "1")

    def _run_impl(self):
        self.in_home_and_back()
        self._last_preset = None  # 最近经式神录换上的预设（只用于探索阶段换队去重；与突破页的锁定阵容无关）
        self._raid_page_teams = None  # v58: 本次运行在各突破页应用过的预设；新一轮运行阵容未知 → 首次进页必换
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 60)) * 60
        # v49: 探索/突破两类失败分开计「连续」次数。此前共用一个计数且探索阶段一成功就清零——
        # 票满时探索阶段 0 圈即停也算「成功」，于是突破每次 error 计数都被清掉，3 次保护永不触发：
        # 突破入口持续失败时会以每 ~0.6 分钟一轮的节奏空转狂点导航直到 Loop Minutes 到点
        # （仿真 F 场景：55 分钟 93 轮）。现在突破连续 error 3 次即中止，只由突破成功清零。
        explore_fails = raid_fails = 0
        first_cycle = True
        cycles = 0
        while time.time() < deadline:
            cycles += 1
            # v57 宏观作息（默认关闭）：处在夜间休息窗 / 当日活跃已满时在轮边界原地休息。
            # 只在轮边界检查——正在进行的阶段照常打完收尾；休息期间 Loop Minutes 仍在流逝，醒来后自然收尾
            self.humanize_schedule_pause()
            self.remember_frame()  # v60 留证：循环边界留一帧，中止时有现场可看
            remain = deadline - time.time()
            if remain < self.MIN_PHASE_MARGIN:
                self.log_info(f"剩余时间不足 5 分钟，循环收尾（共 {cycles} 轮）")
                break

            # 轮边界：先确保在主页（上一轮突破 error 路径不回主页），再按摸鱼时钟摸鱼。
            # 不在主页时 idle_humanize 会保留额度，但那样日志每轮重复一条，不如先归位
            if not self._home_visible():
                self.Back_Home()
            self.idle_humanize()
            remain = deadline - time.time()  # 摸鱼最长 ~40 秒，之后的余量重新取

            # ① 开局读票（v60v 重排：换队 → 大地图开加成 → 详情页读票，一条路不回头——
            #   票不足（常态）时此刻已在详情页且加成已开，探索阶段 on_detail=True 直接续打，
            #   省掉旧流程「进详情页读票 → Back_Home → 再原路进一遍」的整趟主页往返（实测 ~15 秒）；
            #   票满 → 直接进突破，刚开的几秒加成牌由 _raid_phase 开头的防御关加成兜底关掉；
            #   详情页进不去 → 落回下方完整探索阶段重试（失败计数不变）
            on_detail = False
            if first_cycle:
                first_cycle = False
                self._switch_preset(self._resolve_preset(self.config["Preset Team"]))
                on_detail = self.Exploration_page(hard=False)
                if on_detail:
                    tickets = self._tickets_ocr_now()
                    if tickets is not None and tickets >= int(self.config["Tickets"] or 27):
                        self.log_info(f"开局突破券 {tickets}/30 已满，直接进突破")
                        abort, raid_fails = self._raid_checked(deadline - time.time(), raid_fails)
                        if abort:
                            return False
                        continue
                else:
                    self.log_warning("开局进困28详情页失败，改走完整探索阶段重试")

            # ② 探索连打（开加成 → 连续圈，圈边界票满/时间将尽自动停；开局票不足时已在详情页直接续打）
            if not self._explore_phase(deadline, on_detail=on_detail):
                explore_fails += 1
                self.log_warning(f"探索连打未完成（连续失败 {explore_fails} 次）")
                if explore_fails >= 3:
                    # v60: 终止性失败——通知 + 现场截图（此前只有一行日志，无人值守时等于静默停摆）
                    self.log_warning("连续失败 3 次，结束循环任务", notify=True, screenshot=True)
                    self.dump_evidence("循环中止-探索连续失败")
                    return False
                continue
            explore_fails = 0

            # ③ 突破（关加成 → 个人+寮交替打到票尽）——仅当探索阶段确认「票满」停圈才进：
            # 圈数轮换收圈时票未必满，此时进突破可能被个人门槛拒收+白烧寮次数；
            # 时间将尽('time')不进突破，由循环顶部余量检查自然收尾
            if self._explore_stop_reason != 'full':
                if self._explore_stop_reason != 'time':
                    self.log_info("探索连打未确认票满（圈数轮换收圈），跳过突破继续刷困28回票")
                continue
            remain = deadline - time.time()
            if remain < self.MIN_PHASE_MARGIN:
                self.log_info(f"探索连打用完时间，循环收尾（共 {cycles} 轮）")
                break
            # 探索→突破过渡：此刻在主页且加成已关，是票满路径上唯一的主页时机（它不经循环顶）
            self.idle_humanize()
            abort, raid_fails = self._raid_checked(deadline - time.time(), raid_fails)
            if abort:
                return False
        return True

    def _raid_checked(self, remain_s, raid_fails):
        """调度一次突破段并维护连续 error 计数。返回 (应否中止循环, 新计数)。"""
        if self._raid_phase(remain_s) == 'error':
            raid_fails += 1
            self.log_warning(f"突破阶段异常（连续 {raid_fails} 次）")
            if raid_fails >= 3:
                self.log_warning("突破阶段连续异常 3 次，结束循环任务", notify=True, screenshot=True)  # v60: 终止性失败要通知+现场
                self.dump_evidence("循环中止-突破连续异常")
                return True, raid_fails
        else:
            raid_fails = 0
        return False, raid_fails

    # ---------- 探索连打 ----------

    def _explore_phase(self, deadline, on_detail=False):
        """② 探索连打：确保主页 → 换队 → 探索大地图开加成 → 连续打困28圈（圈间不关加成），
        圈边界 stop_when 票≥Tickets('full')/时间将尽('time')自动停 → 关加成回主页。
        返回 True=阶段正常结束（含开局即被停止条件打断的 0 圈情况）。
        on_detail=True（v60v 开局读票路径专用）：此刻已在困28详情页且加成已开——跳过主页检查/
        换队/Exploration_page 与进章节前的停止条件复查（开局刚决策过），直接选难度进场景。"""
        self._explore_stop_reason = None
        lap_gate = False
        if not on_detail:
            # 上一阶段失败路径（raid error / Alone_battle 失败）可能把画面留在探索大地图/章节页，
            # 不先回主页则换队（底栏不在）与进探索（入口不在）必败，会白吃 3 次失败中止任务
            if not self._home_visible():
                self.Back_Home()
            self._switch_preset(self._resolve_preset(self.config["Preset Team"]))
            if not self.Exploration_page(hard=False):
                self.log_warning("Exploration_page 失败")
                return False
            # v51: 详情页上就能读到票——已满/时间将尽就不进场景白打一圈
            lap_gate = self._explore_stop_check(deadline)
            if lap_gate:
                self.log_info("进入章节前已满足停止条件，不打圈直接收尾")
        if not lap_gate and not self.select_hard_mode():
            self.log_warning("选中困难难度失败")
            return False
        # ⚠️ 点「困难」只是选中左栏难度页签，画面仍在章节详情页（真实日志：alone_battle 开局 2 秒即点到
        # 右下角「探索」）。进章节场景由 Alone_battle 每圈开头的导航完成——它的设计前提就是从详情页/
        # 落地页出发。v51~v54 这里叫 enter_chapter_scene()、注释写"进章节场景"，是误判（v55 更正）
        if not lap_gate and not self.Alone_battle(laps=self.EXPLORE_MAX_LAPS,
                                                  stop_when=lambda: self._explore_stop_check(deadline)):
            self.log_warning("Alone_battle 未正常结束")
            return False
        self.close_buff_after_task()  # 阶段末关加成（票满转突破/时间收尾，加成牌是限时的）
        return True

    def _explore_stop_check(self, deadline):
        """Alone_battle 圈边界停止条件（此刻应在困28详情页/落地页，右上角票数 HUD 可见）：
        时间将尽或票≥Tickets → True 停止连打（同时在 _explore_stop_reason 记录停止原因，
        供主循环门控是否进突破段）；票数读不到 → False 继续打（EXPLORE_MAX_LAPS 圈数兜底）。"""
        if time.time() >= deadline - self.MIN_PHASE_MARGIN:
            self.log_info("探索连打时间将尽，本阶段收圈")
            self._explore_stop_reason = 'time'
            return True
        tickets = self._tickets_ocr_now()
        if tickets is None:
            return False
        threshold = int(self.config["Tickets"] or 27)
        self.log_info(f"圈边界读票：突破券 {tickets}/30，门槛 {threshold}")
        if tickets >= threshold:
            self._explore_stop_reason = 'full'
            return True
        return False

    # ---------- 突破 ----------

    def _raid_phase(self, remain_s):
        """③ 突破阶段：关加成（防御残留）→ 个人+寮交替（_raid_alternation 整段复用，
        含个人刷新冷却转寮、打八留一保级、战败重试全套）打到票尽/盘面冷却。
        返回 'done'=正常结束（含入场门槛判定票不足直接跳过）；'cooldown'=盘面打空且
        刷新冷却中（票没花完，主循环自然回探索连打）；'error'=进不了结界页面。"""
        # 防御残留加成（正常流程探索阶段末已关）：突破不吃经验加成，限时牌挂着白烧
        self.close_buff_after_task()
        cap = None
        if remain_s < 25 * 60:
            cap = max(1, int(remain_s // self.RAID_FIGHT_SECONDS))
            self.log_info(f"时间余量 {remain_s:.0f} 秒，本轮个人突破最多打 {cap} 场")
        # flag 生命周期见 _raid_alternation 注释；ryou_may_have_work 开启后个人刷新冷却
        # 会自动转寮突破消耗等待（用户要求包含寮突破）
        self.personal_wait_refresh = False
        self.ryou_may_have_work = bool(self.config["RyouToppa"])
        self.ryou_certainly_done = False
        self.ryou_detoured = False
        # v58: 突破的换队记录（_raid_page_teams）与探索阶段的式神录记录（_last_preset）是两回事——
        # 突破阵容在突破页里锁定、独立于式神录的当前阵容，两边不再互相同步（v55 的同步建立在
        # "式神录换队对突破生效"这个错误前提上）。首次进突破页时记录为 None → 必换，见 _raid_alternation
        ok = self._raid_alternation(max_attacks=cap)
        paused = self.personal_wait_refresh
        self.personal_wait_refresh = False
        if not ok:
            return 'error'
        return 'cooldown' if paused else 'done'

    # ---------- 决策/公共 ----------

    def _read_tickets_on_chapter_page(self):
        """进困28**详情页**读右上角突破券「x/30」。返回票数 / None（读不到）。
        决策导航不加 buff；enter=False 停在详情页——章节场景里 HUD 不可见（v51 修复）。读完结 Back_Home。
        v60v：正式开局不再走这里（重排为换队→开加成→详情页读票一条路），保留给验证项「开局读票」。"""
        if not self.Exploration_page(open_buff=False, hard=False):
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

    def _switch_preset(self, preset):
        """跨阶段换队去重：同一预设不重复进式神录。"""
        if not self.config["Preset Enable"] or preset is None:
            return
        if preset != self._last_preset and self.switch_preset_team(preset):
            self._last_preset = preset
