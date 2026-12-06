import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class MailTask(BaseOmjTask):
    README = """领取「系统邮件」中的奖励，每次运行最多领取三批。邮箱没有未领取的奖励时会直接关闭。"""
    FLOW_CHART = [
        ("start", "打开邮箱"),
        ("loop", "仍可一键领取，且未到批次上限", [
            ("step", "点「一键领取」并确认"),
            ("step", "关闭奖励弹窗"),
        ]),
        ("end", "关闭邮箱"),
    ]

    ENTRY_BOX = (0.82, 0.0, 1.0, 0.14)
    TITLE_BOX = (0.40, 0.05, 0.60, 0.17)
    CLAIM_SIGN_BOX = (0.0, 0.70, 0.20, 1.0)
    CLAIM_OCR_BOX = (0.03, 0.78, 0.14, 0.92)
    DIALOG_OK_BOX = (0.30, 0.70, 0.72, 0.90)
    CLOSE_X_BOX = (0.85, 0.08, 0.98, 0.25)
    MAX_CLAIM_ROUNDS = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-邮件领取"
        self.description = "邮箱一键领取全部邮件奖励"

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if not self.in_home_and_back():
                self.log_warning("回主页失败")
                return False
            if not self._open_mail_page():
                return False
            claimed = self._claim_all()
            closed = self._close_mail_page()
            return claimed and closed
        finally:
            self.log_summary(t0, "邮件小结")

    # ---------- 页面进出 ----------
    def _open_mail_page(self):
        if not self.wait_click_feature('Home_Email', threshold=0.7,
                                       box=self.box_of_screen(*self.ENTRY_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到庭院的邮箱入口")
            return False
        if not self.wait_ocr(match=re.compile('邮箱'),
                             box=self.box_of_screen(*self.TITLE_BOX),
                             raise_if_not_found=False, time_out=6):
            self.log_warning("未进入邮箱页（标题未出现）")
            return False
        self.log_info("进入邮箱页")
        return True

    def _close_mail_page(self):
        if not self.wait_click_feature('Mail_Close', threshold=0.7,
                                       box=self.box_of_screen(*self.CLOSE_X_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到邮箱右上关闭钮")
            return False
        if not self.In_Home():
            self.log_warning("关闭邮箱后未回到主页")
            return False
        self.log_info("邮箱已关闭，回到主页")
        return True

    # ---------- 领取 ----------
    def _claim_sign_visible(self):
        """有未领取的邮件时显示「一键领取」。"""
        if self.find_one('Email_Finish', threshold=0.7,
                         box=self.box_of_screen(*self.CLAIM_SIGN_BOX)):
            return True
        return bool(self.ocr(match=re.compile('一键|领取'),
                             box=self.box_of_screen(*self.CLAIM_OCR_BOX)))

    def _claim_all(self):
        if not self._claim_sign_visible():
            self.log_info("一键领取木牌不在，无未领邮件（已领态）")
            return True
        for round_no in range(self.MAX_CLAIM_ROUNDS):
            self.log_info(f"第{round_no + 1}批领取")
            if not self.wait_click_feature('Email_Finish', threshold=0.7,
                                           box=self.box_of_screen(*self.CLAIM_SIGN_BOX),
                                           raise_if_not_found=False, time_out=4, after_sleep=1.5):
                self.log_warning("点击一键领取木牌失败")
                return False
            if self.wait_ocr(match=re.compile('确定'),
                             box=self.box_of_screen(*self.DIALOG_OK_BOX),
                             raise_if_not_found=False, time_out=4):
                self.ocr_and_click(['确定'], box=self.box_of_screen(*self.DIALOG_OK_BOX),
                                   time_out=2)
                self.log_info("全部领取弹窗按「确定」")
            else:
                self.log_info("未弹全部领取确认框（可能直接领取）")
            # 「获得奖励」卷轴：点左上空白关闭（基类 dismiss_reward_scroll 单源），关不掉按失败收
            scroll = self.dismiss_reward_scroll(time_out=6, attempts=3)
            if scroll is False:
                self.log_warning("获得奖励卷轴未能关闭")
                return False
            if scroll is None:
                self.log_info("未出现获得奖励卷轴")
            if not self._claim_sign_visible():
                self.log_info("一键领取木牌已消失，全部邮件领取完成")
                return True
        self.log_warning(f"领取 {self.MAX_CLAIM_ROUNDS} 批后木牌仍在，停止")
        return False
