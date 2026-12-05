"""妖气探索遭遇卡与大厅角标的入场幂等检查（2026-12 定版）。

遭遇卡页（探索大地图底栏「妖气探索」→ 遭遇卡列表，222 实拍）：
- 「剩余挑战次数：N/M」行中心实测：金币 (0.204,0.764)、愤怒的石距 (0.524,0.700)
  满态/零态两帧同位；**经验行位随卡片状态浮动**——满态 2/2 在 (0.203,0.387)
  （222），零态 0/2 在 (0.203,0.354)（13-57-48 实拍）→ 读框放宽盖两态；
- 零态卡上另有「刷新时间：10:02:16」倒计时行（13:57+10:02=24:00 整，
  0:00/12:00 恢复口径再证）；石距卡带「周一~周五开放」字样（232/233 同口径）；
- OCR 形近/变体：222 全帧把「剩」读作「刺」一次（刺余挑战次数）、冒号全角
  半角在两帧间摆动 → 正则只锚「挑战次数」，分隔符摆动用 \\D* 吸收；
- 周一~周五石距卡无次数行实拍证据 → 石距平日不做卡检（NEEDS LIVE）。

组队大厅左列倒计时角标（13-57-19 零态实拍）：次数用完后目标项名上方出现
「N时M分」倒计时小签——'10时2分' (0.147,0.436) 在「经验妖怪」项名 (0.199,0.470)
上方 delta 0.034（conf 1.000，13:57+10:02≈24:00 与卡页刷新倒计时互证）；
项距 0.102，邻项角标（-0.136）不会落进本项角标带。可用态（186-189/226-228）
无角标。三条路共用角标判据：队长/单人建队路每轮选中后复核、石距建队路
dungeon_page 复核、匹配路经 auto_match 的 on_selected 钩子复核（2026-12 幂等
定版，见 _hub_badge_veto）。

身份口径：队长/自动匹配/单人做入场检查（开局卡检 + 建队/匹配选中后角标检）；
队员跟随邀请不适用（在探索页等被拉，不经过大厅/卡页）。检查一律 fail-open：
页面没进去/读不出均放行，不拦任务（读数只是省无谓的建队/匹配开销，
失败不构成任务失败）。
"""
import re

from src.tasks.mixins.team_hub import TeamHubNavigator


class YoukaiCardMixin:
    """遭遇卡剩余次数读取、大厅倒计时角标检测与入场幂等检查
    （依赖 HomeNavMixin 的 into_explore/Back_Home 与框架 ocr/box_of_screen/frame）。

    纯机制 Mixin（不声明任何配置，配置归属各业务任务，见 AGENTS §2）。
    """

    # 「剩余挑战次数：N/M」行读框（盖满态/零态两态行位；正则锚「挑战次数」+斜杠约束
    # 不怕同框杂行，「刷新时间：10:02:16」行无「N/」形态，数字残缺时宁可读不出
    # fail-open 也不回溯到刷新倒计时误取 10）
    EXP_ATTEMPTS_BOX = (0.04, 0.32, 0.38, 0.425)         # 经验妖怪卡（满态 0.387 / 零态 0.354）
    GOLD_ATTEMPTS_BOX = (0.04, 0.73, 0.38, 0.80)         # 金币妖怪卡（双帧 0.764）
    ANGRY_SEKIJI_ATTEMPTS_BOX = (0.39, 0.67, 0.66, 0.735)  # 愤怒的石距卡（双帧 0.700）
    # 「剩」可误读「刺」、冒号全/半角摆动 → 只锚「挑战次数」；`\s*[/／]` 锁定
    # 「N/M」分式形态（审计 F-F3：堵数字残缺时 \D* 跨行回溯到刷新倒计时的取数面）
    ATTEMPTS_RE = re.compile(r'挑战次数\D*(\d+)\s*[/／]')

    # ── 大厅左列倒计时角标（13-57-19 零态实拍）──
    # 左玩法列单源 TeamHubNavigator.LEFT_COL_BOX（审计 C-F4：0.29/0.30 双框在全部
    # 素材命中集相同——左列字形 ≤0.275、右面板 ≥0.305，两值都落在空带，单源防漂移）
    HUB_LEFT_COL_BOX = TeamHubNavigator.LEFT_COL_BOX
    COOLDOWN_BADGE_RE = re.compile(r'\d{1,2}时\d{1,2}分')   # 角标「10时2分」
    # 角标相对项名中心的 y 偏移带（237 实测角标 y 跨 0.417-0.453、中心 delta 0.0357；
    # 带 [cy-0.056, cy-0.016] 两侧余量各 ~0.020 对准实测中心——审计 A-F3 收紧 0.018 旧值
    # 下缘与角标字形底边相切；项距 0.102，邻项角标 -0.136 不入带）
    COOLDOWN_BADGE_BAND = (0.056, 0.016)

    def _enter_youkai_card_page(self):
        """进探索 → 底栏「妖气探索」到遭遇卡页（BaseYoukaiTask.youkai_page 同链，
        独立实现供石距等非 BaseYoukaiTask 任务复用）。"""
        if not self.into_explore():
            return False
        if not self.wait_click_feature(
                'Exploration_Youkai', threshold=0.7,
                box=self.B('bottom'), raise_if_not_found=False,
                time_out=6, after_sleep=1):
            return False
        self.log_info("进入妖气探索")
        return True

    def _card_attempts_left(self, box):
        """读遭遇卡「剩余挑战次数：N/M」的 N（=剩余数）；读不到返回 None。"""
        text = ''.join(b.name or '' for b in self.ocr(box=self.box_of_screen(*box)))
        m = self.ATTEMPTS_RE.search(text)
        return int(m.group(1)) if m else None

    def _daily_attempts_exhausted(self, cards):
        """入场幂等检查（身份=队长/自动匹配/单人；队员跟随邀请不适用）：
        逐卡读剩余次数，任一卡=0 → True（今日已打完）；读不出跳过该卡；
        页面没进去 → None（fail-open 放行）。完成后回主页——建队/匹配/选层
        均从主页出发，检查完的落位与后续流程解耦。"""
        if not self._enter_youkai_card_page():
            self.log_warning("未进入妖气探索页，跳过剩余次数检查")
            self.Back_Home()
            return None
        exhausted = False
        for label, box in cards:
            left = self._card_attempts_left(box)
            if left is None:
                self.log_info(f"{label}剩余次数未读出，跳过该卡检查")
                continue
            self.log_info(f"{label}剩余挑战次数：{left}")
            if left <= 0:
                exhausted = True
        self.Back_Home()
        return exhausted

    def _hub_item_in_cooldown(self, item):
        """大厅左列倒计时角标检测（13-57-19 零态实拍）：目标项名命中且其上方窄带
        （名中心 -0.062~-0.018）出现「N时M分」→ True（今日已打完）。
        无角标（可用态 186-189/226-228 实测）/读不出 → False（fail-open）。"""
        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        fh, fw = frame.shape[:2]
        x1, _, x2, _ = self.HUB_LEFT_COL_BOX
        for h in self.ocr(match=re.compile(re.escape(item)),
                          box=self.box_of_screen(*self.HUB_LEFT_COL_BOX)) or []:
            cy = (h.y + h.height / 2) / fh
            up, down = self.COOLDOWN_BADGE_BAND
            band = self.box_of_screen(x1, max(0.0, cy - up), x2, max(0.0, cy - down))
            if self.ocr(match=self.COOLDOWN_BADGE_RE, box=band):
                return True
        return False

    def _hub_badge_veto(self, item):
        """角标否决（检测+置位+日志单源）：可见 → 置位 `_attempts_exhausted`
        返回 True（调用方按已打完收场）；不可见 False。建队路（_hub_room/
        dungeon_page）直接消费返回值；匹配路经 auto_match 的 on_selected 钩子
        调用（auto_match 复核标记后中止匹配，循环消费标记按完成收工）。"""
        if self._hub_item_in_cooldown(item):
            self.log_warning(f"{item}大厅倒计时角标可见，今日次数已用完")
            self._attempts_exhausted = True
            return True
        return False
