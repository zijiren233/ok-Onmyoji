import re
import time

from src.tasks.BaseBattleTask import BaseBattleTask

_TITLE_RE = re.compile('阴界之门')
_READY_RE = re.compile('准备')
# 模式结算页（实机 19:27 定版）：手动退出与 70 层自然结束落同一页——
# 「胜利 / 共击退了58轮妖怪 / 奖励将通过邮件发送 / 点击屏幕继续」
_SETTLE_RE = re.compile('共击退了|奖励将通过邮件')


class GateTask(BaseBattleTask):
    """寮内阴界之门：周五~周日 17:00-23:00 开放（神社排期卡），每日一次。

    流程：庭院 → 阴阳寮 → 寮首页入口横幅 / 神社排期卡（两态落位兼容）→ 寮活动地图
    点右下「阴界之门 攻打中」横幅 → 主界面（可选队伍预设出战）→ 挑战 → 轮数确认弹窗
    （确定=从寮进度轮开打 / 取消=从第 1 轮，配置「从寮进度开始」默认确定）→
    协战队伍房间 → 点右下挑战 → 标准准备页 → 准备连战。配目标轮数：打满该轮即点
    左上退出图标+确认弹窗结算收工；未配目标打满 70 层自然结束——两路共同落
    「胜利 共击退了N轮妖怪」模式结算页，点屏幕继续回主界面收工。
    """

    TEAM_SESSION = True  # 协战房间多人玩法，休息/摸鱼/抖动一律不做

    README = """## 任务说明
寮内阴界之门：周五~周日 17:00-23:00 开放，每日一次。进阴阳寮 → 寮首页入口横幅或
神社排期卡 → 寮活动地图 → 阴界之门主界面 → 挑战 → 协战队伍房间 → 准备连战。
## 要点
- **预设换队**：开启后在主界面「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍），
  换队失败即结束任务；该场景没有阵容锁定功能，预设出战后进挑战手动点准备。
- **轮数确认弹窗**：点挑战后游戏会问「是否要从 N 轮战斗开始进行挑战？」——
  「从寮进度开始」开=点确定（从寮进度轮开打），关=点取消（从第 1 轮开始打）。
- **目标轮数**：按绝对轮数计（主界面「开始轮数」+本次打完轮数；取消开打则从 1 起算），
  打完该轮（含）即点左上角退出图标，确认弹窗（「退出后根据当前消灭数立即结算奖励」）
  点确定；0=不限制。开打前开始轮数读不到时，从弹窗文案兜底解析，
  再读不到则放弃本次限制照常打满。
- 连战轮数由寮进度决定（消灭轮数上限 70）：打满 70 层游戏自动结束，提前退出与打满
  落同一「胜利 共击退了N轮妖怪」结算页，点屏幕继续回主界面即收工；准备鼓出现即点。"""

    FLOW_CHART = [
        ("start", "启动：日常-寮内-阴界之门"),
        ("step", "回主页 → 进阴阳寮 → 寮首页入口横幅 / 神社排期卡（两态兼容）"),
        ("step", "寮活动地图点右下「阴界之门 攻打中」横幅"),
        ("dec", "按钮位已变为「今日已挑战」?", [
            ("是", [("step", "今日已完成，直接收尾")]),
            ("否", [
                ("dec", "开启「预设换队」?", [
                    ("是", [("step", "主界面「队伍预设」面板按「队伍名」选队出战", "失败直接结束任务")]),
                    ("否", []),
                ]),
                ("step", "点「挑战」→ 轮数确认弹窗按配置选 确定/取消"),
                ("step", "协战队伍房间 → 点右下挑战 → 标准准备页"),
                ("loop", "准备连战循环（时限 60 分钟，可配目标轮数提前收工）", [
                    ("step", "准备鼓出现即点 → Find_finish 等每轮结算"),
                    ("dec", "达到目标轮数（打完该轮（含））?", [
                        ("是", [("step", "等下一轮准备页落定 → 点左上退出图标 → 确认弹窗点确定 → 结算页点屏幕继续 → 回主界面收工")]),
                        ("否", [("step", "继续下一轮；打满 70 层自动结束 → 结算页点屏幕继续收工")]),
                    ]),
                    ("step", "主界面标题回归 → 收工"),
                ]),
            ]),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    GATE_CARD_BOX = (0.05, 0.50, 0.50, 0.72)       # 神社排期板「阴界之门」卡
    MAP_BANNER_BOX = (0.85, 0.80, 1.0, 1.0)        # 寮活动地图右下「阴界之门 攻打中」横幅
    MAP_BANNER_FALLBACK_RECT = (0.94, 0.87, 0.96, 0.89)  # 横幅 OCR 未命中时的矩形随机兜底点
    MAIN_TITLE_BOX = (0.38, 0.03, 0.60, 0.16)      # 主界面标题「阴界之门」
    MAIN_CHALLENGE_BOX = (0.25, 0.81, 0.36, 0.90)  # 主界面「挑战」
    PRESET_ENTRY_BOX = (0.095, 0.80, 0.163, 0.93)  # 主界面「队伍预设」入口标签（框紧贴该标签，
                                                   # 排除右侧相邻的「式神录」，宽框会把两个标签
                                                   # 读成一块导致点中点落进式神录）
    PRESET_ENTRY_POINT = (0.130, 0.858)            # 「队伍预设」图标中心（点击固定走这里，
                                                   # 标签文字只是可见性校验，标签本身未必可点）
    POPUP_TEXT_BOX = (0.30, 0.38, 0.70, 0.48)      # 轮数确认弹窗正文
    POPUP_OK_BOX = (0.52, 0.55, 0.66, 0.66)        # 弹窗「确定」
    POPUP_CANCEL_BOX = (0.34, 0.55, 0.48, 0.66)    # 弹窗「取消」
    ROOM_TITLE_BOX = (0.04, 0.01, 0.20, 0.11)      # 房间「协战队伍」标题
    # 房间右下金色「挑战」徽记固定位（量测记录保留，点击已改走下方 ROOM_CHALLENGE_RECT）
    ROOM_CHALLENGE_POINT = (0.95, 0.86)
    ROOM_CHALLENGE_RECT = (0.93, 0.84, 0.97, 0.88)  # 同位矩形随机点击口径（中心=旧点；艺术字体
                                                    # OCR 读不出、模板也不同款，跳转成功由准备鼓出现校验兜底）
    READY_BOX = (0.84, 0.71, 0.99, 0.97)           # 准备鼓（与 matched_room 同位）
    ALREADY_BOX = (0.18, 0.75, 1.0, 0.98)          # 主界面「挑战/已挑战」状态同框检测（底部长条：
                                                   # 已挑战时按钮原位变为「今日已挑战」）
    ROUND_PILL_BOX = (0.56, 0.83, 0.74, 0.92)      # 主界面「开始轮数 36」药丸（只开打前读一次）（底部长条全覆盖，
                                                   # 挑战按钮位与右下徽记位两种渲染都扫到）
    # 模式结算页锚文本带（「共击退了58轮妖怪」y0.360-0.446 /「奖励将通过邮件发送」
    # y0.597-0.647，实机 19:27）；左上退出按钮复用基类 BATTLE_EXIT_RECT +
    # _exit_via_topleft_confirm（与契灵结契战斗内退出同钮同弹窗版式）
    MODE_SETTLE_BOX = (0.30, 0.34, 0.92, 0.67)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-阴界之门"
        self.description = "寮内阴界之门，周五~周日 17:00-23:00 开放，每日一次；多人玩法全程不休息、不摸鱼"
        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
            "Start From Progress": True,
            "Target Round": 0,
        })
        self.config_type.update({
            "Target Round": {"min": 0, "max": 70},
        })
        self.config_description.update({
            "Preset Enable": "预设换队：主界面「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍），"
                             "换队失败即结束任务；该场景没有阵容锁定功能，预设出战后进挑战再手动准备",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队，按当前阵容战斗",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
            "Start From Progress": "轮数确认弹窗的选择：开=点「确定」（从寮进度轮开打，如 36 轮）；"
                                   "关=点「取消」（从第 1 轮开始打）",
            "Target Round": "目标轮数：按绝对轮数计（主界面「开始轮数」+本次打完轮数；取消开打则从 1 起算），"
                            "打完该轮（含）后收工；0=不限制，打满整场为止",
        })
        # 阴界之门单轮连战耗时较长，战斗超时默认提到 900 秒（基类默认 180 秒不够用）
        self.default_config["BattleTime"] = 900
        self.config_type["BattleTime"] = {"min": 60, "max": 1800}
        self.config_description["BattleTime"] = (
            "单轮连战的战斗超时时间，默认 900 秒；打得更慢可调大，"
            "超时该轮留证按失败记账并尽快结束本次连战")
        # 每日一次连战，次数与时限记账都不适用；多人玩法永不触发伪装人类
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()

            if not self.gate_page():
                self.log_warning("没有进入阴界之门页面")
                self._back_home_after_task()
                return False
            return self.battle()
        finally:
            self.log_summary(t0, "阴界之门小结")

    def gate_page(self):
        """进阴阳寮并到达阴界之门主界面；落位可能是寮首页或神社页，两态都兼容。"""
        if not self.wait_click_feature('YinYang_Lodge', threshold=0.7,
                                       box=self.B('YinYang_Lodge'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到阴阳寮入口")
        self.info_set("步骤", "进入阴阳寮")
        # 寮首页入口横幅与神社排期卡都宽框先试 OCR「阴界之门」
        if self.wait_click_ocr(match=_TITLE_RE, box=self.box_of_screen(0.0, 0.10, 0.60, 0.75),
                               raise_if_not_found=False, time_out=3, after_sleep=1):
            self.log_info("寮内找到阴界之门入口")
            return self._to_gate_main()
        # 兜底：底栏神社 → 排期板卡片
        if not self.wait_click_feature("YinYang_Shrine", threshold=0.7,
                                       box=self.box_of_screen(0.65, 0.83, 0.76, 0.99),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到神社入口")
        if not self.wait_click_ocr(match=_TITLE_RE, box=self.box_of_screen(*self.GATE_CARD_BOX),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("神社排期板上没有阴界之门（可能不在开放时段）", screenshot=True)
            return False
        return self._to_gate_main()

    def _to_gate_main(self):
        """寮活动地图 → 点右下「阴界之门 攻打中」横幅 → 主界面（标题复核）。
        横幅点击走基类 click_entry_confirm 单源（转场 2-4s，确认窗 4s；被吞补点一次）。"""
        self.info_set("步骤", "寮活动地图")
        if not self.wait_ocr(match=re.compile('攻打中'), box=self.box_of_screen(*self.MAP_BANNER_BOX),
                             raise_if_not_found=False, time_out=8):
            self.log_warning("寮活动地图上没找到「阴界之门 攻打中」横幅", screenshot=True)
            return False
        banner = self.ocr(match=_TITLE_RE, box=self.box_of_screen(*self.MAP_BANNER_BOX))
        if banner:
            def click():
                self.click_box(banner[0], after_sleep=0.5)
        else:
            # 横幅 OCR 命中失败时按横幅带内固定点矩形随机兜底
            def click():
                self.click_rect_random(self.MAP_BANNER_FALLBACK_RECT, after_sleep=0.5)
        if not self.click_entry_confirm(
                click,
                lambda: bool(self.wait_ocr(match=_TITLE_RE,
                                           box=self.box_of_screen(*self.MAIN_TITLE_BOX),
                                           raise_if_not_found=False, time_out=0.3)),
                window=4.0):
            self.log_warning("点了入口横幅但没等到主界面标题", screenshot=True)
            return False
        self.log_info("进入阴界之门主界面")
        return True

    def battle(self):
        """主界面 → 挑战 → 房间 → 准备连战；返回是否完成本次每日。
        所有退出路径统一回主页收尾（_back_home_after_task：挤下线守卫+停止打断补试）。"""
        try:
            # 「挑战/已挑战」同框等待：可挑战时字样一出现即走挑战分支（零空等），
            # 已挑战即时判定收工；wait_ocr 同时覆盖落位转场的出现延迟。
            # 已挑战时按钮原位文案是「今日已挑战」，靠 re.search 子串语义命中「已挑战」
            hit = self.wait_ocr(match=re.compile('已挑战|挑战'),
                                box=self.box_of_screen(*self.ALREADY_BOX),
                                raise_if_not_found=False, time_out=4)
            if not hit:
                self.log_warning("主界面没等到「挑战」或「已挑战」", screenshot=True)
                return False
            if any('已挑战' in h.name for h in hit):
                self.log_info("今日阴界之门已挑战，无需再打")
                return True
            self.info_set("步骤", "主界面准备")
            # 目标轮数按绝对轮数计：开始轮数（主界面药丸，弹窗文案兜底）+ 本次打完的轮数。
            # 「从寮进度开始」关=点取消，必从第 1 轮起算（无弹窗时寮进度本身就是第 1 轮），
            # 不读药丸也不按药丸预检——否则寮进度读数 ≥ 目标会误判「无需开打」整天空过
            target = int(self.config.get("Target Round") or 0)
            start_from_progress = bool(self.config.get("Start From Progress"))
            if not target:
                start_round = None
            elif start_from_progress:
                start_round = self._read_start_round()
                if start_round is None:
                    self.log_warning("开了目标轮数但没读到「开始轮数」，稍后从轮数弹窗兜底解析", screenshot=True)
                elif start_round >= target:
                    self.log_info(f"开始轮数 {start_round} 已到目标轮数 {target}，无需开打")
                    return True
            else:
                start_round = 1
            if team_name := self._preset_swap_team():
                if not self.switch_team_by_page_panel(
                        team_name,
                        str(self.config.get("Group Name") or "").strip(),
                        entry_box=self.PRESET_ENTRY_BOX,
                        entry_point=self.PRESET_ENTRY_POINT,
                        # 分组列延伸到面板底 ≈0.74（行距 ≈0.07，旧值 0.42 连分组3 的
                        # 中心 ≈0.44 都盖不住）；底端「队伍预设/式神录」图标行 ≈0.90 需排除
                        group_box=(0.02, 0.25, 0.12, 0.74),
                        name_box=(0.13, 0.25, 0.45, 0.72),
                        go_box=(0.23, 0.70, 0.33, 0.79)):
                    self.log_warning("阴界之门「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                    return False
            if not self.wait_click_ocr(match=re.compile('挑战'), box=self.box_of_screen(*self.MAIN_CHALLENGE_BOX),
                                       raise_if_not_found=False, time_out=4, after_sleep=1):
                self.log_warning("找不到主界面「挑战」按钮", screenshot=True)
                return False
            # 轮数确认弹窗（寮进度>1 时出现）：按配置点 确定/取消，两者都会进组队
            hit = self.wait_ocr(match=re.compile('战斗开始进行挑战'), box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                                raise_if_not_found=False, time_out=3)
            if hit:
                if target and start_from_progress and start_round is None:
                    m = re.search(r'从\s*第?\s*(\d+)\s*轮', hit[0].name)
                    if m:
                        start_round = int(m.group(1))
                        self.log_info(f"从弹窗文案兜底解析到开始轮数 {start_round}")
                if start_from_progress:
                    self.log_info("轮数确认：点「确定」（从寮进度轮开打）")
                    self.wait_click_ocr(match=re.compile('确定'), box=self.box_of_screen(*self.POPUP_OK_BOX),
                                        raise_if_not_found=False, time_out=3, after_sleep=1)
                else:
                    self.log_info("轮数确认：点「取消」（从第 1 轮开始）")
                    self.wait_click_ocr(match=re.compile('取消'), box=self.box_of_screen(*self.POPUP_CANCEL_BOX),
                                        raise_if_not_found=False, time_out=3, after_sleep=1)
            # 协战队伍房间 → 点右下挑战徽记（固定位点击，靠准备鼓出现验证跳转成功）
            if not self.wait_ocr(match=re.compile('协战队伍'), box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                                 raise_if_not_found=False, time_out=8):
                self.log_warning("没进到协战队伍房间", screenshot=True)
                return False
            self.log_info("协战队伍房间就位，点挑战进入准备")
            self.click_rect_random(self.ROOM_CHALLENGE_RECT, after_sleep=2)
            return self._ready_loop(target, start_round)
        finally:
            self._back_home_after_task()

    def _ready_loop(self, target=0, start_round=None):
        """准备连战循环：准备鼓出现即点（Find_finish 等每轮结算）。达到目标轮数
        点左上退出图标+确认弹窗收工；未配目标打满（70 层自然结束）模式结算页停着
        没有准备鼓时点屏幕继续收工——两路共同落「胜利 共击退了N轮妖怪」结算页。
        主界面标题回归即收工。"""
        deadline = time.time() + 60 * 60
        first = True
        rounds = 0
        cleared = 0
        while time.time() < deadline and self.enabled:
            if self.wait_click_ocr(match=_READY_RE, box=self.box_of_screen(*self.READY_BOX),
                                   raise_if_not_found=False, time_out=8 if first else 12, after_sleep=1):
                rounds += 1
                if first:
                    first = False
                    self.log_info("进入战斗准备页")
                    self.change_auto()
                self.log_info(f"第 {rounds} 轮开打")
                res = self.Find_finish(self.BattleTime)
                if res == 2:
                    self.log_warning("连战轮战斗失败")
                elif res == 3:
                    self.log_warning("连战轮战斗超时")
                else:
                    cleared += 1
                    if target and start_round is not None and start_round + cleared >= target:
                        self.log_info(f"已打完 {start_round + cleared} 轮，到达目标轮数 {target}，"
                                      "点左上退出结算收工")
                        return self._leave_and_settle()
                continue
            if self.wait_ocr(match=_TITLE_RE, box=self.box_of_screen(*self.MAIN_TITLE_BOX),
                             raise_if_not_found=False, time_out=6):
                self.log_info(f"连战结束回到主界面（共打完 {cleared} 轮）")
                return True
            # 打满自然结束（70 层）：无准备鼓无标题，模式结算页停着等点击——点掉收工
            # （每轮战败也会落类似结算：锚词不命中则走下方既终止口径，不恶化现状）
            if self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.MODE_SETTLE_BOX),
                             raise_if_not_found=False, time_out=4):
                self.log_info(f"模式结算页出现（打满自动结束，共打完 {cleared} 轮），收工")
                return self._settle_click_through()
            self.log_warning("准备鼓与主界面都没等到，结束本次连战", screenshot=True)
            return rounds > 0
        self.log_warning("连战超时未结束", screenshot=True)
        return False

    def _leave_and_settle(self):
        """目标轮数达成收工（实机 19:27 定版）：先等下一轮准备页落定（目标轮结算后
        游戏转入 N+1 轮准备鼓，不点鼓就停在这——退出点稳定，避开结算转场期点击被吞），
        点左上退出按钮（复用基类 BATTLE_EXIT_RECT）→ 退出确认弹窗「退出后根据当前
        消灭数立即结算奖励…确定吗?」点确定（复用 _exit_via_topleft_confirm，POPUP_OK_BOX
        同位）→ 落模式结算页走共同点击继续。确认没点到（异常态）由结算等待/主界面
        判据兜底。"""
        self.wait_ocr(match=_READY_RE, box=self.box_of_screen(*self.READY_BOX),
                      raise_if_not_found=False, time_out=8)
        self._exit_via_topleft_confirm()
        return self._settle_click_through()

    def _settle_click_through(self):
        """模式结算页点屏幕继续 → 等主界面标题回归。结算页等不到（Find_finish 已
        点掉转场完成的态）直接按标题判据收尾，交 finally Back_Home 兜底。"""
        if self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.MODE_SETTLE_BOX),
                         raise_if_not_found=False, time_out=12):
            self.log_info("模式结算页确认，点屏幕继续")
            self.click_rect_random((0.30, 0.80, 0.72, 0.98), after_sleep=1)
        if self.wait_ocr(match=_TITLE_RE, box=self.box_of_screen(*self.MAIN_TITLE_BOX),
                         raise_if_not_found=False, time_out=8):
            self.log_info("已回主界面，连战收工")
            return True
        self.log_warning("结算后未回主界面，交 Back_Home 兜底", screenshot=True)
        return False

    def _read_start_round(self):
        """读主界面「开始轮数 N」药丸上的数字；读不到返回 None（弹窗文案兜底）。"""
        hits = self.ocr(match=re.compile(r'^\d+$'), box=self.box_of_screen(*self.ROUND_PILL_BOX))
        if hits:
            return int(hits[0].name)
        for b in self.ocr(box=self.box_of_screen(*self.ROUND_PILL_BOX)):
            m = re.search(r'\d+', b.name)
            if m:
                return int(m.group())
        return None
