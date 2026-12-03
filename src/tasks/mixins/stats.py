"""运行统计与小结 Mixin（StatsMixin）：战斗胜负/退战/休息/超时计数与 log_summary 一行小结。

从 BaseOmjTask 拆出的纯统计能力：每轮入口由 _humanize_reset 清零 _stat_dict，
战斗/导航/休息路径用 _bump 计数，结束时 log_summary 输出耗时与各项计数（默认推送）。
"""
import time


class StatsMixin:
    """运行统计能力：_bump 计数、wait_until 静默超时记账与 log_summary 小结。

    纯机制 Mixin（不声明配置）；依赖框架 wait_until/log_info 与 HumanizeMixin 的
    _humanize_reset（每轮入口清零 _stat_dict）。
    """

    _stat_dict = None            # 运行统计（win/lose/timeout…）：每轮入口清零后由 _bump 懒创建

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
