from src.tasks.BaseYoukaiTask import BaseYoukaiTask
from src.tasks.youkai_guide import attempts_description, guide


class GoldYoukaiTask(BaseYoukaiTask):
    DUNGEON_LABEL = "金币副本"
    # 运行小结标题
    SUMMARY_TITLE = "金币妖怪小结"

    # 组队大厅左列目标项（金币妖怪无二级菜单项，选中标题 (0.373,0.214)
    # 与御魂/觉醒同位；底部 刷新/自动匹配/创建队伍 三钮齐）；身份分流/两列弹窗/
    # 匹配路骨架见 BaseYoukaiTask
    HUB_ITEM = "金币妖怪"

    README, FLOW_CHART = guide(HUB_ITEM)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-金币妖怪"
        self.default_config["AttackNumber"] = 2
        self.config_description["AttackNumber"] = attempts_description()
