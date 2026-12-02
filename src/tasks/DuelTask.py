import re
import random

from src.tasks.BaseBattleTask import BaseBattleTask

DUEL_RANKS = ["一段", "二段", "三段", "四段", "五段", "六段", "七段", "八段", "九段", "名仕"]

# 段位匹配正则模块级预编译，避免循环内重复 compile
_DUEL_RANKS_RE = re.compile("|".join(DUEL_RANKS))


class DuelTask(BaseBattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "周常-斗技"
        self.description = "挂机打斗技：目标段位选「一段」时按挑战次数收尾，其它段位打到该段位即停；自动点「自动上阵」与「自动战斗」（轮换选式神模式），上阵顺序请第一次手动设置好；长时间没打过斗技请先手动打一场消除弹窗"
        self.rank = 0 #斗技分数
        self.rank_num = 0 #斗技段数
        self.default_config.update({
            "Duel": "一段",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_type.update({
            "Duel": {
                "type": "drop_down",
                "options": ["一段", "二段", "三段", "四段", "五段", "六段", "七段", "八段", "九段", "名仕"],
            },
        })
        self.config_description.update({
            "Duel": "目标段位：选「一段」时按挑战次数挂机，其它段位会一直打到该段位后收尾",
            "AttackNumber": "「Duel」选「一段」时生效：按挑战次数挂机，打满该次数即收尾，适合每周刷斗技积分换蓝票的玩家",
            "Preset Enable": "预设换队：开启后首场斗技在准备界面点「预设」按「队伍名」应用队伍，之后场次沿用该队伍",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字），留空不换队",
            "Group Name": "队伍预设分组名（可选）：填写后先在预设弹窗左列定位到该分组再找队伍，留空则逐个分组搜索",
        })

        # 绿标点击点，格式 (x, y)，与基类 change_auto/click_green 一致
        self.green = {
            1: (0.25, 0.60),
            2: (0.39, 0.545),
            3: (0.52, 0.535),
            4: (0.65, 0.545),
            5: (0.79, 0.615),
            6: (0.52, 0.71),
        }
        # 绿标按钮矩形区域 (x1, y1, x2, y2)，供点击用
        self.green_rects = {
            1: (0.24, 0.56, 0.26, 0.64),
            2: (0.38, 0.52, 0.40, 0.57),
            3: (0.51, 0.51, 0.53, 0.56),
            4: (0.64, 0.52, 0.66, 0.57),
            5: (0.78, 0.58, 0.80, 0.65),
            6: (0.51, 0.69, 0.53, 0.73),
        }

    def _current_rank_idx(self):
        """清弹窗后 OCR 检测当前段位，返回段位索引，识别不到返回 -1。"""
        res = self.wait_ocr(match=_DUEL_RANKS_RE,
                            time_out=3,
                            box=self.box_of_screen(0.42, 0.58, 0.58, 0.74),
                            raise_if_not_found=False)
        for _ in range(5):
            if res:
                break
            # 段位文字被弹窗遮挡：点击顶部空白关闭弹窗后重读
            self.click_rect_random((0.24, 0.16, 0.77, 0.32))
            self.sleep(1)
            self.log_info("可能有弹窗，关闭后重读段位")
            res = self.wait_ocr(match=_DUEL_RANKS_RE,
                                time_out=3,
                                box=self.box_of_screen(0.42, 0.58, 0.58, 0.74),
                                raise_if_not_found=False)
        if res:
            text = "".join(r.name for r in res)
            for i, rank in enumerate(DUEL_RANKS):
                if rank in text:
                    return i
        return -1

    def run(self):
        self._humanize_reset()
        self.in_home_and_back()

        if self.duel_page() is False:
            return False
        return self.battle()
    def duel_page(self):
        self.into_town()
        if self.wait_click_feature('Duel', threshold=0.8,
                                          time_out=6, box=self.box_of_screen(0.57, 0.16, 0.65, 0.34),
                                          raise_if_not_found=False):
            self.log_info("进入斗技")
            self.sleep(1)
        else:
            self.log_warning("没找到斗技")
            return False
        self.click_rect_random((0.3, 0.05, 0.7, 0.18))#长时间不进入消除弹窗

    def battle(self):
        target = self.config["Duel"]
        target_idx = DUEL_RANKS.index(target) if target in DUEL_RANKS else 0
        self.log_info(f"目标段位:{target}, 模式:{'按次数' if target_idx == 0 else '按段数'}")
        self.count = 1
        while True:
            # 挑战时限对两种模式统一生效；按次数模式另有次数上限
            if self._time_up():
                break
            if target_idx == 0 and self.AttackNumber > 0 and self.count > self.AttackNumber:
                break
            for i in range(3):
                if self.wait_ocr(match=re.compile("斗技"),
                                        time_out=3,
                                        box=self.box_of_screen(0, 0, 0.2, 0.2),
                                        raise_if_not_found=False, ):
                    self.log_info(f"进入战斗准备页面")
                    break
                else:
                    self.click_rect_random((0.44, 0.17, 0.55, 0.27))
            if target_idx != 0:
                # 目标段位模式：完成清弹窗和段位读取后再判断是否达标
                cur_idx = self._current_rank_idx()
                if cur_idx >= target_idx:
                    self.log_info(f"已达到目标段位 {target}，停止斗技")
                    break
                if cur_idx >= 0:
                    self.log_info(f"当前段位:{DUEL_RANKS[cur_idx]}")
                else:
                    self.log_info("未识别到段位")
            if self.count == 1 and self._preset_pending():
                # 准备界面「预设」弹窗按名字应用队伍；不代点出战，下方统一点开始
                self.apply_preset_on_prep(start_battle=False)
            self.sleep(1)
            self.click_rect_random((0.92, 0.81, 0.95, 0.88)) #start
            if not self.wait_click_feature('Duel_Auto_Choose', threshold=0.8,
                                           time_out=6, box=self.box_of_screen(0.0, 0.13, 0.08, 0.27),
                                           raise_if_not_found=False):
                self.log_warning("没有检测到自动上阵")
            if not self.wait_click_feature('Duel_Auto_Battle', threshold=0.8,
                                           time_out=120, box=self.box_of_screen(0.0, 0.74, 0.13, 0.99),
                                           raise_if_not_found=False):
                self.log_warning("没有检测到自动战斗")
            self.log_info("进入绿标")
            self.sleep(0.3)
            if self.GreenNum != 0:
                self.click_rect_random(self.green_rects[self.GreenNum])
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                # 正常战败：记录后继续下一场
                self.log_warning("斗技战败，继续下一场")
            elif res != 1:
                # 超时等异常情况：中止任务
                self.log_warning(f"战斗未正常结束（返回码 {res}），中止斗技")
                self.Back_Home()
                return False
            self.log_info(f"{self.count}次斗技战斗结束")
            self.count += 1
            self._grind_rest("斗技")  # 时间制短休
        self.Back_Home()
        return True




