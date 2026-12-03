import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class DailyTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
每日签到 + 礼包屋签到两段：庭院签到位点「一键完成」处理各弹窗；再进商店礼包屋领每日礼包。
礼包屋签到完成后会推送通知。"""
    FLOW_CHART = [
        ("start", "启动：日常-签到"),
        ("step", "回主页"),
        ("title", "第一段：庭院签到 Sign"),
        ("step", "点签到入口 → 签到页 → 点右上方「一键完成」"),
        ("step", "弹窗清理：结界经验满「确认」/ 五日签到 / Daily_New_Cancel / 万花关闭（点右上）"),
        ("step", "签到成功弹窗（模板/OCR「成功」）"),
        ("step", "Home_Button 返回主页"),
        ("title", "第二段：礼包屋签到 Gift_Shop_Sign"),
        ("step", "回主页 → 点「商店」→ 点中间 → 确认在商店（不在重进一次）"),
        ("step", "点「礼包」页签 → Gift_Daily → Gift_Daily_Finish 领取"),
        ("step", "「获得奖励」卷轴 → 点左上空白关闭（禁点屏幕中心，会弹物品详情）"),
        ("step", "Home_Button 返回主页（找不到 → return False）"),
        ("end", "完成（礼包屋段完成时推送通知）"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-签到"
        self.description = "签到，黑蛋"
    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            if not self.Sign():
                return False
            if not self.Gift_Shop_Sign():
                return False
            return True
        finally:
            self.log_summary(t0, "日常小结")
    def Sign(self):
        """签到流程"""

        # 点击签到入口
        if not self.wait_click_feature('Home_Sign', threshold=0.7,
                                        box=self.B('Home_Sign'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到签到入口 Home_Sign")
            if self.In_Home():
                # 已在主页但无签到入口（如已签过），跳过庭院签到继续礼包屋
                self.log_info("已在主页，跳过庭院签到")
                return True
            self.log_warning("不在主页且找不到签到入口")
            return False
        self.log_info("进入签到页面")
        self.click_relative(0.92, 0.22, after_sleep=1)

        # 点击一键完成
        if self.wait_click_feature('Sign_Button', threshold=0.7,
                                   box=self.B('Sign_Button'),
                                   raise_if_not_found=False, time_out=5,after_sleep=1):
            self.log_info("已点击一键完成")
        else:
            self.log_info("没有一键完成")

        # 结界式神经验满弹窗（通用确认弹窗实测用字多为「确定」，正则双词兜住两种文案）
        if texts := self.wait_ocr(match=re.compile('确认|确定'), box=self.B('ocr_confirm_dialog'),
                             threshold=0.8,time_out=1):
            self.click_box(texts[0])
            self.log_info("点击 确认")
        else:
            self.log_info("无")
        self.sleep(2)

        def check():
            if res := self.find_one('Battle_Finish', threshold=0.7,
                                    box=self.box_of_screen(0.3, 0.3, 0.8, 0.8)):
                self.log_info("五日")
                self.click(res)
                if not self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                               box=self.B('Daily_New_Cancel'),
                                               raise_if_not_found=False, time_out=5):
                    self.log_info("找不到一键完成每日签到关闭")
                return True
            if res := self.find_one('Daily_New_Cancel', threshold=0.7,
                                    box=self.B('Daily_New_Cancel')):
                self.click(res, after_sleep=1)
                self.log_info("每日签到关闭")
                return True
            return False

        if not self.wait_until(check, time_out=5, settle_time=0, raise_if_not_found=False):
            self.log_warning("没有签到或者签到失败")
        # 跳过
        skipped = self.wait_click_feature('Sign_Daily_Skip', threshold=0.7,
                                          box=self.B('Sign_Daily_Skip'),
                                          raise_if_not_found=False, time_out=6)
        if not skipped:
            if texts := self.ocr(box=self.B('ocr_skip_topright'), match='跳过'):
                self.click_box(texts[0], after_sleep=2)
                self.log_info("跳过")
                skipped = True
        if skipped:
            # 两种跳过方式命中后统一关闭万花弹窗
            if not self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                           box=self.B('Daily_New_Cancel'),
                                           raise_if_not_found=False, time_out=6):
                self.log_warning("找不到万花关闭")
                self.click_relative(0.947, 0.153, after_sleep=1)  # 实测关闭钮中心，旧点 (0.9,0.09) 会点空

        # 签到成功
        if not self.wait_click_feature('Daily_Sign_Success', threshold=0.7,
                                        box=self.B('Daily_Sign_Success'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.ocr_and_click("成功", box=self.B('Daily_Sign_Success'))

        # 返回主页
        if self.wait_click_feature('Home_Button', threshold=0.7,
                                box=self.B('Home_Button'),
                                raise_if_not_found=False, time_out=6,after_sleep=2):
            self.log_info("签到完成")
            return True
        self.log_warning("签到完成但找不到主页按钮，无法确认回到主页")
        return False

    def Gift_Shop_Sign(self):
        """礼包屋签到流程"""
        self.in_home_and_back()

        if not self.wait_click_feature('Home_Store', threshold=0.7,
                                        box=self.B('Home_Store'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("找不到Home_Store")

        self.click_relative(0.5, 0.5, after_sleep=2)
        self.log_info("点击中间")
        if not self.in_store():
            self.Back_Home()
            if not self.wait_click_feature('Home_Store', threshold=0.7,
                                            box=self.B('Home_Store'),
                                            raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("找不到Home_Store")

        self.ocr_and_click('礼包', box=self.B('Gift_Store'))
        if not self.wait_click_feature('Gift_Daily', threshold=0.7,
                                        box=self.B('Gift_Daily'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("找不到Gift_Daily")
        if not self.wait_click_feature('Gift_Daily_Finish', threshold=0.7,
                                        box=self.B('Gift_Daily_Finish'),
                                        raise_if_not_found=False, time_out=6, after_sleep=2):
            self.log_info("找不到Gift_Daily_Finish")

        if self.wait_ocr(match=re.compile('获得|奖励'), box=self.box_of_screen(0.35, 0.24, 0.65, 0.37),
                         raise_if_not_found=False, time_out=6):
            self.log_info("找到获得奖励卷轴，点击左上空白关闭")
            self.sleep(0.5)
            self.click_relative(0.2, 0.2, after_sleep=0.5)
        else:
            self.log_info("找不到奖励")

        if not self.wait_click_feature('Home_Button', threshold=0.7,
                                box=self.B('Home_Button'),
                                raise_if_not_found=False, time_out=6, after_sleep=2):
            self.log_warning("礼包屋签到后找不到返回按钮")
            return False
        self.log_info("礼包屋签到完成", notify=True)
        return True

