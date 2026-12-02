from ok import communicate

from src.tasks.BaseBattleTask import BaseBattleTask


class WantedQuestsTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动（按悬赏清单），移除无效的「挑战时限」选项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
自动完成悬赏封印：依次点 4 张悬赏卡，识别「式神碎片挑战」入口打完对应副本。
勾协、需要邀请好友的协作任务不自动完成，检测到时仅推送提示，请手动处理。
## 要点
- 悬赏详情弹窗用顶部空白点击关闭，避免遮挡后续卡片。
- 每场开战前锁定阵容；首场检测自动，后续点绿标集火。
- 战斗失败/超时直接结束任务；打完 4 张回主页收尾。"""
    FLOW_CHART = [
        ("start", "启动：日常-悬赏封印"),
        ("step", "回主页 → 点「悬赏封印」入口（双模板兜底）→ 确认悬赏页"),
        ("loop", "逐张悬赏卡（最多 4 张）", [
            ("dec", "第 1 张检测到勾协/邀请好友任务?", [
                ("是", [
                    ("note", "推送提示「请手动处理」，跳过该张"),
                ]),
                ("否", [
                    ("step", "点悬赏卡 → 识别「式神碎片挑战」入口并点挑战", "非碎片挑战或已完成 → 关弹窗跳过"),
                ]),
            ]),
            ("step", "挑战页锁定阵容 → 点开战", "首场检测自动，后续点绿标"),
            ("step", "等结算", "失败/超时 → return False"),
            ("step", "回主页 → 重新进悬赏继续下一张"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-悬赏封印"
        self.description = "自动完成悬赏封印；勾协、需邀请好友的协作任务不自动完成，检测到时仅提示，请手动处理"
        # 悬赏按 4 张悬赏卡固定打完，不换预设队伍（不声明相关配置），次数不由配置驱动
        self._drop_config_keys("AttackNumber")
    def run(self):
        self._humanize_reset()
        self.in_home_and_back()
        if not self.wanted_page():
            self.log_warning("找不到悬赏封印页面")
            return False
        if not self.wanted_battle():
            self.log_warning("悬赏失败")
            return False
        return True
    def wanted_page(self):
        if self.wait_click_feature('Wanted', threshold=0.7,
                             box=self.box_of_screen(0.16, 0.17, 0.27, 0.6),
                             raise_if_not_found=False, time_out=3):
            self.log_info('点击悬赏封印')
        elif self.wait_click_feature('Wanted2', threshold=0.7,
                             box=self.box_of_screen(0.16, 0.17, 0.27, 0.6),
                             raise_if_not_found=False, time_out=3):
            self.log_info('点击悬赏封印')
        self.sleep(1)

        if not self.wait_feature('WantedQuests_Feature', threshold=0.7,
                                 box=self.box_of_screen(0.42, 0.05, 0.59, 0.18),
                                 raise_if_not_found=False, time_out=3):
            self.log_warning("找不到悬赏封印")
            return False
        self.log_info("进入悬赏")
        return True

    def wanted_battle(self):
        click_rows={
            1: (0.11, 0.56, 0.32, 0.7),
            2: (0.34, 0.56, 0.56, 0.7),
            3: (0.58, 0.56, 0.79, 0.7),
            4: (0.81, 0.56, 0.9, 0.7),
        }
        self.count = 1 #打到第几个了
        self.trigger_count = 1 #战斗了几次

        while self.count <= 4:

            if self.count == 1:
                jade = self.find_one(["Home_WantedQuests_Jade"],
                                     threshold=0.75, box=self.box_of_screen(0.11, 0.23, 0.32, 0.83))
                self.sleep(0.5)
                friend = self.find_one(["Home_WantedQuests_Friend","Home_WantedQuests_Friend2"],
                                       threshold=0.75, box=self.box_of_screen(0.11, 0.23, 0.32, 0.83))
                if jade and friend:
                    communicate.notification.emit('有勾协请手动处理', '提示', False, True, None, None)
                    self.log_warning("有勾协请手动处理")
                    self.count += 1
                    continue
                if friend:
                    self.count += 1
                    self.log_warning("有需要邀请好友的任务请手动处理")

                    continue
            self.click_rect_random(click_rows[self.count])
            self.log_info(f"开始第 {self.count} 个悬赏")
            if self.wait_feature('Wanted_Todo_Feature', threshold=0.7,
                                       box=self.box_of_screen(0.39, 0.28, 0.54, 0.44),
                                       raise_if_not_found=False, time_out=3):
                self.sleep(0.5)
                self.log_info("式神碎片挑战")
                self.click_rect_random((0.77, 0.35, 0.83, 0.4))
            elif self.wait_feature('Wanted_Todo_Feature', threshold=0.7,
                                     box=self.box_of_screen(0.41, 0.43, 0.52, 0.52),
                                     raise_if_not_found=False, time_out=3):
                    self.sleep(0.5)
                    self.log_info("式神碎片挑战")
                    self.click_rect_random((0.77, 0.45, 0.83, 0.49))
            else:
                self.log_info("不是式神碎片挑战或已完成，跳过")
                self.click_rect_random((0.09, 0.09, 0.87, 0.17))
                self.sleep(1)
                self.count += 1
                continue
            if not self.wait_feature('Shikigami_Challenge', threshold=0.7,
                                     box=self.box_of_screen(0.37, 0.0, 0.42, 0.09),
                                     raise_if_not_found=False, time_out=3):
                self.log_warning("挑战页面未出现，跳过该悬赏")
                # 先点顶部空白关闭悬赏详情弹窗，避免遮挡后续卡片
                self.click_rect_random((0.09, 0.09, 0.87, 0.17))
                self.sleep(1)
                self.count += 1
                continue
            self.sleep(2)
            # 后续轮次重新上锁，避免停在准备界面等人工开战
            self.Lock_team((0.82, 0.66, 0.96, 0.8))
            self.sleep(1)
            self.click_rect_random((0.85, 0.84, 0.91, 0.9)) #开始战斗

            if self.trigger_count == 1:
                self.log_info("进入检测1")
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
            self.trigger_count += 1
            self.count += 1
            if not self.wait_click_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8,
                                           raise_if_not_found=False,
                                           time_out=6):
                self.log_warning("找不到返回")
                return False
            if self.count <= 4:
                if self.In_Home():
                    self.sleep(2)
                    if self.wait_click_feature('Wanted', threshold=0.7,
                                         box=self.box_of_screen(0.16, 0.17, 0.27, 0.6),
                                         raise_if_not_found=False, time_out=3):
                        self.log_info('点击悬赏封印')
                        self.sleep(1)
                    elif self.wait_click_feature('Wanted2', threshold=0.7,
                                         box=self.box_of_screen(0.16, 0.17, 0.27, 0.6),
                                         raise_if_not_found=False, time_out=3):
                        self.log_info('点击悬赏封印')
                        self.sleep(1)
                    self.sleep(1)
                if not self.wait_feature('WantedQuests_Feature', threshold=0.7,
                                         box=self.box_of_screen(0.42, 0.05, 0.59, 0.18),
                                         raise_if_not_found=False, time_out=3):
                    self.log_warning("找不到悬赏封印")
                    return False
                self.log_info("进入悬赏")
                self.sleep(0.5)
                self.click_rect_random((0.09, 0.09, 0.87, 0.17))
        self.Back_Home()
        return True







