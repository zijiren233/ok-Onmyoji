"""玩法每日上限记账 Mixin（DailyCapMixin）：命中「该玩法次数已达本日上限」横幅后按游戏日记账。

从 BaseOmjTask 拆出：读侧 _daily_capped / 写侧 _mark_daily_capped / 探测 _daily_capped_toast /
点击入口后的复合钩子 _cap_hit 与突破专用 _raid_cap_hit。记录存类属性（进程内跨任务实例共享），
0 点换日自动失效（游戏日口径见 _game_day）。
"""
import re
from datetime import datetime


class DailyCapMixin:
    """玩法每日上限记账能力（读/写/探测/复合钩子）。

    纯机制 Mixin（不声明配置）；依赖框架 wait_ocr/box_of_screen/log_warning
    （notify+screenshot）。
    NEEDS LIVE：「本日上限|次数已达」toast 无正样本（鬼王专属
    「每日最多挑战1个鬼王」toast，不匹配本判据），探测框为通用横幅推断。
    """

    _DAILY_CAP_TOAST_BOX = (0.12, 0.18, 0.78, 0.42)
    _daily_capped_areas = None   # {area: 'YYYY-MM-DD'}：按玩法记录游戏日，换日自动失效

    @staticmethod
    def _game_day(now=None):
        """返回游戏日字符串（YYYY-MM-DD）。阴阳师每日 0 点刷新（用户定论，曾误作 05:00——
        否则 0:00-5:00 之间运行时误用昨天的上限记录）。now 仅供测试注入。"""
        return (now or datetime.now()).strftime('%Y-%m-%d')

    def _daily_capped(self, area):
        """判断当前游戏日内该玩法是否已达上限（读取类属性跨实例共享，换日自动失效）。"""
        d = (DailyCapMixin._daily_capped_areas or {}).get(area)
        return d == self._game_day()

    def _mark_daily_capped(self, area):
        """记录某玩法已达每日上限；当日首次置位时推送留证一次。"""
        today = self._game_day()
        if DailyCapMixin._daily_capped_areas is None:
            DailyCapMixin._daily_capped_areas = {}
        first = DailyCapMixin._daily_capped_areas.get(area) != today
        DailyCapMixin._daily_capped_areas[area] = today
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
