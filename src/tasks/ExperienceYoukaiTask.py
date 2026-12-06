from src.tasks.BaseYoukaiTask import BaseYoukaiTask
from src.tasks.youkai_guide import attempts_description, guide


class ExperienceYoukaiTask(BaseYoukaiTask):
    DUNGEON_LABEL = "经验副本"
    LEADER_SETTLE_RECT = (0.34, 0.15, 0.52, 0.19)
    ALONE_SETTLE_RECT = (0.32, 0.05, 0.66, 0.2)
    # 运行小结标题
    SUMMARY_TITLE = "经验妖怪小结"

    # 组队大厅左列目标项（经验妖怪与金币妖怪同为无二级菜单项，
    # 选中标题 y 0.214 与御魂/觉醒同位）；身份分流/两列弹窗/匹配路骨架见 BaseYoukaiTask
    HUB_ITEM = "经验妖怪"

    README, FLOW_CHART = guide(HUB_ITEM)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-经验妖怪"
        self.default_config["AttackNumber"] = 2
        self.config_description["AttackNumber"] = attempts_description()

    def _wait_and_click_settle(
        self,
        settle_rect: tuple[float, float, float, float] | None = None,
    ) -> bool:
        """点击胜利画面的空白处。如果随后出现经验奖励，再点一次。"""
        target_rect = settle_rect or self.LEADER_SETTLE_RECT
        success_box = self.box_of_screen(*self.SUCCESS_BOX)
        if not self.wait_feature(
            'Youkai_Success',
            threshold=0.7,
            box=success_box,
            raise_if_not_found=False,
            time_out=self.BattleTime,
            post_action=lambda: self.sleep(0.3),
        ):
            return False
        self.sleep(2)
        self.click_rect_random(target_rect)
        if self.wait_feature(
            'Youkai_Success',
            threshold=0.7,
            box=success_box,
            raise_if_not_found=False,
            time_out=2,
            post_action=lambda: self.sleep(0.3),
        ):
            self.log_info("继续关闭结算画面")
            self.click_rect_random(target_rect)
        return True
