"""组队大厅左列倒计时角标检测（入场幂等单判据，2026-12 用户定版）。

判据（13-57-19 零次态实拍 237）：每日次数用完后，大厅左列目标项格子左上角出现
「N时M分」倒计时小签——'10时2分' (0.147,0.436) 在「经验妖怪」项名 (0.199,0.470)
上方 delta 0.034（conf 1.000，13:57+10:02≈24:00 整，与 0:00/12:00 恢复口径互证）；
项距 0.102，邻项角标（-0.136）不落进本项角标带；可用态素材（186-189/226-228）
均无角标。三条路共用：队长/单人建队路每轮选中后复核（_hub_room）、石距建队路
dungeon_page 复核、匹配路经 auto_match 的 on_selected 钩子复核（金币/经验/石距/
年兽四任务全覆盖），可见=今日已打完，置位 `_attempts_exhausted` 由调用方循环
消费后按完成收工（收工恒 PASS）。

身份口径：队长/自动匹配/单人在建队/匹配链内复核（零额外导航）；队员跟随邀请
不适用（在探索页等被拉，不经过大厅）。检测 fail-open：读不出/无帧放行，不拦
任务（角标只是省无谓的建队/匹配开销，失败不构成任务失败）。

历史注记（2026-12-05 审计定版撤出主流程）：探索遭遇卡「剩余挑战次数：N/M」
判据曾接入开局检查（进探索→妖气探索页读卡），实拍几何（金币 0.204,0.764、
愤怒的石距 0.524,0.700 两态同位；经验行位随状态浮动 满态 0.387/零态 0.354；
零态另有「刷新时间」倒计时行）与 OCR 变体（剩→刺、冒号全/半角）已在素材库
README 与 AGENTS §1 留档备查；用户定版开局不绕探索页，主流程只查大厅角标。
"""
import re

from src.tasks.mixins.team_hub import TeamHubNavigator


class YoukaiCardMixin:
    """大厅左列倒计时角标检测（依赖框架 ocr/box_of_screen/frame）。

    纯机制 Mixin（不声明任何配置，配置归属各业务任务，见 AGENTS §2）。
    """

    # ── 大厅左列倒计时角标（237 零次态实拍）──
    # 左玩法列单源 TeamHubNavigator.LEFT_COL_BOX（审计 C-F4：0.29/0.30 双框在全部
    # 素材命中集相同——左列字形 ≤0.275、右面板 ≥0.305，两值都落在空带，单源防漂移）
    HUB_LEFT_COL_BOX = TeamHubNavigator.LEFT_COL_BOX
    COOLDOWN_BADGE_RE = re.compile(r'\d{1,2}时\d{1,2}分')   # 角标「10时2分」
    # 角标相对项名中心的 y 偏移带（237 实测角标 y 跨 0.417-0.453、中心 delta 0.0357；
    # 带 [cy-0.056, cy-0.016] 两侧余量各 ~0.020 对准实测中心——审计 A-F3 收紧 0.018 旧值
    # 下缘与角标字形底边相切；项距 0.102，邻项角标 -0.136 不入带）
    COOLDOWN_BADGE_BAND = (0.056, 0.016)

    def _hub_item_in_cooldown(self, item):
        """大厅左列倒计时角标检测（237 零次态实拍）：目标项名命中且其上方窄带
        （名中心 -0.056~-0.016）出现「N时M分」→ True（今日已打完）。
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

    # ── 「今日已打完」toast 兜底（角标识别失败时的第二道闸）──
    # 14-47-49（大厅点匹配）/14-48-46（探索点卡）实拍：次数用完时点击会弹
    # 「你还需要N小时M分钟才可以再次进入」——与「体力不足」同槽位的专属措辞，
    # 中心 (0.501,0.331) 框 (0.325,0.308,0.677,0.353)，倒计时同样指向 0:00/12:00
    ATTEMPTS_TOAST_RE = re.compile(r'才可以再次进入')
    ATTEMPTS_TOAST_BOX = (0.30, 0.29, 0.70, 0.37)

    def _attempts_toast_veto(self):
        """toast 否决：命中专属措辞 → 置位标记返回 True（fail-open：读不到 False）。
        auto_match 点匹配后的等待循环内调用（约 0.5s 节流），命中即快速失败，
        不再空等匹配横幅超时。"""
        hits = self.ocr(match=self.ATTEMPTS_TOAST_RE,
                        box=self.box_of_screen(*self.ATTEMPTS_TOAST_BOX))
        if not hits:
            return False
        self.log_warning(f"今日次数已用完（toast：{hits[0].name}）")
        self._attempts_exhausted = True
        return True
