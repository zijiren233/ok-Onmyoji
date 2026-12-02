import re
import random
from src.tasks.BuffBattleTask import BuffBattleTask

class GoryouRealmTask(BuffBattleTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
御灵副本（神龙/白藏主/黑豹/孔雀四选一）：进探索开加成 → 底栏「御灵」→ 点选配置的御灵 →
循环点「挑战」打满次数/时限；场间 _grind_rest 时间制短休。失败/超时直接结束。"""
    FLOW_CHART = [
        ("start", "启动：战斗-御灵"),
        ("step", "回主页"),
        ("step", "进探索 → 开加成 → 底栏「御灵」→ 确认「御灵|之境」页"),
        ("step", "按配置点对应御灵", "神龙/白藏主/黑豹/孔雀 各自固定区域"),
        ("step", "锁定阵容；首场开启预设换队则先解锁阵容"),
        ("loop", "战斗循环（挑战次数 / 挑战时限）", [
            ("step", "点「挑战」→（换队场：准备界面「预设」弹窗按名字应用队伍后出战并重新锁定）→ 首场检测自动，后续 click_green"),
            ("step", "Find_finish 等结算", "失败/超时 → return False"),
            ("step", "_grind_rest 短休（时间制）"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-御灵"
        self.default_config.update({
            "GoryouRealm": "神龙",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "GoryouRealm": "选择要挑战的御灵：神龙/白藏主/黑豹/孔雀",
            "Preset Enable": "预设换队：开启后首场御灵挑战前解锁阵容，在挑战准备界面点「预设」按「队伍名」应用队伍后重新锁定；之后场次锁定直打",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字），留空不换队",
            "Group Name": "队伍预设分组名（可选）：填写后先在预设弹窗左列定位到该分组再找队伍，留空则逐个分组搜索",
        })
        self.config_type.update({
            "GoryouRealm": {
                "type": "drop_down",
                "options": ["神龙", "白藏主", "黑豹","孔雀"],
            },
        })
    def run(self):
        self._humanize_reset()
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()

    def _run_impl(self):
        self.in_home_and_back()
        self.count = 1
        if not self.GoryouRealm_page():
            self.log_warning("找不到页面")
            return False
        if not self.battle():
            self.log_warning("御灵战斗失败")
            return False
        self.Back_Home()
        return True

    def GoryouRealm_page(self):
        self.into_explore()
        if self.config["Buff Enable"] and self.count == 1:
            if self.open_buff(self.config.get("Buff Enable", [])):
                self.log_info("加成开启成功")
            else:
                self.log_info("加成未开启")
        if self.wait_click_feature('Exploration_GoryouRealm', threshold=0.7,
                                   box=self.B('bottom'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击御灵")
        if text := self.wait_ocr(match=re.compile("御灵|之境"), box=self.box_of_screen(0.11, 0, 0.17, 0.1)):
            self.log_info("进入御灵页面")
            self.sleep(1)
            if self.config["GoryouRealm"] == "神龙":
                self.click_rect_random((0.11, 0.22, 0.22, 0.53))
            elif self.config["GoryouRealm"] == "白藏主":
                self.click_rect_random((0.36, 0.21, 0.47, 0.52))
            elif self.config["GoryouRealm"] == "黑豹":
                self.click_rect_random((0.58, 0.22, 0.71, 0.54))
            else:
                self.click_rect_random((0.82, 0.22, 0.95, 0.54))
            return True
        return False
    def battle(self):
        self.count = 1
        if self._preset_pending():
            self.Lock_team((0.53, 0.9, 0.63, 1.0), lock=False)  # 解锁才会出现准备界面与「预设」按钮
        else:
            self.Lock_team((0.53, 0.9, 0.63, 1.0))
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self.count >= 2:
                # 第二场起点「挑战」前重新上锁，避免停在准备界面等人工开战
                self.log_info("第二场起重新锁定阵容")
                self.Lock_team((0.53, 0.9, 0.63, 1.0))
            if self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.79, 0.75, 0.93, 0.98),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("进入战斗")
            if self.count == 1 and self._preset_pending():
                # 准备界面「预设」弹窗按名字应用队伍 → 出战 → 重新锁定，之后场次直打
                self.apply_preset_on_prep(lock_box=(0.53, 0.9, 0.63, 1.0))
            if self.count == 1:
                self.log_info("进入检测1")
                self.log_info("检测是否为自动")
                self.change_auto(self.green, self.GreenNum)
            else:
                self.click_green(self.green, self.GreenNum)
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False

            self._grind_rest("御灵")  # 时间制短休
            self.count += 1
            self.trigger_count += 1
        return True
