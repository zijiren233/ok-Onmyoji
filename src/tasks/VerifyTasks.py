"""验证任务族（v51）：把大型任务拆成可独立运行、可单独判定通过/失败的最小功能单元。

每个验证项都是一个普通的一次性任务：任务页里各自有启动按钮 / 日志 / 停止 / 配置，走的完全是
正式任务的代码路径（同一套方法，不是另一份实现）。全部声明 group_name="验证" → 任务页自动出现
「验证」分组过滤标签；命名「<emoji> 验证-<类别>-<功能>」。

  用法：把游戏停在任务描述要求的位置 → 任务页「验证」分组里点对应项的启动 → 看日志里的 ✓/✗。
  收藏：⭐「收藏夹」任务的配置里多选常用验证项（框架持久化），之后一键按顺序跑完出汇总表。
  全量：「全量自检」按固定顺序跑所有不消耗体力的安全项。

  分类：🧭 导航（回主页/进探索/进详情页/进场景/进突破页/换队）  👁 识别（只看不点）
        🐟 摸鱼（四种 idle 动作各自独立）  ⚡ 加成（只读状态/开/关/任意位置关/往返）
        ⚔️ 战斗（会消耗体力，首次运行有确认提示）  🔁 循环任务片段
"""
import random
import re
import time

from ok import TaskDisabledException

from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask

VERIFY_GROUP = "验证"
# 收藏夹/全量自检运行子项时，把这些配置从运行器同步给子项（在运行器里配一次即可）
SHARED_KEYS = ("Buff Enable", "Preset Enable", "Preset Team", "Team Name", "RealmRaid_Team",
               "RyouToppa_Team", "Lock Team Enable", "Humanize")


class VerifyTask(ExploreRaidLoopTask):
    """验证任务基类：继承循环任务 → 同时拥有探索侧与突破侧的全部成品方法与配置项。
    子类只需实现 verify()：用 self.check(项, 条件, 说明) 记录每一项并返回总体是否通过。"""
    ICON, SECTION, TITLE, DESC = "🧪", "其它", "验证", ""
    SAFE = True            # 全量自检是否包含（会消耗体力/突破券的战斗类为 False）

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = f"{self.ICON} {VERIFY_GROUP}-{self.SECTION}-{self.TITLE}"
        self.group_name = VERIFY_GROUP
        self.description = self.DESC
        self.default_config.update({"Loop Minutes": 10})   # 验证默认 10 分钟（循环任务默认 60）
        self._results = []

    # ---------- 结果记录 ----------
    def check(self, item, cond, detail=""):
        cond = bool(cond)
        self._results.append((item, cond))
        self.log_info(f"{'✓' if cond else '✗'} {item}" + (f"：{detail}" if detail else ""))
        return cond

    @property
    def passed(self):
        return bool(self._results) and all(ok for _, ok in self._results)

    def run(self):
        self._results = []
        ok = False
        try:
            ok = bool(self.verify())
        except TaskDisabledException:
            self.log_info("验证被手动停止")
            raise
        except Exception as e:
            self.log_error(f"验证异常: {type(e).__name__}: {e}")
        failed = [item for item, ok_ in self._results if not ok_]
        summary = f"【{'通过' if ok else '失败'}】{self.TITLE}：{len(self._results) - len(failed)}/{len(self._results)} 项通过"
        if failed:
            summary += "；未通过: " + "、".join(failed)
        self.log_info(summary, notify=not getattr(self, "_quiet", False))
        return ok

    def verify(self):
        raise NotImplementedError

    # ---------- 加成读态（验证专用，不改任何开关）----------
    def _read_buffs(self):
        """在探索大地图上打开加成面板读各加成开关状态后关面板。
        返回 {加成名: True/False/None/('row_not_found')}；面板打不开 → None。"""
        selected = self.config.get("Buff Enable", [])
        rows = self._open_buff_panel(selected)
        if rows is None:
            return None
        states = {}
        for name in selected:
            match = next((r for r in rows if name in r.name), None)
            states[name] = self._buff_state(match)[0] if match is not None else "row_not_found"
        if rows:
            self.click_relative(0.32, 0.07)  # 只关面板，不动任何开关
            self.sleep(1)
        return states

    def _check_buffs(self, label, expected):
        """从主页进探索大地图核对所有已配置加成是否处于 expected 状态，然后回主页。"""
        if not self.click_explore_entrance(time_out=6):
            return self.check(f"{label}：进入探索大地图", False)
        states = self._read_buffs()
        ok = states is not None and bool(states) and all(v is expected for v in states.values())
        self.check(f"{label}：全部加成{'已开启' if expected else '已关闭'}", ok, str(states))
        self.Back_Home()
        return ok

    def _need_buffs(self):
        selected = self.config.get("Buff Enable", [])
        self.check("已配置至少一个加成（任务配置里的 Buff Enable）", bool(selected),
                   "" if selected else "请先在本任务配置里勾选要验证的加成")
        return bool(selected)


# ═══════════════════ 🧭 导航 ═══════════════════
class VerifyBackHome(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "回主页（从当前位置）"
    DESC = "先手动切到任意页面（章节场景/突破页/式神录/弹窗…）再运行。走与正式任务完全相同的 Back_Home 恢复流程。"

    def verify(self):
        self.log_info(f"运行前主页探测: {self._home_visible()}")
        ok = self.Back_Home()
        self.check("Back_Home 返回成功", ok)
        self.check("轻量主页探测通过", self._home_visible())
        self.check("In_Home 完整探测通过（底栏可用）", self.In_Home())
        return self.passed


class VerifyHomeProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "主页模板与皮肤识别（只看不点）"
    DESC = "停在主页运行。逐个报告主页相关模板的匹配度，以及皮肤判定 home_ui（1=经典庭院 2=狐栖归处）。"

    def verify(self):
        for f in ("Fox_Home_Explore", "Home_Town", "Home_Explore", "Home_Shikigami_Chronicles",
                  "Home_Team", "Home_Friend", "Home_Email", "Home_Collection", "YinYang_Lodge", "Home_Store"):
            box = self.find_one(f, threshold=0.3)
            self.log_info(f"  {f:28} {'匹配 %.2f' % box.confidence if box else '无'}")
        in_home = self.In_Home()
        self.check("In_Home 完整探测通过", in_home, f"home_ui={self.home_ui}")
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
        self.Back_Home()
        self.check("回主页", self._home_visible())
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
        self.Back_Home()
        self.check("回主页", self._home_visible())
        return self.passed


class VerifyEnterScene(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28章节场景再退出（从主页）"
    DESC = "主页→探索→详情页→点「困难」进章节场景，核对左下角「轮换」与怪物入口，再走退出确认弹窗回主页。"

    def verify(self):
        self.in_home_and_back()
        self.check("进入困28章节场景", self.Exploration_page(open_buff=False))
        self.check("左下角「轮换」可见", self.wait_ocr(
            match=re.compile("轮换"), box=self.box_of_screen(0.09, 0.9, 0.2, 0.97), time_out=10,
            raise_if_not_found=False))
        scene_ticket = self._tickets_ocr_now()
        self.log_info(f"章节场景右上角突破券: {scene_ticket if scene_ticket is not None else '不可见（符合预期：HUD 只在详情页）'}")
        self.Back_Home()
        self.check("退出场景回到主页（含「确认退出探索吗」弹窗处理）", self._home_visible())
        return self.passed


class VerifySceneProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "困28场景元素识别（打完一场前只看不点）"
    DESC = "进章节场景后只做识别：自动轮换状态、宝箱、普通怪/Boss 入口模板各自命中情况，然后退出。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入困28章节场景", self.Exploration_page(open_buff=False)):
            return False
        if not self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(0.09, 0.9, 0.2, 0.97), time_out=10,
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
        self.Back_Home()
        self.check("退出场景回到主页", self._home_visible())
        return self.passed


class VerifyRaidPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进个人突破页并读票（从主页）"
    DESC = "主页→探索→结界突破：核对突破页特征、右上角票数与「已破」角标数量，然后回主页。"

    def verify(self):
        self.in_home_and_back()
        self.check("进入突破页", self.RealmRaid_page())
        self.check("RealmRaid_Feature 模板", self.find_one(
            'RealmRaid_Feature', threshold=0.7, box=self.box_of_screen(0.40, 0, 0.65, 0.25)))
        hit = self.wait_ocr(threshold=0.8, box=self.box_of_screen(0.89, 0.02, 0.95, 0.1), time_out=3,
                            raise_if_not_found=False)
        self.log_info(f"  突破页右上角票数区域 OCR: {[b.name for b in hit] if hit else '无'}")
        broken = self.find_feature('Real_Raid_Finish', threshold=0.7, box=self.box_of_screen(0.32, 0.18, 0.87, 0.92))
        self.check("「已破」角标可识别（0~9 个均正常）", True, f"当前 {len(broken)} 个已破")
        self.Back_Home()
        self.check("回主页", self._home_visible())
        return self.passed


class VerifyRyouPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进寮突破页（从主页）"
    DESC = "主页→探索→结界突破→右侧切到寮突破：核对寮页「阵容」文字与阵容锁模板，然后回主页。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        lock_box = self.box_of_screen(0.12, 0.78, 0.30, 0.95)
        self.check("寮页左下角「阵容」文字", self.wait_ocr(
            match=re.compile("阵容"), box=lock_box, time_out=6, raise_if_not_found=False))
        lock = self.find_one('RealmRaid_Ryou_Lock', threshold=0.8, box=lock_box)
        self.log_info(f"  阵容锁模板: {'匹配 %.2f（已锁定）' % lock.confidence if lock else '未匹配（视为未锁）'}")
        self.Back_Home()
        self.check("回主页", self._home_visible())
        return self.passed


class VerifySwitchPreset(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "式神录预设换队（从主页）"
    DESC = "按本任务配置的 Preset Team / Team Name 进式神录换预设队伍，核对换队成功并回到主页。"

    def verify(self):
        self.in_home_and_back()
        preset = self._resolve_preset(self.config["Preset Team"])
        if not self.check("预设配置可解析（Preset Team 或 Team Name）", preset is not None, str(preset)):
            return False
        self.check("式神录换队成功", self.switch_preset_team(preset))
        self.check("换队后回到主页", self._home_visible())
        return self.passed


# ═══════════════════ ⚡ 加成 ═══════════════════
class VerifyBuffState(VerifyTask):
    ICON, SECTION, TITLE = "⚡", "加成", "加成面板状态（只看不改）"
    DESC = "从主页进探索大地图打开加成面板，逐项报告黄牌/红牌比例与开关判定，然后关面板回主页。不点任何开关。"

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
        self.check("回主页", self._home_visible())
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
    DESC = ("先手动切到任意位置再运行（章节场景 / 突破页 / 式神录 / 加成面板开着 / 探索大地图…）："
            "验证 close_buff_after_task 自带的 Back_Home 能否从那里恢复并把加成关掉。")

    def verify(self):
        self.log_info("运行前主页探测: %s（False 是预期的：本项专门验证从非主页恢复）" % self._home_visible())
        return self._close_and_check()


class VerifyBuffToggle(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "加成开启→关闭往返"
    DESC = "循环 N 轮：开加成→复查全部开启→关加成→复查全部关闭。默认 2 轮，用来压测开关判定是否稳定。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"往返次数": "2"})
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
    DESC = "停在主页运行。"
    CHAT_OK = ("ok", "closed_by_back", "closed_by_retry")

    def verify(self):
        self.in_home_and_back()
        t0 = time.time()
        action, status = self.idle_humanize(force=self.ACTION or True)
        self.check("动作被执行", action is not None, f"action={action} status={status}")
        if action == "chat":
            self.check("聊天面板打开并成功关闭", status in self.CHAT_OK,
                       {"not_opened": "点了气泡但没识别到面板——气泡坐标或面板文字「世界|频道|聊天」需校准",
                        "left_open": "面板没能关上——收起方式需校准"}.get(status, status))
        elif action == "shikigami":
            self.check("式神录进入后返回", status == "entered", status)
        self.check("结束后在主页", self._home_visible())
        self.log_info(f"耗时 {time.time() - t0:.1f} 秒")
        return self.passed


class VerifyIdleChat(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "开聊天围观", "chat"
    DESC = "停在主页运行。点右上角聊天气泡→OCR 确认面板→围观→收起→确认已关。这是唯一尚未经真实运行验证的摸鱼动作。"


class VerifyIdleWander(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "庭院闲逛", "wander"
    DESC = "停在主页运行。在角色右侧空地点 1~2 下让角色走动。"


class VerifyIdleShikigami(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "瞄一眼式神录", "shikigami"
    DESC = "停在主页运行。从底栏进式神录看一眼再 Back 退出。"


class VerifyIdleStare(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "原地发呆", "stare"
    DESC = "停在主页运行。原地等待 12~40 秒（验证只是确认这段时间里停止按钮仍然有效）。"


class VerifyIdleRandom(_VerifyIdleBase):
    ICON, SECTION, TITLE = "🐟", "摸鱼", "随机摸鱼一个（真实概率）"
    DESC = "停在主页运行。按正式任务同样的概率随机挑一种摸鱼动作立即执行（不看时间间隔）。"


# ═══════════════════ ⚔️ 战斗（消耗体力）═══════════════════
class VerifyOneFight(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一场普通怪"
    SAFE = False
    DESC = "进章节场景只打 1 场普通怪就退出（不开 Boss）。会消耗体力；结束按配置关闭加成。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_first_run_alert("此项会实际进入困28 打一场普通怪（消耗体力），确认继续？")

    def verify(self):
        self.in_home_and_back()
        self.count = 1
        try:
            if not self.check("进入困28章节场景", self.Exploration_page(open_buff=True)):
                return False
            self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(0.09, 0.9, 0.2, 0.97), time_out=10,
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
        self.check("结束后在主页", self._home_visible())
        return self.passed


class VerifyOneLap(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一圈（含Boss）"
    SAFE = False
    DESC = "走正式任务同样的 Alone_battle(laps=1)：3 场普通怪+Boss，报告前后突破券数量。消耗体力。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_first_run_alert("此项会实际打一圈困28（消耗体力），确认继续？")

    def verify(self):
        self.in_home_and_back()
        self._switch_preset(self._resolve_preset(self.config["Preset Team"]))
        try:
            if not self.check("进入困28详情页", self.Exploration_page(open_buff=True, enter=False)):
                return False
            before = self._tickets_ocr_now()
            self.check("进入章节场景", self.enter_chapter_scene())
            self.check("一圈打完并回到主页", self.Alone_battle(laps=1))
        finally:
            self.close_buff_after_task()
        self.in_home_and_back()
        after = None
        if self.Exploration_page(open_buff=False, enter=False):
            after = self._tickets_ocr_now()
            self.Back_Home()
        self.log_info(f"突破券 {before} → {after}")
        return self.passed


class VerifyRaidOne(VerifyTask):
    ICON, SECTION, TITLE = "⚔️", "战斗", "个人突破打一个目标"
    SAFE = False
    DESC = "进个人突破页只打 1 个目标（realmraid_battle(max_attacks=1)）。消耗 1 张突破券。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Tickets": 1})     # 门槛降到 1：有票就打
        self.add_first_run_alert("此项会实际打 1 场个人突破（消耗 1 张突破券），确认继续？")

    def verify(self):
        self.in_home_and_back()
        if self.config["Preset Enable"]:
            spec = self._resolve_preset(self.config["RealmRaid_Team"])
            if spec is not None:
                self.switch_preset_team(spec)
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.personal_wait_refresh = False
        ok = self.realmraid_battle(max_attacks=1)
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.check("回到主页", self._home_visible())
        self.check("打完一个目标", ok, f"personal_wait_refresh={self.personal_wait_refresh}")
        return self.passed


# ═══════════════════ 🔁 循环任务片段 ═══════════════════
class VerifyLoopReadTickets(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "开局读票"
    DESC = "循环任务第一步：进困28详情页读右上角突破券再回主页。读到数字即通过。"

    def verify(self):
        self.in_home_and_back()
        t = self._read_tickets_on_chapter_page()
        self.check("详情页读到突破券", t is not None, f"读到 {t}/30，门槛 {self.config['Tickets']}")
        self.check("读完回主页", self._home_visible())
        return self.passed


class VerifyLoopExplore(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "探索阶段（限时连打）"
    SAFE = False
    DESC = "只跑循环任务的探索阶段：开加成→连续打圈→圈边界读票，票满或到时间（Loop Minutes，默认 10 分钟）收尾并关加成。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_first_run_alert("此项会实际连续打困28（消耗体力），确认继续？")

    def verify(self):
        self.in_home_and_back()
        self._last_preset = None
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 10)) * 60
        ok = self._explore_phase(deadline)
        self.check("探索阶段正常结束", ok, f"停止原因: {self._explore_stop_reason}")
        self.check("结束后在主页", self._home_visible())
        return self.passed


class VerifyLoopRaid(VerifyTask):
    ICON, SECTION, TITLE = "🔁", "循环片段", "突破阶段（个人+寮）"
    SAFE = False
    DESC = "只跑循环任务的突破阶段：个人+寮交替打到票尽/盘面冷却。剩余时间按 Loop Minutes（默认 10 分钟）。消耗突破券。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_first_run_alert("此项会实际打个人/寮突破（消耗突破券与寮突破次数），确认继续？")

    def verify(self):
        self.in_home_and_back()
        self._last_preset = None
        res = self._raid_phase(max(1, int(self.config["Loop Minutes"] or 10)) * 60)
        self.check("突破阶段结束", res != "error", f"结果: {res}（done=打完 cooldown=盘面冷却 error=进不了突破页）")
        self.check("结束后在主页", self._home_visible())
        return self.passed


# ═══════════════════ 📦 汇总运行器 ═══════════════════
RUNNABLE = [VerifyBackHome, VerifyHomeProbe, VerifyEnterExplore, VerifyChapterDetail, VerifyEnterScene,
            VerifySceneProbe, VerifyRaidPage, VerifyRyouPage, VerifySwitchPreset,
            VerifyBuffState, VerifyBuffOpen, VerifyBuffToggle, VerifyBuffClose, VerifyBuffCloseHere,
            VerifyIdleChat, VerifyIdleWander, VerifyIdleShikigami, VerifyIdleStare, VerifyIdleRandom,
            VerifyLoopReadTickets, VerifyOneFight, VerifyOneLap, VerifyRaidOne, VerifyLoopExplore, VerifyLoopRaid]
BY_TITLE = {c.TITLE: c for c in RUNNABLE}
assert len(BY_TITLE) == len(RUNNABLE), "验证项 TITLE 重复"


class VerifyRunner(VerifyTask):
    """在进程内按顺序运行一组验证任务并汇总（收藏夹 / 全量自检共用）。
    子项直接调 run()（不走 run_safe）：单项失败不污染 fail_count，由本任务统一汇总成败。
    停止指令经子项的 sleep 向上抛 TaskDisabledException，这里原样继续上抛。"""
    SECTION = "汇总"

    def _run_list(self, classes, stop_on_fail=None):
        if stop_on_fail is None:
            stop_on_fail = not self.config.get("遇失败继续", True)
        results = []
        for cls in classes:
            if not self.enabled:
                self.log_info("任务已停止，不再开始后续验证")
                break
            self.log_info(f"━━━━━ 开始：{cls.TITLE} ━━━━━")
            self.info_set("步骤", f"验证 {cls.TITLE}")
            t = cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            for k in SHARED_KEYS:
                if k in self.config and k in t.config:
                    dict.__setitem__(t.config, k, self.config[k])   # 只影响本次运行，不写回子项配置文件
            t._quiet = True      # 子项不单独弹桌面通知
            t._enabled = True
            ok = False
            try:
                ok = bool(t.run())
            except TaskDisabledException:
                self.log_info("收到停止指令，中止后续验证")
                raise
            except Exception as e:
                self.log_error(f"{cls.TITLE} 异常: {type(e).__name__}: {e}")
            results.append((cls.TITLE, ok, [item for item, passed in getattr(t, "_results", []) if not passed]))
            if not ok and stop_on_fail:
                self.log_warning(f"{cls.TITLE} 未通过，按配置遇失败即停")
                break
        failed = [r for r in results if not r[1]]
        self.log_info("━━━━━ 验证汇总 ━━━━━")
        for title, ok, items in results:
            self.log_info(f"  {'✓' if ok else '✗'} {title}" + (f"   未通过: {'、'.join(items)}" if items else ""))
        self.check("全部验证项通过", bool(results) and not failed,
                   f"共 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}")
        return bool(results) and not failed


class VerifyFavorites(VerifyRunner):
    ICON, TITLE = "⭐", "收藏夹（按顺序运行勾选的验证项）"
    DESC = ("把常用/正在排查的验证项勾进「收藏的验证项」（框架会记住），以后一键按顺序跑完并给汇总。"
            "加成/预设等配置在本任务里配一次即可，会同步给每个子项。")
    SAFE = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "收藏的验证项": [VerifyBackHome.TITLE, VerifyBuffState.TITLE, VerifyIdleChat.TITLE,
                             VerifyLoopReadTickets.TITLE],
            "遇失败继续": True,
        })
        self.config_description.update({
            "收藏的验证项": "勾选要收藏的验证项（按列表顺序运行）",
            "遇失败继续": "某一项失败时是否继续跑后面的",
        })
        self.config_type.update({
            "收藏的验证项": {"type": "multi_selection", "options": [c.TITLE for c in RUNNABLE]},
        })

    def verify(self):
        titles = [t for t in self.config.get("收藏的验证项", []) if t in BY_TITLE]
        self.check("收藏夹非空", bool(titles), "请在配置里勾选验证项")
        return self._run_list([BY_TITLE[t] for t in titles]) if titles else False


class VerifyAll(VerifyRunner):
    ICON, TITLE = "📦", "全量自检（所有安全项，不含战斗）"
    DESC = "按固定顺序跑全部不消耗体力/突破券的验证项（导航→加成→摸鱼→开局读票），结束时加成一定是关着的，给出汇总表。"
    SAFE = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"遇失败继续": True})
        self.config_description.update({"遇失败继续": "某一项失败时是否继续跑后面的（默认继续，拿完整汇总）"})

    def verify(self):
        return self._run_list([c for c in RUNNABLE if c.SAFE], stop_on_fail=False)


VERIFY_CLASSES = RUNNABLE + [VerifyFavorites, VerifyAll]
