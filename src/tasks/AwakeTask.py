import re

from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask


class AwakeTask(BaseTeamDungeonTask):
    """觉醒之塔：组队/单人/队员骨架复用 BaseTeamDungeonTask，本类只保留副本导航差异。

    基类默认参数（锁区域、邀请框、队友等待 30s、结束走 in_home_and_back 等）即觉醒流程，
    无需再覆写。
    """
    # 页面「队伍预设」面板尚未接入时告警用的页面名
    PRESET_PAGE_NAME = "觉醒"

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
觉醒之塔（火/风/水/雷四属性，壹层/拾层可选）：队长组队、队员跟随、单人三种模式。
第二场起自动重新上锁（否则会停在准备界面等人工开战）。
## 要点
- 队长模式全员到位才开战（AND 语义，等不齐 30s 记缺席收队）。
- 开战前扫「协战|队伍」确认在准备页；首场后处理默认队伍确认弹窗。
- 副本页面有「队伍预设」选队出战（同时替换御魂和队伍）；面板自动选队接入中。
- 配置了第一/第二个队友名字才等待队友；属性/层数由下拉配置决定，页内按 OCR 导航。"""
    FLOW_CHART = [
        ("start", "启动：战斗-觉醒"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "进探索 → 开加成 → 底栏「觉醒」→ 觉醒之塔"),
                ("step", "点选属性（火/风/水/雷）→ 选层（壹层/拾层，页内滑动）"),
                ("step", "组队：不公开/仅邀请 → 邀请好友"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "等全部队友到位（AND，各等 30s）", "等不齐 → 记缺席 → Back_Home → return False"),
                    ("step", "扫「协战|队伍」确认准备页 → 第二场起重新上锁 → 点开战"),
                    ("step", "首场检测自动，后续 click_green"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：默认队伍确认弹窗（「默认」→「确定」）"),
                ]),
                ("step", "Back → 确认 → Home_Button → in_home_and_back"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "进探索 → 开加成 → 觉醒之塔 → 选属性/层数"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "第二场起重新上锁 → 点「挑战」→ 首场检测自动"),
                    ("step", "Find_finish 等结算", "失败/超时 → return False"),
                    ("step", "首场后：队长邀请弹窗处理"),
                ]),
                ("step", "Back → 确认 → Home_Button → in_home_and_back"),
            ]),
            ("队员", [
                ("title", "队员流程"),
                ("step", "进探索开加成 → 等队长邀请（Invitation_Confirm，300s）"),
                ("dec", "收到邀请?", [
                    ("是", [
                        ("step", "Member_battle：跟随进战", "首场换预设/自动；Member_Confirm/Leader_Invitation 弹窗处理"),
                    ]),
                    ("否", [
                        ("step", "等待邀请超时 → return False"),
                    ]),
                ]),
            ]),
        ]),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-觉醒"

        self.default_config.update({
            "Awake": "火",
            "Awake Zones": "拾层",
        })
        self.config_type.update({
            "Awake": {
                "type": "drop_down",
                "options": ["火", "风", "水", "雷"],
            },
            "Awake Zones": {
                "type": "drop_down",
                "options": ["拾层", "壹层"],
            },
        })

    def awake_page(self):
        if not self.click_explore_entrance(time_out=6):  # 部分皮肤下 Home_Explore 模板匹配不到，统一走探索入口点击
            self.log_warning("找不到探索入口（Home_Explore/Fox_Home_Explore）")
        self.info_set("步骤", "进入探索页面")

        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")
        if self.wait_click_feature('Exploration_Awake', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("Exploration_Awake")
        elif self.ocr_and_click(['觉醒','材料'],1,box=self.box_of_screen(0.03, 0.88, 0.11, 0.99)):
            self.log_info("已点击「觉醒/材料」入口")
        else:
            self.log_info('找不到觉醒 ')
            return False

        if self.wait_ocr(match=re.compile("觉醒|之塔"), box=self.box_of_screen(0.11, 0, 0.17, 0.1), time_out=6):
            if self.config["Awake"] == "火":
                self.click_relative(0.15,0.34)
                self.sleep(1)
            if self.config["Awake"] == "风":
                self.click_relative(0.4,0.34)
                self.sleep(1)
            if self.config["Awake"] == "水":
                self.click_relative(0.63,0.34)
                self.sleep(1)
            if self.config["Awake"] == "雷":
                self.click_relative(0.86,0.34)
                self.sleep(1)
        if self.config["Awake Zones"] == "壹层":
            self._swipe(0.11, 0.22,0.11, 0.69,  0.5)
            self._swipe(0.11, 0.22,0.11, 0.69,  0.5)
            self.sleep(0.5)
            if text := self.ocr_and_click('壹层', 1, box=self.box_of_screen(0.05, 0.1, 0.21, 0.26), time_out=6, ):
                self.log_info('壹层')
                return True
            else:
                self.log_info('找不到壹层')
                return False
        elif self.config["Awake Zones"] == "拾层":
            self._swipe(0.11, 0.69, 0.11, 0.22, 0.5)
            self._swipe(0.11, 0.69, 0.11, 0.22, 0.5)
            self.sleep(0.5)
            if text:=self.ocr_and_click('拾层',1,box=self.box_of_screen(0.05, 0.67, 0.21, 0.96),time_out=6,):
                    self.log_info('拾层')
                    return True
            else:
                self.log_info('找不到拾层')
                return False

    # 基类 _run_impl 调用的副本导航钩子
    dungeon_page = awake_page
