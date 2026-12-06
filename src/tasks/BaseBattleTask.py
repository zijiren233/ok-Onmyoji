import re
import time
import random

import numpy as np

from ok import TaskDisabledException

from src.tasks.BaseOmjTask import BaseOmjTask


class BaseBattleTask(BaseOmjTask):
    """战斗任务基类：统一管理阵容锁定、预设队伍切换等战斗配置。"""
    # 是否由「挑战次数/挑战时限」驱动战斗循环；非次数驱动任务置 False，初始化时移除无效的 Time Limit 配置项
    COUNT_DRIVEN = True
    # 加成可能开启（收尾 close_buff_after_task 需要执行关闭）的记账标记：
    # 类属性默认 True（配置了加成的任务收尾一律尝试关闭）；确认关闭成功后置 False 去重。
    # 声明 Buff Enable 的任务族（BuffBattleTask 下游）在任务开头早开加成时也会置位。
    _buffs_may_be_on = True
    # ── 竖向滚动条滑块识别（标定 track=滑块中心行程：y0=顶部态滑块中心、y1=底部态
    # 滑块中心，顶部态读数≈0 / 底部态读数≈1，与 0.05/0.95 阈值两侧留真实余量）──
    # 式神录预设列表：strip(0.806,0.826) track(0.1824,0.8648) + 六边形滑块模板——
    # 模板匹配实测顶/底态滑块中心（顶态 0.182 / 底态 0.865），三态
    # conf 0.72/0.87/1.00、负样本 ≤0.34。教训：旧 track_y1=0.5843 反推自素材库
    # 一帧文件名「滑块0.584」，该名系误标——真实滑块中心在 0.86 一带，0.584 只是帧
    # 里 y≈0.58 处一条 6px 静态亮缘；窗口被误标截短后，滑块一游出窗口（真进度 ~60%）
    # 就读到静态缘恒 ~0.98→日志恒 0.99、未到底即报到界（实机复现）。此带**不能用
    # 剖面法**：strip 带内混入列表卡片金边（随滚动移动）与静态亮缘，最上亮段启发式
    # 必咬错（floor 12-15 全参数实测误读 0.59-0.87）→ 该面板走第 5 元素指定的模板匹配
    # （模板文件名坐标=裁片左上角，sprite 须在裁片内居中——中心换算 loc+半模板 依赖它）。
    # at-top ≤0.05 / at-bottom ≥0.95 对称阈值。其他已实测面板几何（御魂页队伍预设
    # strip(0.725,0.737) track(0.265,0.618)，实机三态 顶0.025/中0.615/底0.980 多帧
    # 互证；战斗准备/妖气组队左下面板 strip(0.534,0.560)
    # track(0.387,0.824) 同法反推，复验 顶0.019/中0.524/底0.982）仍走剖面法
    # （亮度门槛 floor 15/最短段 10px：滑块段对比 ≥19，面板静缘只有 Δ10-12）。
    SHIKIGAMI_PRESET_SCROLLBAR = (0.806, 0.826, 0.1824, 0.8648,
                                  'Shikigami_Preset_Thumb_1920x1080_1543_906')
    # 标定滑块到顶/到底比例阈值（判定共用，对称 0.05/0.95）；底界收严史：实机出现过
    # 真底前一页读 0.92（惯性步进未贴轨底），0.80 会把接近底/误报读数当到底漏扫末页，
    # 到底判定的主力是补滑交叉验证与文本 stale，比例只收严不做宽
    AT_TOP_RATIO = 0.05
    AT_BOTTOM_RATIO = 0.95

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 绿标固定点表：仅作量测记录/矩形中心参考保留，点击一律走下方 green_rects
        self.green = {
            1: (0.1, 0.75),
            2: (0.3, 0.67),
            3: (0.45, 0.62),
            4: (0.61, 0.71),
            5: (0.79, 0.75),
            6: (0.44, 0.85),
        }
        # 绿标矩形随机口径：x 半宽 ±0.02、y 半高 ±0.04；战场目标会移动，
        # 每场固定坐标高斯散布太窄，改矩形随机落点
        self.green_rects = {
            1: (0.08, 0.71, 0.12, 0.79),
            2: (0.28, 0.63, 0.32, 0.71),
            3: (0.43, 0.58, 0.47, 0.66),
            4: (0.59, 0.67, 0.63, 0.75),
            5: (0.77, 0.71, 0.81, 0.79),
            6: (0.42, 0.81, 0.46, 0.89),
        }
        self.trigger_count = 1  # 累计启动次数
        self.count = 1  # 本轮战斗次数

        self.default_config.update({
            "AttackNumber": 1,
            "Time Limit": 0,
            "BattleTime": 180,
            "Green Enable": 0,
            "翻页上限": 15,
        })

        self.config_description.update({
            "AttackNumber": "挑战次数：打满即结束；0 或留空表示不限次数（建议配挑战时限兜底，避免一直运行）",
            "Time Limit": "挑战时限（分钟，0 为不限）：从本轮开始计时，到点后打完当前场次即结束，与挑战次数谁先到谁停；两项均为 0 或留空表示一直运行",
            "BattleTime": "单场战斗的超时时间，一般无需修改；若战斗时长接近或可能超过 180 秒，可设为预计战斗时长加 30 秒",
            "Green Enable": "是否绿标（协战时标记集火目标的绿色序号）：从左到右填写 1-6，6 为阴阳师，0 为不绿标",
            "翻页上限": "列表翻页手势上限（全局，默认 15）：预设/分组等列表回顶与翻到底的最大滑动轮数，"
                        "预设特别多时可调大；到底由滑块比例/钳底证据/连续三轮文本无变化共同判定，翻满即停",
        })
        self.config_type.update({
            "AttackNumber": {"min": 0, "max": 9999},
            "Time Limit": {"min": 0, "max": 1440},
            "BattleTime": {"min": 10, "max": 1800},
            "Green Enable": {"min": 0, "max": 6},
            "翻页上限": {"min": 5, "max": 30},
        })
        if not self.COUNT_DRIVEN:
            # 非次数驱动任务不使用挑战时限，三处同步移除避免界面出现无效选项及孤儿描述
            self.default_config.pop("Time Limit", None)
            self.config_description.pop("Time Limit", None)
            self.config_type.pop("Time Limit", None)
        # 伪装人类（休息/摸鱼间隔）的三个独立配置项，见 HumanizeMixin
        self._init_humanize_config()

    @property
    def AttackNumber(self):
        try:
            return int(self.config.get("AttackNumber") or 0)
        except (TypeError, ValueError):
            return 0  # 0 或未声明（非次数驱动任务）表示不限次数

    @property
    def BattleTime(self):
        try:
            return int(self.config.get("BattleTime") or 180)
        except (TypeError, ValueError):
            return 180  # 留空或非法值回退默认 180 秒

    @property
    def GreenNum(self):
        try:
            n = int(self.config.get("Green Enable") or 0)
        except (TypeError, ValueError):
            return 0  # 留空或未声明（不做绿标的任务）视为不绿标
        # 手编 config.json 可绕过 UI 的 min/max 钳制（框架 verify_config 只查类型不查范围，
        # 已核），越界号位会在 green_rects[GreenNum] 处 KeyError 中断战斗，就地钳回有效域
        return n if 0 <= n <= len(self.green_rects) else 0

    @property
    def _attack_total_text(self):
        """返回战斗次数日志的总数文本：0 或留空显示「不限」。"""
        n = self.AttackNumber
        return "不限" if n <= 0 else str(n)

    _time_limit_start = None   # 挑战时限计时起点
    _attack_budget = None      # 本轮次数预算，由 _time_up 登记
    _rest_skip_logged = False  # 临近收尾跳过休息的一次性日志标记

    def _time_up(self):
        """判断挑战时限是否到期（0 或留空表示不限）。
        首次调用时记录起点并登记次数预算 _attack_budget，供 _endgame_near 判断收尾；
        每轮入口由 _humanize_reset 重置起点。超时返回 True，否则返回 False。"""
        now = time.time()
        minutes = self._num_config("Time Limit", 0)
        self._attack_budget = self.AttackNumber if self.AttackNumber > 0 else None
        if self._time_limit_start is None:
            self._time_limit_start = now
            if minutes > 0:
                self.log_info(f"挑战时限 {minutes:g} 分钟已启用")
            elif self.AttackNumber <= 0:
                self.log_warning("挑战次数与时限都为 0：将不限次不限时一直打，需要手动停止")
            return False
        if minutes <= 0:
            return False
        if now - self._time_limit_start >= minutes * 60:
            self.log_info(f"挑战时限 {minutes:g} 分钟已到，不再开新的一场")
            return True
        return False

    def _endgame_near(self):
        """判断是否临近收尾（剩余时间 <= 90 秒或剩余次数 <= 2）。
        满足时尾段跳过休息，避免单次短休消耗过多剩余预算。"""
        if self._time_limit_start is not None:
            minutes = self._num_config("Time Limit", 0)
            if minutes > 0 and self._time_limit_start + minutes * 60 - time.time() <= 90:
                return True
        budget = self._attack_budget
        if budget and budget - self.count + 1 <= 2:
            return True
        return False

    def _preset_team_name(self):
        """本次任务要应用的预设队伍名（游戏内「队伍预设」/式神录预设列表里的名字）；留空返回 None。"""
        name = str(self.config.get("Team Name") or "").strip()
        return name or None

    def _preset_swap_team(self):
        """B 类页面「队伍预设」面板换队的队伍名决策（全任务单源）：开关未开启返回
        None（静默）；开启但未填「队伍名」返回 None 并打一次 info——空名=明确不换队，
        按当前阵容战斗；填了名返回名字，应用失败由调用方按失败收尾
        （失败即败口径不变）。"""
        if not self.config.get("Preset Enable"):
            return None
        name = self._preset_team_name()
        if not name:
            self.log_info("开启了预设换队但未填队伍名，跳过换队，按当前阵容战斗")
        return name

    # ---- 预设应用的两条路径 ----
    # 1) 页面级「队伍预设」面板（突破/结契/地域鬼王/御灵/英杰/觉醒/御魂等）：出战同时
    #    替换御魂和队伍，识别失败应当失败收尾，不允许回落到战斗内再换。
    # 2) 式神录预设应用（斗技/妖气组队/秘闻等）：这些场景的战斗准备界面预设不会替换
    #    御魂（甚至可能直接开战），必须进战斗前在式神录把对应队伍的御魂套到当前阵容上。
    #    两条路径的分组定位同口径：分组名非空先点分组列再找队伍，
    #    留空在当前分组直接找，禁止跨分组自动搜索。

    def switch_team_by_page_preset(self, team_name, group_name=""):
        """页面级「队伍预设」面板换队的统一入口：按本任务声明的 _PRESET_* 几何常量
        打开面板选队出战（同时替换御魂和队伍），任一步失败返回 False，由调用方按失败
        收尾。入口默认用 _PRESET_ENTRY_POINT 固定点（OCR 框偏低会点空的场景）；未声明
        该常量的任务（如鬼王详情页已通关/未通关两态入口漂移）改点 OCR 命中框中心
        自适应。几何实测与面板版式说明见各任务的 _PRESET_* 注释块。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self._PRESET_ENTRY_BOX,
            entry_point=getattr(self, "_PRESET_ENTRY_POINT", None),
            group_box=self._PRESET_GROUP_BOX, name_box=self._PRESET_NAME_BOX,
            go_box=self._PRESET_GO_BOX)

    def switch_team_by_page_panel(self, team_name, group_name="", *,
                                  entry_box, entry_point=None, group_box, name_box, go_box=None,
                                  open_re=None, open_box=None,
                                  confirm_box=(0.38, 0.52, 0.72, 0.72),
                                  entry_text="队伍预设", go_text="出战", max_pages=4,
                                  scrollbar=None):
        """在页面「队伍预设」面板中按名称选队并点「出战」（同时替换御魂和队伍）。

        需停留在目标页面；入口在屏幕边缘（多为右缘竖排文字）时传固定 entry_point
        （OCR 框偏低会点空）；入口在底部图标行等整体可点区域时可不传 entry_point，
        直接点 OCR 命中框中心。选队先看当前视口，找不到先回滚到列表顶部（面板会
        记住上次滚动位置）再逐页下翻。scrollbar= 传面板列表滑块标定几何时，回顶
        优先走「拖滑块一步回顶/已在顶部零滑动」（如妖气准备页 PREP_PANEL_SCROLLBAR），
        未传走自适应滑块定位。任一步识别失败都返回 False，由调用方按失败
        收尾——绝不允许按当前阵容继续开打。

        两种面板形态：go_box 传框=标准面板（选队后点「出战」）；go_box=None 时为
        点卡片直接生效的面板（无独立出战按钮），此时必须提供 open_re/open_box
        作为面板开启与收起的判据。
        """
        if go_box is None and (open_re is None or open_box is None):
            raise ValueError("go_box 为空时必须提供 open_re 与 open_box（面板开启判据）")
        if not team_name:
            return False

        def panel_open():
            # ocr() 无 raise_if_not_found 参数（只有 wait_ocr 有），误传会 TypeError；
            # 无命中时 ocr() 本就返回空列表，bool() 即可
            if go_box is None:
                return bool(self.ocr(match=open_re, box=self.box_of_screen(*open_box)))
            return bool(self.ocr(match=re.compile(f'^{go_text}$'),
                                 box=self.box_of_screen(*go_box)))

        def close_panel():
            # 面板已关（出战消失）就不碰入口：实测该类入口常显，误点会把面板重新打开
            if not panel_open():
                return True
            hit = self.wait_ocr(match=re.compile(entry_text),
                                box=self.box_of_screen(*entry_box),
                                raise_if_not_found=False, time_out=2)
            if hit:
                if entry_point:
                    self.click_relative(*entry_point, after_sleep=0.8)
                else:
                    self.click_box(hit[0], after_sleep=0.8)
            return bool(self.wait_until(lambda: not panel_open(), time_out=2, settle_time=0,
                                        raise_if_not_found=False))

        if not panel_open():
            # OCR 确认入口可见后点击；面板未弹出则重试，最多 3 次
            for attempt in range(3):
                hit = self.wait_ocr(match=re.compile(entry_text),
                                    box=self.box_of_screen(*entry_box),
                                    raise_if_not_found=False, time_out=4 if attempt == 0 else 2)
                if not hit:
                    self.log_warning(f"找不到页面「{entry_text}」入口", screenshot=True)
                    return False
                if entry_point:
                    self.click_relative(*entry_point, after_sleep=1)
                else:
                    self.click_box(hit[0], after_sleep=1)
                if self.wait_until(panel_open, time_out=2, settle_time=0, raise_if_not_found=False):
                    break
                if attempt < 2:
                    self.log_info(f"点了「{entry_text}」但面板没弹出，再点一次")
            else:
                self.log_warning(f"点了「{entry_text}」但面板没有打开", screenshot=True)
                return False
        if go_box is not None:
            # go 模式再等一次出战按钮；无出战按钮面板已由 panel_open 确认开启
            if not self.wait_ocr(match=re.compile(f'^{go_text}$'), box=self.box_of_screen(*go_box),
                                 raise_if_not_found=False, time_out=4):
                self.log_warning(f"「{entry_text}」面板没有打开（没看到「{go_text}」按钮）", screenshot=True)
                return False

        if group_name:
            grp = self._locate_in_column(group_name, group_box)
            if grp is None:
                self.log_warning(f"「{entry_text}」面板里没有找到分组「{group_name}」，换队失败")
                close_panel()
                return False
            self.click_box(grp, after_sleep=0.8)

        rx = re.compile(re.escape(team_name))
        name_region = self.box_of_screen(*name_box)
        mid_x = (name_box[0] + name_box[2]) / 2

        def scan_visible():
            cands = [b for b in (self.ocr(match=rx, box=name_region) or [])
                     if re.search(rx, b.name)]
            if not cands:
                return None
            # 精确同名优先：搜「葛叶土」不应先命中前缀相似的「葛叶土单」
            return next((b for b in cands if b.name.strip() == team_name), cands[0])

        def page_texts():
            # 当前视口全部文本，用于翻页前后对比（内容不变 = 触底/到顶）
            return tuple(b.name for b in (self.ocr(box=name_region) or []))

        target = scan_visible()
        if target is None:
            # 面板会记住上次的滚动位置，可能停在列表中部：先回滚到顶部再逐页下翻，
            # 否则位于当前视口上方的队伍永远扫不到。回顶验收用 _swipe_list_to_top：
            # scrollbar= 标定几何（如妖气准备页 PREP_PANEL_SCROLLBAR）可读时拖滑块
            # 一步回顶、已在顶部零滑动；未标定面板自适应滑块定位（list_box=name_box，
            # 御魂页/地域鬼王等）拖滑块一步回顶；文本判据连续两轮无变化兜底，
            # 防滑动未生效误判；预算走全局「翻页上限」配置（默认 15）
            self._swipe_list_to_top(
                mid_x, name_box[1] + 0.06, name_box[3] - 0.08,
                scrollbar=scrollbar,
                list_box=name_box, page_texts=page_texts,
                stop=lambda: scan_visible() is not None)
            target = scan_visible()
        if target is None:
            # 逐页下翻扫描到底：到底早停（标定滑块 ≥0.95 / 自适应钳底证据 / 文本
            # stale-2，_swipe_list_to_bottom）——预算已配置化为全局「翻页上限」；
            # 预设多时浪费、迟滞页单轮误判风险与回顶同构
            self._swipe_list_to_bottom(
                mid_x, name_box[1] + 0.06, name_box[3] - 0.08,
                list_box=name_box, page_texts=page_texts,
                stop=lambda: scan_visible() is not None)
            target = scan_visible()
        if target is None:
            self.log_warning(f"「{entry_text}」面板里没有找到名为「{team_name}」的队伍，换队失败",
                             screenshot=True)
            close_panel()
            return False

        if go_box is None:
            # 无出战按钮面板：点卡片即出战，以面板收起判生效；点了没反应补点一次
            for attempt in range(2):
                self.click_box(target, after_sleep=1)
                if self.wait_until(lambda: not panel_open(), time_out=3, settle_time=0,
                                   raise_if_not_found=False):
                    self.log_info(f"已在页面「{entry_text}」里选中「{team_name}」（点卡片直接出战）")
                    return True
                if attempt == 0:
                    self.log_warning("点了队伍卡片但面板没有收起，再点一次")
            close_panel()
            return False

        self.click_box(target, after_sleep=0.6)
        for _ in range(2):
            if not self.wait_click_ocr(match=re.compile(f'^{go_text}$'), box=self.box_of_screen(*go_box),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_warning(f"点中预设卡片后找不到「{go_text}」按钮")
                close_panel()
                return False
            # 点「出战」后可能弹出御魂不一致/覆盖预设确认弹窗，限定按钮行区域点「确定」（最多两层）
            for _dlg in range(2):
                if not self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(*confirm_box),
                                           raise_if_not_found=False,
                                           time_out=2 if _dlg == 0 else 1, after_sleep=0.8):
                    break
                self.log_info("预设出战确认弹窗：已点「确定」")
            if self.wait_until(lambda: not panel_open(), time_out=3, settle_time=0,
                               raise_if_not_found=False):
                self.log_info(f"已在页面「{entry_text}」里选中「{team_name}」并出战")
                return True
            self.log_warning("点了「出战」但面板没有收起，再试一次")
        close_panel()
        return False

    _THUMB_TPL_CACHE = {}

    def _scrollbar_thumb_ratio(self, strip_x0, strip_x1, track_y0, track_y1, template=None):
        """竖向滚动条滑块位置比例（0=轨道顶，1=轨道底）；识别不出返回 None（fail-open）。

        传第 5 参 template（模板文件名，见 SHIKIGAMI_PRESET_SCROLLBAR）走模板匹配
        （`_template_thumb_ratio`）；否则走剖面法：strip x 带内逐行取亮度中值，
        在 track y 范围内找**最上连续亮段**（滑块亮于轨道底/面板底色）取其中心。
        track 语义=滑块中心行程（y0/y1=顶部态/底部态滑块中心），顶部态读数≈0、
        底部态读数≈1。几何按面板实测：式神录预设列表走模板法（strip 带内混入卡片
        金边与静态亮缘，剖面法最上亮段必咬错——旧 track_y1=0.5843 反推自误标素材
        「滑块0.584」，真实滑块中心 0.859，窗口截短后滑块游出即恒读 ~0.98，未到底
        即报到界，实机复现）；战斗准备左下预设面板 strip(0.534,0.560)
        track(0.387,0.824)（旧口径 track(0.36,0.85) 顶/底态读 0.055/0.946 反推，
        单人/妖气组队准备页同版式）。御魂页窄条 strip(0.725,0.737) track(0.265,0.618)
        （已接线 `BaseTeamDungeonTask.PANEL_SCROLLBAR`，复验 顶 0.025/中 0.615/底 0.980；
        旧口径 strip(0.713,0.724) 量到列表卡片亮边、track_y0 0.282 使顶态整段出窗读
        None——「仅顶态可读」旧结论系标定错位，非滑块形态不可读）。at-top 阈
        ≤0.05 / at-bottom 阈 ≥0.95 对称，两侧余量真实（顶部态读数≈0）。
        剖面法亮度门槛 floor 8→15、最短段 5→10px：滑块段对比度 ≥19（三轨实测
        22-48），面板静缘只有 Δ10-12（门槛 15 在御魂/准备页/式神录素材帧上验证）。"""
        if template is not None:
            return self._template_thumb_ratio(strip_x0, strip_x1, track_y0, track_y1, template)
        frame = getattr(self, 'frame', None)
        if not isinstance(frame, np.ndarray):
            return None   # 无像素帧（测试桩 FakeFrame 等）fail-open，退回文本判据
        fh, fw = frame.shape[:2]
        strip = frame[int(track_y0 * fh):int(track_y1 * fh),
                      int(strip_x0 * fw):int(strip_x1 * fw)].astype(int)
        if strip.size == 0:
            return None
        prof = np.median((strip[..., 0] + 2 * strip[..., 1] + strip[..., 2]) // 4, axis=1)
        base = np.percentile(prof, 30)
        hi = np.percentile(prof, 90)
        on = prof > base + max(15, (hi - base) * 0.45)
        start = None
        for i, v in enumerate(on):
            if v and start is None:
                start = i
            elif not v and start is not None:
                break   # 最上亮段即滑块（track 范围已排除静态装饰）
        if start is None:
            return None
        end = start
        while end < len(on) and on[end]:
            end += 1
        if end - start < 10:
            return None
        center = (start + end) / 2 / len(on)
        return float(min(1.0, max(0.0, center)))

    @classmethod
    def _thumb_template(cls, name):
        """加载滑块模板（assets/templates，app 根优先、仓库根回退供单测直跑），缓存。"""
        tpl = cls._THUMB_TPL_CACHE.get(name)
        if tpl is not None:
            return tpl
        import os
        path = None
        try:
            from ok.util.file import get_path_relative_to_exe
            path = get_path_relative_to_exe(os.path.join('assets', 'templates', f'{name}.png'))
        except Exception:
            path = None
        if not path or not os.path.isfile(path):
            path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'assets', 'templates', f'{name}.png')
        if not os.path.isfile(path):
            return None
        import cv2
        tpl = cv2.imread(path)
        if tpl is None:
            return None
        cls._THUMB_TPL_CACHE[name] = tpl
        return tpl

    def _template_thumb_ratio(self, strip_x0, strip_x1, track_y0, track_y1, template_name):
        """滑块比例（模板法）：strip 邻域带内 TM_CCOEFF_NORMED 匹配六边形滑块模板，
        中心经 track 映射 0..1。conf<0.6 → None（负样本实测 ≤0.46，正样本 ≥0.74，
        两侧余量足）。帧非模板参考分辨率（1920x1080）时先缩放（框架 FeatureSet 同口径）。"""
        frame = getattr(self, 'frame', None)
        if not isinstance(frame, np.ndarray):
            return None
        tpl = self._thumb_template(template_name)
        if tpl is None:
            return None
        import cv2
        th, tw = tpl.shape[:2]
        fh, fw = frame.shape[:2]
        if (fh, fw) != (1080, 1920):
            interp = cv2.INTER_CUBIC if fh * fw < 1080 * 1920 else cv2.INTER_AREA
            frame = cv2.resize(frame, (1920, 1080), interpolation=interp)
        pad_x = 20
        x0 = max(0, int(strip_x0 * 1920) - pad_x)
        x1 = min(1920, int(strip_x1 * 1920) + pad_x)
        y0, y1 = int(0.08 * 1080), int(0.97 * 1080)
        region = frame[y0:y1, x0:x1]
        if region.shape[0] <= th or region.shape[1] <= tw:
            return None
        res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score < 0.6:
            return None
        cy = (loc[1] + th / 2 + y0) / 1080
        return float(min(1.0, max(0.0, (cy - track_y0) / (track_y1 - track_y0))))

    def _detect_scrollbar_thumb(self, list_box, prev_frame):
        """在 list_box 右缘外侧带内**自适应定位**滚动条滑块（无需每页面板标定，
        其余列表不再要截图）。

        原理（**差分主导**，真图审计）：滑动前后两帧逐像素差分，
        检测带内找「**窄差分列簇**」——实测定标：滑块簇宽 32-41px、差分行占比峰
        ≤0.19；行文本/装饰宽簇 ≥54px、峰 0.5-0.9。判别三则：簇宽 12~54px、
        colmoved 峰 ≤0.35、面板边线（6px）被宽度下限排除；滑块跨骑/贴边与行文本
        连通成宽簇时（御魂 实测 157px），按「滑块列=簇内 colmoved 低谷」
        二次剖分分离候选。静态装饰零差分天然出局。滑块现位置 y：差分行内取
        **当前帧最亮行簇**
        （滑块到达行亮度最高，离开行露出轨道变暗——地域鬼王六边形滑块 45 vs 轨道
        42 的 3 级亮度差即可分辨，亮度剖面 percentile 归一化无法跨过的低对比滑块
        由差分通路解决）。列簇评分 = 差分行占比峰值 + 贴近列表右缘加分。
        检测带 **(右缘-0.05, 右缘+0.155)**：滑块可跨骑行区右缘（地域鬼王页六边形
        滑块 0.883-0.897 vs 行区右缘 0.893、页面B 0.905-0.915 vs 0.914，247-255
        实测；实为地域鬼王队伍预设面板）。
        右缘 ≥0.94 贴屏（式神录分组列滑块 0.982-0.995 实测）：带内收
        (右缘-0.05, 右缘+0.02) 防越过屏幕右缘。
        prev_frame=滑动前帧（ndarray copy），与 self.frame（滑动后）差分。
        框架契约：两帧差分依赖 `_swipe` 内 `reset_scene()` 使下一次 `self.frame`
        访问触发新采集——新增滑动路径若绕过 reset_scene，差分会静默退化为零位移。
        返回 (strip_x0, strip_x1, thumb_cy_abs) 或 None（fail-open，调用方退回文本判据）。"""
        frame = getattr(self, 'frame', None)
        if (not isinstance(frame, np.ndarray) or not isinstance(prev_frame, np.ndarray)
                or frame.shape != prev_frame.shape or frame.ndim != 3):
            return None
        fh, fw = frame.shape[:2]
        if not isinstance(list_box, tuple) and hasattr(list_box, 'width'):
            # 防御归一化：误传 ok Box 对象（绝对像素 x/y/width/height）时转换，
            # 不让 list_box[2] 直接 TypeError 崩任务
            list_box = (list_box.x / fw, list_box.y / fh,
                        (list_box.x + list_box.width) / fw,
                        (list_box.y + list_box.height) / fh)
        if list_box[2] >= 0.94:     # 贴屏：滑块被切在列表右缘与屏幕边之间
            x0 = max(list_box[2] - 0.05, 0.0)
            x1 = min(list_box[2] + 0.02, 1.0)
        else:
            x0 = max(list_box[2] - 0.05, 0.0)   # 左扩跨骑行区右缘的滑块
            x1 = min(list_box[2] + 0.155, 1.0)
        y0, y1 = int(list_box[1] * fh), int(list_box[3] * fh)
        if y1 - y0 < 40 or x1 - x0 < 0.012:
            return None

        def lum(img):
            return (img[..., 0].astype(int) + 2 * img[..., 1].astype(int)
                    + img[..., 2].astype(int)) // 4

        # 性能（P2）：先裁行区间+检测带再算亮度——全帧 lum 有 150MB+ 内存流量，
        # 裁剪后（带高×带宽 ≈ 500×400）成本降约 95%，结果完全等价
        xa, xb = int(x0 * fw), int(x1 * fw) + 1
        cur, prv = lum(frame[y0:y1, xa:xb]), lum(prev_frame[y0:y1, xa:xb])
        moved = np.abs(cur - prv) > 22
        colmoved = moved.mean(axis=0)
        on = np.nonzero(colmoved > 0.015)[0]
        if not len(on):
            return None
        clusters = []
        start = on[0]
        for p, q in zip(on, on[1:], strict=False):    # 列簇（合并 ≤3px 断口）
            if q - p > 3:
                clusters.append((start, p))
                start = q
        clusters.append((start, on[-1]))
        max_w = int(0.028 * fw)     # 滑块簇宽上限：实测窄簇 32-41px
        min_w = 12                  # 下限：排除面板边线（式神录 0.841-0.843 实测 6px）
        cands = []
        for g0, g1 in clusters:
            seg = colmoved[g0:g1 + 1]
            width = g1 - g0 + 1
            if width > max_w:
                # 宽簇（行文本/装饰差分带）二次剖分：滑块跨骑/贴边时与行文本差分
                # 连通成宽簇（御魂 实测 157px、页面B 128px），滑块列是簇内
                # colmoved 低谷（峰 ≤0.19 vs 文本 0.5-0.9）——分离「弱差分连续段」
                # （≥0.015 且 <峰×0.25，边框过渡带 0.2 级不入段，页面B 实测教训）
                # 为候选；右端纯零区不计入段宽。剖分段在行区内，评分 ×0.7 降权
                # （独立窄簇优先，如地域鬼王装饰带尾部 vs 真滑块）
                low_thr = max(seg.max() * 0.25, 0.015)
                idx = np.nonzero((seg >= 0.015) & (seg < low_thr))[0]
                if not len(idx):
                    continue
                lstart = idx[0]
                for p, q in zip(idx, idx[1:], strict=False):
                    if q - p > 3:
                        cands.append((g0 + lstart, g0 + p, 0.7))
                        lstart = q
                cands.append((g0 + lstart, g0 + idx[-1], 0.7))
                continue
            if seg.max() > 0.35:
                continue    # 行文本/装饰强差分簇（峰 0.5-0.9），滑块簇峰实测 ≤0.19
            cands.append((g0, g1, 1.0))
        best = None
        band_w = max(1.0, float(xb - xa))   # 簇索引均为带内坐标，映射回全屏时加 xa
        for g0, g1, penalty in cands:
            width = g1 - g0 + 1
            if width < min_w or width > max_w:
                continue
            strip_moved = moved[:, g0:g1 + 1]
            mrows = np.nonzero(strip_moved.mean(axis=1) > 0.30)[0]
            if not len(mrows):
                continue
            prof = np.percentile(cur[:, g0:g1 + 1], 75, axis=1)
            vals = prof[mrows]
            cand = mrows[vals >= np.percentile(vals, 85)]   # 差分行中最亮 15% ≈ 滑块现位置
            cy = float((y0 + (cand[0] + cand[-1]) / 2) / fh)
            near = 1.0 - g0 / band_w
            score = (colmoved[g0:g1 + 1].max() * 2 + near * 0.3) * penalty
            if best is None or score > best[0]:
                # float() 收口对齐 _scrollbar_thumb_ratio（np.float64 不可 JSON 序列化）
                best = (score, (float((xa + g0) / fw), float((xa + g1) / fw), cy))
        if best is None:
            return None
        _, (sx0, sx1, cy) = best
        return (sx0, sx1, cy)

    def _drag_thumb_to_list_top(self, list_box, strip, thumb_cy):
        """自适应模式拖滑块：拖到**列表顶缘**（轨道顶恒≈列表顶，无需标定 track），
        拖完由调用方复核「滑块中心 ≤ 列表顶+0.06」。"""
        frame = getattr(self, 'frame', None)
        if not isinstance(frame, np.ndarray):
            return
        fh, fw = frame.shape[:2]
        x = (strip[0] + strip[1]) / 2 * fw
        self.log_info(f"拖动列表滑块回顶（{thumb_cy:.3f} → 列表顶 {list_box[1] + 0.02:.3f}）")
        self._swipe(x, thumb_cy * fh, x, (list_box[1] + 0.02) * fh, 0.6)

    def _drag_scrollbar_thumb_to_top(self, scrollbar, ratio):
        """把滑块拖到轨道顶（一步回顶）：按当前滑块中心比例反推
        绝对坐标，沿 strip 中线拖到轨道顶（含 0.02 余量），拖完由调用方复核比例。
        scrollbar 允许带第 5 元素（模板名，式神录），几何只取前 4 项。"""
        strip_x0, strip_x1, track_y0, track_y1 = scrollbar[:4]
        frame = self.frame
        if not isinstance(frame, np.ndarray):
            return
        fh, fw = frame.shape[:2]
        x = (strip_x0 + strip_x1) / 2 * fw
        y_thumb = (track_y0 + ratio * (track_y1 - track_y0)) * fh
        y_top = (track_y0 + 0.02) * fh
        self.log_info(f"拖动滚动条滑块回顶（比例 {ratio:.2f} → 0）")
        self._swipe(x, y_thumb, x, y_top, 0.6)

    def _scan_rounds(self):
        """全局「翻页上限」配置（默认 15）：列表回顶/翻到底的最大
        滑动手势轮数，钳位 5~30。桩环境无 config 或非法值回落 15。"""
        cfg = getattr(self, 'config', None)
        v = cfg.get("翻页上限") if isinstance(cfg, dict) else None
        try:
            return max(5, min(30, int(v)))
        except (TypeError, ValueError):
            return 15

    def _swipe_list_to_top(self, mid_x, y_near_top, y_near_bottom, scrollbar=None,
                           list_box=None, page_texts=None, stop=None, max_rounds=None):
        """下滑把竖列表滚回顶部（视口向上），返回是否判定为到顶。

        三层 fallback：
        ① scrollbar=(x0,x1,y0,y1) 显式标定几何（式神录等已实测页面）——滑块可读时
        **先拖动滑块到轨道顶一步回顶**（最多 2 次），拖完复核比例 ≤0.25 即到顶；
        ② list_box=(x1,y1,x2,y2) 未标定页面——**自适应定位滑块**（`_detect_scrollbar_thumb`
        两帧差分，无需截图标定）后拖到列表顶一步回顶，拖后复核滑块中心 ≤ 列表顶+0.06
        （轨道顶恒≈列表顶，与各页 track 无关）；最多拖 2 次；
        ③ 拖不动/不可读/定位失败退回逐屏滑动，文本不变判据**连续两轮**无变化才算到顶
        ——单轮无变化可能是滑动未生效，单轮即停会把停在列表中部的面板误判成顶
        。
        stop() 返回 True 时立即结束（如回顶途中扫到目标）。"""
        if max_rounds is None:
            max_rounds = self._scan_rounds()   # 全局「翻页上限」配置
        explicit = False
        if scrollbar is not None:
            # ① 拖动滑块到轨道顶：一步回顶（比逐屏滑动快）；
            # 最多拖 2 次，拖偏/拖不动（滑块未到顶或不可读）退回下面的逐屏滑动验收
            for _ in range(2):
                ratio = self._scrollbar_thumb_ratio(*scrollbar)
                if ratio is None:
                    break
                explicit = True
                if ratio <= self.AT_TOP_RATIO:
                    return True
                self._drag_scrollbar_thumb_to_top(scrollbar, ratio)
                self.sleep(0.9)
                if stop is not None and stop():
                    return True
                ratio2 = self._scrollbar_thumb_ratio(*scrollbar)
                if ratio2 is not None and ratio2 <= self.AT_TOP_RATIO:
                    return True
        if not explicit and list_box is not None:
            # ② 自适应滑块定位：留存滑动前帧 → 一次下滑 → 两帧差分找滑块细条
            # （候选须随滚动位移，静态装饰伪命中被硬性排除）→ 拖到列表顶一步回顶
            # → 复核滑块贴列表顶（拖不动/无候选退回文本判据）
            prev = getattr(self, 'frame', None)
            prev = prev.copy() if isinstance(prev, np.ndarray) else None
            # 慢速受控步进：每滑≈一视口（stop 逐步采样不跳页），滑动位移供差分定位
            self._swipe(mid_x, y_near_top, mid_x, y_near_bottom, 0.8)
            self.sleep(0.9)
            if stop is not None and stop():
                return True
            auto = self._detect_scrollbar_thumb(list_box, prev) if prev is not None else None
            for _ in range(2):
                if auto is None:
                    break
                self._drag_thumb_to_list_top(list_box, auto[0:2], auto[2])
                self.sleep(0.9)
                if stop is not None and stop():
                    return True
                fresh = self._detect_scrollbar_thumb(list_box, prev)
                if fresh is not None and fresh[2] <= list_box[1] + 0.06:
                    return True
                auto = fresh
        seen = page_texts() if page_texts is not None else None
        stale = 0
        for _ in range(max_rounds):
            # 慢速受控步进：每滑≈一视口，stop 逐步采样不跳页（快甩跨多页会漏采样）
            self._swipe(mid_x, y_near_top, mid_x, y_near_bottom, 0.8)
            self.sleep(0.9)
            if stop is not None and stop():
                return True
            if scrollbar is not None:
                ratio = self._scrollbar_thumb_ratio(*scrollbar)
                if ratio is not None:
                    if ratio <= self.AT_TOP_RATIO:
                        return True
                    continue    # 滑块可读且未到顶：继续滑（文本判据仅在滑块不可读时兜底）
            if page_texts is not None:
                now = page_texts()
                if now == seen:
                    stale += 1
                    if stale >= 2:
                        return True
                else:
                    stale = 0
                    seen = now
        return False

    def _swipe_list_to_bottom(self, mid_x, y_near_top, y_near_bottom, scrollbar=None,
                              list_box=None, page_texts=None, stop=None, max_rounds=None):
        """上滑翻到列表底（视口向尾），返回是否判定到底。与 `_swipe_list_to_top` 对称
        的三层 fallback：
        ① scrollbar 标定几何可读 → 滑块比例 ≥0.95 即到底（式神录实测轨道）；
        ② list_box 自适应**钳底证据**：逐轮翻页前后帧差分找滑块——曾命中过（滑块
        存在证据）后某轮 detect None 且**行文本仍在变** → 滑块停在轨道底钳制=到底。
        不受「轨道底≠列表底」影响（式神录 track 底 0.62 vs 列表底 0.90 实测，
        绝对位置贴底判定不可用）；从未命中（无可见滑块面板，如页面B/C）不判滑块
        到底，落 ③；
        ③ 文本 stale-2 兜底：**连续两轮**无变化才算到底——单轮无变化可能是滑动
        未生效，旧单轮即停会在迟滞页提前误判到底漏扫（与回顶问题同构）。
        stop() 每轮手势后检查（如途中扫到目标），命中立即 True。"""
        if max_rounds is None:
            max_rounds = self._scan_rounds()   # 全局「翻页上限」配置
        seen = page_texts() if page_texts is not None else None
        stale = 0
        thumb_seen = False
        prev = getattr(self, 'frame', None)
        prev = prev.copy() if isinstance(prev, np.ndarray) else None
        for _ in range(max_rounds):
            # 手指上滑=视口下移；慢速受控步进：每滑≈一视口，stop 逐步采样不跳页
            self._swipe(mid_x, y_near_bottom, mid_x, y_near_top, 0.8)
            self.sleep(0.9)
            if stop is not None and stop():
                return True
            now = page_texts() if page_texts is not None else None
            if scrollbar is not None:
                ratio = self._scrollbar_thumb_ratio(*scrollbar)
                if ratio is not None:
                    if ratio >= self.AT_BOTTOM_RATIO:
                        return True
                    continue    # 标定可读且未到底：继续翻（文本兜底仅在不可读时）
            cur = getattr(self, 'frame', None)
            if list_box is not None and isinstance(cur, np.ndarray) and prev is not None:
                hit = self._detect_scrollbar_thumb(list_box, prev)
                if hit is not None:
                    thumb_seen = True
                elif thumb_seen and now is not None and now != seen:
                    return True     # 行文本在滚而滑块未动 → 轨道底钳制=到底
                prev = cur.copy()
            if now is not None:
                if now == seen:
                    stale += 1
                    if stale >= 2:
                        return True
                else:
                    stale = 0
                    seen = now
        return False

    def _locate_in_column(self, name, box):
        r"""在竖排单列（分组列）内按名定位：先扫当前视口（精确同名优先，防「分组1」
        误中「分组12」）；未命中先滚回列顶再逐屏下翻——面板/页签会记住上次滚动位置，
        不回顶就扫不到视口上方的分组。画面文字不再变化=到顶/到底。
        匹配带 (?!\d) 负向数字断言：目标在下方屏幕而视口只有「分组10」这类高位编号时，
        子串命中会误点（精确同名优先只救得了同屏场景）——数字后缀排除后
        继续下翻找真正的目标，非数字后缀（如「土」vs「土单」）不受影响。
        box 传归一化 (x1, y1, x2, y2)。返回命中框或 None（到底仍未命中）。"""
        rx = re.compile(re.escape(name) + r'(?!\d)')
        region = self.box_of_screen(*box)
        mid_x = (box[0] + box[2]) / 2
        y_near_top, y_near_bottom = box[1] + 0.06, box[3] - 0.08

        def texts():
            return tuple(b.name for b in (self.ocr(box=region) or []))

        def scan():
            hits = [b for b in (self.ocr(match=rx, box=region) or []) if re.search(rx, b.name)]
            return next((b for b in hits if b.name.strip() == name), hits[0]) if hits else None

        hit = scan()
        if hit is not None:
            self.log_info(f"分组「{name}」当前视口命中")
            return hit
        # 滚回列顶：手指下滑（视口向上）；自适应滑块定位（list_box=box，分组列
        # 未标定几何）拖滑块一步回顶；文本判据连续两轮无变化兜底
        # （单轮无变化可能是滑动未生效「分组多时回不到顶漏扫」）
        self._swipe_list_to_top(mid_x, y_near_top, y_near_bottom,
                                list_box=box, page_texts=texts,
                                stop=lambda: scan() is not None)
        # 逐屏下翻扫描到底（手指上滑=视口向下）：自适应钳底证据 + 文本 stale-2
        # 到底早停（_swipe_list_to_bottom），到底仍无命中返回 None
        self._swipe_list_to_bottom(mid_x, y_near_top, y_near_bottom,
                                   list_box=box, page_texts=texts,
                                   stop=lambda: scan() is not None)
        final = scan()
        if final is not None:
            self.log_info(f"分组「{name}」回顶下翻后命中")
        else:
            self.log_info(f"分组列扫到底未找到「{name}」")
        return final

    def _apply_preset_souls(self, team_name=None):
        """任务开始时在式神录按队伍名应用预设御魂（只套御魂配置，不更换出战式神）。

        team_name=None 读取「队伍名」配置；分组名读「Group Name」配置（可空），
        随队伍名一起在式神录预设列表定位（不跨分组自动搜索）。返回 False 表示填了名
        但应用失败，调用方必须按失败收尾；开关未开启返回 False 是历史口径（现有调用方
        都先判开关再调用），未填名返回 True（空名=明确不换队，按当前御魂战斗，爬塔
        先例）——绝不允许的只是「填了名应用失败还拿错误御魂继续战斗」。
        """
        if not self.config.get("Preset Enable"):
            return False
        name = self._preset_team_name() if team_name is None else str(team_name or "").strip()
        if not name:
            self.log_info("开启了预设换队但未填队伍名，跳过御魂应用，按当前配置战斗")
            return True
        return self._shikigami_apply_souls(name, str(self.config.get("Group Name") or "").strip())

    def _warn_preset_panel_pending(self, page_name):
        """页面级「队伍预设」面板尚未接入时的诚实告警：开启预设但不做任何换队动作。"""
        if self.config.get("Preset Enable"):
            self.log_warning(f"{page_name}页面「队伍预设」面板尚未接入自动选队，本次按当前锁定阵容继续（换队未生效）",
                             notify=True)

    def _preset_tab_apply_souls(self, team_name: str, group_name: str = ""):
        """式神录「预设」页签内按名字找到队伍并应用其御魂配置（需已停留在式神录界面）。
        group_name 非空先在分组列定位该分组（与页面「队伍预设」面板同口径：正则子串
        命中、精确同名优先，列内先扫当前视口、未命中回列顶再逐屏下翻，找不到即失败），
        再只在当前所选分组内翻页搜队伍——不跨分组
        自动搜索（分组由配置显式指定）；group_name 留空在当前分组
        直接找。应用时点队伍卡右侧「应用御魂」图标并点掉最多两次确认弹窗。找不到
        「预设」页签时告警返回 False（不负责退出式神录：由调用方按 SHIKIGAMI_BACK_RECT
        盲点 + 落地复验收尾）。返回是否应用成功；失败时调用方按失败收尾（失败即败口径）。"""
        if not team_name:
            return False
        if not self.wait_click_ocr(match='预设',
                                   box=self.B('Home_Shikigami_Presets'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning('找不到预设页签')
            return False
        self.sleep(1)

        group_name = str(group_name or "").strip()
        if group_name:
            from src.feature_boxes import BOX
            grp = self._locate_in_column(group_name, BOX['Home_Shikigami_Group'])
            if grp is None:
                self.log_warning(f"式神录预设分组列中未找到分组「{group_name}」")
                return False
            self.click_box(grp, after_sleep=0.8)
            self.log_info(f"已定位预设分组「{group_name}」")

        # 卡片名列 (0.43, 0.16, 0.69, 0.90)：避开顶栏「队伍预设」、左侧等级「60」、右端三图标(x>=0.697)及底端「新建预设队伍」
        # 两个名字框各司其职：OCR 一律用框架 Box 对象——ok 的
        # ocr(box=) 只认 Box（box.y 访问），传 BOX tuple 会 'tuple' object has no
        # attribute 'y' 崩任务；自适应滑块带（list_box）才用 BOX 归一化 tuple
        from src.feature_boxes import BOX
        name_box = self.B('Home_Shikigami_Group_Name')
        name_list_box = BOX['Home_Shikigami_Group_Name']
        # 精确匹配队名（兼容偶发前置序号），防止「葛叶土」误命中「葛叶土单」
        rx = re.compile(rf'^(?:\d+\s*)?{re.escape(team_name)}$')

        def page_names():
            return tuple(b.name for b in (self.ocr(box=name_box) or []))

        def search_current_view():
            # 下滑回到列表顶部：标定滚动条验收（实测 strip/track）拖滑块
            # 一步回顶；标定读不出时自适应定位（list_box=name_box）兜底，再退回
            # 文本不变判据（连续两轮）；预算为全局「翻页上限」防「预设特别多回不到顶漏扫」
            self._swipe_list_to_top(
                0.59, 0.30, 0.74, scrollbar=self.SHIKIGAMI_PRESET_SCROLLBAR,
                list_box=name_list_box, page_texts=page_names,
                stop=lambda: next(((b) for b in (self.ocr(box=name_box) or [])
                                   if rx.search(b.name.strip())), None) is not None)
            last = None
            stale = 0
            rounds = self._scan_rounds()
            ratio = None   # 上一轮翻页后的滑块比例（本轮开头先消费它判到界）

            def find_in(boxes):
                return next((b for b in boxes if rx.search(b.name.strip())), None)

            def flip_once():
                # 慢速受控翻页：拖动阶段列表跟手 1:1、抬手速度≈0 不触发惯性连翻
                # ——快速甩动一次跨多页时中间页从未被采样，目标恰落在页隙即漏扫
                self._swipe(0.59, 0.68, 0.59, 0.34, 1.0)
                self.sleep(random.uniform(1.0, 1.4))

            for page in range(rounds):
                boxes = self.ocr(box=name_box) or []
                hit = find_in(boxes)
                if hit is not None:
                    return hit
                names = [b.name for b in boxes]
                if names == last:
                    # 单轮无变化先补滑一次（长滑动可能被列表迟滞吞掉），补滑后仍无
                    # 变化才计 stale；连续两轮无变化即判到底（两次滚动无变化=真到底，
                    # 与回顶/到底 helper 同阈值）；有标定滑块比例兜底（真到底
                    # ratio≥0.95 会先触发），stale 只是滑块不可读时的保守文本判据
                    self._swipe(0.59, 0.70, 0.59, 0.32, 1.0)
                    self.sleep(random.uniform(1.2, 1.6))
                    boxes = self.ocr(box=name_box) or []
                    hit = find_in(boxes)
                    if hit is not None:
                        return hit
                    names = [b.name for b in boxes]
                    if names != last:
                        stale = 0
                        last = names
                        continue
                    stale += 1
                    self.log_info(f"预设列表第 {page + 1} 轮无变化（stale {stale}/2）")
                    if stale >= 2:
                        self.log_info(f"预设列表连续 {stale} 轮无变化，判定到底（共翻 {page + 1} 轮）")
                        return None
                else:
                    stale = 0
                    last = names
                if ratio is not None and ratio >= self.AT_BOTTOM_RATIO:
                    # 上一轮翻页后滑块已在界内：补滑一轮交叉验证是否真到底——
                    # 比例误报时提前停会把后半列表漏扫
                    self.log_info(f"上一轮翻页后滑块到界（比例 {ratio:.2f}），补滑验证是否真到底")
                    flip_once()
                    boxes = self.ocr(box=name_box) or []
                    hit = find_in(boxes)
                    if hit is not None:
                        return hit
                    names = [b.name for b in boxes]
                    if names == last:
                        self.log_info(f"滑块到界且补滑后文本无变化，判定到底（共翻 {page + 1} 轮，"
                                      f"末页读到：{'、'.join(names) if names else '无文本'}）")
                        return None
                    self.log_info("滑块读数误报（补滑后文本仍变化），继续翻页")
                    last = names
                    stale = 0
                    ratio = None   # 已消费；顺势走本轮常规翻页并重读比例（不 continue）
                # 上滑向后翻页，等待列表停稳；翻完再读滑块——日志反映本轮翻页后的位置
                # （旧实现翻页前读：日志里的比例其实是上一轮留下的状态，误导排查）
                flip_once()
                ratio = self._scrollbar_thumb_ratio(*self.SHIKIGAMI_PRESET_SCROLLBAR)
                ratio_txt = f"{ratio:.2f}" if ratio is not None else "不可读"
                self.log_info(f"预设列表第 {page + 1} 轮翻页后（滑块比例 {ratio_txt}）")
            self.log_info(f"预设列表翻满 {rounds} 轮未找到目标"
                          f"（末页读到：{'、'.join(last) if last else '无文本'}）")
            return None

        target = search_current_view()
        found = target is not None
        if found:
            h = self.frame.shape[0]
            # 点击队伍卡片右侧的「应用御魂」图标（三图标 ⇅/☰/御魂↘ 最右一个 x=0.762~0.788，中心 0.775）
            self.click_relative(0.775, (target.y + target.height / 2) / h)
            self.sleep(0.5)
            for i in range(2):  # 确认弹窗可能连续弹出两次（「即将更换…的预设御魂」取消/确定，确定框在 0.48~0.68, 0.54~0.70）
                if not self.wait_click_ocr(match=re.compile('^确定$'),
                                           box=self.box_of_screen(0.48, 0.54, 0.68, 0.70),
                                           time_out=2 if i == 0 else 1,
                                           raise_if_not_found=False, after_sleep=0.6):
                    break
            self.log_info(f"已在式神录应用预设队伍「{team_name}」的御魂")
        else:
            self.log_warning(f"式神录预设列表中未找到名为「{team_name}」的队伍")
        return found

    def _shikigami_apply_souls(self, team_name: str, group_name: str = ""):
        """式神录→预设：在预设列表中按名字找到队伍并应用其御魂配置，完成后回主页。
        入口走主页底栏式神录；group_name 可选先定位分组（口径见 _preset_tab_apply_souls，
        与场景内嵌式神录入口共用）。"""
        if not team_name:
            return False
        if self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                   box=self.B('bottom'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("进入式神录")
        elif not self.ocr_and_click(['式神'], 1, box=self.B('Home_Shikigami_Chronicles')):
            self.log_warning('找不到式神录入口')
            return False

        found = self._preset_tab_apply_souls(team_name, group_name)
        # 式神录左上是灯笼罩式返回箭头：离线复测 Back 模板在此页可命中 0.937（模板裁片
        # 本身即灯笼罩式——审计复测更正旧「全 MISS」结论；准备页才是真 MISS），
        # 实机 Back_Home 能否穿透式神录待验（NEEDS LIVE）。返回链维持盲点箭头 + 主页
        # 特征复验 + 补点 + in_home_and_back 兜底：盲点与模板命中同一区域，两态都安全
        if found:
            self.log_info('御魂应用完成，返回主页')
        else:
            self.log_warning('预设应用未成功（页签/分组/队伍未找到），返回主页收尾')
        for _ in range(2):
            self.click_rect_random(self.SHIKIGAMI_BACK_RECT, after_sleep=1)
            if self._home_visible(time_out=3):
                break
            self.log_info('返回后未见主页，补点返回一次')
        self.in_home_and_back()
        return found

    def _grind_rest(self, what="连续作战"):
        """战斗间隙的时间制短休：Humanize 到期时原地休息 20~60 秒。
        多人会话由 humanize_due 拦截不休息；临近收尾时跳过休息并提示一次。"""
        if self._endgame_near():
            if not self._rest_skip_logged:
                self._rest_skip_logged = True
                self.log_info("临近收尾（剩余时间或次数不多），跳过休息")
            return
        if not self.humanize_due():
            return
        rest = random.uniform(20.0, 60.0)
        self.log_info(f"{what}有一会儿了，原地休息 {rest:.0f} 秒")
        self.sleep(rest)
        self.humanize_done()

    def Lock_team(self, confirm_box: tuple, lock: bool = True, confirm: float = 0):
        """切换战斗准备界面的阵容锁：锁定=点挑战直接开打；解锁=出现准备界面（可换预设）。
        所有调用方只在需要改变当前状态时传入 lock，识别不到图标时按原状继续。
        confirm>0：点击后等锁图标真翻到目标态再返回，超时未翻转补点（防截图滞后把
        同一次锁定连点两次翻转回去——爬塔实测定位）；0=旧语义点了即返回。"""
        LOCK_NAMES = ["Soul_Lock", "Lock", "Areaboss_Lock", "RealmRaid_Lock","Secret_Lock","Challenge_Lock"]
        NOT_LOCK_NAMES = ["Soul_Not_Lock", "Not_Lock", "Areaboss_Not_Lock", "RealmRaid_Not_Lock","Secret_Not_Lock","Challenge_Not_Lock"]
        box = self.box_of_screen(*confirm_box)
        for _attempt in range(3):
            if res := self.find_one(LOCK_NAMES, threshold=0.8, box=box):
                if lock:
                    self.log_info("检测到阵容已锁定")
                    return True
                self.click(res)
                self.log_info("已解锁阵容")
                return False
            if res := self.find_one(NOT_LOCK_NAMES, threshold=0.8, box=box):
                if not lock:
                    self.log_info("保持解锁阵容")
                    return False
                self.click(res)
                self.log_info("已锁定阵容")
                if confirm <= 0:
                    return True
                if self.wait_until(lambda: self.find_one(LOCK_NAMES, threshold=0.8, box=box),
                                   time_out=confirm, settle_time=0, raise_if_not_found=False):
                    return True
                self.log_warning("点了阵容锁但没翻到已锁态，再试一次")
                continue
            self.log_warning("无法识别阵容锁定状态")
            return False
        return False

    def _resolve_preset(self):
        """解析当前预设配置，返回 ('name', 队伍名) 或 None（未填 Team Name）。"""
        name = str(self.config.get("Team Name") or "").strip()
        return ('name', name) if name else None

    # ---- 通用准备页（全游戏同版式，219/220 普通秘闻准备页实测）----
    # 锁定=不出现准备页直进战斗（自动准备），解锁=出现准备页可换预设——Lock_team 文档口径。
    # 准备页右下鼓形「准备」conf 0.999 @(0.918,0.815)；左下「预设」conf 1.0 @(0.047,0.947)
    # 常显（实测面板开启时仍可读出），点开=标准队伍预设面板（分组列 x≈0.078、队伍名
    # x≈0.218-0.239、「出战」conf 1.0 @(0.332,0.925)），点出战无任何提示直接关闭——面板
    # 开/合一律以「出战」出现/消失为判据，不以入口可见性判断；此面板只换式神不换御魂
    # （御魂走式神录 A 类），左下「加成」相邻但被名称框排除
    PREP_READY_BOX = (0.84, 0.75, 1.0, 0.88)
    PREP_PANEL_ENTRY_BOX = (0.015, 0.90, 0.085, 1.0)
    PREP_PANEL_ENTRY_POINT = (0.047, 0.95)
    PREP_PANEL_GROUP_BOX = (0.02, 0.26, 0.135, 0.90)
    PREP_PANEL_NAME_BOX = (0.20, 0.30, 0.31, 0.88)
    PREP_PANEL_GO_BOX = (0.27, 0.88, 0.40, 0.97)
    # 战斗准备页左下面板列表滑块标定（单人准备页与妖气组队准备页同版式；track=滑块
    # 中心行程，由旧几何 track(0.36,0.85) 顶部态读 0.055/底部态读 0.946 反推）。
    # track_y0=0.387 避开面板顶缘装饰亮段（0.30-0.31 亮段会抢「最上连续亮段」致全帧
    # 误读 0.01）。只接回顶判定，不接到底：深处态未必真底（贴底界会早停漏扫），
    # 到底走自适应钳底证据+stale
    PREP_PANEL_SCROLLBAR = (0.534, 0.560, 0.3868, 0.8237)
    # 返回箭头盲点区：式神录（37/38/218 灯笼罩式，亮区 x0.021-0.064/y0.021-0.104）与
    # 准备页（219 圆钩式，~(0.035,0.045)）左上箭头无独立模板特征，返回走盲点 + 落地复验。
    # 离线复测更正（审计 C）：仓库 Back 模板裁片本身是灯笼罩式，对式神录三帧 HIT 0.937、
    # 仅准备页真 MISS（0.544）；实机 Back_Home 能否穿透式神录待验（NEEDS LIVE）——盲点
    # 链保留为统一口径（同区域点击 + 复验，两态都安全），收尾前先把现场带出的原则不变
    SHIKIGAMI_BACK_RECT = (0.022, 0.028, 0.060, 0.095)
    PREP_BACK_RECT = (0.015, 0.025, 0.055, 0.075)
    # 副本/战斗内左上退出按钮（↩ 圆钮，实机同位两处：契灵结契战斗内与阴界之门副本内，
    # 图标可见圈 x0.008-0.047/y0.011-0.083 中心 ≈(0.027,0.047)）：点击弹「确定/取消」
    # 确认弹窗（全游戏确认弹窗同版式，OK 位通用 POPUP_OK_BOX；语义=放弃本次挑战，
    # 与 PREP_BACK_RECT 的「页面返回无弹窗」是两种职责，不共用）
    BATTLE_EXIT_RECT = (0.014, 0.020, 0.046, 0.078)
    # 全游戏确认弹窗同版式「确定」钮通用位（实测跨场景恒 @(0.588,0.608)）：狭间开启/零奖励、
    # 阴界之门轮数确认与 _exit_via_topleft_confirm 缺省框共用。基类单源声明，子类不再各自
    # 重复定义（曾导致漏声明的子类走缺省框时 AttributeError 的隐患）
    POPUP_OK_BOX = (0.52, 0.55, 0.66, 0.66)

    def _exit_via_topleft_confirm(self, confirm_box=None):
        """点左上退出按钮 → 确认弹窗点「确定/确认」（单源：契灵 _exit_no_plate 与
        阴界之门目标轮收工共用）。返回是否点到确认（False=弹窗没出现，调用方按
        页面状态兜底）；confirm_box 缺省用 POPUP_OK_BOX（同版式弹窗通用位）。"""
        self.click_rect_random(self.BATTLE_EXIT_RECT, after_sleep=1)
        return bool(self.wait_click_ocr(match=re.compile('确认|确定'),
                                        box=self.box_of_screen(*(confirm_box or self.POPUP_OK_BOX)),
                                        raise_if_not_found=False, time_out=3, after_sleep=1))

    def click_entry_confirm(self, click, entered, window=2.0, attempts=2,
                            poll_range=(0.3, 0.4), signal='appear', gone_rounds=2,
                            pre_check=True):
        """入口点击通用确认口径（困28点怪 _explore_battle_once 同款，单源：悬赏封印
        入口/阴界之门地图横幅/探索灯笼/探索点怪与 Boss 入口共用）。多轮确认按信号
        方向拆分：
        - signal='appear'（正向，默认）：entered()=目标页标题/锚点出现，**识别到
          一轮即成功**——锚点出现本身就是强证据；
        - signal='gone'（反向）：entered()=入口按钮消失，**连续 gone_rounds 轮
          （默认 2）都不再出现才算进入**——防转场单帧闪烁把「还在」误判成「已进」。
        click() 执行一次入口点击（含模板等待）；先探一次 settled（已在目标页零点击
        直通；pre_check=False 跳过——目标按钮已知在场时省 0.6s/次）；确认窗 window
        秒内以 poll_range 随机间隔轮询；窗耗尽=点击疑似被吞 → 补点（共 attempts 次
        点击）。返回最终是否确认进入。"""
        rounds = 1 if signal == 'appear' else gone_rounds

        def settled():
            for i in range(rounds):
                if not entered():
                    return False
                if i < rounds - 1:
                    self.sleep(random.uniform(*poll_range))
            return True

        if pre_check and settled():
            return True
        for attempt in range(1, attempts + 1):
            click()
            deadline = time.time() + window
            streak = 0
            while time.time() < deadline:
                streak = streak + 1 if entered() else 0
                if streak >= rounds:
                    return True
                self.sleep(random.uniform(*poll_range))
            if attempt < attempts:
                self.log_info("入口首点未生效，补点一次")
        return settled()

    def prep_panel_swap(self, team_name, group_name=""):
        """准备页左下「预设」面板按队伍名换出战式神（点出战无提示直接关闭；只换式神
        不换御魂，御魂走式神录 A 类）。复用 switch_team_by_page_panel（与突破/狩猎战
        等同一套面板机器，名字子串匹配兼容编号前缀如「5魂土」）；可选 group_name 先
        定位分组再找队伍，留空在当前分组直接找。失败即败由调用方收尾。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self.PREP_PANEL_ENTRY_BOX, entry_point=self.PREP_PANEL_ENTRY_POINT,
            group_box=self.PREP_PANEL_GROUP_BOX, name_box=self.PREP_PANEL_NAME_BOX,
            go_box=self.PREP_PANEL_GO_BOX, entry_text="预设",
            scrollbar=self.PREP_PANEL_SCROLLBAR)

    def prep_enter_battle(self):
        """准备页点右下「准备」开战：以「准备」消失为进战判据，未生效补点（最多 3 次；
        「已准备」态不匹配 ^准备$，同样按已进战收口）。
        首击前先落定 0.8 秒再识别：实跑日志「点了准备未进战斗」高频——刚进准备页
        （挑战/进入战斗转场，按钮还在入场动画中位置未稳）或预设面板刚关闭（遮罩盖到
        y>=0.26，准备钮在遮罩区内，淡出略滞后于「出战」消失判据）时，检测即点容易点空；
        点空一次要烧满 2 秒消失等待才补点，落定半秒多换首击即中是净赚。补点轮页面已稳
        不再等待。消失等待 2 秒：真点上时按钮随进战转场快速消失，2 秒足够；慢机转场超
        2 秒误判为未点上时，补点轮扫不到「准备」会返回 False，调用方的转场探针按已进战
        接管，不会弃场。"""
        for _try in range(3):
            if _try == 0:
                self.sleep(0.8)
            ready = self.wait_ocr(match=re.compile('^准备$'),
                                  box=self.box_of_screen(*self.PREP_READY_BOX),
                                  raise_if_not_found=False, time_out=6)
            if not ready:
                return False
            self.click_box(ready[0], after_sleep=1)
            if self.wait_until(lambda: not self.ocr(match=re.compile('^准备$'),
                                                    box=self.box_of_screen(*self.PREP_READY_BOX)),
                               time_out=2, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.2)):
                return True
            self.log_info("点了「准备」未进战斗，补点一次")
        return False

    # 「点击屏幕继续」追加屏的判据与动作区已上收 BaseOmjTask 单源（登录/场景门与
    # Back_Home 循环同样消费），本类经继承取用。

    def _dismiss_continue_screens(self, max_rounds=3, probe_time_out=0.0,
                                  after_sleep=0.5, what="奖励弹窗",
                                  tip=None, tip_box=None, click_rect=None):
        """以「点击屏幕继续」tip 为门逐屏点掉结算追加弹窗（Bondling 奖励碗/突破三连胜
        聚宝盆等同位第二屏，无按钮、点任意处关闭）。

        probe_time_out=0 单帧探测（调用方刚确认过 tip 状态）；>0 首轮等 tip 渲染——
        结算点掉到弹窗渲染之间有空白期，tip_gone 可能抢跑（空窗竞态），耐性探测封洞。
        返回 False 表示耗尽且 tip 仍在（已 log_warning + snapshot 留证）。"""
        tip = tip or self.CONTINUE_TIP_RE
        box = self.box_of_screen(*(tip_box or self.CONTINUE_TIP_BOX))
        rect = click_rect or self.CONTINUE_TAP_RECT
        for i in range(max_rounds):
            if probe_time_out > 0 and i == 0:
                hit = self.wait_ocr(match=tip, box=box, raise_if_not_found=False,
                                    time_out=probe_time_out)
            else:
                hit = self.ocr(match=tip, box=box)
            if not hit:
                return True
            self.log_info(f"{what}待关，第 {i + 1}/{max_rounds} 次补点")
            self.click_rect_random(rect, after_sleep=after_sleep)
        if self.ocr(match=tip, box=box):   # 耗尽再复核一帧，防渲染延迟误报
            self.log_warning(f"{what}连续 {max_rounds} 轮未点掉，tip 仍在", notify=True)
            self.snapshot(f"{what}-未关")
            return False
        return True

    def Find_finish(self, battle_time):
        """等待战斗结束并处理结算画面。

        Returns:
            1  战斗成功
            2  战斗失败
            3  超时
        """
        if self._stamina_recent():
            # 挑战点击刚被体力弹窗挡下（门禁已关弹窗）：战斗根本没开始，不空等单场
            # 超时（先触发场景的实际落点在战斗等待内，循环头检查要等本轮结束才轮到），
            # 按超时语义快速返回交调用方收场——调用方两个落点都通：res==3 分支按
            # 标记干净收工（如爬塔），或循环头守卫下一轮接住（如超鬼王）
            self.log_warning("体力不足拦截：本轮挑战未生效，跳过结算等待")
            return 3
        result = 1
        tip = re.compile("点击|屏幕|继续")   # 模糊匹配仅作「提示存在性」判据；
        tip_box = self.box_of_screen(*self.CONTINUE_TIP_BOX)

        def tip_gone():
            """等待结算面板的「点击屏幕继续」提示消失，连续稳定不可见即返回真值。"""
            return self.wait_until(lambda: not self.ocr(match=tip, box=tip_box),
                                   time_out=1, settle_time=0.1, raise_if_not_found=False)

        def finish():
            if self.wait_ocr(match=tip, box=tip_box, raise_if_not_found=False, time_out=3):
                # 命中即点易落在转场动画中被吞（点空 → 触发「可能有第二屏」补点），多等一拍
                self.sleep(0.65)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.68, 0.1, 0.97, 0.19))
                else:
                    self.click_rect_random((0.49, 0.89, 0.97, 0.96))
                if tip_gone():
                    self.log_info("已点击结算继续提示")
                    return True
                # 补点只走底部：提示仍在多半是透明背景的第二屏（如突破三连胜奖励
                # 弹窗）——右上区会露出宿主页的红 X 关闭钮，点中即退页
                self.log_info("结算提示仍在（可能有奖励弹窗等第二屏），补点一次")
                self.sleep(0.5)
                self.click_rect_random((0.49, 0.89, 0.97, 0.96))
                return True
            if self.wait_feature('Battle_Finish', threshold=0.9,
                                        box=self.B('Battle_Finish'),
                                        raise_if_not_found=False, time_out=6):
                self.sleep(0.5)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.06, 0.3, 0.17, 0.66))
                else:
                    self.click_rect_random((0.87, 0.31, 0.96, 0.62))

                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                          box=self.B('Battle_Finish')):
                    self.click(res1, after_sleep=0.1)
                    self.click(res1, after_sleep=0.1)
                    self.click(res1, after_sleep=0.1)
                    self.log_info("首次未点中结算画面，补点完成")
                    return True
                else:
                    self.log_info("已点击结算画面")
                    return True
            return False

        rounds = 0  # 轮计数：「通关|时间」OCR 兜底隔轮扫——单次 ~72ms 是轮询主成本（模板毫秒级每轮全扫不节流）

        def check():
            nonlocal result, rounds
            rounds += 1
            # 每轮单帧扫描全部结算标志，未命中时由外层 post_action 间隔 0.2 秒轮询
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('Battle_Success')):
                self.sleep(0.2)
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                if res1 := self.find_one('Battle_Success', threshold=0.9,
                                                          box=self.B('Battle_Success')):
                    self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                    self.sleep(0.5)
                    self.log_info("首次未点中胜利横幅，补点一次")
                else:
                    self.log_info("已点击胜利横幅")
                if finish():
                    return True
                else:
                    return False
            if res := self.find_one('Battle_Finish', threshold=0.7,
                                        box=self.B('Battle_Finish')):
                self.click_rect_random(res)
                self.sleep(1)
                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                          box=self.B('Battle_Finish')):
                    self.click_rect_random(res1)
                    self.log_info("首次未点中结算画面，补点一次")
                    self.sleep(1)
                    return True
                else:
                    self.log_info("已点击结算画面")
                    return True
            # 结算常驻文字（ '通关时间00:23' center (0.172,0.765)，旧框 y0=0.77 拦腰切断），单帧识别；
            # 奇数轮才扫（结算页停留数秒，最坏 +0.2s 识别延迟），战斗常态整场不存在结算画面，省一半 OCR 推理
            if rounds % 2 and self.ocr(match=re.compile("通关|时间"), box=self.box_of_screen(0.04, 0.71, 0.30, 0.92)):
                self.sleep(1)
                self.click_rect_random((0.36, 0.07, 0.61, 0.18))
                self.log_info("检测到通关结算")
                return True
            if res := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                self.click_rect_random(res)
                self.sleep(0.5)
                if res1 := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                    self.click_rect_random(res1)
                    self.log_info("首次未点中战斗失败画面，补点一次")
                    self.sleep(1)
                    result = 2
                    return True
                else:
                    self.log_info("已点击战斗失败画面")
                    result = 2
                    return True
            return False

        # 未命中时通过 post_action 间隔 0.2 秒轮询，使用 self.sleep 确保停止按钮随时生效
        if self.wait_until(check, time_out=battle_time, settle_time=0, raise_if_not_found=False,
                           post_action=lambda: self.sleep(0.2)):
            self._bump('win' if result == 1 else 'lose')  # 统计胜负（1=胜，2=负）
            return result

        self.log_warning("战斗结束超时")
        self.snapshot('战斗结束超时')
        self._bump('timeout_fight')
        return 3

    def _buff_state(self, match):
        """根据加成行内「剩余时间牌」颜色判断开关状态（黄牌=已开启，红牌=未开启）。
        返回 (state, 黄牌比例, 红牌比例, rel_y_top, rel_y_bot)；state 为 True/False，
        两种颜色占比均过低时返回 None，避免动画未完成或遮挡时误操作。"""
        h = self.frame.shape[0]
        rel_y_top = match.y / h
        rel_y_bot = (match.y + match.height) / h
        pill_box = self.box_of_screen(0.575, max(rel_y_top - 0.008, 0.0),
                                      0.70, min(rel_y_bot + 0.008, 1.0))
        red_ratio = self.calculate_color_percentage(
            {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
        yellow_ratio = self.calculate_color_percentage(
            {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
        if yellow_ratio >= 0.10 and yellow_ratio >= red_ratio:
            state = True
        elif red_ratio < 0.10 and yellow_ratio < 0.10:
            state = None
        else:
            state = False
        return state, yellow_ratio, red_ratio, rel_y_top, rel_y_bot

    def _open_buff_logged(self):
        """开配置加成并记日志（四个字的日志口径与既有调用点一致），返回 open_buff 结果。"""
        ok = self.open_buff(self.config.get("Buff Enable", []))
        self.log_info("open buff" if ok else "not open buff")
        return ok

    def open_buff(self, selected, close=False):
        """按 selected 中的加成名称开启或关闭对应加成，操作后收起面板。
        面板入口由 HomeBuffMixin 提供（buff 主页化：庭院「加成」灯笼）。
        未配置加成或未识别到文字时返回 True；打不开面板时返回 False；
        开/关动作均以时间牌颜色复核，任一项复核不生效返回 False（调用方据此
        重试或保持「加成可能仍开着」的记账，绝不静默假成功）。"""
        if not selected:
            return True
        results = self._open_buff_panel(selected)
        if results is None:
            return False
        if not results:
            return True

        all_done = True
        for name in selected:
            match = next((r for r in results if name in r.name), None)
            if match is None:
                self.log_warning(f"屏幕上未找到加成文字: {name}")
                all_done = False
                continue

            is_on, yellow_ratio, red_ratio, rel_y_top, rel_y_bot = self._buff_state(match)
            pill_box = self.box_of_screen(0.575, max(rel_y_top - 0.008, 0.0),
                                          0.70, min(rel_y_bot + 0.008, 1.0))
            self.log_info(f"{name} 时间牌颜色: 黄牌比例={yellow_ratio:.2f} 红牌比例={red_ratio:.2f}")
            is_on = is_on is True

            if is_on:
                if close:
                    # 关闭后轮询复核红牌恢复（点空时加成会整夜残留）：0.3s 采样、
                    # 最多 ~2.3s——固定 0.5s 单次复测在关闭动画偏慢时会过早判失败，
                    # 重试的第二次点击会把刚关掉的加成再打开（双击翻转）
                    for attempt in range(2):
                        self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=0.5)
                        confirmed = False
                        for _ in range(6):
                            if self.calculate_color_percentage(
                                    {"b": (0, 70), "g": (0, 75), "r": (140, 245)},
                                    box=pill_box) >= 0.10:
                                confirmed = True
                                break
                            self.sleep(0.3)
                        if confirmed:
                            self.log_info(f"{name} 加成已关闭")
                            break
                        if attempt == 0:
                            self.log_info(f"{name} 点击后未检测到关闭，重试一次")
                    else:
                        self.log_warning(f"{name} 关闭复核未生效（时间牌仍为开启色）")
                        self.snapshot('加成关闭复核失败')
                        all_done = False
                else:
                    self.log_info(f"{name} 加成已开启")
                continue
            if yellow_ratio < 0.10 and red_ratio < 0.10:
                self.log_warning(f"{name} 时间牌颜色无法识别，跳过以免误操作")
                all_done = False
                continue
            if close:
                # 关闭模式只处理已开启项，避免误开启未激活加成
                self.log_info(f"{name} 加成本就未开启，无需关闭")
                continue

            # 未开启时点击右侧开关并轮询复核黄牌亮起（0.3s 采样、最多 ~2.4s）：
            # 命中即刻收工，不再固定睡 1.0-1.6s；二次点击只发生在完整轮询窗仍无
            # 黄牌之后，避免把刚开启的加成又点关（双击翻转，与关闭侧同源）
            for attempt in range(2):
                self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=0.6)
                confirmed = False
                for _ in range(6):
                    yellow_after = self.calculate_color_percentage(
                        {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
                    red_after = self.calculate_color_percentage(
                        {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
                    if yellow_after >= 0.10 and yellow_after >= red_after:
                        confirmed = True
                        break
                    self.sleep(0.3)
                if confirmed:
                    self.log_info(f"{name} 加成已开启")
                    # 确认开启后置位，确保收尾阶段不会跳过关闭加成
                    self._buffs_may_be_on = True
                    break
                if attempt == 0:
                    self.log_info(f"{name} 点击后未检测到开启，重试一次")
            else:
                self.log_warning(f"{name} 开启复核失败（两次点击后仍非开启色）")
                self.snapshot('加成开启复核失败')
                all_done = False
        self._close_buff_panel(selected)
        return all_done

    def _map_back_home(self):
        """处于探索大地图时点击左上角返回按钮直达庭院，返回是否已回到主页；不在大地图返回 False。"""
        try:
            if not self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"],
                                     threshold=0.75, box=self.B('bottom')):
                return False
            if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('探索大地图点击返回直达庭院')
                return self.In_Home()
        except TaskDisabledException:
            # 停止异常必须上抛，避免任务执行器漏发停止状态
            raise
        except Exception:
            return False
        return False

    def _close_buff_steps(self, selected):
        """在主页（庭院）通过「加成」灯笼关闭 selected 中已开启的加成（buff 主页化：
        开与关都只在主页操作，不再绕路探索大地图），返回是否成功完成关闭。"""
        ok = bool(self.open_buff(selected, True))
        if ok:
            self.log_info("任务结束，加成已全部关闭")
        else:
            self.log_warning("关闭加成未完成（庭院找不到「加成」入口）")
        return ok

    def _ensure_home_for_buff(self):
        """关加成前确保位于主页：先轻量检测主页是否可见，不可见再执行 Back_Home。"""
        if not self._home_visible():
            self.Back_Home()

    def close_buff_after_task(self):
        """任务结束统一关闭配置中已开启的加成并返回主页（buff 主页化：先确保在主页，
        直接点庭院「加成」灯笼关闭，不再绕路探索大地图）；未配置 Buff Enable 时跳过。
        通过 _buffs_may_be_on 去重，仅在确认关闭或停止异常穿透时置 False，失败则留待外层兜底重试。
        已检测被挤下线时直接跳过，避免在失效窗口上误操作。"""
        selected = self.config.get("Buff Enable", [])
        if not selected:
            return
        if getattr(BaseOmjTask, '_kicked_offline', False):
            # 须在 _buffs_may_be_on 守卫前检查，避免在失效窗口上执行回主页
            self.log_info("已检测到被挤下线，跳过关加成收尾")
            return
        if not self._buffs_may_be_on:
            if not self._map_back_home():
                self._back_home_after_task()
            return
        self.log_info("关闭加成")
        closed = False
        try:
            self._ensure_home_for_buff()
            closed = self._close_buff_steps(selected) is not False
        except TaskDisabledException:
            # 停止异常仅抛一次：先置 False 防外层重跑，补关加成并回主页后原样上抛
            self._buffs_may_be_on = False
            self.log_info("关加成收尾被停止打断，补试一遍后停止")
            try:
                self._ensure_home_for_buff()
                self._close_buff_steps(selected)
            except Exception:
                pass
            try:
                if not self._map_back_home():
                    self._back_home_after_task()
            except Exception:
                pass
            raise
        except Exception as e:
            self.log_info(f"关加成收尾被打断（{type(e).__name__}），补试一次")
            # 收尾期新检出被挤下线直接上抛，不继续重试
            if getattr(BaseOmjTask, '_kicked_offline', False):
                raise
            try:
                self._ensure_home_for_buff()
                closed = self._close_buff_steps(selected) is not False
            except Exception:
                pass
        if closed:
            self._buffs_may_be_on = False
        # 极少数收尾路径若已在大地图（如异常中断残留），点返回直达庭院；通常已在主页，走通用兜底
        if not self._map_back_home():
            self._back_home_after_task()

    def change_auto(self):
        """切自动战斗（绿标配置 self.GreenNum 非 0 时顺带标记集火目标）。

        每轮先做毫秒级胜利探针，再用单帧 OCR（不阻塞）判底栏 自动/手动——战斗在
        检测窗内被打完（自动已开+速通队）时，胜利横幅会顶掉底栏，阻塞式轮询会
        白烧满超时窗才轮到 Find_finish。横幅常驻直到被点击，探针每轮（~0.4s）
        必能接住，见到即提前收工交 Find_finish 接管结算（对全部共用任务语义
        正确：胜利=本场已按自动打完，切自动已无意义）。"""
        bottom_box = self.box_of_screen(0.02, 0.85, 0.99, 1.0)

        def check():
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('Battle_Success')):
                self.log_info("战斗已胜利，跳过自动检测")
                return True
            if self.ocr(match=re.compile('妖术|普攻|自动'), box=bottom_box):
                self.log_info("当前已为自动战斗")
                self.sleep(0.3)
                if self.GreenNum != 0:
                    self.click_rect_random(self.green_rects[self.GreenNum], after_sleep=1)
                    return True
                return True
            elif res := self.ocr(match=re.compile('手动'),
                                  box=self.box_of_screen(0.02, 0.88, 0.08, 0.96)):
                self.click(res[0])
                self.sleep(0.6)   # 留足翻转渲染时间，减少下一轮验证窗内的冗余补点
                self.log_info("切换为自动战斗")
                if self.GreenNum != 0:
                    self.click_rect_random(self.green_rects[self.GreenNum], after_sleep=1)
                return False
            return False
        if self.wait_until(check, time_out=5, settle_time=0, raise_if_not_found=False,
                           post_action=lambda: self.sleep(0.2)):
            return True

    def click_green(self):
        """标记绿标（协战集火目标）；未配置（self.GreenNum=0）静默跳过。"""
        if self.GreenNum == 0:
            return False  # 未配置绿标（0=不绿标），静默跳过，不打「准备标记绿标」日志
        self.log_info("准备标记绿标")
        if self.wait_ocr(
                match=re.compile('妖术|普攻|自动'),
                box=self.box_of_screen(0.02, 0.85, 0.99, 1.0),
                time_out=8
        ):
            self.sleep(0.3)
            rect = self.green_rects[self.GreenNum]
            self.log_info(f"点击绿标 {rect}")
            self.click_rect_random(rect, after_sleep=1)
            return True
        return False
