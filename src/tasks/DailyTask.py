import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class DailyTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
每日签到 + 礼包屋签到两段：庭院签到入口（小纸人手持「签」木牌，三皮实测）进签到页
点「一键完成」处理各弹窗；再进商店礼包屋领每日礼包。礼包屋签到完成后会推送通知。"""
    FLOW_CHART = [
        ("start", "启动：日常-签到"),
        ("step", "回主页"),
        ("title", "第一段：庭院签到 Sign"),
        ("step", "点签到入口（小纸人「签」木牌，旧清单图标兜底）→ 签到页 → 点「一键完成」"),
        ("step", "弹窗清理：结界经验满「确认」/ 五日签到 / Daily_New_Cancel / 万花关闭（点右上）"),
        ("step", "签到成功弹窗（模板/OCR「成功」）"),
        ("step", "Home_Button 返回主页"),
        ("title", "第二段：礼包屋签到 Gift_Shop_Sign"),
        ("step", "回主页 → 点「商店」→ 点中间 → 确认在商店（不在重进一次）"),
        ("step", "点「礼包屋」→ 右侧「日常」→ 点「每日礼包」卡（未见时切顶栏「全部」）"),
        ("step", "详情页判已领取红印（已领直接跳过）；未领点「免费」并关「获得奖励」卷轴"),
        ("step", "点弹窗外左侧空白关每日礼包详情 → Home_Button 返回主页"),
        ("end", "完成（礼包屋段完成时推送通知）"),
    ]

    # 签到入口：小纸人手持「签」木牌（真实庭院三皮实测——初始 175 = Courtyard_Sign_Slip
    # 自匹配 1.000、焕新 173 = 0.741（余量 0.041 偏紧）；fox 171 = Courtyard_Sign_Slip_Fox
    # 自匹配 1.000，两模板交叉不命中）。木牌随小纸人游走，用宽框搜索；三皮观察位置均在
    # x 0.21-0.32 / y 0.62-0.76，游走边界未见素材 → 框外漏检按 NEEDS LIVE 处理（宽框已放宽）。
    # 竖排「签」字 OCR 零读出（同「已封印」印章案例），必须走模板。
    SIGN_SLIP_BOX = (0.15, 0.50, 0.48, 0.85)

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
    def _open_sign_entry(self):
        """点签到入口，返回命中的入口名（'Courtyard_Sign_Slip'/'Courtyard_Sign_Slip_Fox'/
        'Home_Sign'），都没命中返回 'none'。
        主判据为小纸人手持「签」木牌（三皮实测模板）；旧 Home_Sign 清单图标素材为庭院
        事务入口旧切图，在当前三皮庭院 0.43-0.45 不命中，仅作旧 UI 兜底。"""
        for name in ('Courtyard_Sign_Slip', 'Courtyard_Sign_Slip_Fox'):
            if self.wait_click_feature(name, threshold=0.7,
                                       box=self.box_of_screen(*self.SIGN_SLIP_BOX),
                                       raise_if_not_found=False, time_out=2, after_sleep=1):
                self.log_info(f"点击签到入口（{name}）")
                return name
        if self.wait_click_feature('Home_Sign', threshold=0.7,
                                   box=self.B('Home_Sign'),
                                   raise_if_not_found=False, time_out=3, after_sleep=1):
            self.log_info("点击签到入口（Home_Sign 旧清单图标兜底）")
            return 'Home_Sign'
        return 'none'
    def Sign(self):
        """签到流程"""
        entry = self._open_sign_entry()
        if entry == 'none':
            self.log_warning("找不到签到入口")
            if self.In_Home():
                # 已在主页但无签到入口（如已签过），跳过庭院签到继续礼包屋
                self.log_info("已在主页，跳过庭院签到")
                return True
            self.log_warning("不在主页且找不到签到入口")
            return False
        if entry == 'Home_Sign':
            # 旧清单图标进入的是庭院事务页：点右上「日常」页签（Sign_Daily_Button 位置）
            self.click_relative(0.92, 0.22, after_sleep=1)
        # 签页内部流程素材缺失（NEEDS LIVE）：以下「一键完成 + 弹窗清理」链为旧流程保留，
        # 经庭院事务链素材佐证（Sign_Button=一键完成圆钮 0.895 / 确认弹窗 / 领取成功横幅 0.972）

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
        # 右侧「日常」灯笼（137a/137b 实测：旧模板 Gift_Daily 含红点，无红点仅 0.732、选中态 0.619 漏检；
        # OCR 识别「日常」在 137a=0.881 / 137b=0.999、136 负样本不命中，以旧模板作兜底）
        if not self.wait_click_ocr(match=re.compile('日常'),
                                   box=self.box_of_screen(0.88, 0.10, 1.0, 0.70),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            if not self.wait_click_feature('Gift_Daily', threshold=0.7,
                                           box=self.B('Gift_Daily'),
                                           raise_if_not_found=False, time_out=2, after_sleep=1):
                self.log_warning("找不到礼包屋「日常」页签")

        # 新版礼包屋（137b/137c 实测）：旧模板 Gift_Daily_Finish 已失效（0.268/0.252），
        # 改为点「每日礼包」卡进四档详情弹窗，先判「已领取/已領取」红印再决定是否点「免费」
        card_box = self.box_of_screen(0.10, 0.16, 0.86, 0.85)
        card = self.wait_ocr(match=re.compile('每日礼包'), box=card_box,
                             raise_if_not_found=False, time_out=2)
        if not card:
            # 默认子页签未展示「每日礼包」时切顶栏「全部」（137b 实测 conf=0.999，137a 负样本无）
            if self.wait_click_ocr(match=re.compile('^全部$'),
                                   box=self.box_of_screen(0.08, 0.09, 0.86, 0.17),
                                   raise_if_not_found=False, time_out=2, after_sleep=1):
                card = self.wait_ocr(match=re.compile('每日礼包'), box=card_box,
                                     raise_if_not_found=False, time_out=3)

        modal_title_box = self.box_of_screen(0.18, 0.15, 0.40, 0.33)
        if card:
            # 列表层直接领取优先（168 实测+用户口径：每日礼包卡自有「领取」钮 @(0.19,0.435)，
            # 每天可点，平日领的是其他资源，攒够天数才领黑蛋（卡面小字为动态倒计时
            # 「N天后领御行达摩」，168 实拍时 N=15，非固定值）；无需进详情弹窗。
            # 同排另三卡按钮是价格 328/12/18，须按标题列 x 收窄防误点。
            # 布局异常（标题列偏移）或没点到时回落详情弹窗兜底
            handled = False
            b = card[0]
            frame = getattr(self, "frame", None)
            cx = (b.x + b.width / 2) / frame.shape[1] if frame is not None else 0.19
            if abs(cx - 0.19) <= 0.06:
                if self.wait_click_ocr(match=re.compile('^领取$'),
                                       box=self.box_of_screen(cx - 0.055, 0.40, cx + 0.055, 0.47),
                                       raise_if_not_found=False, time_out=2, after_sleep=1.2):
                    handled = True
                    self.log_info("礼包屋列表层直接领取每日礼包")
                    if self.wait_ocr(match=re.compile('获得|奖励'),
                                     box=self.box_of_screen(0.35, 0.24, 0.65, 0.37),
                                     raise_if_not_found=False, time_out=5):
                        self.log_info("找到获得奖励卷轴，点击左上空白关闭")
                        self.sleep(0.5)
                        self.click_relative(0.2, 0.2, after_sleep=0.5)
                    else:
                        self.log_info("未检测到获得奖励卷轴（奖励可能已直接发放）")
            if not handled:
                # 详情弹窗兜底（169/137c 实测）：先判「已領取」红印再点「免费」
                self.click_box(card[0], after_sleep=1.2)
                if self.wait_ocr(match=re.compile('御行达摩'), box=modal_title_box,
                                 raise_if_not_found=False, time_out=3):
                    # 已领取置灰态（137c 实测）：底部仍保留「免费」字样(0.998)，必须先查首档「已領取」红印
                    # （OCR 实测读作「領取」0.967 /「已領取」0.808，137b 负样本不命中），命中直接跳过不点免费
                    if self.ocr(match=re.compile('已?[领領]取'),
                                box=self.box_of_screen(0.18, 0.40, 0.35, 0.58)):
                        self.log_info("每日礼包免费档已领取，跳过")
                    elif self.wait_click_ocr(match=re.compile('^免费$'),
                                             box=self.box_of_screen(0.18, 0.64, 0.35, 0.74),
                                             raise_if_not_found=False, time_out=3, after_sleep=1.5):
                        self.log_info("点击每日礼包免费领取")
                        if self.wait_ocr(match=re.compile('获得|奖励'),
                                         box=self.box_of_screen(0.35, 0.24, 0.65, 0.37),
                                         raise_if_not_found=False, time_out=5):
                            self.log_info("找到获得奖励卷轴，点击左上空白关闭")
                            self.sleep(0.5)
                            self.click_relative(0.2, 0.2, after_sleep=0.5)
                        else:
                            self.log_info("未检测到获得奖励卷轴")
                    else:
                        self.log_info("每日礼包详情页未找到「免费」按钮")
                    # 137c 实测弹窗打开时左上 Home_Button 虽被遮暗仍会匹配(0.942)，直接点仅关闭弹窗；
                    # 先点弹窗左侧暗边空白关闭详情，再点 Home_Button 回主页
                    for _ in range(2):
                        if not self.ocr(match=re.compile('御行达摩'), box=modal_title_box):
                            break
                        self.click_relative(0.08, 0.50, after_sleep=0.8)
                else:
                    self.log_warning("点击「每日礼包」后未打开详情弹窗")
        else:
            self.log_warning("礼包屋「日常」页未找到「每日礼包」入口")

        if not self.wait_click_feature('Home_Button', threshold=0.7,
                                box=self.B('Home_Button'),
                                raise_if_not_found=False, time_out=6, after_sleep=2):
            self.log_warning("礼包屋签到后找不到返回按钮")
            return False
        self.log_info("礼包屋签到完成", notify=True)
        return True

