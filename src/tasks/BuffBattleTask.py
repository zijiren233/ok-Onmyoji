from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.mixins.home_buff import HomeBuffMixin


class BuffBattleTask(HomeBuffMixin, BaseBattleTask):
    """战斗任务基类：HomeBuffMixin 入 MRO（buff 主页化）+ Buff Enable 配置归属。

    加成开启不再依赖「探索大地图」：在庭院走「加成」灯笼直开加成面板（170/174/176
    与 64 逐像素同族实证），在探索大地图原样透传 BaseBattleTask 探索路径——全部
    战斗任务族的 open_buff 由此零改动获得位置自适应（SoulZonesTask 等下游不再逐任务
    显式声明 HomeBuffMixin）。行级开/关/复核逻辑全部复用 BaseBattleTask.open_buff，
    不复制不分支。下游任务不得再显式混入 HomeBuffMixin（与基类层声明会同序冲突）。
    """
    BUFF_NAMES = ["觉醒", "御魂","金币增加50", "金币增加100", "经验增加50", "经验增加100"]

    # buff 主页化的「已提前开启」标记：_open_buff_early 成功后置 True，同一段加成生效期
    # 内幂等跳过重复开面板；每段收尾 close_buff_after_task 关加成后由调用方复位。
    _buff_early_done = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "Buff Enable": [],
        })

        self.config_description.update({
            "Buff Enable": "选择需要打开的加成，不选则不开任何加成。",
        })

        self.config_type.update({
            "Buff Enable": {
                "type": "multi_selection",
                "options": self.BUFF_NAMES.copy(),
            },
        })

    def _open_buff_early(self):
        """buff 主页化：任务流程开头在主页（庭院）提前开启配置的加成，替代旧流程
        「进探索大地图后再开」的途中步骤（探索页加成入口下岗）。

        位置自适应保障（混入 HomeBuffMixin 的任务）：此刻在庭院走「加成」灯笼入口；
        调用点若已被导航到探索大地图则原样透传探索路径；两处都不是时保持旧
        「不在探索页面，跳过加成」语义返回 False——行为永不退化。
        幂等：本段加成生效期内已提前开启过则直接返回 True，不重复开面板。
        返回与 open_buff 同口径：未配置加成/已提前开启/开启成功均 True。
        """
        selected = self.config.get("Buff Enable", [])
        if not selected:
            return True
        if self._buff_early_done:
            return True
        if self.open_buff(selected):
            self._buff_early_done = True
            self.log_info("加成已在主页提前开启")
            return True
        # 开启失败不复位标记：留给后续调用点（如队员分支进探索大地图后）位置自适应补开
        self.log_info("加成未开启/开启失败")
        return False
