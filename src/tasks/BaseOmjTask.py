import math
import os
import random
import re
import sys
import time
from collections import deque
from datetime import datetime, timedelta
from typing import List

import numpy as np

from ok import BaseTask, Logger, og, CannotFindException, TaskDisabledException


def _ease_in_out_quad(t):
    """慢-快-慢（人手拖动最常见的速度曲线；峰值速度为平均的 2 倍）"""
    return 2 * t ** 2 if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2


def _ease_out_quad(t):
    """先快后慢（抬手前已经减速）"""
    return 1 - (1 - t) ** 2


class BaseOmjTask(BaseTask):
    def into_explore(self):
        """进探索页（按庭院皮肤选入口，失败交叉兜底另一皮肤特征）。
        v44 起委托 click_explore_entrance 单一实现——原先这里是另一份不带交叉兜底的皮肤分支复制
        （全项目 12 个调用方），home_ui 未及时置位时会选错入口且无兜底（v33 修过同类问题）。"""
        return self.click_explore_entrance(time_out=6)
    def into_town(self):
        if self.home_ui == 1:
            if not self.wait_click_feature('Home_Town', threshold=0.8,
                                           time_out=6, box=self.B('Home_Town'),
                                           raise_if_not_found=False):
                self.log_warning("找不到町中")
                return False
        elif self.home_ui == 2:
            self.sleep(1)
            self.click_rect_random((0.79, 0.45, 0.81, 0.53))
            self.log_info("进入町中")

    def click_explore_entrance(self, time_out=4):
        """进探索页：按庭院皮肤选入口特征（In_Home 会置 home_ui），失败再交叉兜底另一特征。
        收尾关加成曾写死经典庭院的 Home_Explore，狐栖归处皮肤下入口位置外观不同永远匹配不上，
        导致「找不到探索 Home_Sign」且加成没关就返回（v33 修复）。"""
        fox_box = self.box_of_screen(0.55, 0.27, 0.63, 0.44)
        if getattr(self, 'home_ui', 1) == 2:
            pairs = [('Fox_Home_Explore', fox_box), ('Home_Explore', self.B('Home_Explore'))]
        else:
            pairs = [('Home_Explore', self.B('Home_Explore')), ('Fox_Home_Explore', fox_box)]
        for name, box in pairs:
            if self.wait_click_feature(name, threshold=0.7, box=box,
                                       raise_if_not_found=False, time_out=time_out, after_sleep=1):
                return True
        return False



    # v57（借鉴同类项目 OAS / SmartOnmyoji 的拟人输入设计）：
    #   · 点击落点：围绕目标中心的截断正态（人手落点是钟形分布，边缘远少于中心），而不是均匀铺满整个按钮
    #   · 按压时长：每次随机 50~120ms（框架默认恒为 10ms——每一次触摸的按压时长都是同一个常数）
    #   · 滑动：慢-快-慢的速度曲线 + 轻微弧度（人手拖动不是匀速直线），总时长不变
    #   · 等待抖动：开启 Humanize 时任务级固定等待乘以随机系数，操作间隔不再是常数
    _CLICK_SIGMA = 0.15      # 落点标准差（占目标框尺寸的比例）
    _CLICK_RANGE = (0.15, 0.85)
    _PRESS_RANGE = (0.05, 0.12)
    # 滑动速度曲线及权重。只保留「收尾慢」的两种（抬手时速度接近 0）——先慢后快的曲线抬手瞬间速度是平均的 3 倍，
    # 会被游戏当成甩动产生惯性，翻页找预设时直接滑过头（OAS 有这一档，占 10%，对我们的用法风险大于收益）
    _EASES = (_ease_in_out_quad, _ease_out_quad)
    _EASE_WEIGHTS = (0.7, 0.3)
    _last_click_rel = (0.5, 0.5)   # 最近一次 click_box 实际使用的落点（wait_click_feature 写日志用）

    @staticmethod
    def _gauss_rel(center, sigma=0.15, lo=0.15, hi=0.85):
        """截断正态：围绕 center 的钟形分布，越界重抽，兜底回 center。"""
        for _ in range(8):
            v = random.gauss(center, sigma)
            if lo <= v <= hi:
                return v
        return min(max(center, lo), hi)

    def wait_click_feature(self, feature, *args, relative_x=None, relative_y=None, **kwargs):
        """重写框架方法：落点由 click_box 按截断正态散布在匹配框内（框架固定点中心）。
        没指定相对位置时取框中心作为散布中心；指定了就围绕指定位置散布。"""
        if relative_x is None:
            relative_x = 0.5
        if relative_y is None:
            relative_y = 0.5
        result = super().wait_click_feature(feature, *args,
                                            relative_x=relative_x,
                                            relative_y=relative_y, **kwargs)
        if result:
            self.log_info(f"随机点击相对位置: {self._last_click_rel[0]:.3f}, {self._last_click_rel[1]:.3f}")
        return result

    def wait_click_ocr(self, *args, after_sleep=0, recheck_time=0, **kwargs):
        """重写框架方法：OCR 识别后随机点击匹配框内位置，而非中心。"""
        result = super().wait_ocr(*args, **kwargs)
        if result is not None:
            rx = random.uniform(0.15, 0.85)
            ry = random.uniform(0.15, 0.85)
            self.log_info(f"随机点击相对位置: {rx:.3f}, {ry:.3f}")
            self.click_box(result, relative_x=rx, relative_y=ry, after_sleep=after_sleep)
            return result
        return None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
# region global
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
# endregion
    def run_safe(self):
        """包装 run()：管理 fail_count + onetime_failed + failed_task。"""
        # v57: 把本次运行时长记入当日活跃累计（供「每日活跃上限」使用，默认不限）
        t0 = time.time()
        try:
            return self._run_safe_body()
        finally:
            self._record_active(time.time() - t0)

    def _run_safe_body(self):
        # v49: 摸鱼/休息时钟重置。任务实例跨轮复用，不重置则隔很久再跑时上一轮的到期时间早已
        # 过去，开局第一圈就摸鱼/休息（仿真 H 场景证实）。
        # v55 更正：run_safe 只是三个调度器（TaskScheduler/AutoScheduleRunner/AutoRecover）的入口，
        # **界面点「启动」走框架 TaskExecutor.execute → task.run()，不经过这里**——所以用到的三个任务
        # （探索/突破/循环）在各自 run() 入口也重置了一次；这里那次保留给其它经调度器运行的任务
        self._humanize_reset()
        if not self.logged_in:
            if not self.executor.device_manager.device_connected():
                self.log_info("游戏未启动，尝试启动...")
                if not self.start_game():
                    self.log_warning("请手动启动游戏")
                return False
            elif self.wait_until(
                    condition=lambda:self.base_scene(),
                                        time_out=120,pre_action=lambda : self.log_page(),raise_if_not_found=False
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
                self.log_info('关闭弹窗1')
        
        try:
            result = self.run()
            if result is False:
                if self.logged_in:
                    og.my_app.fail_count[self.name] = og.my_app.fail_count.get(self.name, 0) + 1
                self.onetime_failed = True
                self.failed_task = self.name
                self.log_error(f"[{self.name}] 返回 False，fail_count={og.my_app.fail_count.get(self.name, 0)}")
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
            self.log_error(f"[{self.name}] 异常: {e}，fail_count={og.my_app.fail_count.get(self.name, 0)}")
            return False

    def _rect_random_point(self, rect, margin=0.1):
        """在矩形内取随机点（默认中间 80% 区域）。支持相对坐标元组 (x1,y1,x2,y2) 或 Box 对象。"""
        if hasattr(rect, 'x'):  # Box 对象，转相对坐标
            h, w = self.frame.shape[:2]
            rect = (rect.x / w, rect.y / h, (rect.x + rect.width) / w, (rect.y + rect.height) / h)
        x1, y1, x2, y2 = rect
        x = random.uniform(x1 + (x2 - x1) * margin, x2 - (x2 - x1) * margin)
        y = random.uniform(y1 + (y2 - y1) * margin, y2 - (y2 - y1) * margin)
        return x, y
    def click_rect_random(self, rect, margin=0.1, after_sleep=1):
        """在矩形内随机点击。"""
        x, y = self._rect_random_point(rect, margin)
        self.click_relative(x, y, after_sleep=after_sleep)
        self.log_info(f"点击{x:.2f},{y:.2f}")
# region Logged
    def log_page(self):
        if self.base_scene():
            self.logged_in = True
            return True
        if self.ocr_and_click(['进入','游戏'],3,box=self.box_of_screen(0.41, 0.78, 0.58, 0.88)):
            self.log_info("进入游戏")
            if self.base_scene():
                self.logged_in = True
                return True
        if text := self.ocr(match='公告',box=self.box_of_screen(0,0,0.24,0.81)):
            self.log_info("有公告123")
            if btns := self.find_feature('Daily_New_Cancel', box=self.B('Cancel_Box'), threshold=0.7):
                self.click(btns[0], after_sleep=0.2)
                self.log_info('关闭弹窗1')
        if self.ocr(match=re.compile('下载'),
                     box=self.box_of_screen(0.37, 0.87, 0.63, 0.96)):
            self.log_info("检测到正在下载")
            self.sleep(5)
        if self.ocr(match='切换',box=self.box_of_screen(0.38, 0.69, 0.62, 0.77)):
            self.click_relative(0.5,0.83)
            self.sleep(3)
            if self.base_scene():
                self.logged_in = True
        if self.ocr(match=re.compile('公告|扫码|下载|修复|账号'),
                    box=self.box_of_screen(0.92, 0.08, 0.99, 0.91),):
            self.click_relative(0.5, 0.83)
            self.sleep(3)
            if self.base_scene():
                self.logged_in = True
        if btns := self.find_feature('Daily_New_Cancel',
                                     box=self.B('Cancel_Box'), threshold=0.8):
            self.click(btns[0], after_sleep=0.2)
            self.log_info('关闭弹窗2')
        if btns := self.find_feature('Cancel_Old',
                                     box=self.B('Cancel_Box'), threshold=0.8):
            self.click(btns[0], after_sleep=0.2)
            self.log_info('关闭弹窗3')
        if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
            self.click(btns[0], after_sleep=0.5)
            self.log_info('点击 Back')
        if btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
            self.click(btns[0], after_sleep=0.3)
            self.log_info('点击 Home_Button')
        if res:=self.ocr(match=re.compile("确认|确定"),
                    box=self.box_of_screen(0.2,0.2,0.8,0.8)):
            self.log_info("点击确定")
            self.click(res[0], after_sleep=0.2)
        if text := self.ocr(
            match=re.compile('正在连接|断开|重新连接|其他设备'),
            box=self.box_of_screen(0.34, 0.36, 0.66, 0.65),
        ):
            msg = ' '.join(t.name for t in text)
            self.log_info(f"检测到意外弹窗: {msg}")

            if re.search('正在连接', msg):
                self.log_info("网络问题，等待10秒后重试...")
                self.sleep(10)
                self.unexpected_error()

            if re.search('断开|重新连接', msg):
                self.log_info("游戏已断开连接，重启游戏")
                self.restart_game()

            if re.search('其他设备', msg):
                self.log_info("检测到其他设备登录，重启游戏")
                self.restart_game()
    def start_game(self):
        pkg = self.executor.config.get('adb', {}).get('packages', [''])[0]
        self.log_info("→ 启动游戏...")
        try:
            self.adb_shell(
                f'monkey -p {pkg} -c android.intent.category.LAUNCHER 1',
                timeout=10,
            )
        except Exception as e:
            self.log_error(f"启动游戏失败: {e}")
            return False
        self.log_info("→ 等待游戏加载...")
        if self.wait_until(
            condition=lambda:self.base_scene(),
                                time_out=120,pre_action=lambda : self.log_page(),raise_if_not_found=False
        ):
            self.logged_in = True
            self.log_info("游戏启动成功")
            return True
        self.log_info("游戏启动失败")
        return False
    def _clear_flags(self):
        self.onetime_failed = False
        self.schedule_failed = False
        self.failed_task = ""
        
    
    def restart_game(self):
        """通过 ADB 强制停止并重新启动游戏。返回 True 表示重启成功。"""
        pkg = self.executor.config.get('adb', {}).get('packages', [''])[0]
        if not pkg:
            self.log_error("未配置 ADB packages，无法重启游戏")
            return False

        self.log_info(f"正在重启游戏 ({pkg})...")

        # 强制停止
        self.log_info("→ 停止游戏...")
        try:
            self.adb_shell(f'am force-stop {pkg}', timeout=10)
        except Exception as e:
            self.log_warning(f"force-stop 异常（可能已停止）: {e}")

        self.sleep(2)
        self.logged_in = False
        # 重新启动
        self.log_info("→ 启动游戏...")
        try:
            self.adb_shell(
                f'monkey -p {pkg} -c android.intent.category.LAUNCHER 1',
                timeout=10,
            )
            self.sleep(10)
        except Exception as e:
            self.log_error(f"启动游戏失败: {e}")
            return False
        return True

    def unexpected_error(self):
        """检测意外弹窗并处理。返回 True 表示已处理，False 表示无需处理。"""
        if text := self.ocr(
            match=re.compile('正在连接|断开|重新连接|其他设备'),
            box=self.box_of_screen(0.34, 0.36, 0.66, 0.65),
        ):
            msg = ' '.join(t.name for t in text)
            self.log_info(f"检测到意外弹窗: {msg}")

            if re.search('正在连接', msg):
                self.log_info("网络问题，等待10秒后重试...")
                self.sleep(10)
                return self.unexpected_error()

            if re.search('断开|重新连接', msg):
                self.log_info("游戏已断开连接，重启游戏")
                return self.restart_game()

            if re.search('其他设备', msg):
                self.log_info("检测到其他设备登录，重启游戏")
                return self.restart_game()

        return False

# endregion
#region Home
    def base_scene(self):
        if home := self.find_one(["Home_Store","Home_Shikigami_Chronicles"], threshold=0.8, box=self.B('bottom')):
            self.log_info("home")
            return True
        if town := self.find_feature('Home_Town', threshold=0.8, box=self.B('Home_Town')):
            self.log_info("town")
            return True

        if exploration := self.find_one(["Exploration_Delegation","Exploration_Hero","Exploration_Awake"],
                                        box=self.B('bottom')):
            self.log_info("exploration")
            return True
        else:
            return False
    def handle_coop_invite(self):
        """检测「协助悬赏封印」协作邀请弹窗，按配置自动接受（默认）或拒绝。命中返回 True。
        弹窗布局(1920x1080 实测)：标题协助悬赏封印 x0.42~0.61/y0.06~0.14，接受 (0.72~0.78, 0.66~0.72)，
        拒绝在其正下方 (0.72~0.78, 0.78~0.84)。"""
        if not self.wait_ocr(match=re.compile('协助悬赏封印'),
                             box=self.box_of_screen(0.40, 0.03, 0.65, 0.15),
                             raise_if_not_found=False, time_out=0.4):
            return False
        action = str(self.config.get("Coop Invite") or "接受").strip()
        if action not in ("接受", "拒绝"):
            action = "接受"
        self.log_info(f"检测到协助悬赏封印邀请，自动{action}")
        if self.wait_click_ocr(match=re.compile(action),
                               box=self.box_of_screen(0.60, 0.58, 0.88, 0.92),
                               raise_if_not_found=False, time_out=3, after_sleep=1.2):
            if action == "接受":
                # 接受了协作邀请要发通知提醒（会打断当前任务流程）
                self.log_info("已接受协作邀请", notify=True)
            else:
                self.log_info("已拒绝协作邀请")
        else:
            self.log_warning(f"协作邀请{action}点击失败")
        return True

    _kicked_offline = False   # v83: 被挤下线标记（首次检出置 True；门禁确认弹窗消失才清，v85）

    def _kick_check(self):
        """被挤下线检测：弹窗标题「检测到账号在其他设备登录」，匹配动词短语「在其他设备登录」
        （比泛匹配「其他设备」更具体，避免设置/账号安全类页面文字误触发）。
        v83（用户定案）：检测到 → 推送+留证截图 → 置标记 → 抛异常终止当前任务；
        **不点「确定」**——14:43 实测点了之后 PC 客户端整个退出（窗口 exists:0），等于替用户
        关游戏；弹窗留在屏幕上由用户处理（附加好处 v85 用户指出：误启动其它任务时门禁立即
        检出同一状态、立刻终止）。close_buff_after_task 见标记跳过收尾（死窗口上盲跑只会乱点，
        14:43 日志盲试了 40 秒）。标记只在门禁扫描确认弹窗消失后才清（v85）→ 同一次被挤事件
        跨任务/跨重试只推送一次；用户处理完后的再次被挤是新事件、会重新推送。"""
        if self.ocr(match=re.compile('在其他设备登录'),
                    box=self.box_of_screen(0.25, 0.35, 0.75, 0.55)):
            if not self._kicked_offline:
                self._kicked_offline = True
                self.log_warning("检测到账号在其他设备登录（被挤下线），任务终止；游戏留在此弹窗，"
                                 "回来后请自行处理", notify=True, screenshot=True)
            raise RuntimeError("检测到账号在其他设备登录，任务终止")

    def _dismiss_stamp_popup(self):
        """关闭「印记获得」成就/印记弹窗（2026-12-01_18-46 实证：标题在屏中 x0.40~0.58/y0.27~0.37）。
        点击左上空白关闭，禁点屏幕中心。"""
        if not self.ocr(match=re.compile('印记获得'),
                        box=self.box_of_screen(0.35, 0.24, 0.65, 0.42)):
            return False
        self.log_info("检测到「印记获得」弹窗，自动关闭")
        self.click_rect_random((0.12, 0.15, 0.24, 0.25), after_sleep=0.6)
        return True

    def _coop_gate(self):
        """弹窗拦截门禁（协作邀请 + 被挤下线 + 印记获得）。挂载点：
        1. 所有点击/滑动类原语（click/swipe 等覆写）；
        2. ocr/find_feature 覆写（框架 wait_ocr/wait_feature 的每轮轮询走 self 分发，
           因此纯等待阶段没有点击也会持续检测，长等待不再被弹窗白白卡满超时）。
        2.0 秒节流（v70 用户定：等待轮询期间的大框 OCR 开销从约 10% 再降到约 5%；代价是
        邀请/被挤下线的检出延迟最坏从 ≤1s 变 ≤2s，可接受），_coop_busy 防重入。
        v67：_raid_retreat_once（退四/降级退战链）内挂起本门禁——22:16 日志逐段计时单次退战
        中位 13.05s，链内每秒一次的 0.4×0.52 屏大框门禁 OCR 纯开销约 3-4 秒；链内来的邀请/
        被挤下线最多延迟一张卡的时间，链结束后的下一个有门禁调用立即检出。"""
        if getattr(self, '_coop_gate_suspend', False):
            return
        if getattr(self, '_coop_busy', False):
            return
        now = time.time()
        if now - getattr(self, '_coop_last_scan', 0.0) < 2.0:
            return
        self._coop_last_scan = now
        self._coop_busy = True
        try:
            # 单次 OCR 同时覆盖协作邀请标题（顶部）、被挤下线标题（中屏）与「印记获得」弹窗（中屏），
            # 不增加额外 OCR 次数；命中后各处理函数内部用紧凑框复核再点击，宽框误报不会误点
            hit = self.ocr(match=re.compile('协助悬赏封印|在其他设备登录|印记获得'),
                           box=self.box_of_screen(0.30, 0.03, 0.70, 0.55))
            if hit:
                texts = ' '.join(t.name for t in hit)
                if '协助悬赏封印' in texts:
                    self.handle_coop_invite()
                elif '在其他设备登录' in texts:
                    self._kick_check()
                elif '印记获得' in texts:
                    self._dismiss_stamp_popup()
            elif getattr(self, '_kicked_offline', False):
                # v85: 门禁扫描确认被挤下线弹窗已消失（用户处理完/重新登录）→ 事件结束清标记，
                # 之后的再次被挤是新事件、会重新推送。v83 曾在每轮运行入口盲清——调度重试时
                # 弹窗还在，会把同一事件当新事件再推一次（推送刷屏），此为正确替代
                self._kicked_offline = False
        finally:
            self._coop_busy = False

    def ocr(self, *args, **kwargs):
        # 框架 wait_ocr/wait_click_ocr 的每轮轮询都走 self.ocr（self 分发），挂上门禁后
        # 纯等待阶段（无点击）也能持续检测弹窗；_coop_gate 内部用 busy 标志防递归
        self._coop_gate()
        return super().ocr(*args, **kwargs)

    def find_feature(self, *args, **kwargs):
        # wait_feature/wait_click_feature 轮询走 self.find_one -> self.find_feature，同样挂门禁
        self._coop_gate()
        return super().find_feature(*args, **kwargs)

    def click(self, *args, **kwargs):
        self._coop_gate()
        # v57: 框架默认按下 10~20ms 就抬起——每次触摸的按压时长都是同一个常数（真人手指 50~150ms，每次不同）。
        # 全项目的点击最终都汇到这里；调用方没有特意指定按压时长（仍是框架默认的短按）时换成随机值，
        # 已经是随机值（>30ms）的原样透传，不会二次随机
        dt = kwargs.get('down_time')
        if dt is None or dt <= 0.03:
            kwargs['down_time'] = random.uniform(*self._PRESS_RANGE)
        return super().click(*args, **kwargs)

    def right_click(self, *args, **kwargs):
        self._coop_gate()
        return super().right_click(*args, **kwargs)

    def middle_click(self, *args, **kwargs):
        self._coop_gate()
        return super().middle_click(*args, **kwargs)

    def middle_click_relative(self, *args, **kwargs):
        self._coop_gate()
        return super().middle_click_relative(*args, **kwargs)

    def swipe_relative(self, *args, **kwargs):
        self._coop_gate()
        return super().swipe_relative(*args, **kwargs)

    def in_home_and_back(self):

        if self.In_Home():
            self.log_info("在主页")
        else:
            self.log_info("不在主页")
            self.Back_Home()
        return True
    def In_Home(self):
        want = self.find_one(["Daily_New_Cancel"], threshold=0.8, box=self.box_of_screen(0.57, 0.12, 0.66, 0.24))
        if want:
            self.log_info("悬赏封印")
            if self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                       box=self.box_of_screen(0.57, 0.12, 0.66, 0.24),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_info("关闭悬赏封印")
                self.sleep(1)
        idle = self.find_one(["Home_Idle_setting","Home_Idle_Chat"], threshold=0.75,
                             box=self.box_of_screen(0.01, 0.02, 0.26, 0.15))
        if idle:
            self.log_info("闲庭模式")
            if self.wait_click_feature('Home_Idle_Back', threshold=0.7,
                                           box=self.box_of_screen(0.01, 0.02, 0.26, 0.15),
                                           raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_info("退出闲庭模式")
                self.sleep(1)
        self.log_info("寻找町中")
        # v55: 主页探测改以狐皮**静态装饰** Fox_Home_Feature 为主判据（_find_home_features）。
        # 此前（上游与 v44）靠飘动的探索灯笼 Fox_Home_Explore @0.8 + 轮询等它飘过高分的那一帧：
        # 两天日志 72 次探测里 41 次(61%) 耗时 >1.5s（中位 2.0s、最长 5.5s），4 次 6s 内都没等到
        # 掉进 40s 回主页循环（即用户看到的「寻找町中」卡住）。32 张真实截图实测：静态装饰主页
        # 0.97~0.98 / 非主页最高 0.70，首帧即中；灯笼主页 0.52~0.79 / 非主页 0.53，无区分度且逐帧波动。
        # 一次全屏多模板扫描；wait_until 返回条件真值，settle_time=0 首个命中帧即回。
        hits = self.wait_until(self._find_home_features, time_out=3, settle_time=0, raise_if_not_found=False)
        town = town1 = None
        fox_feature = next((b for b in hits if b.name == self._HOME_STATIC_FEATURE), None) if hits else None
        fox = next((b for b in hits if b.name == 'Fox_Home_Explore'), None) if hits else None
        if fox_feature is not None or fox is not None:
            self.home_ui = 2
            self.log_info("Fox")
            if fox_feature is not None:
                town = fox_feature  # 静态装饰可见 = 庭院正常显示
            else:
                # 只有灯笼命中：紧框(0.55-0.63/0.27-0.44)内=入口在标准位；仅宽框可见=庭院偏位/遮挡，
                # 沿用原 town1→reset() 恢复路径（按命中框中心位置区分）
                w, h = self.frame.shape[1], self.frame.shape[0]
                cx, cy = (fox.x + fox.width / 2) / w, (fox.y + fox.height / 2) / h
                if 0.55 <= cx <= 0.63 and 0.27 <= cy <= 0.44:
                    town = fox
                else:
                    town1 = fox
        elif hits:
            town = hits[0]  # Home_Town / Home_Explore 任一命中即经典庭院（列表按置信度序）
            self.home_ui = 1
            self.log_info("Home")
        if town is None and town1 is None:
            town1 = self.find_one(["Home_Town", "Home_Explore"], threshold=0.8, box=self.B('Home_Exp'))
            if town1:
                self.home_ui = 1
                self.log_info("Home")
        # v60w：删掉底栏扫描前的固定 sleep(1)——庭院装饰命中即主页已渲染完成，底栏同帧可见；
        # 真有卷轴收起的情况走下方「卷轴没有打开」分支自愈（点开卷轴后复核），In_Home 调用极频
        # （每次 Back_Home 台阶/入口检查都进来），1 秒×每次日积月累
        home = self.find_one(["Home_Store","Home_Shikigami_Chronicles","YinYang_Lodge"], threshold=0.75, box=self.B('bottom'))




        if town and home:
            self.log_info("主页")
            return True
        elif town and (not home):
            self.log_info("卷轴没有打开")
            self.sleep(0.5)
            self.click_relative(0.94, 0.89,after_sleep=1)
            if  self.find_one(["Home_Store","Home_Shikigami_Chronicles","YinYang_Lodge"], threshold=0.75, box=self.B('bottom')):
                return True
        elif town1 and home:
            if self.reset():
                return True
        elif town1 and (not home):
            self.log_info("卷轴没有打开,而且角色位置不是很对")
            self.sleep(0.5)
            self.click_relative(0.94, 0.89,after_sleep=1)
            if home := self.find_one(["Home_Store","Home_Shikigami_Chronicles","YinYang_Lodge"], threshold=0.75, box=self.B('bottom')):
                if self.reset():
                    return True
        elif home:
            if self.reset():
                return True
        return False

    def _dismiss_exit_confirm(self, time_out=1):
        """退出/操作确认弹窗兜底：Confirm_Ocr 模板是「确认」形态，部分弹窗按钮是「确定」匹配不上
        （探索左上角退出确认弹窗曾因此无人点击，卡死在回主页循环直到手动停止）。
        OCR 在按钮行兜底点击；y≥0.55 避开含「确定」二字的弹窗正文（刷新弹窗 v15 教训）。
        v60w：默认等待 2s→1s——确认弹窗在点击后即时渲染，1 秒内首轮扫描必中；更慢的弹窗由
        In_Home 失败后的第二次兜底与 Back_Home_loop 接住，不丢。"""
        if self.wait_click_ocr(match=re.compile('确定|确认'), box=self.box_of_screen(0.35, 0.55, 0.85, 0.78),
                               raise_if_not_found=False, time_out=time_out, after_sleep=1):
            self.log_warning("OCR 兜底点击确定/确认关闭弹窗")
            return True
        return False

    def _back_home_after_task(self):
        """任务收尾的回主页（v60k）：正常情况 Back_Home 一次到位（已在主页时快速返回）。
        若恰好被「手动停止」打断——框架的停止异常（TaskDisabledException）只在首次抛出并清掉
        current_task，之后交互不再拦（ok/task/TaskExecutor.py check_enabled）——补一次。
        Back_Home 自己确认无法恢复时会告警+推送（返回 False），那种情况不重试，避免重复推送。"""
        try:
            self.Back_Home()
        except Exception as e:
            self.log_info(f"收尾回主页被打断（{type(e).__name__}，多半是刚点了停止任务），补试一次")
            try:
                self.Back_Home()
            except Exception:
                self.log_warning("收尾回主页补试也被打断，不再重试")

    def Back_Home(self):
        """快速路径：Home_Button → Back → Home_Button。"""
        self.log_info('进入backhome')
        self._bump('home')  # v60 运行小结：回主页次数
        self.remember_frame()  # v60 留证：回主页多半是事情不对的时刻，留一帧
        if btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
            self.click_rect_random(btns[0])
            # self.click(btns[0], after_sleep=2)
            self.log_info('点击 Home_Button')
            # v41: 先快速消可能的退出确认弹窗再探测主页——原顺序是先 In_Home 后消弹窗，
            # 弹窗遮挡时 In_Home 全套探测（2×3s Fox + 3s 町中 + 底栏）13s+ 全部无效，
            # 消弹窗还要再等 5s，实测弹窗挂 15s 无人点（01:53 日志）
            self._dismiss_exit_confirm()
            if self.In_Home():
                return True
            self._dismiss_exit_confirm()  # 探测失败=仍在过渡或弹窗未消干净，再兜一次
        self.sleep(0.3)
        if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
            self.click_rect_random(btns[0])
            # self.click(btns[0], after_sleep=0.5)
            self.log_info('点击 Back')
            self._dismiss_exit_confirm()
            if self.In_Home():
                return True
            self._dismiss_exit_confirm()
        self.sleep(0.3)
        if btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
            self.click_rect_random(btns[0])
            self.log_info('点击 Home_Button')
            self._dismiss_exit_confirm()
            if self.In_Home():
                return True
            self._dismiss_exit_confirm()
        if self.Back_Home_loop():
            return True
        else:
            self.log_warning("无法回到主页，可能出现未知错误，尝试重启")
        if self.wait_until(
                    condition=lambda:self.base_scene(),
                                        time_out=60,pre_action=lambda : self.log_page(),raise_if_not_found=False
                ):
            self.logged_in = True
            self.log_info("游戏启动成功")
            # v55: 成功恢复要返回 True——此前掉到函数末尾返回 None，调用方（Alone_battle 的
            # elif Back_Home()、验证项「Back_Home 返回成功」）把一次成功的恢复当成失败；
            # 下方重启分支的成功路径本来就是 return True
            return True
        else:
            self.log_warning("出现未知错误！重启")
            self.restart_game()
            if self.wait_until(
                    condition=lambda: self.base_scene(),
                    time_out=120, pre_action=lambda: self.log_page(), raise_if_not_found=False
            ):
                self.logged_in = True
                return True
            else:
                # v60: 到这一步任务已经不可能自己恢复了（此前只有一行日志，无人值守时等于静默停摆）——
                # 发桌面/推送通知，并把最近几帧留作现场
                self.log_warning("无法恢复，请手动查看情况", notify=True, screenshot=True)
                self.dump_evidence("无法恢复")
                return False

    def Back_Home_loop(self):
        """顽固路径：循环消弹窗直到回到主页。"""
        self.log_info('进入backhome循环')

        cancel_box = self.box_of_screen(0.5, 0, 1, 0.5)

        def try_back():
            # v44: 两个取消弹窗模板同框同阈值，合并为一次多模板扫描（原为两次串行全帧扫描）
            if btns := self.find_feature(['Daily_New_Cancel', 'Cancel_Old'],
                                          box=cancel_box, threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('关闭弹窗')
                return
            elif self._dismiss_exit_confirm(time_out=1):
                return
            elif btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('点击 Back')
                return
            elif btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('点击 Home_Button')
            else:
                #如果卡在战斗失败 点击应该有用
                self.click_relative(0.2,0.2,after_sleep=0.1)
                self.click_relative(0.2, 0.2, after_sleep=0.1)
        return self.wait_until(
            self.In_Home,
            time_out=40,
            post_action=try_back,
            raise_if_not_found=False,
        )

    # ---------- 伪装人类：摸鱼+休息（v48 时间制反检测层） ----------
    # 单次点击早已全量随机化（click_relative/click_box/swipe 抖动+插值），但长时间刷同一
    # 内容的整体节奏仍是比微观抖动更明显的脚本特征。v46 的按概率/按场数触发已废弃——
    # 突破一场 ~45s、困28 普通怪实测单场仅 16s，按次数算会让休息频率随内容速度失衡——
    # 统一改时间制：Humanize 配置 "1,10,25" = 开启，每隔 10~25 分钟一次（与战斗快慢无关）：
    #   · 在主页（循环轮边界 / 探索→突破过渡）：idle_humanize 摸鱼（聊天/闲逛/式神录/发呆）
    #   · 在战斗间隙（圈末/突破场间）：_grind_rest 短休 20~60 秒（BaseBattleTask）
    # v49: 两者各用独立到期时钟（_idle_next_at / _rest_next_at）。v48 让二者共享一个时钟，
    # 高频的 _grind_rest（每圈/每场都检查）总是先把额度用掉，主页摸鱼几乎永远轮不到
    # （仿真：57 分钟 0 次摸鱼）。两时钟都在每次运行入口重置（探索/突破/循环任务各自的 run()；
    # run_safe 里那次只覆盖调度器路径——界面启动不经过 run_safe，v55 更正）。
    # 每个动作的退出与回归路径单一出口 _idle_recover（完整 in_home_and_back：主页探测失败
    # 走 Back_Home 恢复）。
    # v59 单人/多人统一闸门 humanize_allowed：休息、摸鱼、等待抖动只在"没有人在等我"的会话里做。
    #   单人模式（UserStatus=单人）→ 开启 Humanize 后全部生效
    #   队长 / 队员（带着好友打）→ 一律不做：停下来队友会干等，也是队友眼中最显眼的异常行为；
    #     输入层的落点散布/按压时长/滑动曲线不在此列（它们不拖慢节奏，且真人队友的输入本来也带这些）
    #   任务本身是多人玩法（TEAM_SESSION，如狩猎战）→ 同样一律不做
    # 上游 RandomSleep 的按次数休息机制已移除，所有战斗任务统一走 _grind_rest。

    # 主页特征（In_Home 与 _home_visible 共用一次全屏扫描 _find_home_features）：
    #   Fox_Home_Feature  狐皮左上静态装饰 —— 主判据，主页 0.97~0.98 / 非主页最高 0.70 → 阈值 0.85，首帧即中
    #   Fox_Home_Explore  狐皮探索灯笼 —— 飘动动画，主页 0.52~0.79 逐帧波动，仅作后备（@0.8）
    #   Home_Town / Home_Explore  经典庭院（@0.8）
    # （32 张真实截图 + 两天日志实测，见 In_Home 注释）
    _HOME_STATIC_FEATURE = 'Fox_Home_Feature'
    _HOME_STATIC_THRESHOLD = 0.85
    _HOME_PROBE_FEATURES = ['Fox_Home_Feature', 'Fox_Home_Explore', 'Home_Town', 'Home_Explore']
    _IDLE_CLOCK = '_idle_next_at'
    _REST_CLOCK = '_rest_next_at'

    def _find_home_features(self):
        """一次全屏多模板扫描找主页特征；静态装饰单独用更高阈值。返回命中框列表（可能为空）。"""
        hits = self.find_feature(self._HOME_PROBE_FEATURES,
                                 box=self.box_of_screen(0.0, 0.0, 1.0, 1.0), threshold=0.8)
        return [b for b in hits
                if b.name != self._HOME_STATIC_FEATURE or b.confidence >= self._HOME_STATIC_THRESHOLD]

    def _humanize_gap_minutes(self):
        """解析 Humanize 配置（"1,10,25"）→ (下限, 上限) 分钟；关闭或格式非法返回 None。"""
        parts = str(self.config.get("Humanize") or "").split(",")
        if len(parts) == 3 and parts[0].strip() == "1":
            try:
                lo, hi = float(parts[1]), float(parts[2])
                if 0 < lo <= hi:
                    return lo, hi
            except ValueError:
                pass
        return None

    def _humanize_reset(self):
        """清空两个到期时钟（每轮运行入口调用）：下一次 humanize_due 重新排期，开局不立刻摸鱼/休息。
        v60：同时清空本轮运行统计与留证配额缓存（见 _bump / snapshot）。
        v60q：顺带清掉挑战时限的计时起点（BaseBattleTask._time_up），任务实例跨次复用不带旧钟。
        v60s：以及收尾跳休的一次性日志标记。"""
        self._idle_next_at = None
        self._rest_next_at = None
        self._stat_dict = {}
        self._evidence_left = None
        self._time_limit_start = None
        self._attack_budget = None
        self._rest_skip_logged = False
        # v85: 被挤下线标记不再在运行入口清（入口盲清会让调度重试把同一事件当新事件重复推送）；
        # 改由门禁扫描确认弹窗已消失时清（见 _coop_gate 的 elif 分支）

    # ---------- 玩法每日次数上限（v92，探索 v88 标记的通用化） ----------
    # 「该玩法次数已达本日上限，请明天再来！」toast 是游戏通用横幅（位置固定在屏幕同一层）：
    # v88 困28点怪/点「探索」实锤（15:41 截图，x0.32~0.69/y0.315~0.35）；v92 用户实测突破点
    # 「进攻」同样弹。各玩法在点完「进攻/探索」后探一次，命中即置标记并干净收尾。

    _DAILY_CAP_TOAST_BOX = (0.12, 0.18, 0.78, 0.42)
    _daily_capped_areas = None   # {area: 'YYYY-MM-DD'}：按玩法记标记；日期就是生命周期（换日自动失效，无需清理）

    def _daily_capped(self, area):
        """今日该玩法是否已命中每日次数上限标记（同日有效；跨日残留自动失效）。"""
        d = (getattr(self, '_daily_capped_areas', None) or {}).get(area)
        return d == time.strftime('%Y-%m-%d')

    def _mark_daily_capped(self, area):
        """置某玩法的每日上限标记；当日首次置位推送留证一次（幂等，不刷屏）。"""
        today = time.strftime('%Y-%m-%d')
        if getattr(self, '_daily_capped_areas', None) is None:
            self._daily_capped_areas = {}
        first = self._daily_capped_areas.get(area) != today
        self._daily_capped_areas[area] = today
        if first:
            self.log_warning(f"识别到「该玩法次数已达本日上限」（{area}）：今天该玩法不再恢复",
                             notify=True, screenshot=True)

    def _daily_capped_toast(self, time_out=1):
        """探测「该玩法次数已达本日上限」toast 是否在屏。正则整词匹配，上方滚动活动横幅不会误中。
        ⚠️ 必须走 wait_ocr：框架 self.ocr 是单帧即时扫描，不收 raise_if_not_found/time_out
        （v92 发现：传了会当场 TypeError——sim 桩直接覆写 ocr 把这个契约差异捂住了）。"""
        return bool(self.wait_ocr(match=re.compile('本日上限|次数已达'),
                                  box=self.box_of_screen(*self._DAILY_CAP_TOAST_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def _cap_hit(self, area, where, time_out=0.5):
        """通用：点完「进攻/挑战/探查」类入口后探一次上限 toast；命中 → 置标记+记日志，
        返回 True（调用方按标记干净收尾）。area=玩法名（突破/探索/契灵），where=阶段文案。"""
        if not self._daily_capped_toast(time_out=time_out):
            return False
        self._mark_daily_capped(area)
        self.log_info(f"{area}今日次数已达上限，{where}结束")
        return True

    def _raid_cap_hit(self, where, time_out=0.5):
        """突破专用（v92）：点完「进攻」后探一次上限 toast；命中 → 置标记+记日志，返回 True（调用方收尾）。"""
        return self._cap_hit('突破', where, time_out=time_out)

    TEAM_SESSION = False    # 任务本身是多人玩法（没有 UserStatus 配置也不是单人），如狩猎战；由任务类置 True

    def humanize_allowed(self):
        """单人/多人统一闸门（v59）：休息（_grind_rest）、摸鱼（idle_humanize）、等待抖动（sleep）只在
        "没有人在等我"的会话里做。队长/队员（配置了 UserStatus 且不是单人）和多人玩法（TEAM_SESSION）→ False。"""
        if self.TEAM_SESSION:
            return False
        return str(self.config.get("UserStatus") or "单人") == "单人"

    def humanize_due(self, clock=_REST_CLOCK):
        """时间制到期判断：该时钟首次调用排期一个随机间隔后（不在开局立刻触发），到期返回 True。
        不在主页跳过时不消费额度（下个边界再试）；消费一律走 humanize_done。
        多人会话（humanize_allowed=False）恒 False 且不排期——_grind_rest / idle_humanize 在
        队长、队员、多人玩法里永远不会停下来。"""
        gap = self._humanize_gap_minutes()
        if gap is None or not self.humanize_allowed():
            return False
        nxt = getattr(self, clock, None)
        if nxt is None:
            setattr(self, clock, time.time() + random.uniform(*gap) * 60)
            return False
        return time.time() >= nxt

    def humanize_done(self, clock=_REST_CLOCK):
        """消费本次人类行为额度并排期下一次随机间隔。"""
        gap = self._humanize_gap_minutes()
        if gap is not None and self.humanize_allowed():
            setattr(self, clock, time.time() + random.uniform(*gap) * 60)
            self._bump('rest' if clock == self._REST_CLOCK else 'idle')  # v60 运行小结

    def sleep(self, timeout):
        """v57 拟人等待抖动（Humanize 开启且单人会话时生效）：≥0.25s 的任务级等待乘以随机系数。
        原先各处固定的 0.5/1.0 秒停顿，让「两次可观测操作之间的间隔」几乎是常数（只剩扫描耗时的那点波动），
        而真人的操作间隔是宽分布的。<0.25s 的等待不动；≥30s 的长等待只向上 ×1.0~1.2——
        它们多半是「至少等到某个时刻」（如刷新冷却），不能提前。平均多花约 10% 的等待时间（约总时长 3%）。
        v59: 队长/队员/多人玩法不抖动——v57 这里只看了 Humanize 开关，探索切到队长模式时照样生效，
        队长每步平均慢 10%、全队跟着等（见 humanize_allowed）"""
        if timeout >= 0.25 and self._humanize_gap_minutes() is not None and self.humanize_allowed():
            timeout *= random.uniform(1.0, 1.2) if timeout >= 30 else random.uniform(0.9, 1.3)
        return super().sleep(timeout)

    # ---------- 宏观作息（v57，借鉴同类项目 OAS 的「防风控作息看守器」；默认全部关闭） ----------
    # 24 小时不间断、每天都一样的运行强度，是比任何点击抖动都显眼的宏观特征。两个开关是每个任务的配置项
    # （与 Humanize 同处）；循环任务在每轮开头、调度器在启动每个子任务前检查：
    #   Rest Window         夜间休息窗，如 "2:00-8:00"（跨夜写 "23:30-6:30"）；处在窗口内就不开工，原地等到窗口结束
    #   Daily Active Hours  每日活跃上限（小时，0=不限）：当天累计运行达到上限后长休息 Long Rest Minutes，再清零继续
    # 累计时长在进程内共享（所有任务实例、调度器与被调度任务之间），应用重启后重新计数。
    _SCHEDULE_STATE = {'date': None, 'active': 0.0}

    @staticmethod
    def _hm_range(text):
        """'2:00-8:00' → ((2, 0), (8, 0))；空或格式非法 → None（=关闭）。"""
        m = re.match(r'^\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*[-~—至到]\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*$',
                     str(text or ''))
        if not m:
            return None
        h1, m1, h2, m2 = map(int, m.groups())
        if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59 or (h1, m1) == (h2, m2):
            return None
        return (h1, m1), (h2, m2)

    def _record_active(self, seconds):
        """把一次运行的时长记入当天的活跃累计（状态在类属性 _SCHEDULE_STATE 上，所有任务实例共享）。"""
        state = BaseOmjTask._SCHEDULE_STATE
        today = datetime.now().date()
        if state['date'] != today:
            state['date'] = today
            state['active'] = 0.0
        state['active'] += max(0.0, seconds)

    def _num_config(self, key, default):
        try:
            return float(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _schedule_wake(self, now=None):
        """→ (该休息到的时间点 datetime 或 None, 原因文本)。有副作用：触发长休息时把当日累计清零。"""
        now = now or datetime.now()
        wake, why = None, ''
        rng = self._hm_range(self.config.get("Rest Window"))
        if rng:
            (h1, m1), (h2, m2) = rng
            cur, start, end = now.hour * 60 + now.minute, h1 * 60 + m1, h2 * 60 + m2
            in_window = start <= cur < end if start < end else (cur >= start or cur < end)   # 同日窗 / 跨夜窗
            if in_window:
                wake = now.replace(hour=h2, minute=m2, second=0, microsecond=0)
                if wake <= now:
                    wake += timedelta(days=1)
                why = '夜间休息窗'
        today = now.date()
        if self._SCHEDULE_STATE['date'] != today:
            self._SCHEDULE_STATE['date'] = today
            self._SCHEDULE_STATE['active'] = 0.0
        limit = self._num_config("Daily Active Hours", 0)
        if limit > 0 and self._SCHEDULE_STATE['active'] >= limit * 3600:
            until = now + timedelta(minutes=max(1.0, self._num_config("Long Rest Minutes", 120)))
            wake = max(wake, until) if wake else until
            why = f'当日活跃已满 {limit:g} 小时，长休息'
            self._SCHEDULE_STATE['active'] = 0.0
        if wake is not None and (wake - now).total_seconds() < 60:
            wake = None                                          # 马上就结束的窗口不值得进休息
        return wake, why

    def humanize_schedule_blocked(self, now=None):
        """非阻塞版（每秒触发的调度器用）：现在是否应当休息。返回 (是否休息, 原因文本)。"""
        wake, why = self._schedule_wake(now)
        return (False, '') if wake is None else (True, f'{why}，休息到 {wake:%m-%d %H:%M}')

    def humanize_schedule_pause(self, now=None):
        """阻塞版（长循环任务在轮边界调用）：处在夜间休息窗、或当日活跃已到上限 → 原地休息
        （每 30 秒检查一次停止），返回实际休息的秒数；不需要休息返回 0。默认两项都关闭，直接返回 0。"""
        wake, why = self._schedule_wake(now)
        if wake is None:
            return 0.0
        total = max(0.0, (wake - (now or datetime.now())).total_seconds())
        self.log_info(f"作息：{why}，休息到 {wake:%m-%d %H:%M}（随时可停止）", notify=True)
        done = 0.0
        while done < total and self.enabled:
            step = min(30.0, total - done)
            super().sleep(step)                          # 不走抖动：作息休息按准确时长
            done += step
        self.log_info(f"作息：休息结束（{done / 60:.0f} 分钟）")
        return done

    def _home_visible(self, time_out=2.0):
        """轻量主页判定（无副作用，摸鱼动作的前置/收尾验证）：任一主页特征可见即 True
        （与 In_Home 同一扫描 _find_home_features；v55 起首帧即回，不再等灯笼飘动）。"""
        return bool(self.wait_until(self._find_home_features, time_out=time_out, settle_time=0,
                                   raise_if_not_found=False))

    IDLE_ACTIONS = ('chat', 'wander', 'shikigami', 'stare')
    IDLE_LABELS = {'chat': '开聊天围观', 'wander': '庭院闲逛',
                   'shikigami': '瞄一眼式神录', 'stare': '原地发呆'}

    def idle_humanize(self, force=None):
        """时间制摸鱼：Humanize 间隔到期且确认在主页时，做一次随机小动作（动作/时长全随机）。
        只应在天然停顿点调用；不在主页不产生任何点击，绝不干扰正常流程。
        force（v51，验证任务用）：None=按时间制；True=无视时钟立即随机一个；字符串=立即做指定动作。
        强制执行不消耗摸鱼时钟。返回 (动作名, 结果说明)；没执行时动作名为 None、说明为原因。"""
        if force is None:
            if not self.humanize_due(self._IDLE_CLOCK):
                return None, 'not_due'
        elif not isinstance(force, str) or force not in self.IDLE_ACTIONS:
            force = ''
        if not self._home_visible():
            self.log_info("摸鱼到期但未确认在主页" + ("，保留额度下个边界再试" if force is None else "，跳过"))
            return None, 'not_home'
        action = force or random.choice(self.IDLE_ACTIONS)
        self.log_info(f"摸鱼：{self.IDLE_LABELS[action]}")
        status = ''
        try:
            status = getattr(self, '_idle_' + action)() or ''
        finally:
            self._idle_recover()
            if force is None:
                self.humanize_done(self._IDLE_CLOCK)
        return action, status

    def _idle_recover(self):
        """摸鱼动作统一收尾（退出/回归单一出口）：完整主页探测（In_Home 会顺手处理悬赏/闲庭
        等已知覆盖层），不在主页则 Back_Home 恢复。"""
        if self.chat_panel_open(1.0):
            # 聊天面板是左半屏浮层，开着时主页底栏照常可见 → In_Home/_home_visible 都判不出来，
            # 只能在这里显式兜一层（_idle_chat 自己的关闭梯子都失败才会走到这）
            self.log_warning("摸鱼收尾时聊天面板仍开着，再点一次收起按钮")
            self.click_relative(*self._CHAT_COLLAPSE, after_sleep=1.0)
            if self.chat_panel_open(1.0):      # 「◀」没关上才再点气泡（关上了再点气泡会重新打开）
                self.click_relative(*self._CHAT_BUBBLE, after_sleep=1.0)
        self.in_home_and_back()

    # ---------- 留证截图（v60，借鉴 OAS 的「错误现场包」与桌面版助手的异常截图） ----------
    # 此前只有验证任务会存图；正式任务里"事后说不清画面长什么样"的节点（2026-11-30 12:45 寮页锁图标两种都没认出、
    # 6 胜后卡片未破）全靠用户事后手动截图。现在：
    #   snapshot(label)      把执行器缓存的当前画面交给框架的后台线程存成
    #                        <应用目录>/screenshots/evidence/<任务名>/<时间>_<标签>.png（不阻塞任务；框架按 7 天 / 300MB 清理）
    #   remember_frame()     循环边界调用，内存里留最近 _EVIDENCE_FRAMES 帧（半分辨率）
    #   dump_evidence(...)   终止性失败时把这几帧一起存下来
    # 配置「Evidence Shots」=0 关闭。留证目录里的文件总数封顶 _EVIDENCE_CAP：框架的清理规则是
    # 「screenshots/ 超过 300MB 就整个清空」，会连用户手动截的校准素材一起清掉，所以宁可自己封顶。
    _EVIDENCE_CAP = 150
    _EVIDENCE_FRAMES = 3

    def _evidence_enabled(self):
        _ev = self.config.get("Evidence Shots", True)
        return _ev if isinstance(_ev, bool) else str(_ev).strip().lower() in ("1", "true")

    def _evidence_take(self):
        """留证配额还有没有：有则扣 1 返回 True。只在每轮运行首次调用时数一次目录（_humanize_reset 清缓存）。"""
        left = getattr(self, '_evidence_left', None)
        if left is None:
            try:
                base = os.path.dirname(os.path.abspath(sys.argv[0])) or os.getcwd()
                folder = os.path.join(base, 'screenshots', 'evidence')
                left = self._EVIDENCE_CAP - sum(len(fs) for _, _, fs in os.walk(folder))
            except Exception:
                left = self._EVIDENCE_CAP
        self._evidence_left = max(0, left - 1)
        return left > 0

    def snapshot(self, label=""):
        """留证截图（见上方说明）。验证任务混入（VerifyMixin）会覆盖它，把画面写到 verify_shots/。"""
        if not self._evidence_enabled() or not self._evidence_take():
            return None
        try:
            if getattr(getattr(self, 'executor', None), 'frame', None) is None:
                return None
            # BaseTask.screenshot：名字里的 / 会被框架当作子目录
            self.screenshot(f"evidence/{self.__class__.__name__}/{label or 'shot'}")
        except Exception as e:
            self.log_warning(f"留证截图失败: {e}")

    def remember_frame(self):
        if not self._evidence_enabled():
            return
        ring = getattr(self, '_frame_ring', None)
        if ring is None:
            ring = self._frame_ring = deque(maxlen=self._EVIDENCE_FRAMES)
        try:
            frame = getattr(getattr(self, 'executor', None), 'frame', None)
            if frame is not None:
                ring.append(frame[::2, ::2].copy())  # 隔行隔列抽样 = 半分辨率，足够看清画面、省内存和磁盘
        except Exception:
            pass

    def dump_evidence(self, reason):
        """终止性失败时调用：存下最近几帧 + 当前画面。"""
        if not self._evidence_enabled():
            return
        for i, frame in enumerate(getattr(self, '_frame_ring', None) or ()):
            if not self._evidence_take():
                break
            try:
                self.screenshot(f"evidence/{self.__class__.__name__}/{reason}-最近{i + 1}", frame=frame)
            except Exception as e:
                self.log_warning(f"留证截图失败: {e}")
        self.snapshot(reason)

    # ---------- 运行统计 / 小结（v60） ----------
    # 同类项目里没有现成的可抄（OAS 的掉落统计是空壳）；但每次复盘都要我从日志里重新数一遍。
    # 计数点：Find_finish（胜/负/超时，BaseBattleTask）、退四（RealmRaidTask）、humanize_done（休息/摸鱼）、
    # Back_Home（回主页）、wait_until 超时。每轮运行入口 _humanize_reset 清零；结束时任务自己调 log_summary。
    def _bump(self, key, n=1):
        """计数 +n。计数器懒创建——验证任务与仿真会用 __new__ 绕过 __init__。"""
        stat = getattr(self, '_stat_dict', None)
        if stat is None:
            stat = self._stat_dict = {}
        stat[key] = stat.get(key, 0) + n

    def wait_until(self, condition, time_out=0, pre_action=None, post_action=None, settle_time=-1,
                   raise_if_not_found=False):
        """覆写框架 wait_until：超时计数（运行小结的「等待超时 N 次」），其余原样透传。
        框架所有 wait_feature / wait_ocr 轮询都经由这里，成功时返回真值、超时返回 None。"""
        ret = super().wait_until(condition, time_out, pre_action, post_action, settle_time, raise_if_not_found)
        if ret is None and not raise_if_not_found:
            self._bump('timeout')
        return ret

    def log_summary(self, started_at, title="运行小结", notify=False):
        """每轮运行结束打一行小结：用时 + 战斗结果 + 人类行为 + 恢复/超时次数。主动退战（退四保级）与真败分开计。"""
        stat = getattr(self, '_stat_dict', None) or {}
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

    # 聊天面板真实布局（2026-11-30 用户截图，1920x1080）：占左半屏的浮层（x 0~0.50 全高），
    # 最左侧一列频道标签（x≈0.04），中间消息区（x 0.08~0.49, y 0.13~0.85），底部输入栏+「送信」，
    # 右缘中部「◀」收起按钮；面板开着时右侧庭院、底栏、右上角图标照常可见。
    _CHAT_TABS = re.compile('系统|世界|阴阳寮|附近|守护|回归|密友|应援寮')
    _CHAT_BUBBLE = (0.943, 0.045)      # 右上角聊天气泡中心（图标范围 x 0.924~0.960, y 0.014~0.074）
    _CHAT_COLLAPSE = (0.516, 0.551)    # 面板右缘「◀」收起按钮

    def chat_panel_open(self, wait=1.5):
        """聊天面板是否打开：只看最左侧频道标签列（x 0~0.10）有没有频道名。
        15 张真实截图验证：面板打开 2/2 命中，主页/各页面 0 误命中。
        （v46~v52 的旧判据「世界|频道|聊天」@ 右上半屏在实际布局上 0 命中，摸鱼从未生效。）"""
        return bool(self.wait_ocr(match=self._CHAT_TABS, box=self.box_of_screen(0.0, 0.08, 0.10, 1.0),
                                  time_out=wait, raise_if_not_found=False))

    def _idle_chat(self):
        """右上角聊天气泡：点开 → 标签列确认面板 → 围观（50% 在消息区内滑动）→ 关闭梯子。
        关闭梯子每一步都用 chat_panel_open 复核，只点聊天自己的 UI，不做无验证的盲点：
        气泡再点一次 → 右缘「◀」收起；两步都没关上就明确告警（不再点庭院空地——那是没有证据
        支持的假设：面板是非模态浮层，点空地大概率只是让角色走过去，还有误触 NPC/漂浮图标的风险）。
        返回：ok / closed_by_collapse / not_opened / left_open。
        ⚠「气泡再点一次即收起」「◀ 收起」两项是推断，真实效果看日志命中哪条分支。"""
        self.click_relative(*self._CHAT_BUBBLE, after_sleep=1.2)  # 开
        if not self.chat_panel_open(2.5):
            self.log_info("聊天面板未确认打开，跳过本次围观")
            self.snapshot('聊天面板未确认打开')      # 验证任务混入会覆盖 snapshot 存图；正式任务里是空操作
            return 'not_opened'
        self.snapshot('聊天面板打开')
        self.sleep(random.uniform(2.0, 6.0))  # 围观消息
        if random.random() < 0.5:
            # 必须落在面板的消息区内（旧坐标 x 0.5~0.7 在面板外，会去拖庭院）
            self.swipe(random.uniform(0.20, 0.38), random.uniform(0.62, 0.72),
                       random.uniform(0.20, 0.38), random.uniform(0.30, 0.42),
                       duration=random.uniform(0.3, 0.6), after_sleep=random.uniform(1.0, 3.0))
        self.click_relative(*self._CHAT_BUBBLE, after_sleep=1.0)  # 关：气泡再点一次
        if not self.chat_panel_open():
            return 'ok'
        self.log_info("聊天面板未收起，点右缘「◀」收起")
        self.click_relative(*self._CHAT_COLLAPSE, after_sleep=1.0)
        if not self.chat_panel_open():
            return 'closed_by_collapse'
        self.log_warning("聊天面板仍未关闭（气泡与「◀」均未生效，UI 假设需校准），交由 _idle_recover 兜底")
        return 'left_open'

    def _idle_wander(self):
        """在庭院空地点 1~2 下让角色走动（纯地面点击，无面板，退出即结束）。
        区域取角色右上方的一片空地（主页截图实测：x 0.63~0.74, y 0.56~0.67），
        避开角色/宠物、地面灯笼 (0.625,0.70)、各入口与底栏。"""
        for _ in range(random.randint(1, 2)):
            self.click_relative(random.uniform(0.63, 0.74), random.uniform(0.56, 0.67),
                                after_sleep=random.uniform(1.0, 2.5))
        return 'ok'

    def _idle_shikigami(self):
        """式神录：底栏特征入口（SwitchSoul_by_name 同款已验证）→ 看一眼 → Back 退出。
        返回 entered / entry_not_found。"""
        if not self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                       box=self.B('bottom'), raise_if_not_found=False,
                                       time_out=4, after_sleep=1.2):
            return 'entry_not_found'
        self.sleep(random.uniform(1.5, 3.5))
        self.wait_click_feature('Back', threshold=0.7, box=self.B('Back'),
                                raise_if_not_found=False, time_out=3, after_sleep=1.0)
        return 'entered'

    def _idle_stare(self):
        """原地发呆：人类总要走神，最便宜的休息（只应在加成关闭时调用，纯等待无副作用）。"""
        secs = random.uniform(12.0, 40.0)
        self.sleep(secs)
        return f'{secs:.0f}s'

    def reset(self):
        """从阴阳寮返回主页。"""
        self.log_info("寻从阴阳寮返回主页")
        if not self.wait_click_feature('YinYang_Lodge', threshold=0.7,
                                        box=self.B('YinYang_Lodge'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到YinYang_Lodge")
            return False
        self.info_set("步骤", "进入YinYang_Lodge")
        self.wait_click_feature('Home_Button', threshold=0.8, box=self.B('Home_Button'),
                                after_sleep=2,time_out=5,raise_if_not_found=False)
        return True

    def in_store(self):
        self.log_info('进入判断')
        if self.find_one(
            ['Gift_Store','Grocery_Store'],
            threshold=0.8,box=self.box_of_screen(0, 0.8, 1, 1)
        ):
            self.log_info('in store')
            self.sleep(1)
            return True
        return False
#endregion     
    
    
    def ocr_and_click(self, match, sleep: float = 0.5,time_out :float =6, box=None, random_click: bool = True,raise_if_not_found=False) -> bool:
        """OCR 指定区域模糊匹配文字并点击。返回 True/False。
        match: str 或 list[str]，内部合并为单个正则一次扫描（命中任一即点击，
        无逐词优先级），避免旧版逐词轮询的多倍等待（N 个词最坏 N×time_out）。
        random_click=True 时在识别框内随机选点点击，False 时点中心。
        raise_if_not_found=True 时找不到会向上抛异常（透传框架 wait_ocr 行为）。
        """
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
            self.log_info(f"OCR '{r.name}' 并点击")
            return True
        return False


    def B(self, name: str):
        """快捷获取特征搜索 Box：self.B('Home_Sign') → Box 对象。"""
        from src.feature_boxes import BOX
        coords = BOX.get(name, BOX["full"])
        return self.box_of_screen(*coords)

    def click_nth(self, axis: str, fixed: float, pos_map: dict, n: int, label: str = ""):
        """点击列表中第 n 项。
        axis='x': X 固定，Y 从 pos_map 查（纵向列表）
        axis='y': Y 固定，X 从 pos_map 查（横向列表）
        """
        coord = pos_map.get(n)
        if coord is None:
            self.log_warning(f"第 {n} 个{label} 不在坐标表中")
            return
        x, y = (fixed, coord) if axis == 'x' else (coord, fixed)
        self.click_relative(x, y, after_sleep=1)
        self.log_info(f"选择第 {n} 个{label} ({x}, {y})")
    @staticmethod
    def _gauss_offset(sigma, cap):
        """均值为 0、标准差 sigma 的正态偏移；越出 ±cap 就重抽（截断正态）。
        不能用"超出就压到上限"的硬截断：cap 只有 1.6σ 时会有 10% 的落点被压到正好 ±cap，等于人为造出两条固定的落点线"""
        for _ in range(8):
            v = random.gauss(0, sigma)
            if abs(v) <= cap:
                return v
        return random.uniform(-cap, cap)

    def click_relative(self, x, y, *args, **kwargs):
        self._coop_gate()
        # 固定坐标点击加入小幅随机偏移，模拟人手（框架为精确像素点击，无随机）。
        # v57: 偏移改为正态（钟形，多数贴着目标、偶尔偏一点）。σ 按像素各向同性（≈2.3~2.9px，与真人点小图标的
        # 落点散布相当），最坏情况与原先的均匀偏移完全一致：x ±0.35% 屏宽、y ±0.5% 屏高——上限设在 2.3σ 之外，
        # 靠近上限处自然稀疏（越界重抽，见 _gauss_offset）
        x = min(max(x + self._gauss_offset(0.0015, 0.0035), 0.0), 1.0)
        y = min(max(y + self._gauss_offset(0.0021, 0.005), 0.0), 1.0)
        return super().click_relative(x, y, *args, **kwargs)

    def click_box(self, box=None, relative_x=0.5, relative_y=0.5, raise_if_not_found=False,
                  move_back=False, move=True, down_time=0.01, after_sleep=1):
        self._coop_gate()
        # 框架 relative_with_variance 的方差恒为 ±0.1 像素（int 后等于无随机），
        # 这里改为在框内 15%~85% 范围真实随机取点
        if isinstance(box, list):
            if len(box) > 0:
                box = box[0]
        if isinstance(box, str):
            box = self.get_box_by_name(box)
        if not box:
            self.logger.error("click_box box is None")
            if raise_if_not_found:
                raise Exception("click_box box is None")
            return
        # v57: 落点围绕请求的相对位置（默认框中心）做截断正态散布，仍严格落在框内 15%~85%
        # （原先是 ±0.15 的均匀抖动，再叠加 wait_click_feature 传入的 0.15~0.85 均匀值 → 整个按钮被均匀铺满）
        rx = self._gauss_rel(relative_x, self._CLICK_SIGMA, *self._CLICK_RANGE)
        ry = self._gauss_rel(relative_y, self._CLICK_SIGMA, *self._CLICK_RANGE)
        self._last_click_rel = (rx, ry)
        x, y = int(box.x + box.width * rx), int(box.y + box.height * ry)
        return self.click(x, y, name=box.name, move_back=move_back, move=move,
                          down_time=down_time, after_sleep=after_sleep)

    def _swipe(self,x:float,y:float,to_x:float,to_y:float,duration:float):
        h, w = self.frame.shape[:2]
        # 起终点加入随机偏差，滑动时长也微调
        jx, jy = 0.015, 0.02
        x += random.uniform(-jx, jx)
        y += random.uniform(-jy, jy)
        to_x += random.uniform(-jx, jx)
        to_y += random.uniform(-jy, jy)
        self.swipe(
            int(x * w), int(y * h),  # 起点像素
            int(to_x * w), int(to_y * h),  # 终点像素
            duration=duration + random.uniform(-0.04, 0.08),
        )

        self.log_info('滑动完成')

    _MK_LBUTTON = 0x0001            # win32con.MK_LBUTTON
    _WM_CAPTURECHANGED = 0x0215     # win32con.WM_CAPTURECHANGED

    def _swipe_by_message(self):
        # 没声明「Swipe Mode」配置项的任务（探索/突破/循环之外的）也默认后台消息——它们在界面上没有开关；
        # 出异常会自动回退真实鼠标，但"没反应"不会，真要全局退回真实鼠标改这里的默认值即可
        return str(self.config.get("Swipe Mode", "后台消息")) == "后台消息"

    def swipe(self, from_x, from_y, to_x, to_y, duration=0.5, after_sleep=0.1, settle_time=0):
        """滑动入口（v60）：按配置「Swipe Mode」选后端。
        「后台消息」（默认）= _swipe_via_messages：点击本来就是 PostMessage，滑动也用窗口消息投递，不占鼠标。
        「真实鼠标」= _swipe_real_mouse：pynput 真实光标拖动，要求游戏窗口在光标下可见，会抢占鼠标
        （2026-11-29~30 两天日志 142 次，约每小时 7~15 次，而窗口 90% 时间不在前台 = 用户正在别处用鼠标）。
        **2026-11-30 用户真机实测：后台消息可以正常拖动**（此前一次「拖不动」的报告其实是那次运行没触发到
        滑动——换预设首屏就找到目标直接点了；v60i 因此回滚过默认值，v60j 撤销）。
        若发现该滑动的地方没动：把任务配置里的「Swipe Mode」改回「真实鼠标」。"""
        if self._swipe_by_message():
            self._coop_gate()
            self.executor.reset_scene()
            try:
                self._swipe_via_messages(from_x, from_y, to_x, to_y, duration, settle_time)
            except Exception as e:
                self.log_warning(f"后台消息滑动失败，回退真实鼠标: {e}")
                self._swipe_real_mouse(from_x, from_y, to_x, to_y, duration=duration, after_sleep=0,
                                       settle_time=settle_time)
            if after_sleep > 0:
                self.sleep(after_sleep)
            return
        return self._swipe_real_mouse(from_x, from_y, to_x, to_y, duration=duration, after_sleep=after_sleep,
                                      settle_time=settle_time)

    def _swipe_via_messages(self, from_x, from_y, to_x, to_y, duration, settle_time):
        """后台滑动（配方取自 OAS 桌面端 swipe_desktop_window_message 的做法，独立实现）：
        ① 先移到起点、稍停，再按下——客户端靠悬停状态识别拖拽；
        ② 轨迹点按 ~12ms 间隔密集投递（与真实鼠标路径同一条贝塞尔+缓动曲线）；
        ③ 最后 3 个点放慢——避免被判定成瞬移轻扫；④ 终点精确落位；⑤ 松开后补发 WM_CAPTURECHANGED。
        框架自带的 PostMessage 滑动只投 3~5 个点、50ms 就滑完且最后一步差一格，游戏按快速轻扫处理，位移很小。"""
        interaction = self.executor.interaction
        ax1, ay1 = interaction.capture.get_abs_cords(from_x, from_y)
        ax2, ay2 = interaction.capture.get_abs_cords(to_x, to_y)
        length = math.hypot(ax2 - ax1, ay2 - ay1)
        ease = random.choices(self._EASES, weights=self._EASE_WEIGHTS, k=1)[0]
        bow = length * random.uniform(0.02, 0.08) * random.choice((-1, 1))
        nx, ny = (-(ay2 - ay1) / length, (ax2 - ax1) / length) if length > 1 else (0.0, 0.0)
        cx, cy = (ax1 + ax2) / 2 + nx * bow, (ay1 + ay2) / 2 + ny * bow
        steps = max(12, int(duration / 0.012))
        pts = []
        for i in range(1, steps + 1):
            u = ease(i / steps)
            pts.append(((1 - u) ** 2 * ax1 + 2 * (1 - u) * u * cx + u * u * ax2,
                        (1 - u) ** 2 * ay1 + 2 * (1 - u) * u * cy + u * u * ay2))
        pts[-1] = (ax2, ay2)
        interaction.move(ax1, ay1)
        time.sleep(random.uniform(0.05, 0.09))
        interaction.mouse_down(ax1, ay1)
        time.sleep(random.uniform(0.04, 0.08))
        total = len(pts)
        for i, (px, py) in enumerate(pts):
            interaction.move(int(px), int(py), down_btn=self._MK_LBUTTON)
            time.sleep(0.06 if i >= total - 3 else random.uniform(0.010, 0.014))
        time.sleep(random.uniform(0.04, 0.07))
        interaction.mouse_up()
        interaction.post(self._WM_CAPTURECHANGED, 0, 0)
        if settle_time > 0:
            time.sleep(settle_time)

    def _swipe_real_mouse(self, from_x, from_y, to_x, to_y, duration=0.5, after_sleep=0.1, settle_time=0):
        """真实鼠标滑动（覆盖框架 swipe）：框架按 duration/100 计算插值步数（毫秒值再除100），
        0.35~0.5 秒只有 3~5 步且总拖动时长不到 50ms，属于「瞬移甩动」，
        游戏会按快速轻扫处理（限速/惯性衰减），实际画面位移很小。
        这里按 ~60fps 真实插值移动，模拟人手拖动节奏。失败时回退框架实现。"""
        self._coop_gate()
        self.executor.reset_scene()
        try:
            from pynput import mouse
            interaction = self.executor.interaction
            capture = interaction.capture
            ax1, ay1 = capture.get_abs_cords(from_x, from_y)
            ax2, ay2 = capture.get_abs_cords(to_x, to_y)
            controller = mouse.Controller()
            controller.position = (ax1, ay1)
            time.sleep(0.08)
            controller.press(mouse.Button.left)
            time.sleep(random.uniform(0.03, 0.06))
            steps = max(8, int(duration / 0.016))
            # v57（借鉴 OAS 的贝塞尔滑动）：人手拖动是「起步慢-中间快-收尾慢」且略带弧度，原先是匀速直线。
            # 速度曲线两选一（七成慢-快-慢，三成先快后慢；都以低速抬手），见 _EASES 的说明；
            # 轨迹是过起终点的二次贝塞尔，
            # 控制点在中点基础上沿垂直方向偏移拖动长度的 2%~8%（曲线本身的最大偏离是它的一半，即 1%~4%）。
            # 总步数、每步间隔、终点都不变
            ease = random.choices(self._EASES, weights=self._EASE_WEIGHTS, k=1)[0]
            length = math.hypot(ax2 - ax1, ay2 - ay1)
            bow = length * random.uniform(0.02, 0.08) * random.choice((-1, 1))
            nx, ny = (-(ay2 - ay1) / length, (ax2 - ax1) / length) if length > 1 else (0.0, 0.0)
            cx, cy = (ax1 + ax2) / 2 + nx * bow, (ay1 + ay2) / 2 + ny * bow
            for i in range(1, steps + 1):
                u = ease(i / steps)
                px = (1 - u) ** 2 * ax1 + 2 * (1 - u) * u * cx + u ** 2 * ax2
                py = (1 - u) ** 2 * ay1 + 2 * (1 - u) * u * cy + u ** 2 * ay2
                controller.position = (int(px), int(py))
                time.sleep(0.016)
            time.sleep(random.uniform(0.03, 0.06))
            controller.release(mouse.Button.left)
            if settle_time > 0:
                time.sleep(settle_time)
        except Exception as e:
            self.log_warning(f"自定义滑动失败，回退框架实现: {e}")
            super().swipe(from_x, from_y, to_x, to_y, duration=duration, after_sleep=0, settle_time=settle_time)
        if after_sleep > 0:
            self.sleep(after_sleep)

    # ---------- 游戏重启 ----------

