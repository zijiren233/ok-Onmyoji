import random
import re
import time

from src.tasks.BuffBattleTask import BuffBattleTask

class BondlingTask(BuffBattleTask):
    """战斗-契灵之境（v93，参考 OAS BondlingFairyland 移植，单人流程）。

    玩法结构（OAS 实现多源核实：探查→战斗→球→结契→捕捉，上限资源=盘子/鸣契石/抓捕剩余）：
      探索大地图右缘「契灵之境」入口 → 主界面选地域（平安京/逢魔之原）→
      探查界面：点「探查」打普通战斗攒球（5 球满=探查完成）；结契模式再点球槽进结契界面
      → 点「挑战」打结契战斗 → 「捕获成功/失败」结算（中级/高级盘子支持「再次结契」连抓）。

    ⚠️ 校准状态（铁律）：本项目从未有过契灵界面的真实截图，以下锚点三类来源分层标注——
      [实证] 用户 2026-12-01_15-41 截图可见的元素（大地图右缘「灵之境」竖排入口）；
      [OAS换算] OAS（1280x720，同为 16:9）真实实现的锚点按 rel 换算到 1920x1080 的初始值，
      未经本机画面验证；
      [待校准] 只有截图才能定的（球槽精确位置/锁按钮/结契设置勾选）——对应验证项
      「契灵之境页面导航」跑一遍即可拿到全套留证截图，校准后逐项替换。
    所有探测一律 wait_ocr（v92 契约：self.ocr 不收 raise_if_not_found/time_out）。
    """

    COUNT_DRIVEN = True

    # ── 契灵类型 → 地域（OAS BondlingClass：1-4 平安京、5-8 逢魔之原） ──
    CLASS_AREA = {
        "镇墓兽": "平安京", "茨球": "平安京", "小黑": "平安京", "火灵": "平安京",
        "针女": "逢魔之原", "薙魂": "逢魔之原", "月魔兔": "逢魔之原", "狐火": "逢魔之原",
    }
    # 契灵类型 → 探查首页 4 槽固定下标（逢魔之原 19-02/20-57 实证：0=针女, 1=薙魂, 2=月魔兔, 3=狐火）
    CLASS_SLOT = {
        "镇墓兽": 0, "茨球": 1, "小黑": 2, "火灵": 3,
        "针女": 0, "薙魂": 1, "月魔兔": 2, "狐火": 3,
    }
    SUMMON_TITLE_BOX = (0.35, 0.06, 0.65, 0.16)  # [实证] 20-57「请选择鸣契的契灵数量」
    SUMMON_BTN_BOX = (0.42, 0.83, 0.58, 0.94)    # [实证] 20-57「1 鸣契」按钮

    # ── 锚点框（见类注释的分层标注；box_of_screen 端点坐标约定） ──
    BANNER_BOX = (0.05, 0.20, 0.80, 0.70)     # [实证] 探索大地图「契灵之境」竖排招牌宽扫
    #   （17:59 用户截图在 x≈0.44/y≈0.35-0.50，但地图镜头可移动，宽扫覆盖）
    EXPAND_ARROW_BOX = (0.562, 0.940, 0.580, 0.970)  # [实证] 底栏收起时的 » 展开箭头（22:25 修正：0.54 会点到地域鬼王）
    BONDLING_ICON_BOX = (0.75, 0.84, 0.88, 0.97)  # [实证] 底栏展开后「契灵之境」图标（21:44 截图，模板匹配）
    EXPAND_BAR_BOX = (0.55, 0.84, 0.90, 1.0)      # [实证] 底栏展开后文字行兜底 OCR 紧框（21:44 截图）
    AREA_BTN_BOX = (0.03, 0.84, 0.11, 0.98)   # [实证] 探查界面左下「地域」按钮（19-02 截图）
    AREA_BOXES = {                            # [实证] 地域选择页两个竖排招牌（仅用于 OCR 确认，招牌本身不可点）
        "平安京": (0.34, 0.30, 0.45, 0.58),
        "逢魔之原": (0.66, 0.08, 0.77, 0.38),
    }
    AREA_CLICK_RECTS = {                      # [实证] 19-07 截图：招牌旁边的岛屿地面（点文字招牌无效）
        "平安京": (0.46, 0.42, 0.56, 0.52),
        "逢魔之原": (0.52, 0.18, 0.62, 0.28),
    }
    SEARCH_BTN_BOX = (0.86, 0.76, 0.99, 0.96)  # [实证] 探查按钮（19-02 截图右下）
    FIRE_BOX = (0.85, 0.74, 1.0, 0.97)         # [实证] 结契「挑战」按钮（18-48 截图右下）
    LOCK_BOX = (0.52, 0.88, 0.70, 0.98)        # [实证] 结契页(x≈0.565)与探查首页(x≈0.655)底栏「阵容」锁（18-48/19-02 截图）
    # 盘子/资源计数（[实证] 18-48/01-27 截图：低 22/200、中 34/200、高 45/200，右侧 + 购买按钮）
    PLATE_BOXES = {
        "低级盘子": (0.40, 0.01, 0.51, 0.08),
        "中级盘子": (0.56, 0.01, 0.66, 0.08),
        "高级盘子": (0.71, 0.01, 0.81, 0.08),
    }
    PLATE_PLUS_POS = {
        "低级盘子": (0.518, 0.041),
        "中级盘子": (0.667, 0.041),
        "高级盘子": (0.817, 0.042),
    }
    PLATE_PLUS_BOXES = {                      # [实证] 01-27 截图实测 + 号模板检测框（无 + 号=已达购买上限）
        "低级盘子": (0.495, 0.015, 0.540, 0.070),
        "中级盘子": (0.645, 0.015, 0.690, 0.070),
        "高级盘子": (0.795, 0.015, 0.840, 0.070),
    }
    BUY_PLATE_KEY = {
        "低级盘子": "Buy Low Plate",
        "中级盘子": "Buy Mid Plate",
        "高级盘子": "Buy High Plate",
    }
    STONE_BOX = (0.67, 0.01, 0.75, 0.08)       # [实证] 探查首页顶部鸣契石 10/30（19-02 截图，原 OAS 0.88 是体力）
    BALL_BOX = (0.87, 0.90, 0.99, 0.98)        # [实证] 抓捕契灵剩余 x/99（18-48 截图右下）
    # 结契页「队伍预设」入口与「结契设置」面板（[实证] 18-48 / 18-49 两张截图）
    PRESET_BTN_BOX = (0.52, 0.78, 0.73, 0.88)
    PRESET_BTN_POS = (0.618, 0.81)
    SETTINGS_BTN_BOX = (0.03, 0.59, 0.12, 0.67)
    # 顶部两个开关（18-49 截图实测：开启时左半滑槽为暖橙 RGB≈[223,150,56]）
    SETTINGS_MINIMAL_TRACK = (0.599, 0.226, 0.616, 0.246)
    SETTINGS_MINIMAL_POS = (0.618, 0.236)
    SETTINGS_AUTO_TRACK = (0.599, 0.286, 0.616, 0.306)
    SETTINGS_AUTO_POS = (0.618, 0.296)
    SETTINGS_PLATE_POS = {
        "低级盘子": (0.422, 0.418),            # 百物式盘
        "中级盘子": (0.531, 0.418),            # 千咒式盘
        "高级盘子": (0.638, 0.418),            # 万象式盘
    }
    SETTINGS_CONT_YES = (0.411, 0.675)         # 连续使用式盘(最多10次)至结契成功：是
    SETTINGS_CONT_NO = (0.569, 0.675)          # 连续使用式盘至结契成功：否（百物最多10次/千咒最多5次/万象无此项）
    SETTINGS_BOND_YES = (0.411, 0.805)         # 优先连接羁绊式神：是（20-00/20-01 截图实证）
    SETTINGS_BOND_NO = (0.569, 0.805)          # 优先连接羁绊式神：否
    SETTINGS_OK_BOX = (0.51, 0.85, 0.64, 0.94)
    # 术印联结按钮与 6 位阴阳师/英杰头像中心（[实证] 19-11 截图）
    SPELL_LINK_BTN_BOX = (0.88, 0.66, 0.99, 0.75)
    SPELL_LINK_POS = {
        "神乐": (0.11, 0.35),
        "源博雅": (0.22, 0.56),
        "晴明": (0.40, 0.66),
        "八百比丘尼": (0.60, 0.66),
        "源赖光": (0.78, 0.56),
        "藤原道长": (0.87, 0.35),
    }
    # 结契页「队伍预设」面板（[实证] 21-00 截图：比突破页整体左移 ~0.16，位于 x 0.33~0.74）
    _PRESET_GO_BOX = (0.52, 0.65, 0.64, 0.73)
    _PRESET_NAME_BOX = (0.43, 0.20, 0.62, 0.65)
    _PRESET_GROUP_BOX = (0.33, 0.21, 0.42, 0.68)
    _PRESET_CONFIRM_BOX = (0.38, 0.55, 0.72, 0.70)
    # [实证] 探查首页 4 个契灵槽位中心（19-02 截图实测）
    BALL_SLOTS = [(0.19, 0.72), (0.35, 0.75), (0.55, 0.69), (0.74, 0.70)]
    CAP_RESULT_BOX = (0.20, 0.30, 0.96, 0.94)  # [实证] 19-09/22-04 截图：结契失败+放弃/再次 + 结契成功展示页(联结成功/升至10级解锁)
    REWARD_BOX = (0.35, 0.25, 0.65, 0.42)      # 「获得奖励」卷轴（v34 同款）

    # 结契结算合并正则（19-09/22-04/00-54 截图实证：成功展示页/失败放弃/式盘不足）
    CAP_RESULT_RE = re.compile('结契成功|捕获成功|升至10级解锁|升至20级解锁|联结成功|结契失败|捕获失败|再次结契|放弃结契|放弃|获得奖励|式盘不足')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.name = "战斗-契灵之境"
        self.default_config.pop("Preset Team", None)
        self.config_description.pop("Preset Team", None)
        self.default_config.update({
            "Bondling Mode": "只刷探查",
            "Bondling Class": "镇墓兽",
            "Minimal Mode": True,
            "Continuous Catch": False,
            "Priority Bond": False,
            "Stone Enable": False,
            "Search Enable": True,
            "Buy Low Plate": False,
            "Buy Mid Plate": False,
            "Buy High Plate": False,
            "Group Name": "",
            "Team Name": "",
            "Spell Link": "不切换",
            "Summary Notify": True,
        })
        self.config_description.update({
            "Bondling Mode": "只刷探查=只打探查战斗攒球不结契；低/中/高级盘子=自动在游戏「结契设置」"
                             "中选择对应的百物/千咒/万象式盘进行结契",
            "Bondling Class": "目标契灵（决定进入哪个地域：镇墓兽/茨球/小黑/火灵=平安京，"
                              "针女/薙魂/月魔兔/狐火=逢魔之原）",
            "Continuous Catch": "对应游戏「结契设置」的「连续使用式盘至结契成功」（百物最多10次/千咒最多5次，"
                                "万象必定成功无此项）：关=每次只抓一次；开=游戏内连续使用至成功",
            "Minimal Mode": "对应游戏「结契设置」的「结契极简模式」（默认开）；「自动结契」由任务强制开启",
            "Priority Bond": "对应游戏「结契设置」的「优先连接羁绊式神」（是/否）",
            "Stone Enable": "目标契灵没有球时用鸣契石自动召唤 1 只（20-57 截图实证：点击「1 鸣契」）；关则转探查补球",
            "Search Enable": "结契模式下没有契灵球时自动去探查补球（只刷探查模式忽略此项）；"
                             "捕获成功消耗球后也靠它自动补",
            "Buy Low Plate": "低级盘子（百物式盘）用完时自动点 + 购买 1 个（独立开关防切换模式误买）",
            "Buy Mid Plate": "中级盘子（千咒式盘）用完时自动点 + 购买 1 个（独立开关防切换模式误买）",
            "Buy High Plate": "高级盘子（万象式盘）用完时自动点 + 购买 1 个（独立开关防切换模式误买）",
            "Group Name": "队伍预设分组名（留空则不切换分组，直接在当前分组里找队伍）",
            "Team Name": "队伍预设名字（开启 Preset Enable 时在结契页「队伍预设」面板直接换队，留空不换）",
            "Spell Link": "术印联结目标（35% 概率 UP）：不切换=保持游戏当前选择；"
                          "选具体角色时首进结契页自动切换，已选则不重复点击以防取消",
            "Summary Notify": "任务结束时推送运行小结通知（战绩/用时/休息等）",
        })
        self.config_type.update({
            "Bondling Mode": {
                "type": "drop_down",
                "options": ["只刷探查", "低级盘子", "中级盘子", "高级盘子"],
            },
            "Bondling Class": {
                "type": "drop_down",
                "options": ["镇墓兽", "茨球", "小黑", "火灵", "针女", "薙魂", "月魔兔", "狐火"],
            },
            "Spell Link": {
                "type": "drop_down",
                "options": ["不切换", "神乐", "源博雅", "晴明", "八百比丘尼", "源赖光", "藤原道长"],
            },
        })

    # ---------- 编排 ----------

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()
            self.log_summary(t0, "契灵小结", notify=bool(self.config.get("Summary Notify", True)))

    def _run_impl(self):
        self.in_home_and_back()
        self.count = 1
        self._catch_settings_applied = False
        self._spell_link_applied = False
        self._bondling_team_ready = None
        # 换队统一在结契页「队伍预设」面板按 Group Name / Team Name 执行，不再走式神录编号
        if not self.Bondling_page():
            self.log_warning("进不了契灵之境（入口/标题识别失败），已留证", screenshot=True)
            return False
        if not self._goto_area():
            self.log_warning("选不了地域（平安京/逢魔之原识别失败），已留证", screenshot=True)
            return False
        mode = self.config["Bondling Mode"]
        if mode == "只刷探查":
            ok = self._run_search()
        else:
            ok = self._run_catch_mode()
        if self._daily_capped('契灵'):
            self.log_info("契灵今日次数已达上限，任务结束（明天恢复后再跑）")
        if ok:
            self.Back_Home()
        return ok

    # ---------- 页面导航 ----------

    def Bondling_page(self):
        """主页 → 探索大地图 → 底栏「契灵之境」模板匹配优先（21:44 截图实证，不随地图镜头移动）：
        ①底栏已展开时直接模板匹配点击 Exploration_Bondling；
        ②未展开则点 » 展开底栏，再模板匹配；
        ③模板未命中时用紧框 EXPAND_BAR_BOX OCR 兜底（合并框按字符比例偏移防误点六道之门）。"""
        self.into_explore()
        icon_box = self.box_of_screen(*self.BONDLING_ICON_BOX)
        if not self.wait_click_feature('Exploration_Bondling', threshold=0.8, box=icon_box,
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1.5):
            # 底栏收起时优先模板匹配点 » 展开，未命中再兜底坐标，随后模板匹配契灵图标
            if not self.wait_click_feature('Exploration_Expand', threshold=0.8,
                                           box=self.box_of_screen(0.54, 0.91, 0.61, 0.99),
                                           raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
                self.click_rect_random(self.EXPAND_ARROW_BOX, after_sleep=0.8)
            if not self.wait_click_feature('Exploration_Bondling', threshold=0.8, box=icon_box,
                                           raise_if_not_found=False, time_out=3, after_sleep=1.5):
                hits = self.wait_ocr(match=re.compile('契灵之境'),
                                     box=self.box_of_screen(*self.EXPAND_BAR_BOX),
                                     raise_if_not_found=False, time_out=3)
                if not hits:
                    self.snapshot("契灵-找不到入口（模板+底栏OCR都未命中）")
                    return False
                b = hits[0]
                name = getattr(b, 'name', '') or '契灵之境'
                idx = name.find('契灵之境')
                frac = (idx + 2.0) / max(len(name), 1) if idx >= 0 else 0.5
                cx = int(getattr(b, 'x', 0) + getattr(b, 'width', 0) * frac)
                cy = int(getattr(b, 'y', 0) + getattr(b, 'height', 0) * 0.5)
                if cx > 0 and cy > 0:
                    self.click(cx, max(1, cy - 25), after_sleep=1.5)
                else:
                    self.click_box(b, after_sleep=1.5)
        return self._bondling_ui_confirm()

    def _bondling_ui_confirm(self):
        """进契灵之境后的落点确认：「探查/挑战/地域」任一可读即算到位（主界面/探查/结契三种落点都接受，
        后续 _goto_area/_ensure_* 会把状态收敛到探查界面）。"""
        if self.wait_ocr(match=re.compile('探查|挑战|开战|地域'),
                         box=self.box_of_screen(0.0, 0.5, 1.0, 1.0),
                         raise_if_not_found=False, time_out=8):
            self.log_info("进入契灵之境")
            return True
        self.snapshot("契灵-进了但界面没认出")
        return False

    def _goto_area(self):
        """主界面 → 地域按钮（点图标中心 (0.065,0.905)，避免底部文字 y=1035 丢点击，最多试 2 次）
        → 确认地域图打开 → 点目标地域旁边的岛屿地面 → 探查界面（以「探查」按钮可见为准）。"""
        area = self.CLASS_AREA.get(self.config["Bondling Class"], "平安京")
        for attempt in range(2):
            if not self.wait_ocr(match=re.compile('地域'),
                                 box=self.box_of_screen(*self.AREA_BTN_BOX),
                                 raise_if_not_found=False, time_out=4 if attempt == 0 else 2):
                self.snapshot("契灵-找不到地域按钮")
                return False
            # 20:45 留证实锤：点底部文字 y=1035 被吞，改点「地域」图标中心 (0.065, 0.905)
            self.click_relative(0.065, 0.905, after_sleep=1.2)
            if self.wait_ocr(match=re.compile(area),
                             box=self.box_of_screen(*self.AREA_BOXES[area]),
                             raise_if_not_found=False, time_out=3):
                break
        else:
            self.snapshot(f"契灵-找不到地域{area}")
            return False
        # 实机确认：点文字招牌本身无效，点招牌旁边的岛屿地面才能进入该地域
        self.click_rect_random(self.AREA_CLICK_RECTS[area], after_sleep=1.5)
        self.log_info(f"进入{area}地域（{self.config['Bondling Class']}）")
        return self._ensure_search_ui()

    def _ensure_search_ui(self):
        """确认在探查界面（右下「探查」按钮可读）；不在则从主页重新导航一次。"""
        if self.wait_ocr(match=re.compile('探查'),
                         box=self.box_of_screen(*self.SEARCH_BTN_BOX),
                         raise_if_not_found=False, time_out=4):
            return True
        if self.Back_Home() and self.Bondling_page():
            if self._goto_area():
                return True
        self.snapshot("契灵-不在探查界面")
        return False

    def _ensure_catch_ui(self):
        """确认在结契界面（右下「挑战」按钮可读）。"""
        return bool(self.wait_ocr(match=re.compile('挑战|开战'),
                                  box=self.box_of_screen(*self.FIRE_BOX),
                                  raise_if_not_found=False, time_out=4))

    # ---------- 资源计数（[OAS换算] 框，格式未上机验证——读不到一律按保守处理） ----------

    @staticmethod
    def _first_int(text):
        """从 OCR 文本里取第一个整数；读不到返回 None。"""
        nums = re.findall(r'\d+', text or '')
        return int(nums[0]) if nums else None

    def _plate_left(self):
        mode = self.config["Bondling Mode"]
        box = self.PLATE_BOXES.get(mode)
        if box is None:
            return None
        hits = self.wait_ocr(match=re.compile(r'\d'), box=self.box_of_screen(*box),
                             raise_if_not_found=False, time_out=2)
        text = ''.join(b.name for b in (hits or []))
        return self._first_int(text)

    def _ball_left(self):
        hits = self.wait_ocr(match=re.compile(r'\d'), box=self.box_of_screen(*self.BALL_BOX),
                             raise_if_not_found=False, time_out=2)
        text = ''.join(b.name for b in (hits or []))
        return self._first_int(text)

    def _stone_count(self):
        hits = self.wait_ocr(match=re.compile(r'\d'), box=self.box_of_screen(*self.STONE_BOX),
                             raise_if_not_found=False, time_out=2)
        text = ''.join(b.name for b in (hits or []))
        return self._first_int(text)

    # ---------- 探查（普通战斗攒球） ----------

    def _run_search(self):
        """点「探查」打普通战斗；「探查」按钮消失=5 球满（OAS 同判据）。命中每日上限干净收尾。"""
        self.log_info("契灵探查开始")
        empty = 0
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if not self._ensure_search_ui():
                return False
            if not self.wait_click_ocr(match=re.compile('探查'),
                                       box=self.box_of_screen(*self.SEARCH_BTN_BOX),
                                       raise_if_not_found=False, time_out=4, after_sleep=1):
                empty += 1
                self.log_info(f"探查按钮不在（第 {empty} 次）——5 球满或界面过渡")
                if empty >= 3:
                    self.log_info("探查完成（5 球满），回结契或收尾")
                    return True
                continue
            # v92: 上限 toast 探测（探查被拒=战斗不开，旧式死等 BattleTime）
            if self._cap_hit('契灵', '探查阶段'):
                return True
            if self.trigger_count == 1 and self.config["Lock Team Enable"]:
                self.Lock_team(self.LOCK_BOX, lock=True)   # v18 教训：永远上锁直进最稳
            if self.trigger_count == 1:
                self.log_info("进入检测1")
                self.change_auto(self.green, self.GreenNum)
            else:
                self.click_green(self.green, self.GreenNum)
            res = self.Find_finish(self.BattleTime)
            self.trigger_count += 1
            if res == 2:
                self.log_warning("探查战斗失败，重试一次")
                if not getattr(self, '_search_retried', False):
                    self._search_retried = True
                    continue
                self.snapshot("契灵-探查战败")
                return False
            self._search_retried = False
            if res == 3:
                self.log_warning("探查战斗超时，跳过本场")
            self.count += 1
            self._grind_rest("契灵探查")
        return True

    # ---------- 结契（捕捉） ----------

    def _run_catch_mode(self):
        """低/中/高盘子：探查首页点球槽进结契 → 自动配结契设置/术印联结/队伍预设 → 捕捉循环。
        注意：盘子余量与抓捕剩余(x/99)只在结契页显示（19-02 探查首页顶部 0.52-0.59 是探查券 0/200，
        不是千咒式盘），因此在探查首页不读 _plate_left/_ball_left，进结契页后在 _run_catch 内检查；
        点不进球槽（台上没球）时按配置转探查补球或鸣契石告警。"""
        while True:
            if not self._ensure_search_ui():
                return False
            slot_res = self._click_ball_slot()
            if slot_res == 'empty':
                if self.config["Search Enable"] and not self._daily_capped('契灵'):
                    self.log_info(f"目标契灵「{self.config['Bondling Class']}」当前无球，转探查补球")
                    if not self._run_search():
                        return False
                    continue
                self.log_warning(f"目标契灵「{self.config['Bondling Class']}」当前无球且未开启鸣契/探查，结束结契")
                return True
            if slot_res != 'catch':
                self.snapshot("契灵-点不进球槽")
                return False
            if not self._ensure_catch_ui():
                self.snapshot("契灵-不在结契界面")
                return False
            # 一进结契页 fast-path：盘子为 0 且不可自动购买（未开开关或已无 + 号上限）→ 直接提前结束；
            # 若开启了对应购盘开关且顶部仍有 + 号，则延迟到 _run_catch 点「挑战」前统一购买并复核余量
            if self._plate_left() == 0 and not self._can_buy_plate():
                self.log_warning(f"{self.config['Bondling Mode']}盘子已用完且不可自动购买（未开启或已达上限），提前结束结契")
                return True
            self._apply_catch_settings()
            self._apply_spell_link()
            team_name = str(self.config.get("Team Name") or "").strip()
            group_name = str(self.config.get("Group Name") or "").strip()
            team_key = (group_name, team_name)
            if self.config.get("Preset Enable") and team_name and self._bondling_team_ready != team_key:
                if self._switch_bondling_preset(team_name, group_name=group_name):
                    self._bondling_team_ready = team_key
            res = self._run_catch()
            if self._daily_capped('契灵') or res == 'done':
                return True
            if res != 'next':
                return False
            # 当前球已捕获消耗，等待回到探查首页继续下一球
            if not self._ensure_search_ui():
                return False

    def _is_toggle_on(self, track_rect):
        """检测结契设置滑槽开关是否开启（18-49 截图实测：开启时左半暖橙 RGB≈[223,150,56]）。"""
        frame = getattr(self, "frame", None)
        if frame is None:
            return None
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = track_rect
        patch = frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
        if patch.size == 0:
            return None
        b, g, r = patch.mean(axis=(0, 1))
        return bool(r > 180 and g > 110 and (r - b) > 100)

    def _apply_catch_settings(self):
        """进入结契界面后自动配置游戏自带「结契设置」（18-49 截图实证，每轮运行只配一次）：
        1) 选择默认结契式盘（低=百物 / 中=千咒 / 高=万象）；
        2) 连续使用式盘至结契成功：百物最多10次/千咒最多5次按 Continuous Catch 选「是/否」，
           万象式盘必定成功无此项跳过；
        3) 优先连接羁绊式神：按 Priority Bond 选「是/否」；
        4) 点「确定」保存关闭。"""
        if getattr(self, '_catch_settings_applied', False):
            return True
        mode = self.config.get("Bondling Mode", "低级盘子")
        plate_pos = self.SETTINGS_PLATE_POS.get(mode)
        if not plate_pos:
            return True
        if not self.wait_click_ocr(match=re.compile('结契设置'),
                                   box=self.box_of_screen(*self.SETTINGS_BTN_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("未找到「结契设置」按钮，跳过自动配置")
            return False
        if not self.wait_ocr(match=re.compile('选择默认结契式盘|结契极简模式'),
                             box=self.box_of_screen(0.30, 0.15, 0.70, 0.42),
                             raise_if_not_found=False, time_out=3):
            self.log_warning("「结契设置」面板未打开，跳过自动配置")
            return False
        # 0a) 结契极简模式：按 Minimal Mode 开关对齐
        want_minimal = bool(self.config.get("Minimal Mode", True))
        cur_minimal = self._is_toggle_on(self.SETTINGS_MINIMAL_TRACK)
        if cur_minimal is not None and cur_minimal != want_minimal:
            self.click_relative(*self.SETTINGS_MINIMAL_POS, after_sleep=0.4)
        # 0b) 自动结契：强制开启（未开则自动点开）
        cur_auto = self._is_toggle_on(self.SETTINGS_AUTO_TRACK)
        if cur_auto is False:
            self.click_relative(*self.SETTINGS_AUTO_POS, after_sleep=0.4)
            self.log_info("检测到「自动结契」未开启，已自动开启")
        # 1) 选默认式盘
        self.click_relative(plate_pos[0], plate_pos[1], after_sleep=0.4)
        # 2) 连续使用式盘：万象式盘(高级盘子)必定成功无此单选（20-01 截图实证），跳过不点
        want_cont = bool(self.config.get("Continuous Catch", False))
        if mode != "高级盘子":
            cont_pos = self.SETTINGS_CONT_YES if want_cont else self.SETTINGS_CONT_NO
            self.click_relative(cont_pos[0], cont_pos[1], after_sleep=0.4)
        # 3) 优先连接羁绊式神（三种盘子均有）
        want_bond = bool(self.config.get("Priority Bond", False))
        bond_pos = self.SETTINGS_BOND_YES if want_bond else self.SETTINGS_BOND_NO
        self.click_relative(bond_pos[0], bond_pos[1], after_sleep=0.4)
        # 3) 确定保存
        if not self.wait_click_ocr(match=re.compile('^确定$'),
                                   box=self.box_of_screen(*self.SETTINGS_OK_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("「结契设置」未找到确定按钮")
            return False
        self._catch_settings_applied = True
        cont_txt = "无须" if mode == "高级盘子" else ("是" if want_cont else "否")
        self.log_info(f"已自动配置结契设置：{mode} / 连续={cont_txt} / 优先羁绊={'是' if want_bond else '否'}")
        return True

    def _apply_spell_link(self):
        """首进结契界面按配置切换「术印联结」（19-11 截图实证，每轮运行只切一次）：
        「不切换」直接跳过；选具体角色时打开面板 → 检查目标头像周边是否已有「已选/再次点击/取消选择」
        标记（已在就不点，防止重复点击取消选择）；不在才点目标 → 点顶部空白收起面板。"""
        if getattr(self, '_spell_link_applied', False):
            return True
        target = str(self.config.get("Spell Link") or "不切换").strip()
        pos = self.SPELL_LINK_POS.get(target)
        if not pos:
            self._spell_link_applied = True
            return True
        if not self.wait_click_ocr(match=re.compile('术印联结'),
                                   box=self.box_of_screen(*self.SPELL_LINK_BTN_BOX),
                                   raise_if_not_found=False, time_out=3, after_sleep=0.8):
            self.log_warning("未找到「术印联结」按钮，跳过切换")
            return False
        if not self.wait_ocr(match=re.compile('术印联结|选择一位阴阳师'),
                             box=self.box_of_screen(0.25, 0.10, 0.75, 0.35),
                             raise_if_not_found=False, time_out=3):
            self.log_warning("「术印联结」面板未打开，跳过切换")
            return False
        tx, ty = pos
        local_box = self.box_of_screen(max(0.0, tx - 0.08), max(0.0, ty - 0.14),
                                       min(1.0, tx + 0.08), min(1.0, ty + 0.14))
        if self.wait_ocr(match=re.compile('已选|再次点击|取消选择'),
                         box=local_box, raise_if_not_found=False, time_out=0.6):
            self.log_info(f"术印联结已是「{target}」，不重复点击（防取消）")
        else:
            self.click_relative(tx, ty, after_sleep=0.6)
            self.log_info(f"已切换术印联结：{target}")
        # 点右上角关闭叉收起面板（模板优先，避开左上角误点神乐）
        if not self.wait_click_feature('Bondling_SpellLink_Close', threshold=0.75,
                                       box=self.box_of_screen(0.88, 0.04, 0.96, 0.16),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=0.6):
            self.click_rect_random((0.910, 0.085, 0.928, 0.105), after_sleep=0.6)
        self._spell_link_applied = True
        return True

    def _switch_bondling_preset(self, team_name, group_name=""):
        """在结契页底栏「队伍预设」面板直接按分组名/队伍名换队出战（group_name 留空不切分组）。"""
        if not team_name:
            return False
        go_box = self.box_of_screen(*self._PRESET_GO_BOX)
        if not self.wait_ocr(match=re.compile('^出战$'), box=go_box,
                             raise_if_not_found=False, time_out=0.4):
            for attempt in range(3):
                if not self.wait_ocr(match=re.compile('队伍预设'),
                                     box=self.box_of_screen(*self.PRESET_BTN_BOX),
                                     raise_if_not_found=False, time_out=3 if attempt == 0 else 1.5):
                    self.log_warning("找不到结契页底栏「队伍预设」入口")
                    return False
                self.click_relative(self.PRESET_BTN_POS[0], self.PRESET_BTN_POS[1], after_sleep=1.0)
                if self.wait_ocr(match=re.compile('^出战$'), box=go_box,
                                 raise_if_not_found=False, time_out=2):
                    break
            else:
                self.log_warning("结契页「队伍预设」面板未打开")
                return False
        if group_name:
            grp = self.wait_ocr(match=re.compile(group_name),
                                box=self.box_of_screen(*self._PRESET_GROUP_BOX),
                                raise_if_not_found=False, time_out=2)
            if not grp:
                self.log_warning(f"结契页「队伍预设」里未找到分组「{group_name}」，按当前阵容继续")
                self.click_relative(self.PRESET_BTN_POS[0], self.PRESET_BTN_POS[1], after_sleep=0.6)
                return False
            self.click_box(grp[0], after_sleep=0.8)
        rx = re.compile(team_name)
        name_box = self.box_of_screen(*self._PRESET_NAME_BOX)
        target = None
        for page in range(4):
            target = next((b for b in (self.ocr(match=rx, box=name_box) or [])
                           if re.search(rx, b.name)), None)
            if target is not None:
                break
            if page < 3:
                self._swipe(0.58, 0.60, 0.58, 0.28, 0.4)
                self.sleep(0.9)
        if target is None:
            self.log_warning(f"结契页「队伍预设」里未找到「{team_name}」，按当前阵容继续")
            self.click_relative(self.PRESET_BTN_POS[0], self.PRESET_BTN_POS[1], after_sleep=0.6)
            return False
        self.click_box(target, after_sleep=0.6)
        if not self.wait_click_ocr(match=re.compile('^出战$'), box=go_box,
                                   raise_if_not_found=False, time_out=3, after_sleep=1.0):
            self.log_warning("点中预设卡片后找不到「出战」按钮")
            return False
        # 出战确认弹窗（与突破 v62/v63/v65 同款：自动装配御魂并出战）
        for layer in range(2):
            if not self.wait_click_ocr(match=re.compile('^确定$'),
                                       box=self.box_of_screen(*self._PRESET_CONFIRM_BOX),
                                       raise_if_not_found=False, time_out=2 if layer == 0 else 1,
                                       after_sleep=0.8):
                break
        self.log_info(f"已在结契页切换队伍预设：{team_name}")
        return True

    def _click_ball_slot(self):
        """[实证] 按 Bondling Class 精准点击对应槽位：
        - 已有球 → 直接进结契页，返回 'catch'；
        - 无球 → 弹出「请选择鸣契的契灵数量」（20-57 截图）：开启 Stone Enable 则点「1 鸣契」召唤后进结契页，
          否则关闭弹窗返回 'empty'（交由外层转探查补球或结束）。"""
        cls = self.config.get("Bondling Class", "镇墓兽")
        idx = self.CLASS_SLOT.get(cls, 0)
        slot = self.BALL_SLOTS[idx]
        self.click_rect_random((slot[0] - 0.03, slot[1] - 0.03, slot[0] + 0.03, slot[1] + 0.03),
                               after_sleep=1.2)
        if self._ensure_catch_ui():
            return 'catch'
        if self.wait_ocr(match=re.compile('请选择鸣契|鸣契'),
                         box=self.box_of_screen(*self.SUMMON_TITLE_BOX),
                         raise_if_not_found=False, time_out=2):
            if self.config.get("Stone Enable"):
                if self.wait_click_ocr(match=re.compile('鸣契'),
                                       box=self.box_of_screen(*self.SUMMON_BTN_BOX),
                                       raise_if_not_found=False, time_out=3, after_sleep=1.5):
                    self.log_info(f"已使用 1 鸣契石召唤「{cls}」")
                    if self._ensure_catch_ui():
                        return 'catch'
                    self.click_rect_random((slot[0] - 0.03, slot[1] - 0.03, slot[0] + 0.03, slot[1] + 0.03),
                                           after_sleep=1.2)
                    return 'catch' if self._ensure_catch_ui() else 'error'
                self.log_warning("未找到「鸣契」召唤按钮")
                return 'error'
            # 未开启鸣契石召唤：点左上空白关掉鸣契弹窗
            self.click_rect_random((0.08, 0.20, 0.18, 0.28), after_sleep=0.6)
            return 'empty'
        return 'error'

    def _can_buy_plate(self):
        """判断当前盘子是否「开启了自动购买且顶部仍有 + 按钮可买」（01-27 截图实证：已达上限无 + 号）。"""
        mode = self.config.get("Bondling Mode", "低级盘子")
        cfg_key = self.BUY_PLATE_KEY.get(mode)
        plus_box = self.PLATE_PLUS_BOXES.get(mode)
        if not cfg_key or not plus_box or not self.config.get(cfg_key, False):
            return False
        return bool(self.find_feature('Bondling_Plate_Plus',
                                      box=self.box_of_screen(*plus_box), threshold=0.8))

    def _try_buy_plate(self):
        """当前模式对应的独立购盘开关开启时，点顶部 + 购买 1 个式盘（00:29/01:27/01:32/01:33 截图实证）：
        - 没弹出购买框 = 已达购买上限无 + 号 → 返回 False；
        - 点购买后出现「获得奖励」= 购买成功 → 点左上空白关奖励卷轴 + 关购买框 → 复核余量 → 返回 True；
        - 出现「契忆不足」或未见奖励 = 失败 → 点左上空白关购买框 → 返回 False。"""
        mode = self.config.get("Bondling Mode", "低级盘子")
        cfg_key = self.BUY_PLATE_KEY.get(mode)
        plus_pos = self.PLATE_PLUS_POS.get(mode)
        if not cfg_key or not plus_pos or not self.config.get(cfg_key, False):
            return False
        self.click_relative(plus_pos[0], plus_pos[1], after_sleep=0.8)
        if not self.wait_ocr(match=re.compile('百物式盘|千咒式盘|万象式盘|剩余'),
                             box=self.box_of_screen(0.40, 0.14, 0.60, 0.32),
                             raise_if_not_found=False, time_out=2):
            self.log_warning(f"{mode}没有购买弹窗（可能已达购买上限无 + 号）")
            return False
        # 默认数量为 1，直接点底部购买按钮
        self.click_rect_random((0.44, 0.76, 0.56, 0.84), after_sleep=0.8)
        if self.wait_ocr(match=re.compile('获得奖励'),
                         box=self.box_of_screen(*self.REWARD_BOX),
                         raise_if_not_found=False, time_out=2.5):
            # 点左上空白关闭「获得奖励」卷轴，再点一次关闭购买框回结契页
            self.click_rect_random((0.15, 0.18, 0.25, 0.28), after_sleep=0.6)
            self.click_rect_random((0.15, 0.18, 0.25, 0.28), after_sleep=0.6)
            after = self._plate_left()
            if after == 0:
                self.log_warning(f"购买{mode}后复核余量仍为 0，结束结契")
                return False
            self.log_info(f"已自动购买 1 个{mode}（当前余量：{after if after is not None else '未知'}）")
            return True
        # 契忆不足或购买失败：点左上空白主动关闭购买弹窗回结契页
        self.click_rect_random((0.15, 0.18, 0.25, 0.28), after_sleep=0.6)
        self.log_warning(f"购买{mode}失败（契忆不足或已达上限），已返回结契页")
        return False

    def _run_catch(self):
        """结契循环：失败→点「放弃结契」→同一只 boss 再挑战；成功→球被消耗，返回 'next' 回探查换下一球；
        盘子/抓捕剩余用完或次数/时限/上限到达返回 'done' 正常结束整个结契任务；异常返回 'error'。"""
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if not self._ensure_catch_ui():
                if self._ensure_search_ui():
                    self.log_info("已回到探查界面，本轮结契结束")
                    return 'next'
                self.snapshot("契灵-结契界面丢失")
                return 'error'
            # 先查抓捕剩余，再查盘子与购盘——没抓捕次数时不白买盘子
            if self._ball_left() == 0:
                self.log_warning("抓捕剩余用完，结契结束")
                return 'done'
            plate = self._plate_left()
            if plate == 0 and (not self._can_buy_plate() or not self._try_buy_plate()):
                self.log_warning("盘子用完，结契结束")
                return 'done'
            if not self.wait_click_ocr(match=re.compile('挑战|开战'),
                                       box=self.box_of_screen(*self.FIRE_BOX),
                                       raise_if_not_found=False, time_out=4, after_sleep=1):
                self.snapshot("契灵-找不到挑战按钮")
                return 'error'
            # 00:25 截图实证：式盘较少(<10)时点挑战会弹「所需式盘较少，是否继续挑战?」→ OCR 勾今日不再提示 + 点继续挑战
            if self.wait_ocr(match=re.compile('继续挑战'),
                             box=self.box_of_screen(0.50, 0.55, 0.68, 0.67),
                             raise_if_not_found=False, time_out=0.8):
                self.wait_click_ocr(match=re.compile('今日不再提示'),
                                    box=self.box_of_screen(0.40, 0.46, 0.62, 0.55),
                                    raise_if_not_found=False, time_out=1, after_sleep=0.3)
                self.wait_click_ocr(match=re.compile('继续挑战'),
                                    box=self.box_of_screen(0.50, 0.55, 0.68, 0.67),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
                self.log_info("检测到式盘较少提示弹窗，已勾选今日不再提示并继续挑战")
            if self._cap_hit('契灵', '结契阶段'):
                return 'done'
            if self.trigger_count == 1:
                if self.config["Lock Team Enable"]:
                    self.Lock_team(self.LOCK_BOX, lock=True)   # v18 教训：上锁直进
                self.log_info("进入检测1")
                self.change_auto(self.green, self.GreenNum)
            else:
                self.click_green(self.green, self.GreenNum)
            self._plate_exhausted = False
            win = self._catch_battle_wait()
            played = self.count
            self.trigger_count += 1
            self.count += 1
            if getattr(self, '_plate_exhausted', False):
                self.log_warning("战斗内检测到式盘不足已退出，结束结契")
                return 'done'
            if win:
                self.log_info(f"捕获成功（第 {played} 场）")
            else:
                self.log_warning(f"捕获失败（第 {played} 场）——拿挑战奖励后重刷同一只")
            self._grind_rest("契灵结契")
        return 'done'

    def _exit_no_plate(self):
        """第二层防护（00:52~00:56 截图实证）：无盘子卡在选盘界面时，点左上退出 → 点「确认」→ 点掉失败页退出。"""
        self._plate_exhausted = True
        self.click_rect_random((0.015, 0.02, 0.045, 0.08), after_sleep=0.6)
        if self.wait_click_ocr(match=re.compile('确认|确定'),
                               box=self.box_of_screen(0.50, 0.54, 0.66, 0.66),
                               raise_if_not_found=False, time_out=3, after_sleep=1.0):
            # 确认后弹出失败结算页（00:56 截图），点空白退出回到结契页
            for _ in range(3):
                if not (self.find_one('Battle_Failure', threshold=0.85, box=self.B('Battle_Failure'))
                        or self.wait_ocr(match=re.compile('失败|点击屏幕继续|再次挑战'),
                                         box=self.box_of_screen(0.25, 0.15, 0.80, 0.98),
                                         raise_if_not_found=False, time_out=1.5)):
                    break
                self.click_rect_random((0.10, 0.15, 0.22, 0.28), after_sleep=0.6)

    def _catch_battle_wait(self):
        """结契战斗等待：结算屏是「捕获成功/失败/再次结契/放弃」（通用 Battle_Success 不出现）。
        结构照 Find_finish 的快轮询骨架（v56 单帧合并扫描 + 轮间 0.2s 小睡），
        OCR 合并扫描+通用结算兜底；超时按 BattleTime 语义返回 False。
        「再次结契」仅在 Continuous Catch 开启时作为兜底点击（最多 10 次）；
        关闭时直接点「放弃结契」回同一只 boss（每次只抓一次）。"""
        result_box = self.box_of_screen(*self.CAP_RESULT_BOX)
        win = False
        cap_again = bool(self.config.get("Continuous Catch", False))
        again_left = 10

        def check():
            nonlocal win, again_left
            hits = self.wait_ocr(match=self.CAP_RESULT_RE, box=result_box,
                                 raise_if_not_found=False, time_out=1)
            text = ''.join(b.name for b in (hits or []))
            if any(k in text for k in ('结契成功', '捕获成功', '升至10级解锁', '升至20级解锁', '联结成功')):
                win = True
                self.click_rect_random((0.05, 0.15, 0.15, 0.28))   # 22-04 截图：点左上空白关展示页
                return True
            if '再次结契' in text and cap_again and again_left > 0:
                again_left -= 1
                self.click_rect_random((0.53, 0.83, 0.70, 0.91))   # [实证] 19-09 截图「再次结契」
                self.log_info(f"再次结契（剩余 {again_left} 次）")
                return False
            if '放弃' in text:
                win = False
                self.click_rect_random((0.30, 0.83, 0.48, 0.91))   # [实证] 19-09 截图「放弃结契」
                return True
            if '式盘不足' in text or self.find_one('Bondling_ManualPlate', threshold=0.82,
                                                 box=self.box_of_screen(0.42, 0.50, 0.60, 0.78)):
                win = False
                self._exit_no_plate()
                return True
            if '结契失败' in text or '捕获失败' in text:
                win = False
                return True
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('success_box')):
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                return True
            if self.find_one('Battle_Failure', threshold=0.9, box=self.B('Battle_Failure')):
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                win = False
                return True
            if self.ocr(match=re.compile("获得奖励"), box=self.box_of_screen(*self.REWARD_BOX)):
                self.click_rect_random((0.2, 0.2, 0.3, 0.3))   # v34: 禁点屏幕中心，点左上空白
                return True
            return False

        if self.wait_until(check, time_out=self.BattleTime, settle_time=0,
                           raise_if_not_found=False, post_action=lambda: self.sleep(0.2)):
            self._bump('win' if win else 'lose')
            # 成功与失败收尾拆分，避免无效空等：
            # - 成功：展示页已点 → 等「结契成功」横幅主动点掉 → 等奖励碗「点击屏幕继续」点掉
            # - 失败：「放弃结契」已点 → 直接等奖励碗「点击屏幕继续」点掉（不再扫横幅）
            cont_box = self.box_of_screen(0.35, 0.88, 0.65, 1.0)
            if win:
                if self.wait_ocr(match=re.compile('结契成功|捕获成功'), box=result_box,
                                 raise_if_not_found=False, time_out=3):
                    self.click_rect_random((0.72, 0.82, 0.88, 0.92), after_sleep=0.4)
            for _ in range(3):
                if not self.wait_ocr(match=re.compile('点击屏幕继续'), box=cont_box,
                                     raise_if_not_found=False, time_out=2.5):
                    break
                self.click_rect_random((0.72, 0.82, 0.88, 0.92), after_sleep=0.5)
            return win
        self.log_warning("结契战斗结束超时（可能无盘子卡在选盘界面，尝试左上角退出）")
        self._bump('timeout_fight')
        self._exit_no_plate()
        return False
