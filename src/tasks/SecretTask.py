import re

from src.tasks.BaseBattleTask import BaseBattleTask
class SecretTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动：逐个「未通关」章节打完为止，移除无效的「挑战时限」选项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
周常秘闻副本竞速：进秘闻页 → 下滑到最底 → 点第一个副本 → 「进入」竞速 → 循环扫「未通关」
逐个打完（最多 10 层），全部通关后退出回主页。定位是给小号/不打竞速的玩家稳定通关，
组一套稳定阵容即可。
## 要点
- 第二场起重新上锁（否则会停在准备界面等人工开战）。
- 结算是秘闻专用链路（Battle_Finish/Battle_Success 合并识别）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 秘闻按「未通关」逐层打，不由次数驱动
        self._drop_config_keys("AttackNumber")
    FLOW_CHART = [
        ("start", "启动：周常-秘闻竞速"),
        ("step", "回主页"),
        ("step", "进探索 → 底栏「秘闻」→ 确认「秘闻|副本」页"),
        ("step", "点顶部 → 下滑到列表底部 → 点第一个副本 → 「进入」竞速"),
        ("loop", "逐层挑战（count ≤ 10）", [
            ("dec", "扫到「未通关」?", [
                ("否", [
                    ("step", "挑战完成，退出循环"),
                ]),
                ("是", [
                    ("step", "锁定阵容（首场开启预设换队则先解锁）→ 点进入战斗"),
                    ("step", "（换队场：准备界面「预设」弹窗按名字应用队伍后出战并重新锁定）→ 首场检测自动，后续 click_green"),
                    ("step", "秘闻专用结算识别", "失败/超时 → return False"),
                ]),
            ]),
        ]),
        ("step", "点左上退出 → Back_Home"),
        ("end", "结束"),
    ]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "周常-秘闻竞速"
        self.description = "自动通关秘闻副本竞速：逐层挑战「未通关」章节直到全部通关，配置一套稳定通关的阵容即可"

        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Preset Enable": "预设换队：开启后首层秘闻挑战前解锁阵容，在挑战准备界面点「预设」按「队伍名」应用队伍后重新锁定；之后场次锁定直打",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字），留空不换队",
            "Group Name": "队伍预设分组名（可选）：填写后先在预设弹窗左列定位到该分组再找队伍，留空则逐个分组搜索",
        })
    def run(self):
        self._humanize_reset()
        self.in_home_and_back()
        if not self.secret_page():
            self.log_warning("找不到页面")
            return False
        if not self.secret_battle():
            self.log_warning("秘闻失败")
            return False
        return True

    def secret_page(self):
        self.into_explore()
        self.info_set("步骤", "进入探索页面")

        if self.wait_click_feature('Exploration_Secret', threshold=0.7,
                                   box=self.B('bottom'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 Exploration_Secret")
        if self.wait_ocr(match=re.compile("秘闻|副本"),
                                   time_out=6,
                                   box=self.box_of_screen(0, 0, 0.17, 0.1)):
            self.log_info("进入秘闻页面")
            self.click_relative(0.5,0.1)
            self._swipe(0.36, 0.22, 0.37, 0.86, 0.2)
            self._swipe(0.36, 0.22, 0.37, 0.86, 0.2)
            self._swipe(0.36, 0.3,0.37, 0.81,0.2)
            self.sleep(1)
            self.click_relative(0.22, 0.24)
            if self.wait_click_ocr(match=re.compile("进入"),
                                box=self.box_of_screen(0.88, 0.82, 0.97, 0.95),
                                raise_if_not_found=False,
                                time_out=3,):
                self.log_info("进入竞速")
            return True
        else:
            self.log_info('找不到秘闻')
            return False
    def secret_battle(self):
        if self.wait_ocr(match=re.compile("未通关|未解锁|壹|贰|叁|肆|伍|陆|柒|捌|玖|拾"),
                               box=self.box_of_screen(0.16, 0.21, 0.45, 0.9),
                               time_out=3,
                               raise_if_not_found=False):
            self.log_info("进入秘闻战斗")
        self.count = 1
        if self._preset_pending():
            self.Lock_team((0.86, 0.93, 0.9, 1.0), lock=False)  # 解锁才会出现准备界面与「预设」按钮
        else:
            self.Lock_team((0.86, 0.93, 0.9, 1.0))
        while self.count <= 10:
            if self.wait_click_ocr(match=re.compile("未通关"),
                                                     box=self.box_of_screen(0.33, 0.21, 0.43, 0.89),
                                                     time_out=6,
                                                     raise_if_not_found=False):
                self.log_info("有未通关")
            else:
                self.log_info("挑战完成")
                break
            if self.count == 2:
                # 仅第二场补锁一次：确保后续场次保持锁定直进
                self.log_info("第二场重新锁定阵容")
                self.Lock_team((0.86, 0.93, 0.9, 1.0))

            self.click_rect_random((0.87, 0.77, 0.94, 0.89))
            self.log_info("进入战斗")

            if self.count == 1 and self._preset_pending():
                # 准备界面「预设」弹窗按名字应用队伍 → 出战 → 重新锁定，之后场次直打
                self.apply_preset_on_prep(lock_box=(0.86, 0.93, 0.9, 1.0))
            if self.count == 1:
                self.log_info("进入检测1")
                self.log_info("检测是否为自动")
                self.change_auto(self.green,self.GreenNum)
            else:
                self.click_green(self.green,self.GreenNum)

            res = self.secret_battle_find_finish()
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self.log_info(f"第 {self.count} 个挑战")
            self.count += 1
        self.sleep(1)
        self.click_relative(0,0.06)
        if self.Back_Home():
            return True
        else:
            return False
    def secret_battle_find_finish(self):
        """
                等待战斗结束并处理结算画面。

                Returns:
                    1  战斗成功
                    2  战斗失败
                    3  超时
                """
        result = 1
        def check():
            nonlocal result
            if self.wait_click_feature('Battle_Finish', threshold=0.7,
                                       box=self.B('Battle_Finish'),
                                       raise_if_not_found=False, time_out=1,
                                       after_sleep=0.5):
                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                         box=self.B('Battle_Finish')):
                    self.click(res1)
                    self.sleep(0.5)
                    self.log_info("第一次没点到")
                    return True
                else:
                    self.log_info("第一次点到")
                    return True
            if self.wait_click_feature('Battle_Success', threshold=0.9,
                                       box=self.box_of_screen(0, 0, 0.49, 0.43),
                                       raise_if_not_found=False, time_out=1,
                                       after_sleep=0.5):
                self.log_info("已点击胜利横幅，等待结算按钮")
                # 胜利横幅后仍需点击 Battle_Finish 结算按钮，继续轮询等待
                return False
            if self.ocr(match=re.compile("提升|再次|阴阳师"),
                                box=self.box_of_screen(0.22, 0.53, 0.79, 0.8)):
                result = 2
                if res := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                    self.click_rect_random(res)
                    self.log_info("已点击战斗失败画面")
                return True
            else:
                return False

        if self.wait_until(check, time_out=self.BattleTime, settle_time=0, raise_if_not_found=False):
            return result

        self.log_warning("战斗结束超时")
        return 3




