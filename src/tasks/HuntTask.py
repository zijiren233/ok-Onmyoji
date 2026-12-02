import re
import random

from src.tasks.BaseBattleTask import BaseBattleTask


class HuntTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动：一场打完即收工，移除无效的「挑战时限」选项
    TEAM_SESSION = True     # 寮内狩猎战是多人玩法（带协战、全寮一起打），休息/摸鱼/抖动一律不做
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
寮内狩猎战（每周一~周四）：进阴阳寮 → 狩猎战入口 → 点挑战 → 准备 → 一场打完收工。
多人玩法（TEAM_SESSION）：全程不做休息/摸鱼/输入抖动（队友会干等）。
不支持更换协战式神。"""
    FLOW_CHART = [
        ("start", "启动：日常-寮内-狩猎战"),
        ("step", "回主页 → 解析预设队伍（Preset Enable 时经式神录切换）"),
        ("step", "进阴阳寮 → 点「狩猎」进狩猎战", "寮页签没有 → 神社 YinYang_Shrine → YinYang_Hunt 兜底"),
        ("step", "点「挑战」→ 确认进战斗准备页（扫「预设|加成」）"),
        ("step", "「锁定队伍」开启时在准备页换预设（不解锁锁定）→ 点「准备」→ 检测自动（狩猎协战绿标 6 点位）"),
        ("step", "等 Battle_Success（BattleTime 上限）", "没等到 → 战斗失败 return False"),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-狩猎战"
        self.description = "寮内狩猎战，每周一~周四开放。暂不支持更换协战式神；「锁定队伍」开启时只在准备页尝试按预设编号换队，不会先解锁锁定（队伍上锁时换队可能不生效），与其它任务不同"
        self.default_config.update({

        })
        self.config_description.update({

        })
        self.green = {
            1: (0.04, 0.59),
            2: (0.23, 0.43),
            3: (0.37, 0.53),
            4: (0.58, 0.58),
            5: (0.44, 0.92),
            6: (0.2, 0.71),
        }
    def run(self):
        self._humanize_reset()
        self.in_home_and_back()
        self.group, self.team = self._parse_preset(self.config["Preset Team"])
        if self.config["Preset Enable"]:
            self.SwitchSoul_by_num(self.group, self.team)

        if not self.hunt_page():
            self.log_warning("没有进入狩猎战页面")
            self.Back_Home()
            return False
        if self.battle():
            self.Back_Home()
            return True
        else:
            return False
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
        if not self.wait_click_feature("YinYang_Hunt", threshold=0.7,
                                       box=self.box_of_screen(0.08, 0.49, 0.31, 0.87),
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
        self.click_rect_random((0.89, 0.8, 0.96, 0.94))
        self.log_info("点击挑战")
        if self.wait_ocr(match=re.compile("预设|加成"),time_out=6,
                         box=self.box_of_screen(0.0, 0.89, 0.14, 1),
                         raise_if_not_found=False):
            self.log_info("进入狩猎战战斗页面")
        if self.config["Lock Team Enable"]:
            self.Change_team(self.group, self.team)
        self.sleep(1)
        self.log_info("点击准备")
        self.click_rect_random((0.87, 0.73, 0.96, 0.86))
        self.log_info("检测是否为自动")
        self.change_auto(self.green,self.GreenNum)
        if self.wait_click_feature('Battle_Success', threshold=0.8,
                                box=self.box_of_screen(0.2, 0, 0.5, 0.43),
                                raise_if_not_found=False,
                                time_out=self.BattleTime,
                                after_sleep=0.5):
            self.log_info("战斗完成")
            return True
        else:
            self.log_info("战斗失败")
            self.Back_Home()
            return False

