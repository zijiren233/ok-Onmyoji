import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class MailTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
邮箱一键领取全部邮件奖励：主页右上邮件入口 → 邮箱页点左下「一键领取」木牌 →
确认弹窗「确定」→ 关「获得奖励」卷轴 → 循环直到木牌消失（已领态）→ 关闭邮箱。
## 要点
- 无未领邮件时「一键领取」木牌不显示（181 有 / 184 实测模板 0.466 不命中），
  进入即未见木牌按已领态直接关闭，不算失败。
- 领取后弹「全部领取」确认弹窗（182 实测「确定」conf 1.0），按「确定」后出现
  「获得奖励」卷轴（183 conf 1.0），点左上空白关闭（与礼包屋同口径）。
- 「一键领取 → 弹窗」的出现条件与邮件数量相关（NEEDS LIVE：是否恒弹未实证）。
- 邮件列表层点击单封邮件条目直接领取的交互未经素材证实，未实现（NEEDS LIVE）；
  「特别邮件」页签素材未覆盖，只处理默认「系统邮件」页签。"""
    FLOW_CHART = [
        ("start", "启动：日常-邮件领取"),
        ("step", "回主页 → 点右上邮件信封入口（Home_Email 三皮实测 0.87-0.93）"),
        ("step", "进邮箱页（OCR「邮箱」标题复核，181/184 conf 1.0）"),
        ("dec", "「一键领取」木牌在?（Email_Finish 181=0.996 / 184 负样本 0.466）", [
            ("是", [
                ("loop", "循环领取（最多 3 批）", [
                    ("step", "点「一键领取」木牌 → 弹「全部领取」弹窗按「确定」（182）"),
                    ("step", "关「获得奖励」卷轴（点左上空白，183）"),
                    ("step", "复核木牌：还在 → 继续下一批；消失 → 已领态"),
                ]),
            ]),
            ("否", [
                ("step", "无未领邮件（184 已领态），直接关闭"),
            ]),
        ]),
        ("step", "点右上 X 关闭邮箱（Mail_Close 181/184 实测 1.000）"),
        ("step", "复核回主页"),
        ("end", "结束"),
    ]

    # ── 界面定位框（box_of_screen 端点坐标约定，全部实测自 181-184） ──
    ENTRY_BOX = (0.82, 0.0, 1.0, 0.14)         # 主页右上邮件信封（Home_Email 171/173/175=0.87-0.93）
    TITLE_BOX = (0.40, 0.05, 0.60, 0.17)       # 「邮箱」标题（181/184 conf 1.0 center 0.5,0.109）
    CLAIM_SIGN_BOX = (0.0, 0.70, 0.20, 1.0)    # 左下「一键领取」木牌（Email_Finish 181=0.996）
    CLAIM_OCR_BOX = (0.03, 0.78, 0.14, 0.92)   # 木牌文字 OCR 兜底（一键 conf 0.995；184 负样本）
    DIALOG_OK_BOX = (0.30, 0.70, 0.72, 0.90)   # 弹窗按钮带（182「确定」conf 1.0 center 0.595,0.796）
    REWARD_SCROLL_BOX = (0.30, 0.17, 0.70, 0.30)  # 「获得奖励」卷轴标题（183 conf 1.0 center 0.499,0.217）
    CLOSE_X_BOX = (0.85, 0.08, 0.98, 0.25)     # 右上 X（Mail_Close 181/184 = 1.000）
    BLANK_CLOSE_POS = (0.2, 0.2)               # 卷轴空白关闭点（礼包屋同口径）
    MAX_CLAIM_ROUNDS = 3                        # 一键领取循环上限（防异常页死循环）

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
            # 领取失败也要尝试关闭邮箱页，但关闭失败同样按失败收尾
            return claimed and self._close_mail_page()
        finally:
            self.log_summary(t0, "邮件小结")

    # ---------- 页面进出 ----------
    def _open_mail_page(self):
        if not self.wait_click_feature('Home_Email', threshold=0.7,
                                       box=self.box_of_screen(*self.ENTRY_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到主页邮件入口 Home_Email")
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
        """「一键领取」木牌在 = 有未领邮件（181 实测 0.996；184 已领态 0.466 不命中）。
        模板为主，OCR「一键」兜底（181 conf 0.995，184 负样本不命中）。"""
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
            # 「全部领取」确认弹窗（182 实测「确定」conf 1.0；出现条件 NEEDS LIVE）
            if self.wait_ocr(match=re.compile('确定'),
                             box=self.box_of_screen(*self.DIALOG_OK_BOX),
                             raise_if_not_found=False, time_out=4):
                self.ocr_and_click(['确定'], box=self.box_of_screen(*self.DIALOG_OK_BOX),
                                   time_out=2)
                self.log_info("全部领取弹窗按「确定」")
            else:
                self.log_info("未弹全部领取确认框（可能直接领取）")
            # 「获得奖励」卷轴（183 实测 conf 1.0）：点左上空白关闭，复核关闭成功
            if self.wait_ocr(match=re.compile('获得奖励'),
                             box=self.box_of_screen(*self.REWARD_SCROLL_BOX),
                             raise_if_not_found=False, time_out=6):
                self.log_info("获得奖励卷轴出现，点击空白关闭")
                for _ in range(3):
                    self.click_relative(*self.BLANK_CLOSE_POS, after_sleep=1)
                    if not self.ocr(match=re.compile('获得奖励'),
                                    box=self.box_of_screen(*self.REWARD_SCROLL_BOX)):
                        break
                else:
                    self.log_warning("获得奖励卷轴未能关闭")
                    return False
            else:
                self.log_info("未出现获得奖励卷轴")
            if not self._claim_sign_visible():
                self.log_info("一键领取木牌已消失，全部邮件领取完成")
                return True
        self.log_warning(f"领取 {self.MAX_CLAIM_ROUNDS} 批后木牌仍在，停止")
        return False
