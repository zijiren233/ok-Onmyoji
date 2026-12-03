from src.tasks.BaseYoukaiTask import BaseYoukaiTask


class ExperienceYoukaiTask(BaseYoukaiTask):
    DUNGEON_LABEL = "经验副本"
    ENTRY_RECT = (0.16, 0.28, 0.25, 0.36)
    LEADER_SETTLE_RECT = (0.34, 0.15, 0.52, 0.19)
    ALONE_SETTLE_RECT = (0.32, 0.05, 0.66, 0.2)
    # 运行小结标题
    SUMMARY_TITLE = "经验妖怪小结"

    # 组队大厅左列目标项（188/189 实测：经验妖怪与金币妖怪同为无二级菜单项，
    # 选中标题 y 0.214 与御魂/觉醒同位）；入口分流/两列弹窗/匹配路骨架见 BaseYoukaiTask
    HUB_ITEM = "经验妖怪"

    # GUI「流程」页签展示的任务说明与流程图
    README = """## 任务说明
经验妖怪（妖气探索组队副本）：支持队长建队邀请好友、队员跟随、单人三种模式；使用独立结算画面 Youkai_Success，结算超时会及时退出。
## 要点
- 队长循环内先完成「创建队伍→邀请→确认全部好友到位」再开战。
- 队长「组队入口」可选：场景（默认）=妖气探索页点副本位创建队伍（实测最稳）；
  大厅=回庭院底栏点「组队」进组队大厅左列选「经验妖怪」建队（163 两列弹窗，
  不公开默认已勾，蓝勾像素复核）；智能匹配=大厅选「经验妖怪」后点「自动匹配」，
  加入别人的队伍——成功后你是**队员**，等房主开打（房间约 5 分钟自动开始）或跟随
  战斗，**不再邀请好友、不等好友到位**，好友配置在匹配路被忽略。
  大厅/智能匹配路任一步失败即结束不回落，遇到问题请改回场景；仅队长模式生效。
  金币/经验可单人打：单人模式不受该配置影响，保持原妖气页建队单打流程。
- 加成在任务开头于**庭院**开启（加成面板主页化），妖气路径不再碰加成；
  队员模式沿用基类流程（进探索页开加成后回主页等邀请）。
- 第二轮起游戏会回到妖气探索页，建队自动沿用场景路（匹配路第二轮起队伍仍在，
  无需重建，直接等房主开打下一场）。"""
    FLOW_CHART = [
        ("start", "启动：日常-战斗-经验妖怪"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "庭院开加成 → 进探索 → 底栏「妖气探索」"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "确认妖气页 → 点副本位 → 创建队伍（不公开）",
                     "「组队入口」选大厅则首轮改走：庭院开加成 → 底栏「组队」→ 大厅左列选「经验妖怪」→ 创建队伍（163 两列弹窗）；"
                     "选智能匹配则首轮：大厅选「经验妖怪」→ 点「自动匹配」→ 等匹配进房（以队员身份等房主开打，跳过邀请）"),
                    ("step", "等「协战|队伍」确认进队（6s，失败 return False）"),
                    ("step", "邀请好友（第一/第二个队友名字）→ 逐个确认到位（OCR 30s）"),
                    ("step", "全部到位 → 点开战 → 切自动", "预设御魂已在任务开始时于式神录应用（如开启）"),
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
            ("单人", [
                ("title", "单人流程"),
                ("step", "庭院开加成 → 妖气探索 → 创建队伍（不公开）"),
                ("step", "确认进队 → 点开战 → 切自动", "预设御魂已在任务开始时于式神录应用（如开启）"),
                ("step", "等 Youkai_Success → 结算点击（上方确认区，未生效则补点一次）"),
                ("step", "循环到次数/时限；失败/超时 → return False"),
            ]),
            ("队员", [
                ("title", "队员流程"),
                ("step", "进探索开加成 → Back_Home → 等队长邀请"),
                ("step", "Member_battle：跟随进战，等 Youkai_Success×N", "失败/超时 → return False"),
            ]),
        ]),
        ("end", "收尾：关加成（try/finally 保证任一路径都关）"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-经验妖怪"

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

