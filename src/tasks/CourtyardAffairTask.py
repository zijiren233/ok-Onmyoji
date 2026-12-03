import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class CourtyardAffairTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
庭院事务自动处理（日常页签）：读「寮集体任务」词条 → 按配置刷新到目标关键字 →
一键完成 → 清完成链弹窗（解签/签到等）→ 领取成功 → 手动关闭庭院事务页返回主页。
## 要点
- 入口为庭院里悬浮的金框清单图标（Home_Sign 旧素材），位置随小纸人游走，搜索框放宽
  到整个庭院区；用户口径「点进去过一次后图标就没了（可能完成态隐藏）」，因此入口未出现
  时按「已进入过/已完成」保守跳过，不算失败、不误点。
- 词条刷新：OCR 读「任务类型」行（172/177 实测 conf 0.96+），包含配置关键字即停；
  刷新按钮 Courtyard_Refresh（172/177/178 实测 1.000，全部完成态 185 不命中），
  刷到匹配或次数上限为止。
- 一键完成可能弹确认弹窗（178 实测「取消/确认」版式）：默认按「取消」处理——保留
  未完成的道具类任务（如经验酒壶口径），取消后复核回到庭院事务页；可配置「确认」。
  弹窗出现条件与任务状态相关（NEEDS LIVE：无道具不足类任务时是否弹未实证）。
- 完成链弹窗依次清理：解签（179 实测 conf 1.0）→「点击空白处关闭」（179/180 实测
  conf 1.0）→ 领取成功横幅（模板 0.972）→ 右上关闭钮；领取成功后回到庭院事务页，
  最后必须手动点左上返回箭头关闭（Back 模板 172/185 实测 0.995）并复核主页。
- 全部完成态（185 实测）：右列「已完成」红印 OCR conf 0.98 且行内「完成」按钮消失；
  识别后按游戏日（0 点换日）记账，当日不再重复进入。"""
    FLOW_CHART = [
        ("start", "启动：日常-庭院事务"),
        ("dec", "今日已完成（0 点换日）?", [
            ("是", [
                ("end", "直接跳过，不进庭院"),
            ]),
            ("否", [
                ("step", "回主页 → 找金框清单入口（随小纸人游走，宽框搜索）"),
                ("step", "入口未出现 → 按「已进入过/已完成」保守跳过（结束）"),
                ("step", "进庭院事务页（OCR「庭院事务」标题复核）"),
                ("dec", "全部完成态（已完成红印 + 无「完成」按钮）?", [
                    ("是", [
                        ("step", "记账当日完成 → 手动关闭页面回主页"),
                    ]),
                    ("否", [
                        ("dec", "配置了词条关键字?", [
                            ("是", [
                                ("loop", "最多 N 次刷新", [
                                    ("step", "OCR 读「任务类型」词条", "包含关键字 → 停止刷新"),
                                    ("step", "点 Courtyard_Refresh 刷新按钮", "按钮不在 → 停止刷新"),
                                ]),
                            ]),
                            ("否", [
                                ("step", "跳过刷新"),
                            ]),
                        ]),
                        ("step", "点「一键完成」→ 可能弹确认弹窗（178）", "默认「取消」保留经验酒壶口径 / 可配置「确认」；取消后复核回事务页"),
                        ("step", "清完成链弹窗：解签 → 点击空白处关闭 → 领取成功横幅 → 右上关闭钮"),
                        ("step", "回到庭院事务页 → 手动点左上返回箭头关闭（用户强调）"),
                        ("step", "复核回主页"),
                    ]),
                ]),
                ("end", "结束"),
            ]),
        ]),
    ]

    # ── 界面定位框（box_of_screen 端点坐标约定，全部实测自 172/177/178/179/180/185） ──
    TITLE_BOX = (0.17, 0.03, 0.42, 0.16)      # 页标题「庭院事务」（172/177/185 conf 1.0）
    ENTRY_BOX = (0.15, 0.42, 0.85, 0.78)      # 金框清单入口宽框（随小纸人游走，位置无固定素材）
    DONE_STAMP_BOX = (0.74, 0.18, 0.90, 0.85)  # 右列「已完成」红印（185 conf 0.98）
    ROW_DONE_BTN_BOX = (0.76, 0.18, 0.87, 0.82)  # 行内「完成」按钮列（172 有 / 185 全领后无）
    QUEST_TYPE_BOX = (0.44, 0.53, 0.72, 0.63)  # 寮集体任务「任务类型」词条行（172/177 conf 0.96+）
    REFRESH_BOX = (0.65, 0.50, 0.82, 0.70)    # 词条刷新按钮（172/177/178 = 1.000）
    ONE_KEY_BOX = (0.80, 0.80, 1.0, 1.0)      # 右下「一键完成」圆钮（Sign_Button 0.895）
    CONFIRM_DIALOG_BOX = (0.30, 0.50, 0.72, 0.68)  # 178 确认弹窗按钮带（取消 conf 1.0）
    CONFIRM_CANCEL_BOX = (0.33, 0.53, 0.50, 0.66)  # 弹窗左钮「取消」（178 实测中心 0.418,0.589）
    CONFIRM_OK_BOX = (0.50, 0.53, 0.68, 0.66)  # 弹窗右钮「确认|确定」
    CLOSE_HINT_BOX = (0.38, 0.92, 0.64, 1.0)   # 「点击空白处关闭」提示（179/180 conf 1.0）
    CLOSE_HINT_POINT = (0.501, 0.963)          # 提示文字中心 = 空白关闭点（实测 center）
    JIEQIAN_BOX = (0.68, 0.46, 0.82, 0.60)     # 解签气泡（179 conf 1.0）
    SUCCESS_BANNER_BOX = (0.0, 0.0, 0.55, 0.2)  # 领取成功横幅（Daily_Sign_Success 180=0.972）
    BACK_BOX = (0.0, 0.0, 0.12, 0.15)          # 左上返回箭头（Back 172/185 = 0.995）

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-庭院事务"
        self.description = "庭院事务：刷新寮任务词条并一键完成领取奖励"
        self.default_config.update({
            "Refresh Target": "",
            "Refresh Limit": 20,
            "Confirm Dialog": "取消",
        })
        self.config_description.update({
            "Refresh Target": "寮集体任务词条目标关键字（如「觉醒材料」），词条包含该字即停止刷新；留空不刷新直接一键完成",
            "Refresh Limit": "词条最多刷新次数，防止无限循环",
            "Confirm Dialog": "一键完成弹确认弹窗（如「若不做XX任务无法获得奖励」）时按哪个键：取消=保留未完成的道具类任务（经验酒壶口径），确认=全部完成",
        })
        self.config_type.update({
            "Refresh Limit": {"min": 1, "max": 50},
            "Confirm Dialog": {
                "type": "drop_down",
                "options": ["取消", "确认"],
            },
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if self._daily_capped("庭院事务"):
                self.log_info("庭院事务今日已完成，直接跳过")
                return True
            if not self.in_home_and_back():
                self.log_warning("回主页失败")
                return False
            if not self._open_affairs_page():
                # 入口图标「点进去过一次后就没了」（用户口径）→ 保守跳过，不记失败
                self.log_info("庭院事务入口未出现（已进入过/已完成或小纸人不在视野），跳过")
                return True
            if not self._wait_affairs_page():
                self.log_warning("进入庭院事务页失败")
                return False
            if self._is_all_complete():
                self.log_info("庭院事务已全部完成")
                self._mark_daily_capped("庭院事务")
                return self._close_affairs_page()
            self._refresh_quest_word()
            if not self._one_key_complete():
                return False
            self._clear_popups()
            if not self._close_affairs_page():
                return False
            return True
        finally:
            self.log_summary(t0, "庭院事务小结")

    # ---------- 页面进出 ----------
    def _open_affairs_page(self):
        """点庭院金框清单入口。入口素材仅有旧版清单图标（Home_Sign，源为素材切图），
        当前庭院三皮均无在位正样本（截图时图标已隐藏）→ 模板本身 NOT TESTABLE，
        实机表现 NEEDS LIVE；找不到时由 run() 保守跳过。"""
        if not self.wait_click_feature('Home_Sign', threshold=0.7,
                                       box=self.box_of_screen(*self.ENTRY_BOX),
                                       raise_if_not_found=False, time_out=5, after_sleep=1.5):
            return False
        self.log_info("点击庭院事务入口")
        return True

    def _wait_affairs_page(self, time_out=6):
        return bool(self.wait_ocr(match=re.compile('庭院事务'),
                                  box=self.box_of_screen(*self.TITLE_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def _back_to_affairs_page(self):
        """完成链/确认弹窗后复核回到庭院事务页（用户强调取消后要留在事务页）。"""
        if self._wait_affairs_page():
            return True
        self.log_warning("未回到庭院事务页")
        return False

    def _close_affairs_page(self):
        """庭院事务页需手动关闭：点左上返回箭头并复核主页（用户强调，172/185 实测）。"""
        if not self.wait_click_feature('Back', threshold=0.7,
                                       box=self.box_of_screen(*self.BACK_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到庭院事务页返回箭头")
            return False
        if not self.In_Home():
            self.log_warning("关闭庭院事务页后未回到主页")
            return False
        self.log_info("庭院事务页已关闭，回到主页")
        return True

    # ---------- 完成态 ----------
    def _is_all_complete(self):
        """全部完成判据（185 实测双条件）：右列无「完成」按钮 且 出现「已完成」红印。
        只有一者时不认定（部分完成页两者可能并存），照常走一键完成收尾。"""
        has_done_btn = bool(self.ocr(match=re.compile('^完成$'),
                                     box=self.box_of_screen(*self.ROW_DONE_BTN_BOX)))
        has_stamp = bool(self.ocr(match=re.compile('已完成'),
                                  box=self.box_of_screen(*self.DONE_STAMP_BOX)))
        return (not has_done_btn) and has_stamp

    # ---------- 词条刷新 ----------
    def _read_quest_word(self):
        """读寮集体任务词条文本（172「任务类型:提供N阶式神1个」/177「提交高级觉醒材料1个」）。"""
        texts = self.ocr(box=self.box_of_screen(*self.QUEST_TYPE_BOX))
        return texts[0].name if texts else ""

    def _refresh_quest_word(self):
        """按配置关键字刷新寮集体任务词条：匹配即停；按钮消失/次数上限也停。"""
        target = (self.config.get("Refresh Target") or "").strip()
        if not target:
            self.log_info("未配置词条关键字，跳过刷新")
            return True
        limit = int(self.config.get("Refresh Limit", 20))
        for attempt in range(limit):
            word = self._read_quest_word()
            if word and target in word:
                self.log_info(f"词条已匹配目标（第{attempt + 1}次查看）：{word}")
                return True
            btn = self.find_one('Courtyard_Refresh', threshold=0.7,
                                box=self.box_of_screen(*self.REFRESH_BOX))
            if not btn:
                self.log_warning("刷新按钮不在（任务已完成或无该任务），停止刷新")
                return False
            self.click(btn, after_sleep=1)
            # 词条刷新可能带确认弹窗（本页无素材；按全游戏确认弹窗通用版式处理，
            # 取消/确定 05/09/40/43 实证；刷新意图明确 → 命中即按「确认|确定」继续）
            if self.wait_ocr(match=re.compile('取消|确认|确定'),
                             box=self.box_of_screen(*self.CONFIRM_DIALOG_BOX),
                             raise_if_not_found=False, time_out=1.5):
                self.ocr_and_click(['确认', '确定'],
                                   box=self.box_of_screen(*self.CONFIRM_OK_BOX), time_out=1.5)
                self.log_info("词条刷新确认弹窗按「确认」")
            self.log_info(f"第{attempt + 1}次刷新词条（当前：{word or '未读到'}）")
        self.log_warning(f"刷新达到次数上限 {limit}，未刷到目标词条")
        return True

    # ---------- 一键完成 ----------
    def _one_key_complete(self):
        """点一键完成（Sign_Button 172/177=0.895），确认弹窗按配置取消/确认（默认取消）。"""
        if not self.wait_click_feature('Sign_Button', threshold=0.7,
                                       box=self.box_of_screen(*self.ONE_KEY_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("一键完成按钮不在（页面状态异常）")
            return False
        self.log_info("已点击一键完成")
        # 确认弹窗（178 实测「取消/确认」；出现条件 NEEDS LIVE——可能与存在不可完成的道具任务有关）
        if self.wait_ocr(match=re.compile('取消|确认|确定'),
                         box=self.box_of_screen(*self.CONFIRM_DIALOG_BOX),
                         raise_if_not_found=False, time_out=3):
            if self.config.get("Confirm Dialog", "取消") == "确认":
                self.ocr_and_click(['确认', '确定'],
                                   box=self.box_of_screen(*self.CONFIRM_OK_BOX), time_out=2)
                self.log_info("确认弹窗按「确认」处理")
            else:
                self.ocr_and_click(['取消'],
                                   box=self.box_of_screen(*self.CONFIRM_CANCEL_BOX), time_out=2)
                self.log_info("确认弹窗按「取消」处理（保留未完成的道具类任务）")
            if not self._back_to_affairs_page():
                return False
        else:
            self.log_info("未弹确认弹窗（可能全部任务可直接完成）")
        return True

    # ---------- 完成链弹窗 ----------
    def _clear_popups(self):
        """清完成链各种弹窗（用户口径「完成后弹出各种东西，比如有签到」）：
        解签（179）→「点击空白处关闭」→ 领取成功横幅（180）→ 右上关闭钮；
        循环出口 = 回到庭院事务页标题可见。兜底空白点取提示文字中心（页脚空白区）。"""
        for _ in range(10):
            if self._wait_affairs_page(time_out=2):
                self.log_info("完成链弹窗已清完，回到庭院事务页")
                return True
            if self.ocr_and_click(['解签'], box=self.box_of_screen(*self.JIEQIAN_BOX),
                                  time_out=1.5):
                continue
            if self.ocr_and_click(['空白'], box=self.box_of_screen(*self.CLOSE_HINT_BOX),
                                  time_out=1.5):
                continue
            # 领取成功横幅（180 实测 0.972）：横幅本身不可点，点页脚空白关闭
            if self.find_one('Daily_Sign_Success', threshold=0.7,
                             box=self.box_of_screen(*self.SUCCESS_BANNER_BOX)):
                self.click_relative(*self.CLOSE_HINT_POINT, after_sleep=1.5)
                self.log_info("领取成功，点击空白关闭")
                continue
            if self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                       box=self.B('Daily_New_Cancel'),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1):
                self.log_info("关闭右上弹窗")
                continue
            self.log_warning("未识别到任何完成链弹窗，按空白点兜底")
            self.click_relative(*self.CLOSE_HINT_POINT, after_sleep=1.5)
        self.log_warning("完成链弹窗清理超次，未确认回到庭院事务页")
        return False
