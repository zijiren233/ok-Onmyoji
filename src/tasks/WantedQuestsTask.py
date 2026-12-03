import re
import time

import cv2
import numpy as np
from ok import communicate

from src.tasks.BaseBattleTask import BaseBattleTask


class WantedQuestsTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动（按悬赏清单），移除无效的「挑战时限」选项
    # ── 几何（80-87 号实拍，2026-12-03 悬赏封印改版后 UI）──
    # 列表四张卡的点击横带
    CARD_ROWS = {
        1: (0.07, 0.30, 0.28, 0.60),
        2: (0.31, 0.30, 0.49, 0.60),
        3: (0.52, 0.30, 0.70, 0.60),
        4: (0.73, 0.30, 0.91, 0.60),
    }
    # 目标详情页线索行几何（81/82 实拍）：类型标签列 x 0.501-0.582，行 y 中心
    # 0.417/0.523/0.629/0.732（行距 0.105），「前往」列 x 0.826-0.901——扫描框见 _shard_row_center
    # ── 碎片副本页「队伍预设」面板（83/84 号实拍，与 74 狩猎详情页同族骨架只量偏移）──
    # 入口搜索框必须罩住整行合并标签（实机 OCR 把「阴阳术队伍预设式神录」读成一行
    # conf 1.00，窄框会从中间切断导致正则匹配不到——19:36 实测教训）
    _PRESET_ENTRY_BOX = (0.60, 0.92, 0.88, 1.0)     # 底部图标行整排文字
    _PRESET_ENTRY_POINT = (0.742, 0.90)             # 入口图标中心（OCR 框偏低，点图标不点文字框）
    _PRESET_GROUP_BOX = (0.435, 0.21, 0.52, 0.90)   # 面板左栏分组列（默认分组~分组7 整列）
    _PRESET_NAME_BOX = (0.54, 0.19, 0.67, 0.78)     # 预设卡片名称列（右界避开人数/菜单图标列；下界含第 4 位卡名）
    _PRESET_GO_BOX = (0.66, 0.765, 0.75, 0.845)     # 面板底部「出战」按钮
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
自动完成悬赏封印：进「悬赏封印」列表后逐张点卡片，在目标详情里找「式神碎片」类
线索行点「前往」打完对应碎片副本；结束后把进度已满的可领取奖励一并领取。
勾协、需要邀请好友的协作任务不自动完成，检测到时仅推送提示，请手动处理。
## 要点
- 列表页可领取的卡（红色「领取」圆标）先进度收掉再开打；已封印的卡点不开详情，自动跳过。
- 可选预设换队：每场开打前在碎片副本页底部「队伍预设」面板按队伍名选队出战（同时替换御魂和队伍）；失败直接结束，不拿当前阵容硬打。
- 每场开战前锁定阵容；首场检测自动，后续点绿标集火。
- 战斗失败/超时直接结束任务；打完回主页收尾。"""
    FLOW_CHART = [
        ("start", "启动：日常-悬赏封印"),
        ("step", "回主页 → 点「悬赏封印」入口（双模板兜底）→ OCR 标题验证列表页"),
        ("loop", "逐张悬赏卡（最多 4 张）", [
            ("step", "先收「领取」圆标已亮的可领奖励"),
            ("dec", "点卡打开目标详情?", [
                ("否（已封印等）", [("note", "跳过该张")]),
                ("是", [
                    ("dec", "线索行里有「式神碎片」类?", [
                        ("否", [("step", "关闭详情，跳过（勾协/探索/妖气/秘闻类不自动）")]),
                        ("是", [("step", "点该行「前往」→ 章节页点「式神碎片」→ 挑战副本")]),
                    ]),
                ]),
            ]),
            ("step", "预设换队（可选）→ 锁定阵容 → 点开战", "首场检测自动，后续点绿标"),
            ("step", "等结算", "失败/超时 → return False"),
            ("step", "返回主页 → 重进悬赏继续下一张"),
        ]),
        ("step", "收尾领取 + Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-悬赏封印"
        self.description = "自动完成悬赏封印；勾协、需邀请好友的协作任务不自动完成，检测到时仅提示，请手动处理"
        # 悬赏按 4 张悬赏卡固定打完，次数不由配置驱动；预设换队可选（碎片副本页面板）
        self._drop_config_keys("AttackNumber")
        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_description.update({
            "Preset Enable": "预设换队：每场开打前在碎片副本页底部「队伍预设」面板按「队伍名」选队出战"
                             "（同时替换御魂和队伍，可选先切「分组名」）；换队失败直接结束任务，不按当前阵容硬打",
            "Team Name": "要应用的队伍预设名称（开启预设换队后按此名字在「队伍预设」面板选队并出战，留空任务结束）",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
        })

    def switch_team_by_page_preset(self, team_name, group_name=""):
        """在碎片副本页底部「队伍预设」面板按名称选队并点「出战」（同时替换御魂和队伍）。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self._PRESET_ENTRY_BOX, entry_point=self._PRESET_ENTRY_POINT,
            group_box=self._PRESET_GROUP_BOX, name_box=self._PRESET_NAME_BOX,
            go_box=self._PRESET_GO_BOX)

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            if not self.wanted_page():
                self.log_warning("找不到悬赏封印页面")
                return False
            if not self.wanted_battle():
                self.log_warning("悬赏失败")
                return False
            return True
        finally:
            self.log_summary(t0, "悬赏小结")
    def wanted_page(self):
        """主页 → 悬赏封印列表页；页验=OCR 标题「悬赏/悬賞」（80 号实拍 (0.447,0.064,0.554,0.129)）。"""
        if self.wait_click_feature('Wanted', threshold=0.7,
                                   box=self.box_of_screen(0.15, 0.17, 0.27, 0.6),
                                   raise_if_not_found=False, time_out=3):
            self.log_info('点击悬赏封印')
        elif self.wait_click_feature('Wanted2', threshold=0.7,
                                     box=self.box_of_screen(0.15, 0.17, 0.27, 0.6),
                                     raise_if_not_found=False, time_out=3):
            self.log_info('点击悬赏封印')
        self.sleep(1)
        if not self.wait_ocr(match=re.compile('悬赏|悬賞'),
                             box=self.box_of_screen(0.43, 0.05, 0.57, 0.14),
                             raise_if_not_found=False, time_out=3):
            self.log_warning("找不到悬赏封印列表页")
            return False
        self.log_info("进入悬赏")
        return True

    def close_target_page(self):
        """关闭目标详情页回列表页：右上角粉色 X（90 号实拍 (0.905,0.155,0.955,0.215)，
        与 81 号 (0.91,0.10,0.96,0.15) 两个位置轮换点）；以详情标题（悬赏目标/自己击败，
        协作卡是后者）消失为关闭判据——列表页与详情页顶部都有「悬赏封印」标题，
        不能用它判定（曾误判已关闭）。"""
        for attempt in range(4):
            self.click_rect_random((0.90, 0.14, 0.97, 0.22) if attempt % 2 == 0
                                   else (0.90, 0.09, 0.97, 0.16))
            self.sleep(0.8)
            if not self.wait_ocr(match=self._DETAIL_TITLE_RE,
                                 box=self.box_of_screen(0.48, 0.225, 0.79, 0.275),
                                 raise_if_not_found=False, time_out=0.8):
                return True
        self.log_warning("关闭目标详情后未回到列表页")
        return False

    # 详情页线索类型词（81/82 实测四类 + 勾协）：类型列读出任一即证明页面渲染完成
    _CLUE_TYPE_RE = re.compile('探索|秘闻|妖气|勾玉|碎片')
    # 详情页标题：普通卡=「悬赏目标：击败N个X」；协作卡=「自己击败XXX」（无悬赏目标，
    # 21:42 实机——协作识别与关闭判据都要带它）
    _DETAIL_TITLE_RE = re.compile('悬赏目标|自己击败|好友击败')
    _COOP_TITLE_RE = re.compile('自己击败|好友击败')

    def _shard_row_center(self):
        """目标详情页找「式神碎片」类型行，返回 (行 y 中心或 None, 结论是否可判定)。
        类型列 (0.49,0.36,0.62,0.79) 单帧 OCR 一次读出全部行标签（81/82 实测各标签
        独立成行无合并，~0.3s，替代旧逐行 4×0.6s 轮询）；读到其它线索类型词
        （探索/秘闻等）即证明页面渲染完成——此时无「式神碎片」是确定结论，
        立即返回不再空转重试（21:38 实机无碎片卡曾空转 7 秒）。一个词都没读到
        （页面未渲染完/窗口被遮挡抓帧异常）才隔 0.8s 重读，类型列两轮后换整片
        线索区 (0.46,0.34,0.80,0.82) 兜底。命中行返回标签自身 y 中心（前往按钮
        与标签同行，按标签 y 定位更稳）；threshold 放低仅作保险，文本精确兜误匹配。"""
        column = self.box_of_screen(0.49, 0.36, 0.62, 0.79)
        wide = self.box_of_screen(0.46, 0.34, 0.80, 0.82)
        for attempt in range(5):
            texts = self.ocr(box=column if attempt < 2 else wide, threshold=0.05) or []
            shard = [b for b in texts if '式神碎片' in b.name]
            if shard:
                best = max(shard, key=lambda b: b.confidence)
                h = self.frame.shape[0]
                return (best.y + best.height / 2) / h, True
            if any(self._CLUE_TYPE_RE.search(b.name) for b in texts):
                return None, True
            if attempt < 4:
                self.sleep(0.8)
        return None, False

    def _claim_ready(self):
        """领取进度已满的悬赏奖励：卡上红色「领取」圆标（85 号 (0.375,0.552,0.423,0.601)），
        点击后弹「获得奖励」面板（86 号标题 (0.40,0.28,0.60,0.39)），点面板外空白关闭。
        单帧扫描无可领立即返回（旧口径每轮空等 1s 超时，四卡纯跳过场景白烧 4 秒）。"""
        claimed = False
        for _ in range(4):
            hits = self.ocr(match=re.compile('领取'),
                            box=self.box_of_screen(0.06, 0.52, 0.93, 0.63))
            if not hits:
                break
            self.click_box(hits[0], after_sleep=1)
            claimed = True
            self.log_info("领取悬赏奖励")
            self.wait_ocr(match=re.compile('获得奖励'),
                          box=self.box_of_screen(0.35, 0.26, 0.65, 0.42),
                          raise_if_not_found=False, time_out=3)
            self.click_rect_random((0.10, 0.13, 0.30, 0.20))
            self.sleep(1)
        return claimed

    @staticmethod
    def _sealed_stamp_mask(mat):
        """「已封印」印章金色掩码：印章内部半透明、卡面原画会透出来（随卡变化），
        仅保留金色描边与字符笔画参与模板匹配，屏蔽半透明内部与外围卡面。
        阈值取亮金档（r>170 & g>130 & r-b>60 & r-g>15）：宽档会把透出的锦鲤等
        暖色原画一并放进掩码，异卡面上这些像素会变（先例：突破页阵容锁菱形掩码；
        双真实样本复验：87/90 两页跨卡面 0.92-0.95，负样本最高 0.17）。"""
        b, g, r = (mat[:, :, i].astype(np.int16) for i in range(3))
        gold = (r > 170) & (g > 130) & (r >= b + 60) & (g >= b + 20) & (r >= g + 15)
        mask = np.zeros(mat.shape[:2], np.uint8)
        mask[gold] = 255
        return cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)

    def _coop_on_first_card(self):
        """第一张卡检测协作任务。已接受且好友部分打满的协作（「好友击败X」行下方
        进度分 n/n，21:39 实机 6/6）：剩余「自己击败」部分与普通碎片卡同构，照常
        代打返回 False；好友部分未满或读不出进度 → 推送提示手动处理。旧模板对
        新卡面（山林奇遇+红「协」标）可能漏检——「好友击败/自己击败」是协作卡列表
        独有文案（普通卡是「击败N个X」），作 OCR 兜底判据。"""
        box = self.box_of_screen(0.06, 0.20, 0.29, 0.80)
        jade = self.find_one(["Home_WantedQuests_Jade"], threshold=0.75, box=box)
        self.sleep(0.5)
        friend = self.find_one(["Home_WantedQuests_Friend", "Home_WantedQuests_Friend2"],
                               threshold=0.75, box=box)
        texts = self.ocr(box=box, threshold=0.2) or []
        h = self.frame.shape[0]
        coop_line = next((b for b in texts if '好友击败' in b.name), None)
        if coop_line is not None:
            # 好友部分进度分渲染在行下方 ~0.03（实测 6/6 @行+0.031），取行下方 0.05 带内的分数
            for b in texts:
                m = re.fullmatch(r'(\d+)\s*/\s*(\d+)', b.name.strip())
                if m and 0 < (b.y + b.height / 2) / h - (coop_line.y + coop_line.height / 2) / h <= 0.05:
                    got, need = int(m.group(1)), int(m.group(2))
                    if got >= need > 0:
                        self._coop_farmable = True
                        self.log_info(f"协作卡好友部分已完成（{got}/{need}），照常代打自己击败部分")
                        return False
                    break
            communicate.notification.emit('有勾协请手动处理', '提示', False, True, None, None)
            self.log_warning("协作卡好友部分未完成（需等好友击杀），请手动处理")
            return True
        if '自己击败' in ' '.join(b.name for b in texts):
            # 只有自己击败行（勾玉协办式样无样本）：保守提示手动处理
            communicate.notification.emit('有勾协请手动处理', '提示', False, True, None, None)
            self.log_warning("检测到协作任务（自己击败式样），请手动处理")
            return True
        if jade and friend:
            communicate.notification.emit('有勾协请手动处理', '提示', False, True, None, None)
            self.log_warning("有勾协请手动处理")
            return True
        if friend:
            self.log_warning("有需要邀请好友的任务请手动处理")
            return True
        return False

    def _back_to_wanted(self):
        """战斗后从章节页回到悬赏封印列表页：Back_Home 多级返回到主页再重进。"""
        self.Back_Home()
        return self.wanted_page()

    def _open_card_detail(self, index, slot):
        """点卡打开详情页。战斗后刚重进列表页时页面可能仍在过渡，单次点击
        等 3 秒会被当成「已封印/异常」跳过（21:20 实机：第 4 张是全页唯一未封卡被跳过）。
        标题正则含「自己击败/好友击败」：协作卡详情没有「悬赏目标」标题（21:42 实机）。
        未点开时先复核印章模板排除真封印，再补点一次；补点前复查标题防止详情只是
        开得慢（详情页上补点会误触「前往」列）。返回 True 表示详情页已打开。"""
        title = self.box_of_screen(0.48, 0.21, 0.79, 0.28)
        for attempt, wait in ((1, 3), (2, 4)):
            if attempt == 2:
                # 首次点击可能只是开得慢：复查到标题就不要再点卡
                if self.wait_ocr(match=self._DETAIL_TITLE_RE, box=title,
                                 raise_if_not_found=False, time_out=1.5):
                    self.log_info("详情页延迟打开，继续")
                    return True
                self.log_info("详情未打开且卡面无封印，补点一次")
            self.click_rect_random(self.CARD_ROWS[index])
            self.log_info(f"打开第 {index} 张悬赏卡" + ("（补点）" if attempt == 2 else ""))
            if self.wait_ocr(match=self._DETAIL_TITLE_RE, box=title,
                             raise_if_not_found=False, time_out=wait):
                return True
            # 复核印章：真封印卡点不开是预期，直接跳过；未封印才值得补点
            if self.find_one('Wanted_Sealed', threshold=0.75,
                             box=self.box_of_screen(slot[0], 0.28, slot[2], 0.73),
                             mask_function=self._sealed_stamp_mask):
                self.log_info(f"第 {index} 张已封印（点击后复核），跳过")
                return False
        self.log_warning("详情页始终未打开（页面过渡或响应异常），跳过该卡", screenshot=True)
        return False

    def wanted_battle(self):
        self.count = 1          # 打到第几张卡
        self.trigger_count = 1  # 战斗了几次
        self._coop_farmable = False  # 首卡协作且好友部分已打满时置位（详情闸口据此放行）

        while self.count <= 4:
            # 进度已满的卡先领奖励（领取后会变成已封印，不会再占点击）
            self._claim_ready()

            if self.count == 1 and self._coop_on_first_card():
                self.count += 1
                continue

            # 已封印卡点不开详情：先用 Wanted_Sealed 印章模板（90 号灰白卡面实拍裁整框，
            # 归一化高 0.341；87 与 90 卡1 双真实样本跨卡面复验 0.92-0.95）
            # 在卡位上预判，命中直接跳过，不再白点一次等 3 秒超时；搜索框高度必须
            # ≥ 模板高（FeatureSet 对模板大于搜索区会静默返回空——首次上线即踩此坑）。
            slot = self.CARD_ROWS[self.count]
            if self.find_one('Wanted_Sealed', threshold=0.75,
                             box=self.box_of_screen(slot[0], 0.28, slot[2], 0.73),
                             mask_function=self._sealed_stamp_mask):
                self.log_info(f"第 {self.count} 张已封印，跳过")
                self.count += 1
                continue

            if not self._open_card_detail(self.count, slot):
                self.count += 1
                continue

            # 协作卡详情标题是「自己击败XXX」：列表页已判「好友部分打满可代打」的放行
            # （_coop_farmable），其余协作卡不代打，推送提示后跳过（列表页旧模板可能
            # 漏检新卡面，这是兜底闸口）
            if not self._coop_farmable and self.ocr(match=self._COOP_TITLE_RE,
                                                    box=self.box_of_screen(0.48, 0.21, 0.79, 0.28)):
                communicate.notification.emit('有勾协请手动处理', '提示', False, True, None, None)
                self.log_warning("协作卡详情已打开（标题=自己击败/好友击败），不代打，跳过该卡")
                self.close_target_page()
                self.count += 1
                continue

            row, conclusive = self._shard_row_center()
            if row is None and not conclusive:
                # 扫描不可判定（详情页未渲染完/窗口被遮挡抓帧异常——实机 19:20 案例）：
                # 隔 1.5 秒宽区补扫一次，读到碎片行继续，仍读不到按无碎片跳过并取证
                self.sleep(1.5)
                texts = self.ocr(box=self.box_of_screen(0.46, 0.34, 0.80, 0.82),
                                 threshold=0.05) or []
                shard = [b for b in texts if '式神碎片' in b.name]
                if shard:
                    best = max(shard, key=lambda b: b.confidence)
                    h = self.frame.shape[0]
                    row = (best.y + best.height / 2) / h
                    conclusive = True
                else:
                    conclusive = any(self._CLUE_TYPE_RE.search(b.name) for b in texts)
            if row is None:
                if conclusive:
                    self.log_info("线索里没有「式神碎片」类（勾协/探索/妖气/秘闻），关闭详情跳过",
                                  screenshot=True)
                else:
                    self.log_warning("线索区始终未读出任何类型标签（页面异常），按无碎片跳过",
                                     screenshot=True)
                self.close_target_page()
                self.count += 1
                continue

            # 点该行「前往」：OCR 定位按钮本体点其中心（90 号实拍按钮 x 0.826-0.901、行中心
            # 与常量偏差 ~0.01，固定矩形随机点约两成概率落到按钮外/「推荐」标签上点空）；
            # 以章节页「式神碎片」入口出现为点击生效判据，未进则重新定位再点，最多 3 次
            entry = None
            for _try in range(3):
                go = self.wait_ocr(match=re.compile('^前往$'),
                                   box=self.box_of_screen(0.78, row - 0.05, 0.96, row + 0.05),
                                   raise_if_not_found=False, time_out=3)
                if not go:
                    break
                self.click_box(go[0], after_sleep=1)
                self.log_info("点击「前往」进碎片副本")
                entry = self.wait_ocr(match=re.compile('式神碎片'),
                                      box=self.box_of_screen(0.01, 0.58, 0.17, 0.67),
                                      raise_if_not_found=False, time_out=6)
                if entry:
                    break
                self.log_info("点了「前往」但未进入章节页，重试")
            if not entry:
                self.log_warning("前往碎片副本失败（点「前往」无响应），跳过该卡")
                self.close_target_page()
                self.count += 1
                continue
            self.click_box(entry[0], after_sleep=1)

            if not self.wait_ocr(match=re.compile('挑战'),
                                 box=self.box_of_screen(0.83, 0.79, 0.94, 0.90),
                                 raise_if_not_found=False, time_out=5):
                self.log_warning("碎片副本页未出现「挑战」，跳过该卡")
                self._back_to_wanted()
                self.count += 1
                continue
            self.sleep(1)
            if self.config.get("Preset Enable"):
                # 碎片副本页底部「队伍预设」面板换队出战（同时替换御魂和队伍）；
                # 失败按失败收尾，绝不按当前阵容硬打
                team_name = self._preset_team_name()
                if not team_name:
                    self.log_warning("开启了预设换队但未填队伍名，结束悬赏封印")
                    return False
                group_name = str(self.config.get("Group Name") or "").strip()
                if not self.switch_team_by_page_preset(team_name, group_name=group_name):
                    self.log_warning("碎片副本页「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                    return False
            # 后续轮次重新上锁，避免停在准备界面等人工开战（83 号：阵容锁 (0.838,0.696,0.914,0.759)）
            self.Lock_team((0.82, 0.66, 0.96, 0.8))
            self.sleep(1)
            self.click_rect_random((0.83, 0.80, 0.93, 0.89))  # 挑战

            if self.trigger_count == 1:
                self.log_info("检测是否为自动")
                self.change_auto(self.green, self.GreenNum)
            else:
                self.click_green(self.green, self.GreenNum)
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self.trigger_count += 1
            self.count += 1
            if self.count <= 4 and not self._back_to_wanted():
                return False

        # 全部处理完，收尾再领一轮奖励
        self._claim_ready()
        self.Back_Home()
        return True







