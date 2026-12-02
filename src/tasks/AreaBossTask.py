import re

from src.tasks.BaseBattleTask import BaseBattleTask


class AreaBossTask(BaseBattleTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
地域鬼王每日挑战：按「Area Boss」配置筛选页签（悬赏/热门/最新/征服/收藏），三只鬼王轮换
挑战（1 级锁定阵容自动战斗即可）；建议锁定阵容（打鬼王限定式神）。
## 要点
- 筛选页已开时直点配置页签；没开 → 点「筛选」按钮（模板优先、OCR 兜底）再点页签。
- 三只鬼王按 1→2→3 轮换挑战；每日挑战完成后自动关弹窗收尾。"""
    FLOW_CHART = [
        ("start", "启动：日常-战斗-地域鬼王"),
        ("step", "进探索 → 底栏「地域鬼王」入口（模板优先，OCR 兜底）"),
        ("loop", "挑战循环（挑战次数 / 挑战时限）", [
            ("step", "筛选页已开 → 直点配置的页签", "没开 → 点「筛选」按钮（模板/OCR）再点页签"),
            ("step", "轮换点鬼王行：第 N 场 = (N-1)%3+1 行", "三只鬼王轮换，越界取模"),
            ("step", "锁定阵容；首场开启预设换队则先解锁阵容", "地域鬼王建议锁定打 1 级自动战斗"),
            ("step", "点「挑战」→（换队场：准备界面「预设」弹窗按名字应用队伍后出战并重新锁定）→ 检测自动 → click_green"),
            ("step", "Find_finish 等结算", "失败/超时 → return False"),
            ("step", "Daily_New_Cancel 关闭「今日挑战完成」弹窗", "找不到 → Back_Home → return False"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-地域鬼王"

        self.default_config.update({
            "Area Boss": "悬赏",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Area Boss": "要挑战的鬼王筛选页签：悬赏/热门/最新/征服/收藏；页内三只鬼王按 1→2→3 轮换挑战",
            "Preset Enable": "预设换队：开启后首场鬼王挑战前解锁阵容，在挑战准备界面点「预设」按「队伍名」应用队伍后重新锁定；之后场次锁定直打",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字），留空不换队",
            "Group Name": "队伍预设分组名（可选）：填写后先在预设弹窗左列定位到该分组再找队伍，留空则逐个分组搜索",
        })
        self.config_type.update({
            "Area Boss": {
                "type": "drop_down",
                "options": ["悬赏", "热门", "最新", "征服", "收藏"],
            },
        })


    def run(self):

        self._humanize_reset()
        self.in_home_and_back()
        if not self.AreaBoss_page():
            self.log_warning("找不到鬼王页面")
            return False
        if not self.Battle():
            self.log_warning("地域鬼王挑战失败")
            return False
        self.sleep(1)
        self.Back_Home()
        return True

    def AreaBoss_page(self):
        self.into_explore()

        if self.wait_click_feature('Exploration_AreaBoss', threshold=0.7,
                                        box=self.B('bottom'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 AreaBoss")
            self.info_set("步骤", "进入探索页面")
            return True
        else:
            if self.ocr_and_click(['地域','鬼王'],1,box=self.box_of_screen(0.48,0.94,0.55,0.98)):
                self.log_info("已点击「地域鬼王」入口")
                return True
            else:
                self.log_warning("未找到「地域鬼王」入口")
                return False
        

    def Battle(self):
        self.log_info("进入battle")
        self.count = 1
        self.trigger_count = 1  # 任务实例跨次启动复用，不重置会在第二次运行首战越界
        group_rows = {
            1: (0.84, 0.32, 0.9, 0.42),
            2: (0.84, 0.53, 0.9, 0.63),
            3: (0.84, 0.75, 0.9, 0.84),
        }
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            # 筛选页已开时直点配置的页签
            if self.ocr_and_click(self.config["Area Boss"], 0.5, time_out=2, box=self.B('Areaboss_Filter_Page')):
                self.log_info(f"已点击「{self.config['Area Boss']}」页签")
            else:
                if self.wait_click_feature('Areaboss_Filter', threshold=0.7,
                                            box=self.B('Areaboss_Filter'),
                                            raise_if_not_found=False, time_out=5, after_sleep=1):
                    self.log_info("打开地域鬼王筛选")
                    self.info_set("步骤", "选择鬼王")
                elif self.ocr_and_click(['筛','选'],time_out=5,box=self.B('Areaboss_Filter')):
                    self.log_info("已点击「筛选」按钮")
                self.wait_click_ocr(match=re.compile(self.config["Area Boss"]),
                                    box=self.B('Areaboss_Filter_Page'),
                                    time_out=3)
            self.sleep(1)
            self.click_rect_random(group_rows[(self.trigger_count - 1) % 3 + 1])  # 三只鬼王轮换，越界取模
            if self.count == 1 and self._preset_pending():
                self.Lock_team((0.86, 0.88, 1, 1), lock=False)  # 解锁才会出现准备界面与「预设」按钮
            else:
                self.Lock_team((0.86, 0.88, 1, 1))

            if self.ocr_and_click(['挑战'],0.5,box=self.box_of_screen(0.86,0.73,0.93,0.79)):
                self.log_info("已点击「挑战」")
            else:
                # 未识别到「挑战」（如当日已打完），打日志并中止，不再干等换队与结算超时
                self.log_warning("未找到「挑战」按钮，结束本轮地域鬼王")
                return False
            if self.count == 1 and self._preset_pending():
                # 准备界面「预设」弹窗按名字应用队伍 → 出战 → 重新锁定，之后场次直打
                self.apply_preset_on_prep(lock_box=(0.86, 0.88, 1, 1))
            if self.count == 1:
                self.log_info("检测是否为自动")
                self.change_auto(self.green,self.GreenNum)
            else:
                self.click_green(self.green,self.GreenNum)
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            
            if not self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                    box=self.B('Daily_New_Cancel'),
                                    raise_if_not_found=False, time_out=5, after_sleep=1):
                self.log_warning("找不到Daily_New_Cancel")
                self.Back_Home()
                return False
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count+=1
            self.trigger_count+=1
        return True
