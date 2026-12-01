import json
import os
import re
import random
import time
from datetime import datetime, timedelta

import numpy as np

from src.tasks.BaseBattleTask import BaseBattleTask
class RealmRaidTask(BaseBattleTask):
    COUNT_DRIVEN = False   # v60t：票数驱动（打完票即停，attack_num 来自票数而非 AttackNumber）——移除无效的「挑战时限」选项
    # 点卡片后等「进攻」按钮出现的最长时间（秒）。卡片面板/按钮是纯本地界面、没有网络请求和加载：
    # 2026-11-29~30 日志 63 次实测 中位 0.66s、P90 0.92s、最长 1.01s（含点击后固定 0.5s 的等待）；
    # 之前等 6 秒——8 次"没找到进攻"每次白等 6 秒。个人/寮两个循环 + 退四块 + OCR 兜底共 5 处共用
    _ATTACK_WAIT = 2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-个人、寮突破"

        self.tickets = 0
        self.forward = True
        # v55: 跨方法共享 flag 的实例默认值。realmraid_battle/ryoutoppa_battle 也会被验证任务直接调用
        # （不经 run/_raid_phase 的初始化），此前盘面打空+刷新冷却时 try_refresh_board 读
        # ryou_may_have_work/ryou_detoured 会 AttributeError（生命周期见 _raid_alternation 注释）
        self.personal_wait_refresh = False
        self.ryou_may_have_work = False
        self.ryou_detoured = False
        self.ryou_certainly_done = False
        # v76：旧换队机制（解锁→首战准备面板按编号换队）已删，突破换队只走「队伍预设」面板
        # （v58）——该配置键从突破/循环任务的 UI 移除（JSON 里的旧值会被框架按未知键丢弃；
        # 其它任务不受影响，键仍在 BaseBattleTask 里）
        self.default_config.pop("Lock Team Enable", None)
        self.default_config.pop("Preset Team", None)


        self.default_config.update({
            "Tickets": 1,
            "Raid Level": 58,   # v90: 用户定案默认 58（此前 57；已有配置 JSON 落盘值优先于这里）
            "RealmRaid":True,
            "RyouToppa":False,
            "Group Name": "",
            "Coop Invite": "接受",
            "Humanize": "1,10,25",
            "Evidence Shots": True,
            "Swipe Mode": "后台消息",   # v60j 回到后台消息默认（11-30 那次「拖不动」其实没触发到滑动），同日用户实测可以拖动
        })
        self.config_description.update({
            "Tickets": "至少有多少张票才去挑战个人突破",
            "Raid Level": "结界等级目标（默认 58，2026-12-01 用户定案；社区常提 57=黄金等级：勋章基本满、"
                          "防守练度低，部分老区卡 58）：识别对手"
                          "等级，多数高于目标就自动降级——未破卡逐张进入即退（每人退一次，退九比退八稳），"
                          "退完点刷新换盘（-1 级/页，刷新固定 5 分钟冷却、冷却中原地等待），降到不高于目标为止。"
                          "只在完整新盘（一张破标都没有）判级/开始降级：进盘判一次，此后每换新盘（打完 9/9"
                          " 自动刷新或手动刷新）再判一次，续盘中途不打断。"
                          "低于目标且读数可信（众数得票 ≥3 且不少于读数一半）时自动暂停退四、打满升级，到目标恢复保级；"
                          "读数不足/不一致则维持退四保级。"
                          "退战不消耗突破券，降级零票耗。0/留空=不检测只保级；等级读不到会告警跳过"
                          "（先用验证项「突破盘等级识别」校准）",
            "AttackNumber":"对于结界突破无需填写",
            "Group Name": "突破队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Team Name": "突破队伍预设名字（开启 Preset Enable 时在突破页右下角「队伍预设」面板选队并出战，留空不换）",
            "Coop Invite": "协助悬赏封印邀请弹窗：自动接受或拒绝（每次点击/滑动前自动检测）",
            "Humanize": "伪装人类（时间制）：每隔下限~上限分钟随机摸鱼/休息一次，与战斗快慢无关，如 1,10,25（1开启 0关闭）",
            "Evidence Shots": "留证截图：在说不清画面长什么样的节点（寮页锁图标没认出、点了进攻没进战斗、次数耗尽、无法回到主页等）自动把当前画面存到 screenshots/evidence/（1 开启 0 关闭）",
            "Swipe Mode": "滑动方式：后台消息（默认）=用窗口消息滑动，不占鼠标；真实鼠标=用光标拖动，会抢占鼠标"
                          "——2026-11-30 真机实测后台消息可以正常拖动；若某天发现该滑动的地方没动，改回「真实鼠标」",
        })
        self.config_type.update({
            "Raid Level": {"min": 0, "max": 60},
            "Coop Invite": {
                "type": "drop_down",
                "options": ["接受", "拒绝"],
            },
            "Swipe Mode": {
                "type": "drop_down",
                "options": ["真实鼠标", "后台消息"],
            },
        })
    def run(self):
        self._humanize_reset()  # v55: 界面启动不经 run_safe，休息时钟在 run 入口重置（见 ExploreRaidLoopTask.run）
        self.in_home_and_back()

        if not (self.config["RealmRaid"] or self.config["RyouToppa"]):
            self.log_warning("没有选择任何突破")
            self.Back_Home()
            return True

        # 个人/寮交替 flag 初始化（生命周期见 _raid_alternation 注释）
        self.personal_wait_refresh = False
        self.ryou_may_have_work = bool(self.config["RyouToppa"])
        self.ryou_certainly_done = False
        self.ryou_detoured = False
        # v58: 每次运行开始时，个人页/寮页各自"本次运行已应用过的预设"清空 = 阵容未知 → 首次进页必换
        # （任务实例被界面复用，上一轮的记录不能带到这一轮：两次运行之间阵容可能被手动改过）
        self._raid_page_teams = None
        started = time.time()
        try:
            ret = self._raid_alternation()
        finally:
            # v60k：正常收尾最后一步已是回主页（这里只是快速确认，已在主页时亚秒级）；
            # 手动停止打断时也尽力回主页——停止异常只抛一次，之后交互不再拦（见 _back_home_after_task）
            self._back_home_after_task()
        self.log_summary(started, "突破小结")  # v60 运行小结
        return ret

    def _raid_alternation(self, max_attacks=None):
        """个人/寮交替循环：个人卡在刷新冷却就去打寮突破消耗等待时间，打完回来接着个人；
        寮突破「战斗结束」（对手全破）后不再去；只「次数耗尽」则下轮个人等待时再查是否恢复。
        独立突破任务（run）与困28突破循环（ExploreRaidLoopTask._raid_phase）共用（v45 提取）。
        max_attacks 透传 realmraid_battle（外层按剩余时间截断个人场数）。
        返回 True=流程走完（个人可能因刷新冷却提前收尾，见 personal_wait_refresh）；
        False=进不了结界页面。

        ⚠️ 跨方法共享 flag 生命周期（改循环结构前必读，防 v38 类"陈旧标志"事故）：
          personal_wait_refresh  置位=realmraid_battle 整盘无目标且刷新冷却中（break 前）；
                                 消费=本函数读它决定 personal_pending 是否保留，读后立即清 False
          ryou_may_have_work     置位=调用方（RyouToppa 开关）/本函数（每轮寮阶段结束同步 ryou_pending）；
                                 消费=realmraid_battle 的 try_refresh_board 决定冷却时"转寮"还是"原地等"
          ryou_detoured          置位/消费都在 try_refresh_board（本轮冷却已转过寮就不再转）；
                                 刷新成功后由 try_refresh_board 自己清 False
          ryou_certainly_done    置位=ryoutoppa_battle 打完（对手全破）；消费=本函数决定 ryou_pending；
                                 ryoutoppa_battle 每次进入先重置 False（次数耗尽不算全破）
        换队（v58 按用户设计重做——此前 v25~v57 一直走式神录，是我的理解偏差）：
          突破的阵容是**锁定的，且独立于式神录的"当前阵容"**——在式神录里换预设不影响已锁定的突破阵容，
          所以每次第一场都会停在准备界面。现在换队一律在突破页右下角的「队伍预设」面板里做
          （switch_team_by_page_preset）。个人页与寮页各有自己锁定的阵容、互不相干，分别记录：
          self._raid_page_teams = {'personal': 预设, 'ryou': 预设} = 本次运行已在该页应用过的预设；
          每次运行开始为 None（阵容未知 → 首次进页必换，之后相同则跳过）。
          突破换队完全不进式神录；编号模式（"组,队"）面板里卡片与编号的对应关系没有素材可核，
          暂不支持（明确告警、按当前阵容继续），见 _apply_raid_team。
        票/次数先行（v60j，用户要求）：进页先读个人票数 / 寮剩余次数，不够就不换预设、该阶段本轮直接跳过——
        2026-11-30 15:54 实例：换完预设才读到 0 张票，白开一次「队伍预设」面板。
        guard<5 防个人↔寮无限交替
        """
        personal_pending = bool(self.config["RealmRaid"])
        ryou_pending = bool(self.config["RyouToppa"])
        guard = 0
        applied = getattr(self, '_raid_page_teams', None) or {'personal': None, 'ryou': None}
        self._raid_page_teams = applied
        paused = False  # 最近一次个人阶段是否以「盘面打空且刷新冷却中」收尾

        def enter(page):
            """进突破页；page='ryou' 再切到右侧「阴阳寮」页签。返回是否到位。"""
            if not self.RealmRaid_page():
                self.log_warning("找不到结界页面")
                return False
            if page == 'ryou':
                self.click_relative(0.95, 0.6)
                self.sleep(0.5)
            return True

        def bail():
            self.personal_wait_refresh = paused
            return False

        def apply_team(page, key):
            """把配置的预设应用到该页的锁定阵容上。失败不记录（下次进页重试），按该页当前阵容继续。"""
            if not self.config["Preset Enable"]:
                return True
            spec = self._resolve_preset(self.config.get(key, ""))
            if spec != applied[page] and self._apply_raid_team(spec, page):
                applied[page] = spec
            return True

        while (personal_pending or ryou_pending) and guard < 5:
            guard += 1
            if personal_pending:
                if not enter('personal'):
                    return bail()
                tickets_now = self._personal_tickets()
                if tickets_now is not None and tickets_now < self.config["Tickets"]:
                    # v60j 用户要求：先看票再决定要不要继续——没票就不开「队伍预设」面板白换一队
                    # （2026-11-30 15:54 实例：换完预设才读到 0 张票）。票不会在任务运行中恢复，个人阶段直接结束
                    self.log_warning(f"票数只剩 {tickets_now} 张（要求 {self.config['Tickets']}），不换预设，结束个人阶段")
                    personal_pending = False
                    paused = False
                else:
                    if not apply_team('personal', 'RealmRaid_Team'):
                        return bail()
                    if not self.realmraid_battle(max_attacks=max_attacks):
                        # v92: 上限命中时是干净收尾不是异常，日志分开写
                        if self._daily_capped('突破'):
                            self.log_info("突破今日次数已达上限，个人阶段结束")
                        else:
                            self.log_warning("个人突破未能完成（票数不足或提前结束）")
                    if not self.personal_wait_refresh:
                        personal_pending = False
                    # v55: realmraid_battle 每次进入都会重置该 flag，这里读完即清；是否「卡冷却收尾」记到
                    # paused，结束时写回——此前 _raid_phase 在本函数返回后读到的永远是 False，
                    # 文档承诺的 'cooldown' 返回值从未出现
                    paused = bool(self.personal_wait_refresh)
                    self.personal_wait_refresh = False
                self.wait_click_feature("Cancel_Old",time_out=3,
                                        threshold=0.8,
                                        box=self.box_of_screen(0.91, 0.13, 0.97, 0.23),
                                        raise_if_not_found=False)
                self.Back_Home()
                self.sleep(1)
            if ryou_pending:
                # 寮页的锁定阵容与个人页相互独立：即使两处配置的是同一支队伍，也要在寮页各自应用一次
                if not enter('ryou'):
                    return bail()
                ryou_left = None
                for _ in range(3):        # 刚切到寮页可能还在过渡，读不到就稍等重读
                    ryou_left = self._ryou_attempts()
                    if ryou_left is not None:
                        break
                    self.sleep(0.6)
                if ryou_left == 0 and datetime.now().hour < 21:
                    # v60j 用户要求：先看次数再决定要不要继续——0 次就不开「队伍预设」面板白换一队
                    # （21 点后到次日 5 点不限次数，不受这个数约束；次数约 5 分钟 +1，
                    # 个人还在等冷却时下一轮会再查）。「次数耗尽」的判定口径与此一致（见 ryoutoppa_battle）
                    self.log_info("寮突破剩余次数为 0，本轮不换预设直接跳过")
                    if not personal_pending:
                        # 个人已彻底结束就不为等寮次数恢复拖长任务，下次任务继续；否则保留 pending 下轮再查
                        ryou_pending = False
                    self.ryou_may_have_work = ryou_pending
                else:
                    if not apply_team('ryou', 'RyouToppa_Team'):
                        return bail()
                    if self.ryoutoppa_battle():
                        # v92: 上限收尾也是 return True，日志分开写
                        if self._daily_capped('突破'):
                            self.log_info("突破今日次数已达上限，寮阶段结束")
                        else:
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
        self.personal_wait_refresh = paused
        return True

    # ---------- 换队：突破页右下角的「队伍预设」面板（v58） ----------
    # 个人页与寮页都有这个入口，面板布局相同（2026-11-29 23-49 / 23-53 两张真实截图实测）：
    #   入口「队伍预设」文字标签 (0.959,0.818)；面板 x 0.50~0.92 / y 0.24~0.78
    #   左栏分组「默认分组」(0.540,0.286)、「分组2」(0.541,0.356)…；右侧预设卡片一列，卡片间距 ≈0.134，
    #   名字在卡片左上 x≈0.63~0.70（序号徽章在名字左侧，OCR 可能把它并进名字，如「8阴界之门」）；列表可上下滚动
    #   底部「出战」(0.745,0.731)
    _PRESET_ENTRY_BOX = (0.90, 0.79, 1.00, 0.85)
    _PRESET_GROUP_BOX = (0.49, 0.25, 0.60, 0.46)
    _PRESET_NAME_BOX = (0.605, 0.245, 0.73, 0.705)
    _PRESET_GO_BOX = (0.69, 0.70, 0.80, 0.765)

    def _page_preset_open(self):
        return bool(self.ocr(match=re.compile('^出战$'), box=self.box_of_screen(*self._PRESET_GO_BOX)))

    def _page_preset_close(self):
        """再点一次入口收起面板，并确认「出战」消失。"""
        if self.wait_ocr(match=re.compile('队伍预设'), box=self.box_of_screen(*self._PRESET_ENTRY_BOX),
                         raise_if_not_found=False, time_out=2):
            self.click_relative(0.955, 0.805, after_sleep=0.8)   # v60n：同入口开面板的固定点（OCR 框中心在寮页偏低易丢）
        return bool(self.wait_until(lambda: not self._page_preset_open(), time_out=2, settle_time=0,
                                    raise_if_not_found=False))

    def switch_team_by_page_preset(self, team_name, group_name=""):
        """在突破页右下角的「队伍预设」面板里按名字选队并点「出战」（必须是当前停在个人页或寮页）。
        突破的阵容是锁定的、且独立于式神录的"当前阵容"——在式神录里换预设不影响它，所以突破换队
        只能在这里做（用户的设计）。当前分组（打开时默认所在的分组）从上往下找，找不到再翻其它分组。"""
        if not team_name:
            return False
        if not self._page_preset_open():
            # v60m+v60n：入口点击可能被客户端丢掉（2026-11-30 17:03 寮页首点、17:14 连丢两次——入口 OCR 命中、
            # 页面/页签都对，留证截图核实；与 v60g 个人页"点了没点成"同类）。且实测点击落点有分界：OCR 命中框的
            # 中心在寮页偏低（框内混入下方内容，y≈890~896 的点击 3/3 全丢），y≤876 的 3/3 生效——所以 OCR 只负责
            # 确认入口在，点击用固定点 (0.955,0.805)=y869（落在已验证有效带内），点完没弹出就再点，最多 3 次。
            for attempt in range(3):
                if not self.wait_ocr(match=re.compile('队伍预设'), box=self.box_of_screen(*self._PRESET_ENTRY_BOX),
                                     raise_if_not_found=False, time_out=4 if attempt == 0 else 2):
                    self.log_warning("找不到突破页右下角的「队伍预设」入口")
                    return False
                self.click_relative(0.955, 0.805, after_sleep=1)
                if self.wait_until(self._page_preset_open, time_out=2, settle_time=0, raise_if_not_found=False):
                    break
                if attempt < 2:
                    self.log_info("点了「队伍预设」但面板没弹出，再点一次")
            else:
                self.log_warning("「队伍预设」面板没有打开（没看到「出战」按钮）")
                return False
        if not self.wait_ocr(match=re.compile('^出战$'), box=self.box_of_screen(*self._PRESET_GO_BOX),
                             raise_if_not_found=False, time_out=4):
            self.log_warning("「队伍预设」面板没有打开（没看到「出战」按钮）")
            return False
        self.snapshot("队伍预设面板-打开")      # 真机行为未经实测，留图备查（验证任务会存盘，正式任务里是空操作）
        if group_name:
            grp = self.wait_ocr(match=re.compile(group_name),
                                box=self.box_of_screen(*self._PRESET_GROUP_BOX),
                                raise_if_not_found=False, time_out=2)
            if not grp:
                self.log_warning(f"页面「队伍预设」面板里没有找到分组「{group_name}」，按当前阵容继续")
                self._page_preset_close()
                return False
            self.click_box(grp[0], after_sleep=0.8)
        rx = re.compile(team_name)
        name_box = self.box_of_screen(*self._PRESET_NAME_BOX)
        target = None
        for page in range(4):
            target = next((b for b in (self.ocr(match=rx, box=name_box) or []) if re.search(rx, b.name)), None)
            if target is not None:
                break
            if page < 3:                       # 卡片列表上翻一页（手指上滑），停稳后再认
                self._swipe(0.80, 0.62, 0.80, 0.32, 0.4)
                self.sleep(0.9)
        if target is None:
            self.log_warning(f"页面「队伍预设」面板里没有找到名为「{team_name}」的队伍，按当前阵容继续")
            self._page_preset_close()
            return False
        self.click_box(target, after_sleep=0.6)
        self.snapshot("队伍预设面板-已点卡片")
        for attempt in range(2):
            if not self.wait_click_ocr(match=re.compile('^出战$'), box=self.box_of_screen(*self._PRESET_GO_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_warning("点中预设卡片后找不到「出战」按钮")
                return False
            # v62/v63：点「出战」后可能弹确认，点「确定」（=按预设装配御魂并出战，与用预设的意图
            # 一致；2026-11-30 21:47 / 21:50 实测两张截图，按钮位置相同），见过两种正文：
            #   ① 「检测到当前式神与队伍预设设置的御魂不一致，是否自动装配御魂并出战?」
            #   ② 「即将更换式神XX的预设御魂」（自动装配会覆盖该式神已保存的预设御魂）
            # 按钮行收紧：取消/确定 ≈ x0.38~0.72、y0.55~0.70；正文都无独立的「确定」行
            # （①正文含「出战」二字——v15 刷新弹窗同类教训，锚定+收紧框双保险）。
            # v65：用户实测一次出战只弹一层（两张截图是两次不同的出战，不是连弹两层）——
            # 第二层探针降为 1 秒：真出现时是客户端连续弹、立即渲染，1 秒足够；平时省 1 秒。
            for _dlg in range(2):
                if not self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(0.38, 0.52, 0.72, 0.72),
                                           raise_if_not_found=False, time_out=2 if _dlg == 0 else 1,
                                           after_sleep=0.8):
                    break   # 这一层没有弹窗（后面也不会再有）
                self.log_info("预设出战确认弹窗：已点「确定」")
            if self.wait_until(lambda: not self._page_preset_open(), time_out=3, settle_time=0,
                               raise_if_not_found=False):
                self.log_info(f"已在突破页「队伍预设」里选中「{team_name}」并出战")
                return True
            self.log_warning("点了「出战」但面板没有收起，再试一次")
        return False

    def _apply_raid_team(self, spec, page):
        """把解析后的预设应用到 page（'personal'/'ryou'）的锁定阵容上，返回是否成功。
        只支持名字模式——走突破页右下角的「队伍预设」面板（一键换御魂 + 出战，用户确认）。
        编号模式（"组,队"）：面板里卡片与编号的对应关系没有素材可核，而式神录换的是"当前阵容"、
        对锁定的突破阵容不生效（v25~v57 就是这么错的），所以不再进式神录，明确告警并按当前阵容继续。"""
        if spec is None:
            self.log_warning(f"未配置{'寮' if page == 'ryou' else '个人'}突破队伍（队伍编号留空且没填 Team Name），不换队")
            return False
        if spec[0] == 'name':
            group_name = str(self.config.get("Group Name") or "").strip()
            return self.switch_team_by_page_preset(spec[1], group_name=group_name)
        self.log_warning(f"{'寮' if page == 'ryou' else '个人'}突破队伍配置的是编号 {spec[1]},{spec[2]}：突破页「队伍预设」"
                         f"面板暂不支持按编号选队（式神录换队对锁定的突破阵容不生效），按当前阵容继续。"
                         f"请把队伍编号留空、在 Team Name 里填队伍名字")
        return False

    def _personal_tickets(self):
        """个人页右上角票数 HUD → 剩余票数；读不到返回 None（调用方沿用上一次的旧值继续）。
        先确认在个人页签：个人页独有右下角「刷新」按钮（寮页没有），不在就点右侧「个人」页签 (0.955,0.43)。
        v60j 从 realmraid_battle 提出来：交替循环要在换预设**之前**先看票（用户：没票就别开「队伍预设」面板
        白换一队，2026-11-30 15:54 实例）；battle 进入时会再调一次兜底（直接调 battle 的验证任务不经交替循环），
        面板开/关不影响这块 HUD，重复读一次只多约 0.3 秒。"""
        if not self.wait_ocr(match=re.compile(r'刷新'), box=self.box_of_screen(0.70, 0.76, 0.92, 0.95),
                             raise_if_not_found=False, time_out=1.5):
            self.log_info("突破页未见「刷新」按钮，不在个人页签，点击「个人」页签")
            self.click_relative(0.955, 0.43, after_sleep=1)
        text = self.wait_ocr(threshold=0.8, box=self.box_of_screen(0.89, 0.02, 0.95, 0.1),
                             time_out=6)
        if not text:
            return None
        nums = re.findall(r'\d+', text[0].name)
        self.tickets = int(nums[0]) if nums else 0
        self.log_info(f"{self.tickets}")
        return self.tickets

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

    # v61：结界等级徽章的真实位置（2026-11-29_22-05-52 / 23-02-58 校准截图实测：等级是头像左上角
    # 深色六边形徽章里的纯数字，没有任何 LV/等级 前缀，9 个位置固定）。⚠️ 流程教训：v60z 的识别
    # 正则（LV|等级 前缀）是凭空编的、没查 screenshots/ 真实素材 → 一张都匹配不到，降级功能形同
    # 虚设（用户指出：这个项目的校准必须先看真实图片）。
    # v69：中心按列修正（用户看裁剪图指出「框偏左」——v68 用双方块补救治标不治本，第一块裁到
    # 左半边时「60」被读成 6/16 还当有效值接受）。用 OCR 检测框实测各列数字真实中心：列 dx
    # +0.002/+0.015/+0.018、行 dy≈-0.003，修正后残余偏移 ≤0.003；离线 3 真实图 8/9、8/9、5/9，
    # 裁半 0 个。大上下文（半宽 0.06）实测再证「裁剪越大 det 越容易漏」：6/27 检出。
    _LEVEL_BADGES = {
        1: (0.140, 0.259), 2: (0.398, 0.259), 3: (0.659, 0.259),
        4: (0.140, 0.447), 5: (0.398, 0.447), 6: (0.659, 0.447),
        7: (0.140, 0.634), 8: (0.398, 0.634), 9: (0.659, 0.634),
    }
    # 每徽章的裁剪：小正方形（中心偏移, 半宽）——用户提议并经矩阵实测最优：半宽 0.02（76px）
    # 命中最高，半宽 0.03+ 骤降（裁剪越大 det 越容易漏）。v69 中心修正后单方块已无裁半读值，
    # v68 的第二方块冗余删除；个别卡被头像装饰/弹窗遮挡读不出由众数淹没（实测 ≥5/9 可读）。
    _LEVEL_SQUARES = [(0.0, 0.02)]

    def _board_level_majority(self):
        """v60z/v61/v69：读个人突破盘上各对手的结界等级（头像左上角深色六边形徽章里的纯数字，
        无任何前缀，位置见 _LEVEL_BADGES），返回众数；读不到返回 None。
        v67 重写识别方式：不再一次全盘大框 OCR——PP-OCRv6 的 det 对大裁剪里的小数字整体漏检
        （真实 58 盘 0/9 全漏 →「读不到」→ 降级没启动，2026-11-30 22:46 用户实测；离线复现
        校准截图同样 0/9）。
        v68 改为用户提议的**徽章位置小正方形**（半宽 0.02=76px；矩阵实测半宽 0.03+ 骤降——
        裁剪越大 det 越容易漏）。
        v69 用户看裁剪图指出「框偏左」→ 用 OCR 检测框实测各列数字中心并按列修正
        _LEVEL_BADGES（列 dx +0.002/+0.015/+0.018，残余 ≤0.003），单方块即可、裁半 0 个；
        离线 3 张真实截图 8/9、8/9、5/9（漏的=头像装饰遮挡/弹窗盖板，众数绰绰有余），
        0.08~0.16s/盘。读期间挂起门禁（读盘 <0.2s，不影响邀请检测）。"""
        saved_gate = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            frame = self.executor.next_frame()
            if frame is None:
                return None
            levels = []
            for bx, by in self._LEVEL_BADGES.values():
                for off, half in self._LEVEL_SQUARES:
                    hits = self.ocr(match=re.compile(r'\d{1,2}'),
                                    x=bx + off - half, y=by - half,
                                    to_x=bx + off + half, to_y=by + half,
                                    threshold=0.6, frame=frame)
                    parts = []
                    for b in hits or []:   # v32 教训：找不到时防御空/None
                        text = b.name.strip()
                        if re.fullmatch(r'\d{1,2}', text) and b.confidence >= 0.6:
                            parts.append((b.x + b.width / 2, text))
                    if parts:
                        # v78：det 偶尔把两位数拆成两个单数字框（12-01 12:26 实测 56 盘读出
                        # [5,6,55,56]，其中 5/6 就是拆散的 56）——按 x 中心排序拼接恢复完整值
                        parts.sort(key=lambda p: p[0])
                        levels.append(int(''.join(t for _, t in parts)))
                        break   # 该徽章已读出，不必再试第二组中心
            # v71/v78：读数明细暴露给爬升判定（_raid_climb）——「确定低于目标」需要
            # 众数占优的证据（≥3 票且过半），只看众数不够
            self._last_level_reads = list(levels)
            if not levels:
                return None
            most = max(set(levels), key=levels.count)
            self.log_info(f"盘面结界等级识别：{sorted(set(levels))}（众数 {most}，{len(levels)}/9 张）")
            return most
        finally:
            self._coop_gate_suspend = saved_gate

    def _raid_retreat_once(self, x, y):
        """v60z：进入一张卡并立刻退战（主动降级用）：点卡 → 进攻 → 战斗返回 → 确定 → 等失败结算。
        退战不消耗突破券（战败不扣券，见退四块注释）。返回 True=完成一次退战（看到失败结算）。
        v64（2026-11-30 21:57 日志两处实测白等）：①点卡常点空——刚退完上一场、结算页未关净，
        和主循环 v60g 结论同源（21:57:22 没识别到进攻后照旧死等 21:57:27 才放弃，实际根本没进
        战斗）→ 补 v60g 同款兜底：再点一次卡 + OCR 找进攻；仍找不到直接返回 False——进攻都没
        点成就绝不会有战斗返回键，不必再等（每张省 5 秒）。②战斗加载偶发超 5 秒（21:57:30
        点到进攻，21:57:35 没等到返回键，之后困在战斗里连空等 12 秒直到人工停止）→ 返回键 5→8 秒。
        v67（22:16 日志逐段计时：单次退战中位 13.05s）：
        ①链内轮询期间门禁（挂在 ocr/find_feature 上）每秒插一次 0.4×0.52 屏的大框 OCR，
        全程约 3-4 秒纯门禁开销 → 链内挂起门禁（_coop_gate_suspend，见 _coop_gate 注释）——
        这同时直接缩短「返回键→确认」段（用户点名的主目标：确认慢导致技能动画白放）；
        ②确定点击后的固定睡 0.5s 与失败结算点击后的 0.5s 按用户意见保持不变（用户：
        主要优化返回键→确认这一段即可），确认的 OCR 超时 6→3 只是失败路径的护栏。"""
        saved_gate = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            if not self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                     box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                     raise_if_not_found=False, time_out=6):
                return False
            self.click_relative(x, y, after_sleep=1)
            if not self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                self.log_info("没有识别到进攻，再点一次卡后用 OCR 找（v60g 同款兜底）")
                self.click_relative(x, y, after_sleep=0.5)
                if not self.wait_click_ocr(match=re.compile('进攻'),
                                           box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                           raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                    return False
            # v92: 上限时点「进攻」只弹「该玩法次数已达本日上限」toast、战斗不开——不探就会白等
            # 8 秒返回键，且降级循环会把「退不了→刷新→再退」空转满 6 页。点完立即探一次，命中
            # 置标记并快速失败（降级主循环见标记即中止）
            if self._raid_cap_hit('退战'):
                return False
            if self.wait_click_feature('Battle_Back', threshold=0.7,
                                       box=self.box_of_screen(0, 0, 0.1, 0.1),
                                       raise_if_not_found=False, time_out=8, after_sleep=0.1):
                # 点完退出立刻抢点确定，拖久了战斗里第一个技能已经放出来，白等动画（v21 教训）
                if self.ocr_and_click('确定', box=self.box_of_screen(0.54, 0.55, 0.62, 0.70),
                                      time_out=3):
                    if self.wait_click_feature('Battle_Failure', threshold=0.7,
                                               box=self.B('Battle_Failure'),
                                               raise_if_not_found=False, time_out=10, after_sleep=0.5):
                        self._bump('retreat')  # v60 运行小结：主动退战与真败分开计
                        return True
            return False
        finally:
            self._coop_gate_suspend = saved_gate

    def _judge_climb_only(self, target):
        """v81：续盘（lens>0）入口只判「爬升」、不判降级。读盘 → 确定低于目标（v78 门：
        众数得票 ≥3 且过半）→ _raid_climb=True：本盘暂停退四，杀完剩余卡=本页全胜，
        刷新即升级；读不到 / 票数不足 / ≥目标 → False=维持退四保级（安全默认）。
        降级仍严格只在新盘（v64 用户定案：中途降级会污染退九序列+刷新丢进度）——
        爬升只翻转退四开关，没有序列可污染，故续盘可判。"""
        lv = self._board_level_majority()
        if lv is None:
            self._raid_climb = False
            self.log_info("续盘判级读不到（画面可能未渲染完），本盘维持退四保级")
            return
        reads = getattr(self, '_last_level_reads', [])
        votes = reads.count(lv)
        confident = len(reads) >= 3 and votes >= 3 and votes * 2 >= len(reads)
        if lv < target and confident:
            self._raid_climb = True
            self.log_info(f"续盘判级 {lv} 低于目标 {target}（{votes}/{len(reads)} 张）→ 本盘不退四，杀完升级")
        else:
            self._raid_climb = False
            if lv < target:
                self.snapshot("等级读数分歧")   # v78 同款：不足判的读数留档供校准
            self.log_info(f"续盘判级 {lv}（目标 {target}，{votes}/{len(reads)} 张）→ 维持退四保级")

    def _personal_downgrade(self, target, group_rows, broken_cards, retreat_fn, refresh_fn, max_pages=6):
        """v60z：主动降级（用户需求：结界等级目标如 57，盘面多数对手高于目标时自动降）。
        规则（2026-11-30 攻略多源核实：网易大神/17173/B站/腾讯新闻/百度经验）：退八刷新 =
        进入 8 个不同结界各退一次再刷新 → 结界等级 -1；有玩家反馈退八偶尔不生效，退九更稳妥
        → 对盘上未破卡逐张各退一次（全新盘=退九）。退战不消耗突破券 → 零票耗，只有时间成本。
        刷新固定 5 分钟冷却：降级期间原地等待（不绕寮，保持降级序列连续；退出恢复原标志）。
        返回 'ok'=已到目标/无需降级；'skip'=等级读不到（已告警）；'stuck'=刷新不可用；
        'cap'=连降 max_pages 页仍未到目标（防等级识别卡死空转）。
        v71/v78：lv < 目标且读数高信任（众数得票 ≥3 且不少于读数一半——「完全一致」在实盘
        det 拆字/误读下永不成立，见 _board_level_majority 的 v78 注）→ 置 _raid_climb=True
        （本盘暂停退四，打满 9/9 升级——退四保级会把等级永远按在当前值，目标更高时永远爬不上去）；
        等于目标、读不到、或票数不足 → _raid_climb=False（维持退四保级，安全默认与 v70 前一致）。"""
        saved = self.ryou_may_have_work
        self.ryou_may_have_work = False
        try:
            for page in range(1, max_pages + 1):
                lv = self._board_level_majority()
                if lv is None:
                    self._raid_climb = False   # 读不到：不冒险，维持保级
                    self.log_warning("盘面结界等级读不到（画面可能被遮挡或盘面未渲染完），本盘不再重复判级，换新盘后再试")
                    return 'skip'
                if lv <= target:
                    if lv < target:
                        reads = getattr(self, '_last_level_reads', [])
                        votes = reads.count(lv)
                        # v78：「完全一致」太苛刻——det 拆数字/误读尾数让实盘读数几乎必有杂音
                        # （12-01 12:26 实测 56 盘 [5,6,55,56]，众数 56 明明正确却被判不一致，
                        # 爬升从未激活）。改为「众数得票 ≥3 且不少于读数一半」；不足则留证+维持
                        # 保级（安全默认不变）
                        confident = len(reads) >= 3 and votes >= 3 and votes * 2 >= len(reads)
                        self._raid_climb = confident
                        if confident:
                            self.log_info(f"结界等级 {lv} 低于目标 {target}"
                                          f"（{votes}/{len(reads)} 张读数为 {lv}）→ 本盘不退四，打满升级")
                        else:
                            self.snapshot("等级读数分歧")
                            self.log_info(f"结界等级 {lv} 低于目标 {target}，但众数得票不足"
                                          f"（{votes}/{len(reads)} 张：{sorted(set(reads))}）→ 维持退四保级")
                    else:
                        self._raid_climb = False
                        if page > 1:
                            self.log_info(f"结界等级已降到 {lv}（≤ 目标 {target}），恢复保级")
                    return 'ok'
                self._raid_climb = False   # 高于目标走降级流程，保级/爬升语义都退出
                self.log_info(f"盘面结界等级 {lv} 高于目标 {target}，降级第 {page} 页：未破卡逐张进入即退"
                              f"（每人退一次），退完刷新（-1 级/页）")
                retreats = 0
                for card, rect in group_rows.items():
                    if card in broken_cards:
                        continue   # 已破卡点不开；全新盘 9 张全退（退九比退八稳）
                    x, y = self._rect_random_point(rect)
                    for _try in range(2):
                        if retreat_fn(x, y):
                            retreats += 1
                            self.log_info(f"降级退战 {retreats}：第 {card} 张")
                            break
                        self.log_info(f"第 {card} 张退战没完成，重试一次")
                self.log_info(f"本页共退 {retreats} 次，刷新换盘（冷却固定 5 分钟，冷却中原地等待）")
                if self._daily_capped('突破'):
                    # v92: 上限后点「进攻」只弹 toast、战斗不开（退战链已识别置标）——等级降不动，
                    # 继续只是「退不了→刷新」空转满 max_pages。中止降级，调用方按标记收尾
                    self.log_info("突破今日次数已达上限，降级中止")
                    return 'capped'
                if not refresh_fn():
                    self.log_warning("刷新不可用，提前结束降级")
                    return 'stuck'
            self.log_warning(f"连降 {max_pages} 页仍未到目标等级，停止降级（防等级识别卡死空转）")
            return 'cap'
        finally:
            self.ryou_may_have_work = saved

    def realmraid_battle(self, max_attacks=None):
        self.personal_wait_refresh = False  # 整盘无目标且刷新冷却时置 True，供 run() 在寮突破后回头再试
        # v55: 页签确认。个人/寮两页标题相同（RealmRaid_page 只认标题），从寮突破回头重进时游戏若停在
        # 「阴阳寮」页签，这里会把寮页当个人页打：寮页没有右上角票数 HUD（沿用上一次的旧票数）、
        # 2 列×4 行的卡面被按 3×3 归位。个人页独有右下角「刷新」按钮（寮页没有，两张真实截图实测）；
        # 不在个人页签就点右侧「个人」页签 (0.955,0.43)（寮页签 (0.956,0.60) 即下方切寮用的 0.95,0.6）。
        # 游戏是否记忆页签尚未实证——真触发时日志会说明；误判后果=点一下已选中的页签，无副作用
        # （v60j 页签确认+读票移入 _personal_tickets，交替循环在换预设前也调用）
        tickets_now = self._personal_tickets()
        if tickets_now is None:
            pass    # 读不到票数 HUD：沿用上一次的旧票数继续（原行为）
        elif tickets_now >= self.config["Tickets"]:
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
        # v44: 删除上游遗留的 group_rows_2（定义后从未使用，全项目无引用）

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
        # v55: 入场识别到 9 个「破」时 lens+1=10，下面 group_rows[10] 会 KeyError 中止任务并绕过连续失败保护
        # （9/9 通常自动刷新，触发条件未实证；对 0~8 与原式完全等价）
        self.count = lens % 9 + 1
        # v76：突破换队只走「队伍预设」面板（v58 设计，_raid_alternation 在阶段外换好），进场一律
        # 确保上锁直进战斗。旧 Lock Team Enable 解锁→首战准备面板换队分支（编号模式选 组,队，
        # 2026-12-01 实测把「挖土」换成 1,1 槽位）已删除，配置键一并移除。
        self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)

        dead_targets = set()   # 重试用尽后标记跳过，整盘无目标随刷新清空
        retry = 0              # 当前目标已连败次数
        retreated = False      # 退四每盘只做一次（v60l：打「最后一张」前触发，方向无关；新盘/刷新后重置）
        empty_streak = 0       # 连续无可挑战目标的次数
        refreshed_once = False # 卡盘时是否已尝试过刷新
        team_ready = False     # 首战已选过队伍/检测过自动（重试同一目标不再重复换队）
        relock_once = False    # 首战意外停在准备界面直接开战后，回棋盘补一次上锁
        saw_broken = False     # v65：本盘是否见过破标（用于识别「真换新盘」的过渡）
        dg_block = False       # v65：本盘已判过级/暂时降不动 → 暂停重复判级，换新盘自动恢复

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

        def downgrade_refresh():
            nonlocal refreshed_once
            refreshed_once = False   # 降级的每页刷新独立有效（try_refresh_board 的 once 护栏只防正常循环死转）
            return try_refresh_board()

        # v60z：主动降级（用户需求）。配置 Raid Level（v90 起默认 58）：识别对手等级，多数高于目标
        # 就自动降级（未破卡逐张退一次 + 刷新，-1 级/页），到目标恢复 8胜4退保级。0/留空=不检测。
        # v64：只在完整新盘（lens==0，一张「破」都没有）才允许开始降级——2026-11-30 21:57 用户实测
        # 中途盘（lens=3）开降：已打进度混进来，退八/退九的「整页退满再刷新」序列被污染（胜负比例
        # 结算不再是纯退八），且退战刷新会丢掉已打的进度。续盘跳过降级继续正常打。
        # v65：判级不再只在进盘——用户实测（22:16 那次）进盘 lens=3 跳过后，打完两整盘（9/9 自动
        # 刷新两次、正反向都走了）全程零判级。现在每个新盘都判一次：进盘 lens==0 判一次；循环里
        # 「有破标→无破标」=真换新盘（9/9 自动刷新/手动刷新成功）再判一次，正反向无关。
        # dg_block 只在「本盘已判过（ok）/暂时降不动（stuck 刷新不可用、cap 连降 6 页未达）」时挡住
        # 本盘的重复判级，换新盘自动恢复资格——防「退完 9 张但刷新失败→空扫→再退 9 张」死转。
        # v71：_raid_climb=确定低于目标时本盘暂停退四改打满升级（判定在 _personal_downgrade 与
        # v81 的 _judge_climb_only 内，置位/复位只在每次真实判级处——进盘这里（新盘+续盘 v81 起
        # 都判）与循环内每个新盘的判级点；默认 False=保级，Raid Level=0 时保持 False）。
        self._raid_climb = False
        if self._num_config("Raid Level", 0) > 0:
            if lens == 0:
                _r = self._personal_downgrade(self._num_config("Raid Level", 0), group_rows,
                                              {self._personal_card_of(b) for b in res},
                                              self._raid_retreat_once, downgrade_refresh)
                # v75：'skip'（读不到）也挡住本盘重复判级——2026-12-01 11:33 日志实锤：画面被遮挡/
                # 识别抖动时读不到会在同一张盘里反复触发（80 秒内 9 次 WARNING 刷屏）。
                # v92：'capped'（每日上限，降级中止）同挡——上限期间判级结果不会变
                dg_block = _r in ('ok', 'stuck', 'cap', 'skip', 'capped')
            else:
                self.log_info(f"本盘已打过 {lens} 张（续盘），只在完整新盘降级——跳过降级，继续正常打")
                # v81：续盘也判爬升。12-01 13:14 用户实测：56 续盘（8/9 破）在最后一张未破卡上
                # 照旧退四——而这张盘前 8 张都是已赢的，杀完第 9 张=本页 9/9 全胜=刷新即升级，
                # 退四恰好人差一级卡在 56。只翻转 _raid_climb，不进降级流程（v64 语义不变）
                self._judge_climb_only(self._num_config("Raid Level", 0))

        while(self.trigger_count<=attack_num):
            self.handle_coop_invite()
            self.remember_frame()  # v60 留证：万一后面无法恢复，有现场可看

            # 每轮从画面上的「破」角标实时识别已破目标（角标在卡片右缘，按 3x3 网格归位），
            # 命中即秒级跳过，不再点击空等 6 秒超时
            broken_now = {self._personal_card_of(b) for b in self.find_feature(
                "Real_Raid_Finish", box=self.box_of_screen(0.11, 0.20, 0.88, 0.73), threshold=0.7)}
            # 注：个人页上也有同一种失败标记，但这里刻意不按它跳过（v60e 加过，用户纠正后撤回）——用户说明个人突破里
            # 打输过的卡仍能点、能再打；2026-11-29 23:02 那次"没找到进攻"的「春相续」之前已被连输两次，分不清是
            # "连输后被锁"还是别的状态，按标记跳过可能把还能再打的卡跳掉。个人页只跳过：本轮重试仍败的（dead_targets）和已破的
            if broken_now:
                saw_broken = True
            else:
                retreated = False   # v60l：盘面无破标 → 恢复退四资格，新一盘的「最后一张」还能退
                if saw_broken:
                    # v65：有破标→无破标 = 真换新盘（9/9 自动刷新或手动刷新成功）——恢复判级资格。
                    # v75：先复核一次（0.8 秒后重扫）再认——单帧识别抖动（遮挡/结算动画残留）也会
                    # 扫出空盘，2026-12-01 11:33 日志实锤同一张盘被误判"换新盘"触发判级 9 次
                    self.sleep(0.8)
                    broken_now = {self._personal_card_of(b) for b in self.find_feature(
                        "Real_Raid_Finish", box=self.box_of_screen(0.11, 0.20, 0.88, 0.73), threshold=0.7)}
                    if broken_now:
                        saw_broken = True   # 复核看到破标 → 刚才是抖动，不算换新盘
                    else:
                        saw_broken = False
                        dg_block = False
                # v65：每个新盘都判一次降级（不分正反向；机制与防死转见入口处 v65 注释）
                if not dg_block and self._num_config("Raid Level", 0) > 0:
                    _r = self._personal_downgrade(self._num_config("Raid Level", 0), group_rows,
                                                  set(), self._raid_retreat_once, downgrade_refresh)
                    if _r in ('stuck', 'cap', 'skip', 'capped'):
                        dg_block = True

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

            #退四（v60l：触发点从「正向轮的 9 号位」改为「当前这张就是盘上最后一张可打的未破卡」——方向无关）。
            #保级原理（v20=d836aeb 已核实的上游社区策略「打八留一·退四保级」）：结界等级按一页 9 目标的胜负比例
            #结算，退战=判负，每页 8胜+4退+再杀 = 保级不升级。⚠️ 退战不消耗突破券（失败不扣券，见下方战败
            #重试注释；用户两次强调勿忘）——保级零额外票耗，「进去就退」的降级打法同样零票耗。
            #旧条件 forward and count==9 只在全新盘成立（正向
            #走到 9 号位恰好是最后一张）；续盘时方向由破标分布判定（2026-11-30 16:32 实测：剩 6 破 3上3下 →
            #均值判「倒」），倒向轮永远到不了旧条件 → 整页 4 退丢失、比例变 9胜0退 → 升级（用户实测发现）。
            #已核实上游 v1.4.1~v1.4.5 的条件就是 forward and count==9（无 not retreated 护栏，那是 fork 早期
            #6f486d6ee1 加的）——即上游只覆盖了全新盘场景，续盘是盲区，不是「倒向刻意不退」的设计。
            #新条件：其余未破卡全部已标记不可挑战（或没有其余未破卡）= 当前这张就是「打最后一个」；
            #全新盘行为不变（正向走到 9 号位时同样命中）。方向判定保留原样（只管访问顺序；v20 定论勿改）。
            others_unbroken = [c for c in group_rows if c not in broken_now and c != target]
            # v71：_raid_climb（判级确定低于目标）时跳过退四，直接击杀打满 9/9 → 等级+1；
            # 到目标后判级复位 _raid_climb=False，退四保级自动恢复。置位在 _personal_downgrade。
            if all(c in dead_targets for c in others_unbroken) and not retreated and not self._raid_climb:
                retreated = True
                # v66：退四的「进去就退」与降级退战是同一段流程（点卡→进攻→战斗返回→确定→失败结算），
                # 此前是两份独立实现且已经漂移——v64 只加固了降级那份（点空补点+OCR 兜底/没进攻早退/
                # 返回键 8 秒），这份还留着「没识别到进攻仍死等 Battle_Back 5 秒」「战斗加载慢于 5 秒
                # 就判退战失败」两个旧毛病。统一走 _raid_retreat_once，以后改退战只改一处；
                # 4 次尝试照旧（失败只记日志不中断序列），退满计入运行小结（_raid_retreat_once 内 _bump）。
                for i in range(4):
                    if self._raid_retreat_once(x, y):
                        self.log_info(f"退四第 {i + 1}/4 次完成")
                    else:
                        self.log_warning(f"退四第 {i + 1}/4 次没完成（下一张继续尝试）")
            if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                 box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                 raise_if_not_found=False, time_out=6):
                if relock_once:
                    self.log_info("锁住阵容")
                    self.Lock_team((0.50, 0.70, 0.70, 0.90), lock=True)
                    relock_once = False
                self.sleep(0.5)
                self.click_relative(x, y, after_sleep=0.5)
                self.log_info(f"click: {x}, {y}")
                self.log_info("进攻")
            started = self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                              box=self.box_of_screen(0.22, 0.42, 0.99, 0.98),
                                              raise_if_not_found=False, time_out=self._ATTACK_WAIT)
            if not started:
                # v60g：模板没认出「进攻」时再点一次卡片、改用 OCR 找按钮（与寮循环同一套兜底）。
                # 依据 2026-11-29 23:02:35 日志：点了没破的 1 号卡「春相续」却报"没找到进攻"——用户说明点了就一定有
                # 进攻按钮，所以是那一下没点成（刚打完上一场、页面可能还在过渡）或按钮没被模板认出；这里兜住这两种情况
                self.click_relative(x, y, after_sleep=0.5)
                started = bool(self.wait_click_ocr(match=re.compile("进攻"), time_out=self._ATTACK_WAIT,
                                                   box=self.box_of_screen(0.22, 0.42, 0.99, 0.98)))
                if started:
                    self.log_info("模板没认出进攻按钮，再点一次卡片后用 OCR 找到了")
            if started:
                empty_streak = 0
                self.log_info(f"点击第 {target} 个")
                # v92（用户实测：突破点「进攻」也弹「该玩法次数已达本日上限」toast，点完即渲染、
                # 无转场）：旧流程会白等一整场 BattleTime 超时再把卡标死（9 卡=近半小时/盘）。
                # 点完立即探一次，命中 → 置标记，个人阶段结束（不算失败，调用方按标记干净收尾）
                if self._raid_cap_hit('个人阶段'):
                    return False

                if self.trigger_count == 1 and not team_ready:
                    self.log_info("进入检测1")
                    # 队伍已在阶段外换好（「队伍预设」面板），锁定直进战斗；万一仍停在准备界面，
                    # OCR 点右下角「准备」按钮直接开战，不再进面板重复选队
                    if self.wait_click_ocr(match=re.compile(r'准备|挑战'),
                                           box=self.box_of_screen(0.78, 0.68, 1.0, 0.95),
                                           raise_if_not_found=False, time_out=2, after_sleep=1):
                        self.log_info("首战停在准备界面，已点击准备开战")
                        relock_once = True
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
                        self.log_warning(f"第 {target} 个战斗失败，重试同一目标（第 {retry}/1 次）")
                        continue
                    dead_targets.add(target)
                    retry = 0
                    self.log_warning(f"第 {target} 个重试后仍失败，跳过")
                elif res == 3:
                    # v75：超时≠没赢——2026-12-01 11:31 那场 Battle_Success 已出（确实打赢），
                    # 但结算被遮挡/画面卡住拖到超时，旧逻辑直接把这张卡标死亡 + 触发整盘刷新，
                    # 白白浪费已赢的卡。重扫破标：目标已破 = 实际打赢，按胜利计
                    broken_rescan = {self._personal_card_of(b) for b in self.find_feature(
                        "Real_Raid_Finish", box=self.box_of_screen(0.11, 0.20, 0.88, 0.73), threshold=0.7)}
                    if target in broken_rescan:
                        res = 1
                        self.log_info(f"第 {target} 个战斗超时但目标已破（结算被遮挡拖到超时），按胜利计")
                    else:
                        dead_targets.add(target)
                        retry = 0
                        self.log_warning(f"第 {target} 个战斗超时，跳过")
                if res == 1:
                    retry = 0
                    refreshed_once = False
                    if self.count % 3 == 0:
                        # 上游在此等「勾玉结算」页的 Battle_Finish 最多 5 秒。全量日志 11/11 次超时、0 次命中
                        # （结算页已被 Find_finish 处理掉），每 3 胜白等 5 秒还刷一条误导性 WARN。
                        # v50: 改单帧尽力检测——真出现就点，没有立刻继续
                        self.log_info(f"方向={'正' if self.forward else '倒'},第 {self.count} 个挑战 ,出现了勾玉结算)")
                        if res := self.find_one('Battle_Finish', threshold=0.7,
                                                box=self.box_of_screen(0.39, 0.57, 0.62, 0.88)):
                            self.sleep(1)
                            self.click(res, after_sleep=1)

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
                # 打完第9个翻面换向（v20=d836aeb 定论：只影响访问顺序 正=1→9/倒=9→1，是续盘恢复设计，勿按冗余修）。
                # v60l 起退四不再依赖方向（见上方退四块说明）——翻面纯粹为了让续盘从更可能「未破」的一端开始。
                # 方向不持久化：重启后按「破」角标分布重新判定续打方向。
                # 绕盘≠棋盘刷新，死亡标记保留至真刷新（try_refresh_board）时清除
                self.forward = (not self.forward)
                retreated = False
            self.count = self.count%9 + 1
            self.trigger_count+=1
            self._grind_rest("结界突破")  # v48: 时间制短休（原 RandomSleep 按场数休息废弃）
        return True

    # 寮页左下「阵容」木牌按钮（金色挂锁图标 ≈0.17,0.86；搜索框覆盖整个按钮）
    _RYOU_LOCK_BOX = (0.12, 0.78, 0.30, 0.95)

    @staticmethod
    def _ryou_lock_mask(mat):
        """菱形 mask（v60o）：模板按整个图标（菱形底+挂锁）裁，但只让菱形内部的像素参与匹配。
        原因：图标外围的面板底色会变——11-29 深棕 → 11-30 米黄（结界板块外观随等级/日期变化），
        v55 无 mask 模板跨天只剩 0.533（两种图标都认不出）；而菱形内部的图标像素跨天逐像素一致
        （差分热图实测，11-29 与 11-30 锁图标本体零差异）。菱形取 (半宽35, 半高32)/0.97 内缩，
        已锁/未锁两种菱形都罩住：masked 实测 已锁浅底三张 1.000 / 已锁深底 0.985 / 未锁 1.000，
        跨状态与其它页面全部 ≤0.36。框架 find_feature(mask_function=) → cv2.matchTemplate(mask=)
        走 TM_CCOEFF_NORMED（cv2 5.1 实测支持）。"""
        h, w = mat.shape[:2]
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        keep = (np.abs(xs - w / 2) / (w * 0.4375) + np.abs(ys - h / 2) / (h * 0.4444)) <= 0.97
        out = np.zeros((h, w), np.uint8)
        out[keep] = 255
        return out

    def _ryou_lock_state(self, time_out=2.0):
        """寮页阵容锁状态 → ('locked' | 'unlocked' | None, 命中框)。
        成对专用模板（v60o 重裁自 (282,890) 80x72 + 菱形 mask `_ryou_lock_mask`；v55 版因面板底色
        跨天变化而失效，见 mask 注释）：已锁=蓝紫菱形底闭合挂锁、未锁=深色菱形底敞开挂锁。
        masked 实测：同状态 1.00（跨面板底色 0.985）/ 跨状态 ≤0.36 / 其它页面 ≤0.34 → 阈值 0.8。
        两种图标都没认出返回 (None, None)，调用方不动按钮。
        ⚠️ 历史教训（勿重蹈）：RealmRaid_Ryou_Lock_1600x900_245_748 是从 3.6 倍放大调试图裁的，比真实
        图标大 40%，两条分支的锁检测自 v25 起从未生效；v55 换成对模板后仍未生效（裁松了，底色一变就崩）。"""
        def scan():
            hits = self.find_feature(['RealmRaid_Ryou_Lock', 'RealmRaid_Ryou_Not_Lock'], threshold=0.8,
                                     box=self.box_of_screen(*self._RYOU_LOCK_BOX),
                                     mask_function=self._ryou_lock_mask)
            return max(hits, key=lambda b: b.confidence) if hits else None

        hit = self.wait_until(scan, time_out=time_out, settle_time=0, raise_if_not_found=False)
        if hit is None:
            return None, None
        return ('locked' if hit.name == 'RealmRaid_Ryou_Lock' else 'unlocked'), hit

    _RYOU_COUNT_BOX = (0.10, 0.775, 0.18, 0.055)   # 寮页左下角「击败次数：x/6」：x, y, 宽, 高（相对坐标）

    def _ryou_attempts(self):
        """寮页左下角「击败次数 x/6」= 剩余可进攻次数 → int；读不到返回 None。
        2026-11-30 三张截图 3/3 读出（置信度 1.0；全角冒号）；卡片面板开着时这块区域仍可见。
        ⚠️ 框架 box_of_screen(x, y, to_x, to_y, width=, height=) 的第 3、4 个位置参数是终点坐标——宽高必须用关键字传
        （v60b 按位置传成了 to_x/to_y，框宽为负、什么都读不到）。"""
        try:
            x, y, w, h = self._RYOU_COUNT_BOX
            hits = self.ocr(match=re.compile(r'击败次数[:：]\s*\d\s*/\s*\d'),
                            box=self.box_of_screen(x, y, width=w, height=h)) or []
            for b in hits:
                m = re.search(r'(\d)\s*/\s*(\d)', b.name or '')
                if m:
                    return int(m.group(1))
        except Exception as e:
            self.log_warning(f"读取寮突破剩余次数失败: {e}")
        return None

    def _ryou_reenter(self):
        """卡片面板还开着时回主页再进寮页（把它关掉）。面板开着时页面的 ✕ 不一定生效——2026-11-30 12:48 日志里
        「次数耗尽」后 Cancel_Old 没关掉页面，是 Back_Home 的兜底循环绕回主页的。"""
        self.log_info("回主页后重新进入寮突破页（关掉卡片面板）")
        self.Back_Home()
        if self.RealmRaid_page():
            self.click_relative(0.95, 0.6)  # 右侧「阴阳寮」页签（同 _raid_alternation.enter('ryou')）
            self.sleep(0.5)

    # ---------- 寮突破「已失败的卡不再打」（v60c，用户要求） ----------
    # 两种识别，互相补充：
    #   ① 名单记忆：本任务打输过的寮名记进 <配置目录>/ryou_failed.json（按游戏日 05:00 换日），再进页面按名字跳过。
    #      不依赖新素材，但只认得出本任务自己输过的卡。
    #   ② 画面标记：卡片右上角的失败标记模板 RealmRaid_Ryou_Fail——一支金箭头朝左下、深色箭杆、红羽，插在暗红三角+金色缎带上；
    #      「破」标是箭穿写着「破」的白纸标签，两者都有金箭头和红羽，所以模板取整个标记才分得开。模板从 2026-11-30 14-28-22
    #      原生截图的第 1 张卡裁出（用户指出那张就是输过的），在 35 张截图上验证：4 处真实失败标记全部命中（0.98~1.00）、
    #      零误报，带「破」标的页面最高 0.57。个人突破页上也有同一种标记（22-05-52 / 23-02-58），但个人循环**不**按它跳过
    #      （用户：个人突破里打输过的卡也能再打；见 realmraid_battle 里的说明）。
    _RYOU_FAIL_FEATURE = 'RealmRaid_Ryou_Fail'
    _RYOU_FAIL_BOX = (0.32, 0.16, 0.87, 0.92)          # 寮页失败标记搜索框 x1, y1, x2, y2（上沿比「破」标框高：标记顶在 y≈0.184）
    _RYOU_NAME_X = (0.395, 0.655)           # 两列卡片上寮名区域的 x 起点（2026-11-30 14-26-06 截图：名字在头像右侧）
    _RYOU_NAME_Y = (0.215, 0.405, 0.595, 0.78)   # 四行卡片上寮名区域的 y 起点
    _RYOU_NAME_W, _RYOU_NAME_H = (0.135, 0.15), 0.07   # 右列稍宽：6 个字的长名（如「桂花奶盖四季春」）末字在 x≈0.784

    def _failed_marks(self, card_of, box):
        """画面上带失败标记的卡号集合。card_of(命中框) → 卡号；box = (x1, y1, x2, y2)。模板不在资产目录 → 空集。"""
        if not self.feature_exists(self._RYOU_FAIL_FEATURE):
            return set()
        return {card_of(b) for b in self.find_feature(self._RYOU_FAIL_FEATURE,
                                                      box=self.box_of_screen(*box), threshold=0.8)}

    def _personal_card_of(self, b):
        """个人突破页：把卡片右缘的「破」标命中按中心位置归到 3x3 网格的 1~9 号。"""
        bx = (b.x + b.width / 2) / self.frame.shape[1]
        by = (b.y + b.height / 2) / self.frame.shape[0]
        col = 0 if bx < 0.38 else (1 if bx < 0.66 else 2)
        row = 0 if by < 0.39 else (1 if by < 0.575 else 2)
        return row * 3 + col + 1

    def _ryou_card_of(self, b):
        """把卡片右上角的一个标记命中（「破」/失败）按中心位置归到 1~8 号卡（2 列 × 4 行）。"""
        bx = (b.x + b.width / 2) / self.frame.shape[1]
        by = (b.y + b.height / 2) / self.frame.shape[0]
        col = 0 if bx < 0.66 else 1
        row = 0 if by < 0.34 else (1 if by < 0.53 else (2 if by < 0.72 else 3))
        return row * 2 + col + 1

    def _ryou_card_name(self, card):
        """读第 card 张卡上的寮名（OCR，去掉空白）；读不到返回 ''。"""
        row, col = (card - 1) // 2, (card - 1) % 2
        try:
            # 宽高必须用关键字传（框架 box_of_screen 的第 3、4 个位置参数是终点坐标）
            hits = self.ocr(box=self.box_of_screen(self._RYOU_NAME_X[col], self._RYOU_NAME_Y[row],
                                                   width=self._RYOU_NAME_W[col], height=self._RYOU_NAME_H), threshold=0.6) or []
        except Exception:
            return ''
        if not hits:
            return ''
        return re.sub(r'\s+', '', max(hits, key=lambda b: b.confidence).name or '')

    @staticmethod
    def _ryou_game_day(now=None):
        """寮突破 05:00 换日（21 点后到次日 5 点前不限次数，见 OAS has_ticket）：返回 (now-5h) 的日期。"""
        d = (now or datetime.now()) - timedelta(hours=5)
        return f'{d.year:04d}-{d.month:02d}-{d.day:02d}'

    @staticmethod
    def _ryou_failed_path():
        from ok.util.config import Config
        return os.path.join(Config.config_folder, 'ryou_failed.json')

    def _ryou_failed_today(self):
        """今天（按 05:00 换日）打输过的寮名；文件缺失/是别的日子的/损坏 → 空集。"""
        try:
            with open(self._ryou_failed_path(), encoding='utf-8') as f:
                data = json.load(f)
            if data.get('day') == self._ryou_game_day():
                return {str(n) for n in data.get('names') or []}
        except Exception:
            pass
        return set()

    def _ryou_failed_add(self, name):
        """把打输的寮名记进今日名单（名字为空就不记）。"""
        if not name:
            return
        try:
            names = self._ryou_failed_today()
            if name in names:
                return
            names.add(name)
            path = self._ryou_failed_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'day': self._ryou_game_day(), 'names': sorted(names)}, f, ensure_ascii=False, indent=2)
            self.log_info(f"已记入今日寮突破失败名单：{name}")
        except Exception as e:
            self.log_warning(f"写入寮突破失败名单失败: {e}")

    def ryoutoppa_battle(self):
        self.ryou_certainly_done = False  # 战斗结束（对手全部打完）时置 True；次数耗尽/挑战失败保持 False 以便下轮再查恢复
        self.count = 1
        # v55: trigger_count 此前不重置——个人阶段打完 k 场后它是 1+k，下面「进入检测1」(==1) 与
        # 第二战补锁 (==2) 两道门全部错位/跳过（个人 0 场时恰好正常，所以一直没暴露）
        self.trigger_count = 1
        # 8 张寮卡 = 2 列 × 4 行（2026-11-30 04-10-36 / 04-42-08 两张真实 1920x1080 截图：卡片行 y≈0.19~0.36 /
        # 0.38~0.55 / 0.57~0.74 / 0.75~0.90；「破」标中心 x≈0.55 / 0.81，y≈0.25 / 0.44 / 0.63 / 0.81）。
        # v60 之前只有上两行 4 个目标
        group_rows = {
            1: (0.40, 0.20, 0.57, 0.35),
            2: (0.67, 0.21, 0.83, 0.35),
            3: (0.40, 0.40, 0.56, 0.53),
            4: (0.67, 0.39, 0.83, 0.53),
            5: (0.40, 0.59, 0.56, 0.72),
            6: (0.67, 0.59, 0.83, 0.72),
            7: (0.40, 0.775, 0.56, 0.895),
            8: (0.67, 0.775, 0.83, 0.895),
        }
        unlocked_by_us = False
        if self.config["Preset Enable"]:
            # 队伍已在进页后用页面右下角的「队伍预设」换好（_raid_alternation，v58），全程保持上锁直进战斗；这里兜底确保上锁（手动解锁过也能纠正）。
            # 只认图标：认出「未锁」才点（点的是图标自身的检测框=「阵容」按钮=上锁），两种都没认出就不动——
            # 万一实际未锁：点卡片→进攻停在准备界面，由下方「进入检测1」点准备开战，
            # 并在第二战前由 unlocked_by_us 逻辑补锁
            self.wait_feature('RealmRaid_Feature', threshold=0.7,
                              box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                              raise_if_not_found=False, time_out=6)
            state, box = self._ryou_lock_state()
            if state == 'locked':
                self.log_info("寮阵容已锁定")
            elif state == 'unlocked':
                self.click(box, after_sleep=0.8)
                if self._ryou_lock_state(time_out=3)[0] == 'locked':
                    self.log_info("寮阵容原本未锁，已点击「阵容」上锁")
                else:
                    self.log_warning("点击「阵容」后未确认上锁图标；若停在准备界面会由「进入检测1」开战并补锁")
            else:
                self.log_info("寮阵容锁图标未识别（两种图标都没到 0.8），不动；若实际未锁会走准备界面自动开战并补锁")
                self.snapshot("寮页-锁图标未识别")  # v60 留证：2026-11-30 12:45 实战出现过一次，当时没有画面可查
        # v76：旧 Lock Team Enable 解锁分支（首战准备面板换寮队）删除——寮队与个人队同样只走
        # 「队伍预设」面板（v58），进场保持上锁

        # v60 重写（起因：2026-11-30 12:45 实战——连续 6 胜全打第 1 张卡；以及读码发现的下面两个问题）：
        #   ① 原来只打第 1~4 张卡，且当前这张卡点不出进攻时直接 return False / 判「次数耗尽」，整个寮阶段就此结束
        #   ② 只把上两行 4 张卡当目标，下两行永远不打
        # 寮突破按次数打（2026-11-30 用户说明 + 14-26-06 / 14-28-07 / 14-28-22 三张截图）：
        #   左下角「击败次数 x/6」是剩余次数；点一张卡弹出它的面板，面板里「进攻」按钮始终存在——有次数是橙色，
        #   没次数是灰色，点了只出提示、不进战斗。所以判断顺序是：破标（哪些卡已破，按标的位置归卡）→ 剩余次数 →
        #   点卡 → 点「进攻」→ 进没进战斗。没进战斗且没次数 = 次数耗尽；没进战斗但还有次数 = 这张卡打不了，换下一张。
        #   ③（v60c，用户要求）已经失败的卡不要再试：进页面时跳过带失败标记的卡和今日名单里打输过的寮名；
        #      本轮打输的卡只重试一次——否则每次开任务都会把前面几张打不过的卡重新输一遍，既费时间又白扣击败次数
        #      （不设"输满 N 张就收手"，用户明确不要）
        # 打赢继续打同一张（集中打穿）；打输/超时：同一张重试一次（重试不受失败标记/名单限制——输一场后标记可能立刻
        # 出现，不绕开的话重试永远不会发生），再输就记入 skipped 并把寮名记进今日失败名单；打不了的卡记入 skipped
        skipped = set()
        retried = set()        # 本次会话里已经重试过一次的卡
        retry_target = 0       # 刚打输、正等着重试一次的卡号
        failed_today = self._ryou_failed_today()   # 之前别的会话里打输过的寮名：进页面就不再试
        while True:
            self.handle_coop_invite()
            self.remember_frame()  # v60 留证
            if self.wait_feature('RealmRaid_Feature', threshold=0.7,
                                 box=self.box_of_screen(0.40, 0, 0.65, 0.25),
                                 raise_if_not_found=False, time_out=6):
                self.log_info("进入突破页面")
            else:
                self.log_info('找不到突破')
            stamps = self.find_feature("Real_Raid_Finish",
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                       threshold=0.7)
            lens = len(stamps)
            self.log_info(f"当前已经检测到{lens}已经击破")
            if lens >= 8:
                self.log_info("战斗结束")
                self.ryou_certainly_done = True
                self.snapshot("寮页-全破")
                return True
            broken = {self._ryou_card_of(b) for b in stamps}  # 与个人突破同一做法：按「破」标中心位置归到 2 列 × 4 行
            # v60n：每轮先读剩余次数——0（且 21 点前）直接判次数耗尽，不再点卡试进攻。旧行为只靠「点进攻后面板
            # 还在」兜底，次数打完后的最后一轮必然白点一张卡+一次进攻（2026-11-30 17:17 实测多花约 4 秒；用户：
            # 次数本来就能提前判断，别延后多操作几步）。读不到（None）不挡流程，仍由下方面板检查兜底。
            if datetime.now().hour < 21:
                left_now = self._ryou_attempts()
                if left_now == 0:
                    self.log_info("次数耗尽结束战斗")
                    self.snapshot("寮页-次数耗尽")
                    return True
            if retry_target:
                # 上一场刚打输的那张卡：重试一次，不受失败标记/名单限制（见上方说明）
                target, name = retry_target, self._ryou_card_name(retry_target)
                retry_target = 0
                self.log_info(f"重试第 {target} 个")
            else:
                failed_marks = self._failed_marks(self._ryou_card_of, self._RYOU_FAIL_BOX)  # 之前打输过的卡
                if failed_marks:
                    self.log_info(f"画面上带失败标记的卡：{sorted(failed_marks)}，不打")
                todo = [c for c in group_rows if c not in broken and c not in skipped and c not in failed_marks]
                if not todo:
                    self.log_warning(f"没有可挑战的寮突破对手（已破 {lens} 张，其余不可挑战）")
                    self.snapshot("寮页-无可挑战对手")
                    return False
                # 之前打输过的寮按名字跳过，不点（寮名读不出的卡照常打）
                target, name = 0, ''
                for c in todo:
                    n = self._ryou_card_name(c)
                    if n and n in failed_today:
                        self.log_info(f"第 {c} 个「{n}」今天已打输过，跳过")
                        skipped.add(c)
                        continue
                    target, name = c, n
                    break
                if not target:
                    self.log_warning(f"没有可挑战的寮突破对手（已破 {lens} 张，其余今天都打输过）")
                    self.snapshot("寮页-无可挑战对手")
                    return False
            if unlocked_by_us and self.trigger_count == 2:
                # 解锁是我们点的，第二次战斗前点回去锁住（后续战斗直进不再等准备面板）
                if self.wait_click_ocr(match=re.compile(r'阵容'),
                                       box=self.box_of_screen(*self._RYOU_LOCK_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=0.5):
                    self.log_info("已点击阵容按钮重新锁住阵容")
                unlocked_by_us = False
            x, y = self._rect_random_point(group_rows[target])
            self.sleep(1)
            self.click_relative(x, y, after_sleep=0.5)
            started = False
            if self.wait_click_feature('RealmRaid_Attack', threshold=0.7,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92),
                                       raise_if_not_found=False, time_out=self._ATTACK_WAIT):
                self.log_info(f"挑战第 {target} 个")
                self.sleep(0.3)
                started = True
            else:
                self.click_relative(x, y, after_sleep=0.5)
                if self.wait_click_ocr(match=re.compile("进攻"),
                                       time_out=self._ATTACK_WAIT,
                                       box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                    self.log_info(f"挑战第 {target} 个")
                    started = True
            if not started:
                # 「进攻」按钮始终在卡片面板里——找不到只说明这一下没点到卡、面板没弹出来，直接换下一张
                self.log_info(f"点了第 {target} 张卡没有弹出进攻面板，换下一张")
                self.snapshot(f"寮页-第{target}个未弹面板")
                skipped.add(target)
                continue
            # v92: 上限时点「进攻」只弹「该玩法次数已达本日上限」toast、面板还开着——不限时段先探
            # toast（下面的「面板还在」检查只在 21 点前走，上限却随时可能命中），命中即干净收尾
            if self._raid_cap_hit('寮阶段'):
                return True
            if datetime.now() < datetime.now().replace(hour=21, minute=0, second=0, microsecond=0) \
                    and self.ocr(match=re.compile("进攻"),
                                 box=self.box_of_screen(0.32, 0.18, 0.87, 0.92)):
                # 点了「进攻」面板还在 = 没进战斗。剩余次数用来区分原因（读不到次数时沿用旧判断：当作次数耗尽）
                left = self._ryou_attempts()
                if left:
                    self.log_warning(f"第 {target} 个点了进攻没进战斗（剩余次数 {left}），这张卡不可挑战，换下一张")
                    self.snapshot(f"寮页-第{target}个未开战")
                    skipped.add(target)
                    self._ryou_reenter()  # 面板还开着：回主页再进寮页把它关掉
                    continue
                self.log_info("次数耗尽结束战斗")
                self.snapshot("寮页-次数耗尽")
                return True

            if self.trigger_count == 1:
                self.log_info("进入检测1")
                # 队伍已在阶段外换好（「队伍预设」面板），锁定直进战斗；万一停在准备界面则点「准备」直接开战
                if self.wait_click_ocr(match=re.compile(r'准备|挑战'),
                                       box=self.box_of_screen(0.78, 0.68, 1.0, 0.95),
                                       raise_if_not_found=False, time_out=2, after_sleep=1):
                    self.log_info("首战停在准备界面，已点击准备开战")
                    # 解锁态开战，第二战前由既有 unlocked_by_us 逻辑点「阵容」锁回
                    unlocked_by_us = True

                self.log_info("检测是否为自动")
                self.change_auto(self.green, self.GreenNum)
            else:
                self.click_green(self.green, self.GreenNum)

            res = self.Find_finish(self.BattleTime)
            if res == 1:
                self.log_info(f"第{target}个 挑战成功，继续")
                self.count += 1
                self.trigger_count += 1
                self._grind_rest("寮突破")  # v48: 时间制短休（原 RandomSleep 按场数休息废弃）
            elif res in (2, 3):
                # v60c：本轮打输/超时的卡只重试一次；再输就本轮不再打，并把寮名记进今日失败名单
                why = "挑战失败" if res == 2 else "挑战超时"
                self.trigger_count += 1
                if target not in retried:
                    retried.add(target)
                    retry_target = target
                    self.log_warning(f"第{target}个 {why}，重试一次")
                    continue
                skipped.add(target)
                self.snapshot(f"寮页-第{target}个失败")  # 留证：这张卡的失败标记长什么样
                self.log_warning(f"第{target}个 重试仍{why}，本轮不再打" + (
                    f"，记入今日失败名单「{name}」" if name else "（寮名没读出，下次进页面没法按名字跳过）"))
                self._ryou_failed_add(name)
