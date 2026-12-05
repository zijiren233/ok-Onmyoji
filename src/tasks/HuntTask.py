import re
import time

from src.tasks.BaseBattleTask import BaseBattleTask


class HuntTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动：一场打完即收工，移除无效的「挑战时限」选项
    TEAM_SESSION = True     # 寮内狩猎战是多人玩法（带协战、全寮一起打），休息/摸鱼/抖动一律不做
    # ---------- 换队：狩猎战详情页底部「队伍预设」面板 ----------
    # （1920x1080）量取：入口在页面底部「阴阳术/队伍预设/式神录」图标行，
    # 面板居中弹出：左栏分组（默认分组-分组7 连续可见到 y≈0.80 且可滚动）、
    # 右侧预设卡片列、底部「出战」；与觉醒/御魂选层页同一面板布局。
    _PRESET_ENTRY_BOX = (0.55, 0.92, 0.90, 1.0)     # 底部图标行整排文字（实机 OCR 会把 协战/阴阳术/队伍预设/式神录 读成一行合并文本，窄框会切断匹配——19:36 悬赏同类教训）
    _PRESET_ENTRY_POINT = (0.744, 0.908)            # 入口图标中心（OCR 框偏低，点图标不点文字框）
    _PRESET_GROUP_BOX = (0.465, 0.33, 0.535, 0.81)  # 面板左栏分组按钮列
    _PRESET_NAME_BOX = (0.565, 0.30, 0.665, 0.72)   # 面板右侧预设卡片名称列
    _PRESET_GO_BOX = (0.66, 0.765, 0.75, 0.845)     # 面板底部「出战」按钮
    # 详情页「挑战」按钮（ (0.878,0.825,0.960,0.907)）；今日打完变「已挑战」（78 号）
    DETAIL_CHALLENGE_BOX = (0.87, 0.81, 0.97, 0.92)
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
寮内狩猎战（每周一~周四）：进阴阳寮 → 狩猎战入口 → 点挑战 → 准备 → 一场打完收工。
多人玩法（TEAM_SESSION）：全程不做休息/摸鱼/输入抖动（队友会干等），因此也没有伪装人类选项。
## 要点
- 预设换队：开启后在狩猎战详情页底部「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍，
  可选先切「分组名」）；换队失败直接结束任务，不按当前阵容硬打。
- 今日已挑战（按钮位变「已挑战」）直接按完成收尾。
- 绿标位：战斗中点选我方式神，使其优先获得治疗/增益等支援效果；狩猎战为六式神阵容
  （与常规五式神布局不同），号位顺序以实机校准为准。"""
    FLOW_CHART = [
        ("start", "启动：日常-寮内-狩猎战"),
        ("step", "回主页"),
        ("step", "进阴阳寮 → 点「狩猎」进狩猎战", "寮页签没有 → 神社 YinYang_Shrine → YinYang_Hunt 兜底"),
        ("dec", "按钮位已是「已挑战」?", [
            ("是", [("step", "今日已完成，直接收尾")]),
            ("否", [
                ("dec", "开启「预设换队」?", [
                    ("是", [("step", "详情页「队伍预设」面板按「队伍名」选队出战", "失败直接结束任务")]),
                    ("否", []),
                ]),
                ("step", "点「挑战」→ 准备页点「准备」→ 检测自动"),
                ("step", "等胜利横幅（战斗耗时上限）", "没等到 → 战斗失败 return False"),
            ]),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-狩猎战"
        self.description = "寮内狩猎战，每周一~周四开放。多人玩法全程不休息、不摸鱼（队友会干等）"
        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
            # 狩猎战单局战斗限时 3 分钟：基类默认 180s 会在战斗刚到点时触发超时判负
            # （等待起点=点开战进战斗，非任务开始），留 30 秒结算/加载余量防中途退
            "BattleTime": 210,
        })
        self.config_type["BattleTime"] = {"min": 180, "max": 600}
        self.config_description.update({
            "BattleTime": "单场战斗的超时时间：狩猎战单局限时 3 分钟，默认 210 秒（留 30 秒结算/加载余量，"
                          "避免打满 3 分钟时被误判超时中途退出）；从点击开战进入战斗起算，与任务开始时间无关",
            "Preset Enable": "预设换队：在狩猎战详情页底部「队伍预设」面板按「队伍名」选队出战（同时替换御魂和队伍，"
                             "可选先切「分组名」）；换队失败直接结束任务，不按当前阵容硬打",
            "Team Name": "要应用的队伍预设名称（开启预设换队后按此名字在「队伍预设」面板选队并出战；留空跳过换队，按当前阵容战斗）",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
        })
        # 狩猎战一场打完即收工，次数与时限都不适用；多人玩法永不触发伪装人类
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")
        # 绿标固定点表：仅作量测记录/矩形中心参考保留，点击一律走下方 green_rects
        self.green = {
            1: (0.04, 0.59),
            2: (0.23, 0.43),
            3: (0.37, 0.53),
            4: (0.58, 0.58),
            5: (0.44, 0.92),
            6: (0.2, 0.71),
        }
        # 绿标矩形随机口径（x 半宽 ±0.02、y 半高 ±0.04，DuelTask 先例 x ±0.01 放宽一倍）
        self.green_rects = {
            1: (0.02, 0.55, 0.06, 0.63),
            2: (0.21, 0.39, 0.25, 0.47),
            3: (0.35, 0.49, 0.39, 0.57),
            4: (0.56, 0.54, 0.60, 0.62),
            5: (0.42, 0.88, 0.46, 0.96),
            6: (0.18, 0.67, 0.22, 0.75),
        }

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()

            if not self.hunt_page():
                self.log_warning("没有进入狩猎战页面")
                self.Back_Home()
                return False
            if self.battle():
                self.Back_Home()
                return True
            else:
                return False
        finally:
            self.log_summary(t0, "狩猎小结")
    def hunt_page(self):
        if not self.wait_click_feature('YinYang_Lodge', threshold=0.7,
                                        box=self.B('YinYang_Lodge'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到YinYang_Lodge")
        self.info_set("步骤", "进入YinYang_Lodge")
        if self.wait_click_ocr(match=re.compile("狩猎"), time_out=3,
                         box=self.box_of_screen(0.01, 0.21, 0.19, 0.71),
                         raise_if_not_found=False):
            self.log_info("进入狩猎战")
            if self.wait_ocr(match=re.compile("狩猎"), time_out=6,
                             box=self.box_of_screen(0.06, 0.01, 0.24, 0.11),
                             raise_if_not_found=False):
                self.log_info("进入狩猎战")
                return True
            else:
                return False
        if not self.wait_click_feature("YinYang_Shrine", threshold=0.7,
                                        box=self.box_of_screen(0.65, 0.83, 0.76, 0.99),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到YinYang_Shrine")
        # （1920x1080）：神社日程板「狩猎战」木牌徽标实测 (0.174-0.231, 0.399-0.492)；
        # 旧框 y0=0.49 与徽标几乎无交集，模板不完整落在搜索框内时 FeatureSet 静默返回空，
        # 兜底必失败 → 框改为完整罩住徽标并留余量（框内实匹配 0.986、寮主页负样本 0.334）
        if not self.wait_click_feature("YinYang_Hunt", threshold=0.7,
                                       box=self.box_of_screen(0.10, 0.28, 0.31, 0.60),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到YinYang_Hunt")
        if self.wait_ocr(match=re.compile("狩猎"),time_out=6,
                         box=self.box_of_screen(0.06, 0.01, 0.24, 0.11),
                         raise_if_not_found=False):
            self.log_info("进入狩猎战")
            return True
        else:
            self.log_warning("没有进入狩猎")
            return False
    def battle(self):
        self.sleep(1)
        # 今日已挑战（按钮位变「已挑战」）：直接按完成收尾，不再开战
        if self.wait_ocr(match=re.compile('已挑战'),
                         box=self.box_of_screen(*self.DETAIL_CHALLENGE_BOX),
                         raise_if_not_found=False, time_out=2):
            self.log_info("今日狩猎战已挑战，无需再打")
            return True
        if team_name := self._preset_swap_team():
            # 详情页底部「队伍预设」面板换队出战（同时替换御魂和队伍）；
            # 应用失败按失败收尾，绝不按当前阵容硬打（未开开关/未填名=不换队直接打）
            group_name = str(self.config.get("Group Name") or "").strip()
            if not self.switch_team_by_page_preset(team_name, group_name=group_name):
                self.log_warning("狩猎战「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                return False
        self.click_rect_random(self.DETAIL_CHALLENGE_BOX)
        self.log_info("点击挑战")
        if self.wait_ocr(match=re.compile("预设|加成"),time_out=6,
                         box=self.box_of_screen(0.0, 0.89, 0.14, 1),
                         raise_if_not_found=False):
            self.log_info("进入狩猎战战斗页面")
        else:
            self.log_warning("未检测到「预设|加成」竖签（准备页存疑），仍按当前画面继续")
        self.sleep(1)
        self.log_info("点击准备")
        self.click_rect_random((0.87, 0.73, 0.96, 0.86))
        self.log_info("检测是否为自动")
        self.change_auto()
        if self.wait_click_feature('Battle_Success', threshold=0.8,
                                box=self.box_of_screen(0.2, 0, 0.5, 0.43),
                                raise_if_not_found=False,
                                time_out=self.BattleTime,
                                after_sleep=0.5,
                                # 结算画面整场战斗都不会出现，post_action 节流轮询（仅未命中轮生效，命中即返）
                                post_action=lambda: self.sleep(0.3)):
            self.log_info("战斗完成")
            return True
        else:
            self.log_info("战斗失败")
            self.Back_Home()
            return False

