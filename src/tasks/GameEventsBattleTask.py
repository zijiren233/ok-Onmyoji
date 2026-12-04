import re
import random
import time

from src.tasks.BaseBattleTask import BaseBattleTask


class GameEventsBattleTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 按活动票数驱动，隐藏基类中的「挑战时限」配置项
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
当期活动爬塔：两段可选——短线体力战斗（古迹演武）与长线体力
战斗（刹那试炼）；票数可 OCR 自动识别或手动填写，不支持普通票。
**请每日手动领取活动票、消除活动弹窗**。
## 要点
 - 两段各自独立导航进活动页；活动战斗准备界面的预设不会替换御魂，
   开启预设御魂后各段进战斗前在式神录套用对应御魂配置。
- 短线段结算随机点上下两处、长线段固定右下确认区（防固定点位失效）；场间时间制短休。
- OCR 票数识别失败按 0 处理（循环不打）；关闭「启用OCR识别」时读手填票数。
## NEEDS LIVE（2026-12 盘点：活动页无实拍素材）
短线「拾此|一瞬」活动名正则随活动期轮换易失效；两段入口/页验/票数框均为同族推断
（模板 Battle_Finish/Soul_1 为既有实测）；首跑请留意日志与截图留证。"""
    FLOW_CHART = [
        ("start", "启动：活动-战斗-当期爬塔"),
        ("dec", "短线段（古迹演武）开启?", [
            ("是", [
                ("step", "回主页 →（开启预设御魂：式神录按「古迹演武队伍」应用御魂后回主页；失败 → 结束任务）"),
                ("step", "进活动页 → 点「战斗|古迹|演武」入口"),
                ("step", "读体力票数（OCR 或手填）→ 锁定阵容"),
                ("loop", "短线战斗循环（count < 票数）", [
                    ("step", "第二场起重新上锁 → 点「挑战」"),
                    ("step", "首场检测自动，后续 click_green"),
                    ("step", "等 Battle_Finish → 随机上/下结算点击（两次保险）"),
                    ("step", "_grind_rest 短休"),
                ]),
                ("step", "Back_Home"),
            ]),
            ("否", [
                ("step", "跳过短线段"),
            ]),
        ]),
        ("dec", "长线段（刹那试炼）开启?", [
            ("是", [
                ("step", "回主页 →（开启预设御魂：式神录按「刹那试炼队伍」应用御魂后回主页；失败 → 结束任务）"),
                ("step", "进活动页 → 点「挑战|刹那|试炼」入口"),
                ("step", "读长线票数（OCR 或手填）→ 锁定阵容"),
                ("loop", "长线战斗循环（count < 票数）", [
                    ("step", "第二场起重新上锁 → 点「挑战」"),
                    ("step", "首场检测自动，后续 click_green"),
                    ("step", "等 Soul_1 特征 → 结算点击（右下确认区）"),
                    ("step", "_grind_rest 短休"),
                ]),
                ("step", "Back_Home"),
            ]),
            ("否", [
                ("step", "跳过长线段"),
            ]),
        ]),
        ("end", "结束"),
    ]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-当期爬塔"
        self.description = "当期活动爬塔，请每日手动领取活动票并消除弹窗，不支持普通票，支持长短线体力战斗"
        self.count = 0


        self.isap = True

        self.ap_tickets = 0
        self.general_tickets = 0

        self.default_config.update({
            "ApMode": True,
            "GeneralClimb": True,
            "IsOcr": True,
            "GeneralTickets": 0,
            "ApTickets": 0,
            "Preset Enable": False,
            "Relic Team": "",
            "Instant Team": "",
        })
        self.config_description.update({
            "ApMode": "短线体力战斗（古迹演武）是否开启",
            "GeneralClimb": "长线体力战斗（刹那试炼）是否开启",
            "IsOcr": "是否采用自动识别票数，当识别不出请关闭该参数然后手动填写",
            "GeneralTickets": "长线体力票数量",
            "ApTickets": "短线体力票数量",
            "Preset Enable": "预设御魂：活动战斗准备界面的预设不会替换御魂；开启后各段进战斗前在式神录按"
                             "「古迹演武队伍」/「刹那试炼队伍」应用对应御魂配置（不换出战式神），"
                             "应用失败时直接结束任务，不浪费活动票硬打",
            "Relic Team": "古迹演武专用的式神录预设名称（预设列表里的队伍名字），"
                          "开启预设御魂时必填，留空视为未配置、任务直接结束",
            "Instant Team": "刹那试炼专用的式神录预设名称，开启预设御魂时必填，"
                            "留空视为未配置、任务直接结束",
        })
        self.config_type.update({
            "ApTickets": {"min": 0, "max": 999},
            "GeneralTickets": {"min": 0, "max": 999},
        })
        # 场数由两段的票数存量驱动，挑战次数与时限不适用
        self._drop_config_keys("AttackNumber", "Time Limit")

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if self.config["ApMode"]:
                self.in_home_and_back()
                # 活动战斗准备界面的预设不会替换御魂：开启预设时进战斗前先在式神录套用本段御魂；
                # 套用失败（含未填名）按失败收尾，不浪费活动票硬打
                if self.config.get("Preset Enable") and \
                        not self._apply_preset_souls(str(self.config.get("Relic Team") or "").strip()):
                    self.log_warning("古迹演武预设御魂应用失败，结束活动爬塔")
                    return False
                if not self.Battle_page1():
                    return False
            if self.config["GeneralClimb"]:
                self.in_home_and_back()
                if self.config.get("Preset Enable") and \
                        not self._apply_preset_souls(str(self.config.get("Instant Team") or "").strip()):
                    self.log_warning("刹那试炼预设御魂应用失败，结束活动爬塔")
                    return False
                if not self.Battle_page2():
                    return False
            return True
        finally:
            self.log_summary(t0, "活动小结")

    def Battle_page1(self):
        self.click_rect_random((0.35, 0.27, 0.39, 0.33))

        if self.wait_ocr(match=re.compile("拾此|一瞬"),
                         time_out=3,
                         box=self.box_of_screen(0.01, 0.02, 0.27, 0.12),
                         raise_if_not_found=False):
            self.sleep(2)
        self.sleep(1)   # 页签加载余量：后续 wait_ocr(战斗|古迹|演武) 本就能等加载，无需固定 3s
        if self.config["ApMode"]:
            if not self.wait_ocr(match=re.compile("战斗|古迹|演武"),
                                 time_out=3,
                                 box=self.box_of_screen(0.16, 0.33, 0.27, 0.45),
                                 raise_if_not_found=False):
                self.log_warning("找不到短线战斗入口")
                return False
            self.click_rect_random((0.16, 0.33, 0.27, 0.45))
            if self.wait_ocr(match=re.compile("古迹|演武"),
                             time_out=3,
                             box=self.box_of_screen(0.01, 0.02, 0.27, 0.12),
                             raise_if_not_found=False):
                self.sleep(2)
            self.log_info("进入体力战斗页面")
            if not self.Battle_1():
                return False
            self.Back_Home()
            return True
        return False

    def Battle_page2(self):
        self.click_rect_random((0.35, 0.27, 0.39, 0.33))
        self.sleep(2)
        if self.config["GeneralClimb"]:
            if not self.wait_ocr(match=re.compile("挑战|刹那|试炼"),
                                 time_out=3,
                                 box=self.box_of_screen(0.29, 0.58, 0.43, 0.75),
                                 raise_if_not_found=False):
                self.log_warning("找不到长线战斗入口")
                return False
            self.click_rect_random((0.31, 0.64, 0.39, 0.7))
            if self.wait_ocr(match=re.compile("刹那|试炼"),
                             time_out=3,
                             box=self.box_of_screen(0.01, 0.02, 0.27, 0.12),
                             raise_if_not_found=False):
                self.sleep(2)
            self.log_info("进入长线战斗页面")
            return bool(self.Battle_2())
        return False

    def Battle_1(self):
        if not self.config["IsOcr"]:
            self.ap_tickets = int(self.config["ApTickets"])
            self.log_info(f"体力爬塔票数{self.ap_tickets}")
        else:
            if text := self.ocr(threshold=0.8, box=self.box_of_screen(0.6, 0.01, 0.68, 0.1)):
                self.ap_tickets = self._first_int(text[0].name, 0)
                self.log_info(f"体力爬塔票数{self.ap_tickets}")
        self.Lock_team((0.61, 0.88, 0.66, 0.99))

        self.count = 0

        while self.count < self.ap_tickets:
            if self.count == 1:  # count 从 0 起，第二场战斗时锁定阵容
                self.log_info("进入第二次战斗锁住阵容")
                self.Lock_team((0.66, 0.88, 0.72, 0.99))

            if text := self.wait_ocr(match=re.compile("挑战"),
                                     box=self.box_of_screen(0.87, 0.8, 0.96, 0.95),
                                     raise_if_not_found=False, time_out=6):
                self.click_rect_random((0.88, 0.82, 0.96, 0.94))
            else:
                self.log_warning("找不到「挑战」按钮（入口异常或票数识别偏差），结束短线段")
                self.snapshot('古迹演武-找不到挑战按钮')
                self.Back_Home()
                return False
            if self.count == 0:  # 首场战斗执行自动战斗检测
                self.log_info("进入检测1")
                self.log_info("检测是否为自动")
                self.change_auto()
            else:
                self.click_green()
            self.count += 1

            if self.wait_feature('Battle_Finish', threshold=0.7,
                                    box=self.box_of_screen(0.41, 0.55, 0.62, 0.88),
                                        raise_if_not_found=False,
                                        time_out=self.BattleTime,
                                        post_action=lambda: self.sleep(0.3)):  # 轮询节流：无内建间隔，否则满速空转整场战斗
                self.sleep(2)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.34, 0.06, 0.63, 0.19))
                    self.log_info("点击上面")
                else:
                    self.click_rect_random((0.24, 0.67, 0.75, 0.88))
                    self.log_info("点击下面")
                self.sleep(2)
                # 二次保险复用首次框：模板图章记录位 (0.459-0.524, 0.744-0.815) 在下半屏，
                # 旧框 (0.28,0.15,0.71,0.63) 罩不住 y≥0.744，图章留在原位时永远查不到
                if self.find_one('Battle_Finish', threshold=0.7,
                                    box=self.box_of_screen(0.41, 0.55, 0.62, 0.88)):
                    self.sleep(2)
                    if random.randint(1, 2) == 1:
                        self.click_rect_random((0.34, 0.06, 0.63, 0.19))
                        self.log_info("点击上面")
                    else:
                        self.click_rect_random((0.24, 0.67, 0.75, 0.88))
                        self.log_info("点击下面")
                    self.sleep(0.5)
                    self.log_info("第一次没点到")
                else:
                    self.log_info("第一次点到")
            else:
                self.log_warning(f"短线战斗结算等待超时（BattleTime={self.BattleTime:g}s）")
                self.snapshot('古迹演武-结算等待超时')
                self.Back_Home()
                return False

            self._grind_rest("爬塔")  # 场间按时间制短休
            self.log_info(f"第 {self.count} 次体力爬塔战斗结束 总共{self.ap_tickets}")
        self.Back_Home()
        return True

    def Battle_2(self):
        if not self.config["IsOcr"]:
            self.general_tickets = int(self.config["GeneralTickets"])
            self.log_info(f"长线爬塔票数：{self.general_tickets}")
        else:
            # x0 0.88：旧框宽仅 0.06 实证会切掉首位数字（63 号页同位读成「.2万+」取错值）
            if text := self.ocr(threshold=0.8,box=self.box_of_screen(0.88, 0.02, 0.97, 0.1)):
                self.general_tickets = self._first_int(text[0].name, 0)
                self.log_info(f"长线爬塔票数原文：{text[0].name} → {self.general_tickets}")
        self.Lock_team((0.57, 0.89, 0.62, 0.96))

        self.count = 0

        while self.count < self.general_tickets:
            if self.count == 1:  # count 从 0 起，第二场战斗时锁定阵容
                self.log_info("进入第二次战斗锁住阵容")
                self.Lock_team((0.66, 0.88, 0.72, 0.99))

            if text := self.wait_ocr(match=re.compile("挑战"),
                                     box=self.box_of_screen(0.87, 0.8, 0.97, 0.93),
                                     raise_if_not_found=False, time_out=6):
                self.click_rect_random((0.89, 0.84, 0.96, 0.9))
            else:
                self.log_warning("找不到「挑战」按钮（入口异常或票数识别偏差），结束长线段")
                self.snapshot('刹那试炼-找不到挑战按钮')
                self.Back_Home()
                return False
            if self.count == 0:  # 首场战斗执行自动战斗检测
                self.log_info("进入检测1")
                self.log_info("检测是否为自动")
                self.change_auto()
            else:
                self.click_green()
            self.count += 1

            if self.wait_feature('Soul_1', threshold=0.7,
                                    box=self.box_of_screen(0.06, 0.09, 0.35, 0.38),
                                        raise_if_not_found=False,
                                        time_out=self.BattleTime,
                                        post_action=lambda: self.sleep(0.3)):  # 轮询节流（Battle_1 同款）
                self.sleep(2)
                self.click_rect_random((0.65, 0.76, 0.95, 0.91))
                self.sleep(2)
                if self.find_one('Soul_1', threshold=0.7,
                                    box=self.box_of_screen(0.06, 0.09, 0.35, 0.38)):
                    self.sleep(2)
                    self.click_rect_random((0.65, 0.76, 0.95, 0.91))
                    self.log_info("第一次没点到")
                else:
                    self.log_info("第一次点到")
            else:
                self.log_warning(f"长线战斗结算等待超时（BattleTime={self.BattleTime:g}s）")
                self.snapshot('刹那试炼-结算等待超时')
                self.Back_Home()
                return False

            self._grind_rest("爬塔")  # 场间按时间制短休
            self.log_info(f"第 {self.count} 次体力爬塔战斗结束 总共{self.general_tickets}")
        self.Back_Home()
        return True

        
