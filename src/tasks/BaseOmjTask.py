"""阴阳师任务公共基类：组合主页导航/门禁、拟人化/留证与滑动双后端，提供安全执行、统计小结及通用工具。"""
import random
import re
import time
from datetime import datetime

from ok import BaseTask, og, TaskDisabledException

from src.tasks.mixins import (
    HomeNavMixin,
    HumanizeMixin,
    SwipeBackendMixin,
)


class BaseOmjTask(HomeNavMixin, HumanizeMixin, SwipeBackendMixin, BaseTask):
    """阴阳师所有业务任务的统一基类。"""

    # 是否并入「滑动方式」配置（滑动入口在 BaseOmjTask 层）；不直接滑动游戏画面的
    # 引擎类任务（计划任务/一键多任务/自动登录/自动恢复）置 False 裁掉
    SWIPE_CONFIG = True

    def _drop_config_keys(self, *keys):
        """裁剪本任务用不到的继承配置键（默认值/描述/类型三处同步移除）。

        配置项只应在界面出现于真正使用它的任务；子类对继承来但无意义的键
        统一用这里裁掉，避免界面残留无效参数。
        """
        for key in keys:
            self.default_config.pop(key, None)
            self.config_description.pop(key, None)
            self.config_type.pop(key, None)

    def after_init(self, executor=None, scene=None):
        # 滑动方式在子类配置全部就位后再并入：设置页行序跟随 default_config 的键序，
        # 这里最后注入，让极少用到的「滑动方式」固定排在设置列表末尾
        if self.SWIPE_CONFIG:
            self._init_swipe_config()
        super().after_init(executor, scene)

    # ---------- 全局对象属性代理 ----------
    @property
    def home_ui(self):
        return og.my_app.home_ui

    @home_ui.setter
    def home_ui(self, value):
        og.my_app.home_ui = value

    @property
    def logged_in(self):
        return og.my_app.logged_in

    @logged_in.setter
    def logged_in(self, value):
        og.my_app.logged_in = value

    @property
    def onetime_failed(self):
        return og.my_app.onetime_failed

    @onetime_failed.setter
    def onetime_failed(self, value):
        og.my_app.onetime_failed = value

    @property
    def schedule_failed(self):
        return og.my_app.schedule_failed

    @schedule_failed.setter
    def schedule_failed(self, value):
        og.my_app.schedule_failed = value

    @property
    def failed_task(self):
        return og.my_app.failed_task

    @failed_task.setter
    def failed_task(self, value):
        og.my_app.failed_task = value

    @property
    def pending_tasks(self):
        return og.my_app.pending_tasks

    @pending_tasks.setter
    def pending_tasks(self, value):
        og.my_app.pending_tasks = value

    def _clear_flags(self):
        self.onetime_failed = False
        self.schedule_failed = False
        self.failed_task = ""

    # ---------- 任务安全执行包装 ----------
    def run_safe(self):
        """包装 run()：统计当日活跃时长，并维护 fail_count、onetime_failed 与 failed_task。"""
        # 供自带活跃计时的任务识别当前处于 run_safe 内，避免重复累计
        self._in_run_safe = True
        t0 = time.time()
        try:
            return self._run_safe_body()
        finally:
            self._record_active(time.time() - t0)

    def _run_safe_body(self):
        # 调度器路径每轮启动前重置人类行为与统计时钟（界面直接启动的任务在各自 run() 入口重置）
        self._humanize_reset()
        if not self.logged_in:
            if not self.executor.device_manager.device_connected():
                self.log_info("游戏未启动，尝试启动...")
                if not self.start_game():
                    self.log_warning("请手动启动游戏")
                return False
            elif self.wait_until(
                condition=lambda: self.base_scene(),
                time_out=120, pre_action=lambda: self.log_page(), raise_if_not_found=False
            ):
                self.logged_in = True
                self.log_info("游戏启动成功")
            else:
                self.log_info("游戏启动失败")
                return False
        elif self.unexpected_error():
            self.log_info("出现意外错误")
        elif btns := self.find_feature('Daily_New_Cancel', box=self.B('Cancel_Box'), threshold=0.7):
            self.click(btns[0], after_sleep=0.2)
            self.log_info('关闭日常弹窗')

        try:
            result = self.run()
            if result is False:
                if self.logged_in:
                    og.my_app.fail_count[self.name] = og.my_app.fail_count.get(self.name, 0) + 1
                self.onetime_failed = True
                self.failed_task = self.name
                self.log_error(f"[{self.name}] 返回 False，fail_count={og.my_app.fail_count.get(self.name, 0)}",
                               notify=True)
                return False
            og.my_app.fail_count[self.name] = 0  # 成功归零
            return True
        except TaskDisabledException:
            self.log_info(f"[{self.name}] 已停止")
            raise
        except Exception as e:
            og.my_app.fail_count[self.name] = og.my_app.fail_count.get(self.name, 0) + 1
            self.onetime_failed = True
            self.failed_task = self.name
            self.log_error(f"[{self.name}] 异常: {e}，fail_count={og.my_app.fail_count.get(self.name, 0)}",
                           notify=True)
            return False

    # ---------- 玩法每日次数上限 ----------
    # 命中「该玩法次数已达本日上限」横幅后按游戏日（0 点换日，2026-12-03 用户定论）跨实例记录，当日不再重复进入
    _DAILY_CAP_TOAST_BOX = (0.12, 0.18, 0.78, 0.42)
    _daily_capped_areas = None   # {area: 'YYYY-MM-DD'}：按玩法记录游戏日，换日自动失效
    _stat_dict = None            # 运行统计（win/lose/timeout…）：每轮入口清零后由 _bump 懒创建

    @staticmethod
    def _game_day():
        """返回游戏日字符串（YYYY-MM-DD）。阴阳师每日 0 点刷新（用户定论，曾误作 05:00——
        旧口径会让 0:00-5:00 之间运行时误用昨天的上限记录）。"""
        return datetime.now().strftime('%Y-%m-%d')

    def _daily_capped(self, area):
        """判断当前游戏日内该玩法是否已达上限（读取类属性跨实例共享，换日自动失效）。"""
        d = (BaseOmjTask._daily_capped_areas or {}).get(area)
        return d == self._game_day()

    def _mark_daily_capped(self, area):
        """记录某玩法已达每日上限；当日首次置位时推送留证一次。"""
        today = self._game_day()
        if BaseOmjTask._daily_capped_areas is None:
            BaseOmjTask._daily_capped_areas = {}
        first = BaseOmjTask._daily_capped_areas.get(area) != today
        BaseOmjTask._daily_capped_areas[area] = today
        if first:
            self.log_warning(f"识别到「该玩法次数已达本日上限」（{area}）：今天该玩法不再恢复",
                             notify=True, screenshot=True)

    def _daily_capped_toast(self, time_out=1):
        """探测「该玩法次数已达本日上限」提示横幅，命中返回 True。
        注意：必须调用 wait_ocr，框架 self.ocr 为单帧扫描，不接受 time_out / raise_if_not_found。"""
        return bool(self.wait_ocr(match=re.compile('本日上限|次数已达'),
                                  box=self.box_of_screen(*self._DAILY_CAP_TOAST_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def _cap_hit(self, area, where, time_out=0.5):
        """点击进攻或挑战入口后探测每日上限提示；命中时记录标记、写日志并返回 True。"""
        if not self._daily_capped_toast(time_out=time_out):
            return False
        self._mark_daily_capped(area)
        self.log_info(f"{area}今日次数已达上限，{where}结束")
        return True

    def _raid_cap_hit(self, where, time_out=0.5):
        """突破专用：点击进攻后探测每日上限提示，命中则记账并返回 True。"""
        return self._cap_hit('突破', where, time_out=time_out)

    # ---------- 运行统计与小结 ----------
    # 汇总本轮战斗胜负、主动退战、休息/摸鱼、回主页与等待超时次数；每轮入口清零，结束时调用 log_summary。
    def _bump(self, key, n=1):
        """运行统计计数 +n（首计懒创建字典）。"""
        stat = self._stat_dict
        if stat is None:
            stat = self._stat_dict = {}
        stat[key] = stat.get(key, 0) + n

    def wait_until(self, condition, time_out=0, pre_action=None, post_action=None, settle_time=-1,
                   raise_if_not_found=False):
        """覆写框架 wait_until：静默超时时计入运行统计，其余行为原样透传。"""
        ret = super().wait_until(condition, time_out, pre_action, post_action, settle_time, raise_if_not_found)
        if ret is None and not raise_if_not_found:
            self._bump('timeout')
        return ret

    def log_summary(self, started_at, title="运行小结", notify=True):
        """输出本轮运行小结：耗时、战斗结果、主动退战、人类行为及恢复/超时次数；默认推送通知。"""
        stat = self._stat_dict or {}
        secs = max(0.0, time.time() - started_at)
        parts = [f"用时 {int(secs // 60)} 分 {int(secs % 60):02d} 秒"]
        fights = sum(stat.get(k, 0) for k in ('win', 'lose', 'timeout_fight'))
        if fights:
            parts.append(f"战斗 {fights} 场（胜 {stat.get('win', 0)} · 负 {stat.get('lose', 0)}"
                         + (f" · 超时 {stat['timeout_fight']}" if stat.get('timeout_fight') else '') + "）")
        if stat.get('retreat'):
            parts.append(f"主动退战 {stat['retreat']} 场")
        for key, name in (('rest', '休息'), ('idle', '摸鱼'), ('home', '回主页'), ('timeout', '等待超时')):
            if stat.get(key):
                parts.append(f"{name} {stat[key]} 次")
        self.log_info(f"📊 {title}｜" + "｜".join(parts), notify=notify)

    # ---------- 通用定位与点击工具 ----------
    def ocr_and_click(self, match, sleep: float = 0.5, time_out: float = 6, box=None,
                      random_click: bool = True, raise_if_not_found=False) -> bool:
        """在指定区域 OCR 模糊匹配文字并点击，命中返回 True，否则返回 False。
        match 可为 str 或 list[str]（合并为单个正则一次扫描）；random_click=True 时在识别框内随机点击。
        raise_if_not_found=True 时未命中会透传框架异常。"""
        if isinstance(match, str):
            match = [match]
        results = self.wait_ocr(match=re.compile('|'.join(match)), box=box, threshold=0.7,
                                time_out=time_out, raise_if_not_found=raise_if_not_found)
        if results:
            r = results[0]
            if random_click:
                rx = random.uniform(0.15, 0.85)
                ry = random.uniform(0.15, 0.85)
                self.click_box(r, relative_x=rx, relative_y=ry, after_sleep=sleep)
            else:
                self.click_box(r, after_sleep=sleep)
            self.log_info(f"OCR 命中 '{r.name}' 并点击")
            return True
        return False

    def B(self, name: str):
        """快捷获取特征搜索 Box：self.B('Home_Sign') -> Box 对象。"""
        from src.feature_boxes import BOX
        coords = BOX.get(name, BOX["full"])
        return self.box_of_screen(*coords)
