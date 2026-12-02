import random
import re

from src.tasks.BuffBattleTask import BuffBattleTask



class HeroTask(BuffBattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "战斗-英杰试炼"
        self.description = "英杰试炼挂机打经验本：英杰选「源赖光」走鬼兵演武，选「藤原道长」走传承试炼"
        self.default_config.update({
            "Hero": "源赖光",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Hero": "选择挑战的英杰：源赖光（鬼兵演武）或藤原道长（传承试炼）",
            "Preset Enable": "预设换队：开启后首场英杰试炼挑战前解锁阵容，在挑战准备界面点「预设」按「队伍名」应用队伍后重新锁定；之后场次锁定直打",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字），留空不换队",
            "Group Name": "队伍预设分组名（可选）：填写后先在预设弹窗左列定位到该分组再找队伍，留空则逐个分组搜索",
        })
        self.config_type.update({
            "Hero": {
                "type": "drop_down",
                "options": ["源赖光", "藤原道长"],
            },
        })
        self.israikou = True
    def run(self):
        self._humanize_reset()
        try:
            return self._run_impl()
        finally:
            self.close_buff_after_task()

    def _run_impl(self):
        self.in_home_and_back()
        if not self.hero_page():
            return False
        if not self.battle_page():
            return False
        self.Back_Home()
        return True


    def hero_page(self):
        self.into_explore()

        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("加成开启成功")
        else:
            self.log_info("加成未开启")

        if self.wait_click_feature('Exploration_Hero', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("点击英杰试炼")
        if self.wait_ocr(match=re.compile("英杰|试炼"), box=self.box_of_screen(0, 0, 0.2, 0.2),
                         time_out=6,raise_if_not_found=False):
            self.log_info("进入英杰试炼")
        res = self.wait_ocr(box=self.box_of_screen(0.02, 0.85, 0.11, 0.97),
                            time_out=6, raise_if_not_found=False)
        if not res:
            self.log_warning("未识别到当前英杰页签")
            return False
        text = str(res)
        if "藤原" in text:
            self.israikou = False
        elif "源氏" in text:
            self.israikou = True
        else:
            self.log_warning(f"未识别到英杰名称: {text}")
            return False

        if self.config["Hero"] == "源赖光" and not self.israikou:
            self.sleep(1)
            self.click_rect_random((0.04, 0.17, 0.08, 0.23))
            if self.wait_ocr(match=re.compile("选择"), box=self.box_of_screen(0.11, 0, 0.17, 0.1),
                         time_out=6,raise_if_not_found=False):
                self.log_info("进入英杰选择")
            else:
                return False
            self.sleep(1)
            self.click_rect_random((0.2, 0.37, 0.29, 0.54))
            self.israikou = True

        if self.config["Hero"] == "藤原道长" and self.israikou:
            self.sleep(1)
            self.click_rect_random((0.04, 0.17, 0.08, 0.23))
            if self.wait_ocr(match=re.compile("选择"), box=self.box_of_screen(0.11, 0, 0.17, 0.1),
                         time_out=6,raise_if_not_found=False):
                self.log_info("进入英杰选择")
            else:
                return False
            self.sleep(1)
            self.click_rect_random((0.46, 0.38, 0.53, 0.59))
            self.israikou = False
        return True

    def battle_page(self):
        if self.israikou:
            if self.wait_click_ocr(match=re.compile("鬼兵|演武|经验"), box=self.box_of_screen(0.05, 0.39, 0.17, 0.76),
                         time_out=6,raise_if_not_found=False):
                if self.wait_ocr(match=re.compile("鬼兵|演武"), box=self.box_of_screen(0.11, 0, 0.17, 0.1),
                         time_out=6,raise_if_not_found=False):
                    self.log_info("进入鬼兵演武经验副本")
                    return self.battle()
                else:
                    return False
            return False
        else:
            if self.wait_click_ocr(match=re.compile("传承|试炼|经验"), box=self.box_of_screen(0.22, 0.23, 0.32, 0.68),
                         time_out=6,raise_if_not_found=False):
                if self.wait_ocr(match=re.compile("传承|试炼"), box=self.box_of_screen(0.11, 0, 0.17, 0.1),
                         time_out=6,raise_if_not_found=False):
                    self.log_info("进入传承试炼经验副本")
                    return self.battle()
                else:
                    return False
            return False
    def battle(self):
        self.count = 1
        self._no_challenge = 0  # 入口清零连败计数，避免实例复用残留

        if self._preset_pending():
            self.Lock_team((0.56, 0.86, 0.76, 0.99), lock=False)  # 解锁才会出现准备界面与「预设」按钮
        else:
            self.Lock_team((0.56, 0.86, 0.76, 0.99))
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self.count >= 2:
                # 第二场起点「挑战」前重新上锁，避免停在准备界面等人工开战
                self.log_info("第二场起重新锁定阵容")
                self.Lock_team((0.56, 0.86, 0.76, 0.99))

            if self.wait_click_ocr(match=re.compile("挑战"), box=self.box_of_screen(0.87, 0.79, 0.97, 0.95),
                                time_out=6,raise_if_not_found=False):
                self._no_challenge = 0   # 成功点中即清零：实例跨轮复用，残留计数会让下一轮 OCR 抖动误判连败
                self.log_info("进入战斗")
                if self.count == 1 and self._preset_pending():
                    # 准备界面「预设」弹窗按名字应用队伍 → 出战 → 重新锁定，之后场次直打
                    self.apply_preset_on_prep(lock_box=(0.56, 0.86, 0.76, 0.99))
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
                self._grind_rest("英杰试炼")  # 时间制短休
                self.count += 1
            else:
                # 连续找不到「挑战」（当日次数用尽/入口异常）时按上限退出，避免空转
                self._no_challenge += 1
                if self._no_challenge >= 3:
                    self.log_warning("连续 3 次找不到「挑战」按钮，结束英杰试炼")
                    return False
        return True







