"""手写专项验证任务：导航、识别、加成、摸鱼、输入对照、循环片段、战斗与通用诊断/采集。"""
import json
import os
import re
import time

import cv2
import numpy as np
from ok import get_path_relative_to_exe
from ok.util.config import Config
from ok.util.file import read_json_file

from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.BondlingTask import BondlingTask
from src.tasks.verify.mixin import VerifyMixin, VerifyTask


# ═══════════════════ 🧭 导航（探索/突破/循环）═══════════════════
class VerifyBackHome(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "回主页（从当前位置）"
    DESC = "先手动切到任意页面（章节场景/突破页/式神录/弹窗…）再运行。走与正式任务完全相同的 Back_Home 恢复流程。"

    def verify(self):
        self.log_info(f"运行前主页探测: {self._home_visible()}")
        self.check("Back_Home 返回成功", self.Back_Home())
        self.check("轻量主页探测通过", self._home_visible())
        self.check("In_Home 完整探测通过（底栏可用）", self.In_Home())
        return self.passed


class VerifyEnterExplore(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进探索大地图（从主页）"
    DESC = "从主页点探索入口（含狐栖归处/经典庭院双皮肤兜底），核对底栏页签、加成灯笼与右上角突破券。"

    def verify(self):
        self.in_home_and_back()
        self.check("点中探索入口", self.click_explore_entrance(time_out=6))
        self.check("探索页底栏页签可见", self.find_feature(
            ["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"], threshold=0.75, box=self.B('bottom')))
        self.check("加成灯笼 Open_Buff 可见", self.find_one(
            'Open_Buff', threshold=0.8, box=self.box_of_screen(0.15, 0.01, 0.47, 0.14)))
        t = self._tickets_ocr_now()
        self.log_info(f"探索大地图右上角突破券: {t if t is not None else '不可见'}")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyChapterDetail(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28详情页并读票（从主页）"
    DESC = "主页→探索大地图→点「第二十八章」停在详情页：核对右下角「探索」按钮与右上角突破券 x/30。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入探索大地图", self.into_explore()):
            return False
        hit = self.ocr_and_click(['二十八'], 1, box=self.box_of_screen(0.82, 0.62, 0.92, 0.68))
        self.check("OCR 点中「第二十八章」", hit, str(hit))
        self.check("详情页右下角「探索」按钮", self.wait_ocr(
            match=re.compile("探索"), time_out=6, box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
            raise_if_not_found=False))
        t = self._tickets_ocr_now()
        self.check("右上角突破券 x/30 可读", t is not None, f"读到 {t}")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyEnterScene(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28章节场景再退出（从主页）"
    DESC = "主页→探索→详情页→点右下角「探索」进章节场景，核对左下角「轮换」，再走退出确认弹窗回主页。"

    def verify(self):
        self.in_home_and_back()
        # Exploration_page 停在章节详情页，需点击右下角「探索」进入章节场景
        if not self.check("进入困28章节详情页", self.Exploration_page(open_buff=False)):
            return False
        if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
            return False
        self.check("左下角「轮换」可见", self.wait_ocr(
            match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
            raise_if_not_found=False))
        self.snapshot()
        self.Back_Home()
        self.back_home_checked("退出场景后")
        return self.passed


class VerifyRaidPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进个人突破页并读票（从主页）"
    DESC = "主页→探索→结界突破：核对突破页特征、右上角票数与「已破」角标数量，然后回主页。"

    def verify(self):
        self.in_home_and_back()
        self.check("进入突破页", self.RealmRaid_page())
        self.check("RealmRaid_Feature 模板", self.find_one(
            'RealmRaid_Feature', threshold=0.7, box=self.box_of_screen(0.40, 0, 0.65, 0.25)))
        self.log_info(f"  突破页右上角票数区域 OCR: {[b.name for b in (self.wait_ocr(
            threshold=0.8, box=self.box_of_screen(0.89, 0.02, 0.95, 0.1), time_out=3, raise_if_not_found=False) or [])]}")
        broken = self.find_feature('Real_Raid_Finish', threshold=0.7, box=self.box_of_screen(0.32, 0.18, 0.87, 0.92))
        self.check("「已破」角标可识别（0~9 个均正常）", True, f"当前 {len(broken)} 个已破")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyRyouPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进寮突破页（从主页）"
    DESC = "主页→探索→结界突破→右侧切到寮突破：核对寮页「阵容」文字与阵容锁模板，截图后回主页。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        lock_box = self.box_of_screen(0.12, 0.78, 0.30, 0.95)
        self.check("寮页左下角「阵容」文字", self.wait_ocr(
            match=re.compile("阵容"), box=lock_box, time_out=6, raise_if_not_found=False))
        # 成对模板判定阵容锁状态（闭合挂锁=已锁，敞开挂锁=未锁，阈值 0.8）
        state, box = self._ryou_lock_state()
        self.log_info(f"  阵容锁状态: {state}" + (f"（置信度 {box.confidence:.2f}）" if box else "（两种图标都没到 0.8）"))
        self.check("阵容锁图标可识别（已锁或未锁）", state is not None, f"state={state}")
        self.report_ocr()
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyShikigamiSouls(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "式神录预设应用御魂（按队伍名）"
    DESC = ("按本任务配置的「队伍名」进式神录预设列表应用对应御魂配置"
            "（只套御魂不换出战式神，斗技/妖气组队/秘闻类场景用），核对应用成功并回主页。")

    def verify(self):
        self.in_home_and_back()
        preset = self._resolve_preset()
        if not self.check("已填队伍名", preset is not None, str(preset)):
            return False
        self.check("式神录应用御魂成功", self._shikigami_apply_souls(preset[1]))
        self.back_home_checked("应用御魂后")
        return self.passed


class VerifyRaidPreset(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "突破页队伍预设换队（不打）"
    DESC = ("主页→探索→结界突破：在个人页与阴阳寮页按「队伍名」（可配「队伍分组名」定位分组）"
            "通过右下角「队伍预设」选队出战并截图，随后回主页。只换队不打，会改变突破锁定阵容。")

    def verify(self):
        self.in_home_and_back()
        spec = self._resolve_preset()
        if not self.check("已填队伍名（个人/寮两页共用该队伍）",
                          spec is not None, f"spec={spec}"):
            return False
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.snapshot("突破页-个人")
        self.check(f"个人页：在「队伍预设」里选中「{spec[1]}」并出战", self.switch_team_by_page_preset(spec[1]))
        self.click_relative(0.95, 0.6)
        self.sleep(0.8)
        self.snapshot("突破页-阴阳寮")
        self.check(f"寮页：在「队伍预设」里选中「{spec[1]}」并出战", self.switch_team_by_page_preset(spec[1]))
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        return self.passed


# ═══════════════════ 👁 识别（只看不点）═══════════════════
class VerifyHomeProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "主页模板与皮肤识别（只看不点）"
    DESC = "停在主页运行。逐个报告主页相关模板的匹配度，以及皮肤判定 home_ui（1=经典庭院 2=狐栖归处）。"

    def verify(self):
        # 主判据为狐栖归处左上静态装饰 Fox_Home_Feature，动态灯笼 Fox_Home_Explore 仅作后备
        for f in ("Fox_Home_Feature", "Fox_Home_Explore", "Home_Town", "Home_Explore", "Home_Shikigami_Chronicles",
                  "Home_Team", "Home_Friend", "Home_Email", "Home_Collection", "YinYang_Lodge", "Home_Store"):
            box = self.find_one(f, threshold=0.3)
            self.log_info(f"  {f:28} {'匹配 %.2f' % box.confidence if box else '无'}")
        hits = self._find_home_features()
        self.log_info(f"  合并探测 _find_home_features: {[(b.name, round(b.confidence, 2)) for b in hits]}")
        self.check("轻量主页探测通过", self._home_visible())
        self.check("In_Home 完整探测通过", self.In_Home(), f"home_ui={self.home_ui}")
        return self.passed


class VerifySceneProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "困28场景元素识别（只看不点）"
    DESC = "进章节场景后只做识别：自动轮换状态、宝箱、普通怪/Boss 入口模板各自命中情况，然后退出。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入困28章节详情页", self.Exploration_page(open_buff=False)):
            return False
        if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
            return False
        if not self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
                raise_if_not_found=False)):
            self.Back_Home()
            return False
        white = self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                               box=self.box_of_screen(0.09, 0.92, 0.11, 0.95))
        self.log_info(f"  自动轮换按钮白度={white:.2f}（Alone_battle 判定阈值 0.2，>0.2 视为已开启）")
        chest = self.wait_ocr(match=re.compile("宝箱"), box=self.box_of_screen(0.0, 0.60, 0.30, 1.0),
                              time_out=1, raise_if_not_found=False)
        self.log_info(f"  探索宝箱入口: {'可见 ' + str([b.name for b in chest]) if chest else '无'}")
        hits = self.find_feature(["Exploration_Final_Battle", "Exploration_Battle"], threshold=0.5,
                                 box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        for b in hits[:8]:
            self.log_info(f"  入口模板 {b.name}: 置信度 {b.confidence:.2f} @ ({b.x},{b.y})")
        self.check("找到至少一个怪物/Boss 入口（阈值 0.7）", any(b.confidence >= 0.7 for b in hits),
                   f"共 {len(hits)} 个候选")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked("退出场景后")
        return self.passed


# ═══════════════════ ⚡ 加成 ═══════════════════
class VerifyBuffState(VerifyTask):
    ICON, SECTION, TITLE = "⚡", "加成", "加成面板状态（只看不改）"
    DESC = "从主页进探索大地图打开加成面板，逐项报告黄牌/红牌比例与开关判定并截图，然后关面板回主页。不点任何开关。"

    def verify(self):
        self.in_home_and_back()
        if not self._need_buffs():
            return False
        if not self.check("进入探索大地图", self.click_explore_entrance(time_out=6)):
            return False
        rows = self._open_buff_panel(self.config["Buff Enable"])
        if not self.check("打开加成面板并识别到加成行", rows, "" if rows is None else f"{len(rows)} 行"):
            self.Back_Home()
            return False
        self.snapshot("加成面板")
        for name in self.config["Buff Enable"]:
            match = next((r for r in rows if name in r.name), None)
            if not self.check(f"面板里有「{name}」", match is not None):
                continue
            state, yellow, red, _, _ = self._buff_state(match)
            self.log_info(f"  「{name}」黄牌比例={yellow:.2f} 红牌比例={red:.2f} → "
                          f"{'开启中' if state is True else ('未开启' if state is False else '无法识别')}")
        self.click_relative(0.32, 0.07)
        self.sleep(1)
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyBuffOpen(VerifyTask):
    ICON, SECTION, TITLE = "⚡", "加成", "开启加成（从主页）"
    DESC = "进探索大地图打开配置里勾选的加成，再重读面板核对确实全部开启。会实际开启限时加成。"

    def verify(self):
        self.in_home_and_back()
        if not self._need_buffs() or not self.check("进入探索大地图", self.click_explore_entrance(time_out=6)):
            return False
        self.check("open_buff 执行完成", self.open_buff(self.config["Buff Enable"]))
        self.Back_Home()
        self._check_buffs("开启后复查", True)
        return self.passed


class _VerifyBuffCloseBase(VerifyTask):
    def _close_and_check(self):
        if not self._need_buffs():
            return False
        self.close_buff_after_task()
        self._check_buffs("关闭后复查", False)
        return self.passed


class VerifyBuffClose(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "关闭加成（从主页）"
    DESC = "与正式任务收尾完全相同的 close_buff_after_task 流程，之后重读面板核对确实全部关闭。"

    def verify(self):
        self.in_home_and_back()
        return self._close_and_check()


class VerifyBuffCloseHere(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "关闭加成（从当前位置，不先回主页）"
    DESC = ("先手动切到任意非主页位置再运行（章节场景/突破页/式神录/加成面板等），"
            "验证 close_buff_after_task 自带的 Back_Home 能否恢复并关闭加成。")
    IN_ALL = False    # 全量自检已包含从主页关闭加成，本项需手动切到非主页后单独运行

    def verify(self):
        self.log_info("运行前主页探测: %s（False 是预期的：本项专门验证从非主页恢复）" % self._home_visible())
        return self._close_and_check()


class VerifyBuffToggle(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "加成开启→关闭往返"
    DESC = "循环 N 轮：开加成→复查全部开启→关加成→复查全部关闭。默认 2 轮，用来压测开关判定是否稳定。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"往返次数": 2})
        self.config_description.update({"往返次数": "开启→关闭 往返几轮"})

    def verify(self):
        if not self._need_buffs():
            return False
        rounds = max(1, int(self.config.get("往返次数", "2") or 2))
        for i in range(rounds):
            self.in_home_and_back()
            if not self.check(f"第{i + 1}轮：进入探索大地图", self.click_explore_entrance(time_out=6)):
                return False
            self.open_buff(self.config["Buff Enable"])
            self.Back_Home()
            self._check_buffs(f"第{i + 1}轮开启后", True)
            self.close_buff_after_task()
            self._check_buffs(f"第{i + 1}轮关闭后", False)
        return self.passed


# ═══════════════════ 🐟 摸鱼 ═══════════════════
class _VerifyIdleBase(VerifyTask):
    ACTION = ""
    CHAT_OK = ("ok", "closed_by_collapse")

    def verify(self):
        self.in_home_and_back()
        t0 = time.time()
        action, status = self.idle_humanize(force=self.ACTION or True)
        self.check("动作被执行", action is not None, f"action={action} status={status}")
        if action == "chat":
            self.check("聊天面板打开并成功关闭", status in self.CHAT_OK,
                       {"not_opened": "点了气泡但没识别到频道标签列——气泡坐标 (0.943,0.045) 需校准，看 verify_shots/ 里的截图",
                        "left_open": "气泡和「◀」都没关上面板——看 verify_shots/ 里的截图"}.get(status, status))
            self.check("收尾后面板确实是关着的", not self.chat_panel_open(1.0))
        elif action == "shikigami":
            self.check("式神录进入后返回", status == "entered", status)
        self.back_home_checked("动作后")
        self.log_info(f"耗时 {time.time() - t0:.1f} 秒")
        return self.passed


class VerifyIdleChat(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "开聊天围观", "chat"
    DESC = "停在主页运行。点右上角聊天气泡→OCR 确认面板→围观→收起→确认已关。面板打开时会自动截图。"


class VerifyIdleWander(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "庭院闲逛", "wander"
    DESC = "停在主页运行。在角色右侧空地点 1~2 下让角色走动。"


class VerifyIdleShikigami(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "瞄一眼式神录", "shikigami"
    DESC = "停在主页运行。从底栏进式神录看一眼再 Back 退出。"


class VerifyIdleStare(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "原地发呆", "stare"
    DESC = "停在主页运行。原地等待 12~40 秒，确认等待期间停止按钮可正常生效。"
    IN_ALL = False    # 纯等待 12~40 秒，不进全量自检


class VerifyIdleRandom(_VerifyIdleBase):
    ICON, SECTION, TITLE = "🐟", "摸鱼", "随机摸鱼一个（真实概率）"
    DESC = "停在主页运行。按正式任务同样的概率随机挑一种摸鱼动作立即执行（不看时间间隔）。"


# ═══════════════════ ⌨ 输入 ═══════════════════
class VerifySwipeMode(VerifyTask):
    """滑动方式对照：在主页空地分别执行真实鼠标拖动与后台消息拖动，以相位相关测得画面位移。

    真实鼠标拖动作为位移测量校准基准；当后台消息拖动与基准同向且位移 >= max(40px, 基准的 30%) 时判定有效。
    后台滑动实现见 BaseOmjTask._swipe_via_messages。
    """
    ICON, SECTION, TITLE = "⌨", "输入", "滑动方式对照（主页空地拖动）"
    DESC = ("在主页空地上各做一次真实鼠标拖动和后台消息拖动，比较画面位移以判断「后台消息」滑动是否有效。"
            "有效时可将「滑动方式」设为「后台消息」，避免滑动占用鼠标。")
    IN_ALL = False    # 会拖动主页画面且结论需人工查看，不进全量自检

    _DRAG = (0.66, 0.60, 0.46, 0.60)   # 主页角色右侧空地（与摸鱼闲逛同一片区域），向左拖 0.2 屏

    def _scene_shift(self, a, b):
        """画面主体（去掉四周固定 UI）从 a 到 b 的位移：相位相关，返回 (dx, dy)。"""
        h, w = a.shape[:2]
        y0, y1, x0, x1 = int(h * 0.16), int(h * 0.80), int(w * 0.10), int(w * 0.90)
        g1 = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        g2 = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        win = cv2.createHanningWindow((g1.shape[1], g1.shape[0]), cv2.CV_32F)
        dx, dy = cv2.phaseCorrelate(g1, g2, win)
        return dx, dy

    def _drag_and_measure(self, mode):
        dict.__setitem__(self.config, "Swipe Mode", mode)   # 只在本次运行内切换，不写回配置文件
        base = self.next_frame()
        self.snapshot(f"滑动对照-{mode}-拖动前")
        # swipe() 接收像素坐标，将相对比例 _DRAG 换算为像素
        h, w = self.frame.shape[:2]
        dx1, dy1, dx2, dy2 = self._DRAG
        self.swipe(int(dx1 * w), int(dy1 * h), int(dx2 * w), int(dy2 * h), duration=0.5)
        self.sleep(1.5)                                     # 等镜头跟稳
        after = self.next_frame()
        self.snapshot(f"滑动对照-{mode}-拖动后")
        return self._scene_shift(base, after)

    def verify(self):
        self.in_home_and_back()
        if not self.check("当前在主页", self._home_visible()):
            return self.passed
        original = self.config.get("Swipe Mode", "真实鼠标")
        try:
            real = self._drag_and_measure("真实鼠标")
            msg = self._drag_and_measure("后台消息")
        finally:
            dict.__setitem__(self.config, "Swipe Mode", original)
        self.log_info(f"真实鼠标拖动：画面位移 ({real[0]:.0f}, {real[1]:.0f}) 像素；"
                      f"后台消息拖动：({msg[0]:.0f}, {msg[1]:.0f}) 像素")
        baseline = abs(real[0]) >= 40
        self.check("真实鼠标拖动让画面位移（校准测量方法）", baseline,
                   "" if baseline else "主页空地拖不动画面，此场景无法判断；verify_shots 里有两次拖动前后的图")
        if baseline:
            ok = abs(msg[0]) >= max(40, abs(real[0]) * 0.3) and msg[0] * real[0] > 0
            self.check("后台消息拖动有效（位移 ≥ 真实鼠标的 30% 且方向一致）", ok,
                       "→ 可以把「滑动方式」改成「后台消息」" if ok else "→ 请保持「真实鼠标」")
        return self.passed


# ═══════════════════ 🔁 循环任务片段 ═══════════════════
class VerifyLoopReadTickets(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "开局读票"
    DESC = "循环任务第一步：进困28详情页读右上角突破券再回主页。读到数字即通过。"

    def verify(self):
        self.in_home_and_back()
        t = self._read_tickets_on_chapter_page()
        self.check("详情页读到突破券", t is not None, f"读到 {t}/30，门槛 {self.config['Tickets']}")
        self.back_home_checked("读完")
        return self.passed


class VerifyLoopConfig(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "循环任务配置自检（只读）"
    DESC = "按「战斗-困28突破循环」的配置检查票门槛、时长、预设与伪装人类格式是否自洽。不操作游戏。"

    def verify(self):
        c = self.config
        problems, notes = [], []
        try:
            tickets = int(c["Tickets"] or 27)
            if not 1 <= tickets <= 30:
                problems.append(f"票数门槛={tickets} 应在 1~30")
            if int(c["Loop Minutes"] or 60) < 5:
                problems.append("循环总时长 < 5 分钟：不够跑完一个阶段")
        except (TypeError, ValueError):
            problems.append("票数门槛 / 循环总时长 不是整数")
        if not c.get("Buff Enable"):
            notes.append("未勾选加成：探索阶段不开任何加成")
        if self._humanize_gap_minutes() is None:
            notes.append("伪装人类未开启：循环期间不休息、不摸鱼")
        if c.get("Preset Enable"):
            # 困28使用游戏内自动轮换；突破页按「队伍名」换队
            spec = self._resolve_preset()
            if spec is None:
                problems.append("开启了预设换队但未填队伍名")
            else:
                self.log_info(f"  突破预设: 按名字「{spec[1]}」")
        else:
            notes.append("预设换队未开启：突破页不换队，用当前锁定阵容（探索困28用游戏内自动轮换）")
        for n in notes:
            self.log_info(f"  ℹ {n}")
        self.check("配置无硬性问题", not problems, "；".join(problems))
        return self.passed


class VerifyLoopExplore(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "探索阶段（限时连打）"
    SAFE = False
    ALERT = "此项会实际连续打困28（消耗体力），确认继续？"
    DESC = "只跑循环任务的探索阶段：开加成→连续打圈→圈边界读票，票满或到时间（循环总时长，验证默认 10 分钟）收尾并关加成。"

    def verify(self):
        self.in_home_and_back()
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 10)) * 60
        # _explore_phase 内部 try/finally 覆盖全部出口的关加成逻辑，此处不重复关闭
        ok = self._explore_phase(deadline)
        self.check("探索阶段正常结束", ok, f"停止原因: {self._explore_stop_reason}")
        self.back_home_checked()
        return self.passed


class VerifyLoopRaid(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "突破阶段（个人+寮）"
    SAFE = False
    ALERT = "此项会实际打个人/寮突破（消耗突破券与寮突破次数），确认继续？"
    DESC = "只跑循环任务的突破阶段：个人+寮交替打到票尽/盘面冷却。剩余时间按循环总时长（验证默认 10 分钟）。消耗突破券。"

    def verify(self):
        self.in_home_and_back()
        res = self._raid_phase(max(1, int(self.config["Loop Minutes"] or 10)) * 60)
        self.check("突破阶段结束", res != "error", f"结果: {res}（done=打完 cooldown=盘面冷却 error=进不了突破页）")
        self.back_home_checked()
        return self.passed


# ═══════════════════ ⚔️ 战斗（消耗资源）═══════════════════
class VerifyOneFight(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一场普通怪"
    SAFE = False
    ALERT = "此项会实际进入困28 打一场普通怪（消耗体力），确认继续？"
    DESC = "进章节场景只打 1 场普通怪就退出（不开 Boss）。会消耗体力；结束按配置关闭加成。"

    def verify(self):
        self.in_home_and_back()
        self.count = 1
        try:
            # Exploration_page 停在章节详情页，需点击右下角「探索」进入章节场景
            if not self.check("进入困28章节详情页", self.Exploration_page(open_buff=True)):
                return False
            if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
                return False
            self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
                raise_if_not_found=False))
            if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                               box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
                self.log_info("自动轮换已经开启")
            else:
                self.click_relative(0.1, 0.93, after_sleep=0.5)
                self.log_info("打开自动轮换")
            self._explore_battle_once(0.4)
            self.check("打了一场普通怪", self.count >= 2, f"count={self.count}")
        finally:
            self.close_buff_after_task()
        self.back_home_checked()
        return self.passed


class VerifyOneLap(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一圈（含Boss）"
    SAFE = False
    ALERT = "此项会实际打一圈困28（消耗体力），确认继续？"
    DESC = "走正式任务同样的 Alone_battle(laps=1)：3 场普通怪+Boss，报告前后突破券数量。消耗体力。"

    def verify(self):
        self.in_home_and_back()
        # 困28队伍由游戏内「自动轮换」管理，此处不切预设
        before = after = None
        try:
            if not self.check("进入困28详情页", self.Exploration_page(open_buff=True, hard=False)):
                return False
            before = self._tickets_ocr_now()
            self.check("选中困难难度页签（画面仍在详情页）", self.select_hard_mode())
            # Alone_battle 每圈开头自己点右下角「探索」进场景，必须从详情页出发
            self.check("一圈打完并回到主页", self.Alone_battle(laps=1))
        finally:
            self.close_buff_after_task()
        self.in_home_and_back()
        if self.Exploration_page(open_buff=False, hard=False):
            after = self._tickets_ocr_now()
            self.Back_Home()
        self.log_info(f"突破券 {before} → {after}")
        return self.passed


class VerifyRaidLevel(VerifyTask):
    ICON, SECTION, TITLE = "🔍", "战斗", "突破盘等级识别（降级校准）"
    SAFE = True
    DESC = "进个人突破盘，识别各结界头像左上角等级并报告众数与读数明细后截图，用于校准「结界等级目标」自动降级功能。只看不打，零消耗。"

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        lv = self._board_level_majority()
        hits = self.wait_ocr(match=re.compile(r'\d{1,2}'),
                             box=self.box_of_screen(0.08, 0.14, 0.92, 0.76),
                             raise_if_not_found=False, time_out=2)
        raw = [b.name.strip() for b in (hits or []) if b.name.strip()]
        self.check("盘面结界等级读到", lv is not None, f"众数 {lv}，全盘数字原文 {raw}")
        self.snapshot("突破盘等级识别")
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyBondlingPage(VerifyMixin, BondlingTask):
    """契灵之境页面导航验证：直接混入 BondlingTask，复用其页面导航与盘子/鸣契石计数方法。"""
    ICON, SECTION, TITLE = "🔮", "战斗", "契灵之境页面导航（移植校准）"
    SAFE = True
    DESC = "主页→探索大地图→契灵之境主界面→地域选择→探查界面，逐步骤核对盘子与鸣契石计数并截图留证。全程只导航不消耗。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入契灵之境（入口+标题）", self.Bondling_page()):
            self.snapshot("契灵-入口失败")
            self.Back_Home()
            self.back_home_checked()
            return False
        self.snapshot("契灵-主界面")
        ok_area = self.check("地域选择→探查界面", self._goto_area())
        self.snapshot("契灵-探查界面")
        plate = self._plate_left()
        self.check("盘子计数读到", plate is not None, f"{self.config['Bondling Mode']} 余量={plate}")
        stone = self._stone_count()
        self.check("鸣契石计数读到", stone is not None, f"鸣契石={stone}")
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyRaidOne(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "个人突破打一个目标"
    SAFE = False
    ALERT = "此项会实际打 1 场个人突破（消耗 1 张突破券），确认继续？"
    DESC = "进个人突破页只打 1 个目标（realmraid_battle(max_attacks=1)）。消耗 1 张突破券。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Tickets": 1})     # 门槛降到 1：有票就打
        self.config_description.update({"Tickets": "（本验证项固定门槛 1：有票就打）"})

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        if self.config["Preset Enable"]:
            # 进页后通过右下角「队伍预设」面板应用个人突破队伍
            self.check("突破页「队伍预设」应用队伍",
                       self._apply_raid_team(self._resolve_preset(), 'personal'),
                       f"spec={self._resolve_preset()}（None=未填队伍名）")
        self.personal_wait_refresh = False
        ok = self.realmraid_battle(max_attacks=1)
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        self.check("打完一个目标", ok, f"personal_wait_refresh={self.personal_wait_refresh}")
        return self.passed


class VerifyRyouRaid(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "寮突破（打完所有次数）"
    SAFE = False
    ALERT = "此项会实际打寮突破（消耗寮突破次数），确认继续？"
    DESC = "进寮突破页按正式流程打完：全破或次数耗尽结束。寮突破次数每 5 分钟恢复 1 次。"

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams = None
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        if self.config["Preset Enable"]:
            # 进页后通过右下角「队伍预设」面板应用寮突破队伍
            self.check("寮页「队伍预设」应用队伍",
                       self._apply_raid_team(self._resolve_preset(), 'ryou'),
                       f"spec={self._resolve_preset()}（None=未填队伍名）")
        ok = self.ryoutoppa_battle()
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        self.check("寮突破流程正常结束（全破或次数耗尽）", ok is True,
                   f"返回 {ok!r}；对手全破={self.ryou_certainly_done}（False 且返回 False = 四个对手都打不了/找不到进攻）")
        return self.passed


# ═══════════════════ 通用诊断（不依赖具体任务）═══════════════════
class VerifyCaptureLink(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🖥", "诊断", "截图链路（取帧耗时/尺寸/是否为空）"
    DESC = "连取 10 帧报告耗时与尺寸。窗口被遮挡/最小化时这里会先暴露出来。"

    def verify(self):
        times, none, last = [], 0, None
        for _ in range(10):
            t0 = time.time()
            last = self.next_frame()
            times.append(time.time() - t0)
            none += last is None
        shape = tuple(last.shape[:2]) if last is not None else None
        self.log_info(f"  截图链路: 10 帧，平均 {sum(times) / 10 * 1000:.0f}ms/帧，None {none} 次，尺寸(高,宽) {shape}")
        self.check("每一帧都取到了", none == 0, f"{none}/10 帧为 None（窗口被遮挡/最小化？）")
        self.check("画面是 16:9", shape is not None and abs(shape[1] / shape[0] - 16 / 9) < 0.02, str(shape))
        return self.passed


class VerifyOcr(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🔍", "诊断", "OCR 引擎自检（当前画面）"
    DESC = "对当前画面识别 5 次：报告框数、平均置信度、单次耗时与识别到的文字。停在文字多的页面更有意义。"

    def verify(self):
        times, boxes = [], []
        for _ in range(5):
            t0 = time.time()
            boxes = self.ocr(threshold=0.5) or []
            times.append(time.time() - t0)
        conf = sum(b.confidence for b in boxes) / len(boxes) if boxes else 0.0
        self.log_info(f"  OCR: {len(boxes)} 框，平均置信度 {conf:.3f}，单次耗时 {sum(times) / len(times):.2f}s")
        self.log_info(f"  识别文本: {[b.name for b in boxes][:40]}")
        self.check("OCR 引擎能识别出文字", len(boxes) > 0, "一个字都没识别到（纯场景画面？或引擎异常）")
        return self.passed


class VerifyNotify(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🔔", "诊断", "通知链路（桌面通知）"
    DESC = "发一条带桌面通知的日志。看到弹窗即链路正常；在通知设置里配了 PushPlus/Bark 的话手机也应收到。"

    def verify(self):
        self.log_info("🔔 通知链路测试：看到这条桌面通知即正常（配置了 PushPlus/Bark 则手机也应收到）", notify=True)
        self.check("已发送通知（请目视确认）", True)
        return self.passed


class VerifyStop(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🛑", "诊断", "停止响应（运行后请按停止）"
    DESC = "运行后只倒计时 30 秒。请在倒计时内点「停止」：日志出现「验证被手动停止」即说明停止指令在 1 秒内传达到任务。"
    IN_ALL = False    # 没人按停止就必然判失败，不进全量自检

    def verify(self):
        self.log_info("请在 30 秒内点击停止按钮", notify=True)
        for left in range(30, 0, -5):
            self.log_info(f"剩余 {left} 秒…")
            self.sleep(5)
        self.check("30 秒内被停止", False, "没有收到停止指令（如果你点了停止却看到这条，说明停止没传达到任务）")
        return False


class VerifyScheduleConfig(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🗓", "诊断", "计划任务配置自检（只读）"
    DESC = "读取「计划任务」面板的 schedule.json，检查每行的任务是否存在、cron 与档案是否有效。不操作游戏。"

    def verify(self):
        # 延迟导入：src.config 启动阶段即导入验证模块，src.globals/scheduler_model 依赖
        # 完整任务表与框架路径（多开路径需框架初始化后才确定），留到运行期导入避免
        # 循环/过早导入与多开路径错位
        from src import scheduler_model as sm
        from src.globals import TASK_MAP
        from src.task_profiles import ConfigProfiles
        from ok.util.config import Config
        bad = []
        data = sm.load_schedule(use_cache=False)
        total = enabled_total = 0
        for plan in data.get("plans", []):
            rows = plan.get("rows", [])
            enabled = [r for r in rows if r.get("enabled")]
            total += len(rows)
            enabled_total += len(enabled)
            alive = "（生效中）" if plan.get("id") == data.get("active_id") else ""
            self.log_info(f"  方案「{plan.get('name', '')}」{alive}"
                          f"共 {len(rows)} 行，启用 {len(enabled)} 行")
            for row in enabled:
                name = row.get("task", "")
                cron = row.get("cron", "")
                marks = []
                if name not in TASK_MAP:
                    marks.append("不在任务表里")
                    bad.append(f"[{plan.get('name', '')}] {name}: 不在任务表里")
                if sm.validate_cron(cron):
                    marks.append("cron 不合法")
                    bad.append(f"[{plan.get('name', '')}] {name}: cron 不合法（{cron}）")
                profile = str(row.get("profile") or "").strip()
                if profile and profile not in ConfigProfiles(name, Config.config_folder or "configs").list():
                    marks.append("档案不存在")
                    bad.append(f"[{plan.get('name', '')}] {name}: 配置档案「{profile}」不存在")
                self.log_info(f"  {'✓' if not marks else '✗'} {name}"
                              f"{'（' + row.get('remark', '') + '）' if row.get('remark') else ''}:"
                              f" {sm.cron_describe(cron)} 下次 {row.get('next_run') or '未排期'}{marks}")
        self.log_info(f"  共 {len(data.get('plans', []))} 套方案 {total} 行，启用 {enabled_total} 行")
        self.check("启用的计划行全部有效", not bad, "；".join(bad))
        return self.passed


class VerifyBatchConfig(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🧩", "诊断", "一键多任务批次自检（只读）"
    DESC = "读取「一键多任务」页的 batch.json，检查每项的任务是否存在、档案是否有效。不操作游戏。"

    def verify(self):
        # 延迟导入原因同 VerifyScheduleConfig：避免启动期的循环/过早导入与多开路径错位
        from src import batch_model as bm
        from src.globals import TASK_MAP
        from src.task_profiles import ConfigProfiles
        from ok.util.config import Config
        bad = []
        data = bm.load_batches(use_cache=False)
        total = 0
        for batch in data.get("batches", []):
            items = batch.get("items", [])
            total += len(items)
            self.log_info(f"  批次「{batch.get('name', '')}」共 {len(items)} 项")
            for index, item in enumerate(items, start=1):
                name = item.get("task", "")
                marks = []
                if name not in TASK_MAP:
                    marks.append("不在任务表里")
                    bad.append(f"[{batch.get('name', '')}] 第{index}项 {name}: 不在任务表里")
                profile = str(item.get("profile") or "").strip()
                if profile and name in TASK_MAP and \
                        profile not in ConfigProfiles(name, Config.config_folder or "configs").list():
                    marks.append("档案不存在")
                    bad.append(f"[{batch.get('name', '')}] {name}: 配置档案「{profile}」不存在")
                self.log_info(f"  {'✓' if not marks else '✗'} {index}. {name}{marks}")
        self.log_info(f"  共 {len(data.get('batches', []))} 个批次 {total} 项")
        self.check("批次任务项全部有效", not bad, "；".join(bad))
        return self.passed


class VerifyCapture(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "📸", "采集", "连续变化采集器（手动操作时自动存图）"
    DESC = ("不点任何东西。运行后你手动把游戏切到想截图的状态（打开聊天、寮突破页、各种弹窗、结算页…），"
            "画面一变化就自动存一张到 verify_shots/ 并附 OCR 文字。")
    IN_ALL = False    # 纯等待，不进全量自检

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"采集秒数": 60, "变化灵敏度": 3})
        self.config_description.update({"采集秒数": "采集多长时间", "变化灵敏度": "画面平均变化超过多少（0~255）算一帧新的，越小越灵敏"})

    def verify(self):
        secs = max(5, int(self.config.get("采集秒数", "60") or 60))
        thr = max(0.5, float(self.config.get("变化灵敏度", "3") or 3))
        folder = self.shot_folder()
        self.log_info(f"开始采集 {secs} 秒：请现在手动切到想截图的画面 → {folder}", notify=True)
        last, saved, end = None, 0, time.time() + secs
        while time.time() < end:
            frame = self.next_frame()
            if frame is None:
                self.sleep(0.5)
                continue
            small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90)).astype("float32")
            if last is not None and float(cv2.absdiff(small, last).mean()) <= thr:
                self.sleep(0.5)
                continue
            path = self.save_frame(frame, f"{saved + 1:02d}")
            last, saved = small, saved + 1
            self.log_info(f"  第 {saved} 张 {os.path.basename(path)}  OCR: {[b.name for b in (self.ocr(threshold=0.6) or [])][:12]}")
            self.sleep(0.5)
        self.check("至少保存了 1 张", saved >= 1, f"共 {saved} 张 → {folder}")
        return self.passed
