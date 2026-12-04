"""阴阳师任务公共基类：组合主页导航/门禁、拟人化/留证、滑动双后端、统计小结与每日上限记账，
提供安全执行与通用工具。"""
import random
import re
import time

from ok import BaseTask, og, TaskDisabledException

from src.tasks.mixins import (
    DailyCapMixin,
    HomeNavMixin,
    HumanizeMixin,
    StatsMixin,
    SwipeBackendMixin,
)


class BaseOmjTask(HomeNavMixin, StatsMixin, DailyCapMixin, HumanizeMixin, SwipeBackendMixin, BaseTask):
    """阴阳师所有业务任务的统一基类。

    能力构成见 mixins/：导航与门禁 HomeNavMixin、运行统计 StatsMixin（_bump/超时记账/
    log_summary）、每日上限记账 DailyCapMixin、拟人化与留证 HumanizeMixin、滑动双后端
    SwipeBackendMixin；本类只保留安全执行包装、全局对象代理与通用工具。"""

    # 是否并入「滑动方式」配置（滑动入口在 BaseOmjTask 层）；不直接滑动游戏画面的
    # 引擎类任务（计划任务/一键多任务/自动登录/自动恢复）置 False 裁掉
    SWIPE_CONFIG = True

    @staticmethod
    def _first_int(text, default=None):
        """从 OCR 文本里取第一个整数；读不到返回 default（调用方按保守策略传 0/None）。"""
        nums = re.findall(r'\d+', text or '')
        return int(nums[0]) if nums else default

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

    def info_set(self, key, value):
        # 「步骤」值加时刻前缀：信息页里 Log/Warning/Error 的滚动历史已由
        # src/ui/log_patch.py 打 [HH:MM:SS]，自定义键的当前值原本无时间信息，
        # 出问题时对不上日志时间线
        if key == '步骤' and isinstance(value, str) and value:
            value = f"[{time.strftime('%H:%M:%S')}] {value}"
        super().info_set(key, value)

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
    def fail_count(self):
        """连续失败计数字典 {任务名: 次数}；只就地增改，不提供 setter。"""
        return og.my_app.fail_count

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
                time_out=120, pre_action=lambda: self.log_page(), raise_if_not_found=False,
                # 登录等待期间整圈全帧 OCR 连扫（实测 ~152ms/帧）：命中即返不受影响，未命中轮节流
                post_action=lambda: self.sleep(0.5)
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
                    self.fail_count[self.name] = self.fail_count.get(self.name, 0) + 1
                self.onetime_failed = True
                self.failed_task = self.name
                self.log_error(f"[{self.name}] 返回 False，fail_count={self.fail_count.get(self.name, 0)}",
                               notify=True)
                return False
            self.fail_count[self.name] = 0  # 成功归零
            return True
        except TaskDisabledException:
            self.log_info(f"[{self.name}] 已停止")
            raise
        except Exception as e:
            self.fail_count[self.name] = self.fail_count.get(self.name, 0) + 1
            self.onetime_failed = True
            self.failed_task = self.name
            self.log_error(f"[{self.name}] 异常: {e}，fail_count={self.fail_count.get(self.name, 0)}",
                           notify=True)
            return False

    # ---------- 玩法每日上限与运行统计 ----------
    # 已拆分至 Mixin：每日上限记账（_game_day/_daily_capped/_mark_daily_capped/_cap_hit…）
    # 见 mixins/daily_cap.DailyCapMixin；运行统计与小结（_stat_dict/_bump/wait_until 超时
    # 记账/log_summary）见 mixins/stats.StatsMixin。

    # ---------- 通用定位与点击工具 ----------
    def ocr_and_click(self, match, sleep: float = 0.5, time_out: float = 6, box=None,
                      random_click: bool = True, raise_if_not_found=False,
                      post_action=None) -> bool:
        """在指定区域 OCR 模糊匹配文字并点击，命中返回 True，否则返回 False。
        match 可为 str 或 list[str]（合并为单个正则一次扫描）；random_click=True 时在识别框内随机点击。
        raise_if_not_found=True 时未命中会透传框架异常；post_action 透传给内部 wait_ocr 做轮询节流。"""
        if isinstance(match, str):
            match = [match]
        results = self.wait_ocr(match=re.compile('|'.join(match)), box=box, threshold=0.7,
                                time_out=time_out, raise_if_not_found=raise_if_not_found,
                                post_action=post_action)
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
