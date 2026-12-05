from src.tasks.BaseYoukaiTask import BaseYoukaiTask
from src.tasks.mixins.youkai_card import YoukaiCardMixin


class ExperienceYoukaiTask(BaseYoukaiTask):
    DUNGEON_LABEL = "经验副本"
    LEADER_SETTLE_RECT = (0.34, 0.15, 0.52, 0.19)
    ALONE_SETTLE_RECT = (0.32, 0.05, 0.66, 0.2)
    # 运行小结标题
    SUMMARY_TITLE = "经验妖怪小结"

    # 组队大厅左列目标项（经验妖怪与金币妖怪同为无二级菜单项，
    # 选中标题 y 0.214 与御魂/觉醒同位）；身份分流/两列弹窗/匹配路骨架见 BaseYoukaiTask
    HUB_ITEM = "经验妖怪"

    # 入场幂等：探索页遭遇卡「剩余挑战次数」行（经验卡，222/223 双帧 0.203,0.387）
    ATTEMPTS_CARD = ("经验妖怪", YoukaiCardMixin.EXP_ATTEMPTS_BOX)

    # GUI「流程」页签展示的任务说明与流程图
    README = """## 任务说明
经验妖怪（妖气探索组队副本）：支持队长建队邀请好友、自动匹配路人、队员跟随、单人四种模式；
使用独立结算画面 Youkai_Success，结算超时会及时退出。
## 要点
- 队长/单人/自动匹配建队一律走组队大厅（2026-12 定版）：庭院底栏「组队」→
  左列选「经验妖怪」→ 创建队伍（163 两列弹窗，不公开默认已勾，蓝勾像素复核）。
- 队长循环内先完成「创建队伍→邀请→确认好友到位」再开战；邀请失败/部分好友
  未到位**记缺席照常开战**（2026-12 定版），下一轮重新建队再邀；第二轮起战斗后
  回到妖气探索页，先回主页再进大厅重建。
- 身份=自动匹配：大厅选「经验妖怪」→ 点「自动匹配」，加入别人的队伍——成功后你是
  **队员**，等房主开打（房间约 5 分钟自动开始）或跟随战斗，**不再邀请好友、不等好友
  到位**，好友配置在匹配身份下被忽略；匹配房间通常一场即散，第二轮起自动回主页
  重新匹配，房主不开打也会退房重配，直到次数/时限兜底（2026-12 定版）。
- 单人=大厅建队后直接开战，不邀请。
- 入场幂等：队长/自动匹配/单人开局先绕探索页遭遇卡读「剩余挑战次数」，
  0 次直接收工（次数储存上限 2 次，每日 0:00 和 12:00 各恢复 1 次）；队长/单人
  每轮建队前、自动匹配每轮匹配前（on_selected 钩子）另查大厅左列倒计时角标
  （13-57-19 零态实拍），角标可见=已打完按完成收工；队员跟随邀请不做此检查。
- 加成在任务开头于**庭院**开启（加成面板主页化）；队员模式沿用基类流程
  （庭院开加成 → 进探索 → 等队长邀请）。"""
    FLOW_CHART = [
        ("start", "启动：日常-战斗-经验妖怪"),
        ("step", "入场检查：探索遭遇卡读「剩余挑战次数」（0 次 → 收工，队长/匹配/单人）"),
        ("dec", "身份（队长/自动匹配/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "庭院开加成 → 底栏「组队」→ 大厅左列选「经验妖怪」→ 创建队伍（163 两列弹窗）",
                     "第二轮起战斗后回妖气探索页：先回主页再进大厅重建"),
                    ("step", "邀请好友（第一/第二个队友名字）→ 逐个确认到位（OCR 30s）"),
                    ("step", "点开战 → 切自动", "未到位记缺席照常开战；预设御魂已在任务开始时于式神录应用（如开启）"),
                    ("step", "等 Youkai_Success（独立结算画面）", "点击上方确认区，未生效则补点一次"),
                    ("dec", "结算超时?", [
                        ("是", [
                            ("step", "结算等待超时 → return False"),
                        ]),
                        ("否", [
                            ("step", "count+1 下一场"),
                        ]),
                    ]),
                ]),
            ]),
            ("自动匹配", [
                ("title", "自动匹配流程"),
                ("step", "庭院开加成 → 底栏「组队」→ 大厅选「经验妖怪」→ 点「自动匹配」→ 等匹配进房",
                 "以队员身份等房主开打，跳过邀请；打完散房 → 回主页重新匹配（次数/时限兜底）"),
                ("step", "等 Youkai_Success → 结算点击（上方确认区，未生效则补点一次）"),
                ("step", "收队 Back_Home 退出别人房间"),
            ]),
            ("单人", [
                ("title", "单人流程"),
                ("step", "庭院开加成 → 底栏「组队」→ 大厅选「经验妖怪」→ 创建队伍（不邀请）"),
                ("step", "点开战 → 切自动", "预设御魂已在任务开始时于式神录应用（如开启）"),
                ("step", "等 Youkai_Success → 结算点击（上方确认区，未生效则补点一次）"),
                ("step", "循环到次数/时限；失败/超时 → return False"),
            ]),
            ("队员", [
                ("title", "队员流程"),
                ("step", "庭院开加成 → 进探索 → 等队长邀请"),
                ("step", "Member_battle：跟随进战，等 Youkai_Success×N", "失败/超时 → return False"),
            ]),
        ]),
        ("end", "收尾：关加成（try/finally 保证任一路径都关）"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-经验妖怪"
        # 官方介绍口径（231）：挑战次数储存上限 2 次，每日 0:00 和 12:00 各恢复 1 次；
        # 战斗限时 150 秒（含准备时间）、失败不扣次数——默认打满 2 次
        self.default_config["AttackNumber"] = 2
        self.config_description["AttackNumber"] = ("挑战次数：经验妖怪副本次数储存上限 2 次，每日 0:00 和 "
                                                   "12:00 各恢复 1 次（官方介绍口径），默认打满 2 次；"
                                                   "0 或留空表示不限次数（超出无收益，不推荐）")

    def _wait_and_click_settle(
        self,
        settle_rect: tuple[float, float, float, float] | None = None,
    ) -> bool:
        """等待独立结算画面 Youkai_Success，点击指定确认区域，未生效则补点一次。"""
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
            self.log_info("首次结算点击未生效，补点一次")
            self.click_rect_random(target_rect)
        return True
