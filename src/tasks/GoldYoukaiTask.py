from src.tasks.BaseYoukaiTask import BaseYoukaiTask


class GoldYoukaiTask(BaseYoukaiTask):
    DUNGEON_LABEL = "金币副本"
    ENTRY_RECT = (0.16, 0.66, 0.25, 0.75)
    ALONE_ENTRY_DELAY = 1
    # 运行小结标题
    SUMMARY_TITLE = "金币妖怪小结"

    # GUI「流程」页签展示的任务说明与流程图
    README = """## 任务说明
金币妖怪（妖气探索组队副本）：支持队长建队邀请好友、队员跟随、单人三种模式；使用独立结算画面 Youkai_Success，结算超时会及时退出。
## 要点
- 队长循环内先完成「创建队伍→邀请→确认全部好友到位」再开战。
- 队员模式先在探索页开启加成后返回主页，再等待队长邀请。"""
    FLOW_CHART = [
        ("start", "启动：日常-战斗-金币妖怪"),
        ("dec", "身份（队长/队员/单人）?", [
            ("队长", [
                ("title", "队长流程"),
                ("step", "进探索 → 开加成 → 底栏「妖气探索」"),
                ("loop", "战斗循环（挑战次数 / 挑战时限）", [
                    ("step", "确认妖气页 → 点副本位 → 创建队伍（不公开）"),
                    ("step", "等「协战|队伍」确认进队（6s，失败 return False）"),
                    ("step", "邀请好友（第一/第二个队友名字）→ 逐个确认到位（OCR 30s）"),
                    ("step", "全部到位 → 点开战 → 切自动", "预设御魂已在任务开始时于式神录应用（如开启）"),
                    ("step", "等 Youkai_Success（独立结算画面）→ 结算点击"),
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
                ("step", "进探索 → 开加成 → 妖气探索 → 创建队伍（不公开）"),
                ("step", "确认进队 → 点开战 → 切自动", "预设御魂已在任务开始时于式神录应用（如开启）"),
                ("step", "等 Youkai_Success → 结算点击"),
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

    # 兼容页面验证任务对入口方法名的引用
    goldyoukai_page = BaseYoukaiTask.youkai_page

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-战斗-金币妖怪"
