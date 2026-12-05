"""日常-年兽：组队玩法，仅自动匹配（无法主动创建队伍）。

素材实证（tools/ocr_audit.py 真实引擎 + 像素量测，spec/report 存 agentP）：
- 大厅左列「年兽」项选中态（187）：底行 刷新(0.395)/自动匹配(0.617)/创建队伍
  (0.837) 三钮位，「创建队伍」置灰不可用（186 石距同框对照可点态）——年兽无法
  主动建队（一般得刷探索才能出），大厅路只有 匹配/加入 两条路；左列项
  与标题 OCR conf 全 1.0；
- 匹配横幅：点「自动匹配」后游戏自动回主页，顶部横幅带
  (0.28,0.01,0.71,0.17) 副行「前方约有0排队」conf 0.889、X 取消钮 (0.662,0.075)，
  匹配成功自动进协战房间；
- 协战房间骨架与御魂（55）/经验妖怪（114）/石距（193）同族：右下「挑战」模板
  Challenge_Featrue 跨房间实测 0.965-0.997。

NEEDS LIVE（如实标注，详见 README）：
- 年兽匹配横幅版式（190 只实证经验妖怪横幅）；
- 年兽协战房间内部（邀请框/成员名牌/准备页按钮/结算版式，全部沿用同族框）；
- 匹配进房后的队长/成员身份与房间持续时间；
- 年兽遭遇卡「剩余挑战次数」行形态（金币/经验/愤怒的石距卡已实证 222/238），
  年兽不做卡检；匹配路已挂大厅角标否决（机制 237 实证，年兽项角标形态未实拍，
  fail-open 只在不否决时空查一次）。
"""
from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
from src.tasks.mixins.matched_room import MatchedRoomBattleMixin
from src.tasks.mixins.team_hub import TeamHubNavigator
from src.tasks.mixins.youkai_card import YoukaiCardMixin


class NianBeastTask(YoukaiCardMixin, TeamHubNavigator, MatchedRoomBattleMixin, BaseTeamDungeonTask):
    """年兽挂机：大厅选年兽 → 自动匹配 → 等进房 → 战斗循环。

    与御魂/石距流程的差异：
    - 只有自动匹配一条组队路（187 实证创建队伍置灰，无法主动建队、无邀请环节）；
    - 战斗循环用匹配房间骨架（MatchedRoomBattleMixin）：等首个队友入房 → 点房间
      「挑战」（队长位）→ 等准备页/战斗界面 → 检测自动 → Find_finish 结算；
    - 「匹配等待上限」控制等横幅进房的超时（超时点横幅 X 取消，按失败收工）；
  进房后房主不开打/打完散房会自动退房重新匹配，直到次数/时限兜底（2026-12 定版）；
    - 预设御魂仍在任务开始时于式神录应用（A 类口径，房间内没有换队入口）。
    """

    # 运行小结标题
    SUMMARY_TITLE = "年兽小结"

    # 多人玩法（HumanizeMixin 口径）：休息/摸鱼/等待抖动一律不做——TEAM_SESSION=True
    # 时 humanize_allowed 恒 False，本就无放行问题；UserStatus 已裁（年兽仅匹配一条路）。
    # 等首个队友的窗口由匹配骨架的 MATCH_ROOM_READY_WAIT=60 给出（与 README 口径一致），
    # 无需 TEAM_WAIT_TIMEOUT
    TEAM_SESSION = True

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
年兽：只能「自动匹配」组队（187 实证创建队伍置灰，无法主动建队），匹配成功
自动进房开打；战斗循环复用组队骨架。
## 要点
- 流程：组队大厅左列选「年兽」→ 点「自动匹配」→ 自动回主页等顶部匹配横幅（190）
  → 匹配成功自动进房；等待超时（「匹配等待上限」，默认 120 秒）自动点横幅 X
  取消收工。
- 年兽无法主动创建队伍（187 实证创建按钮置灰），本任务也不含邀请好友环节；
  想和固定好友组队请由好友建房邀请你（队员跟随不在本任务覆盖范围）。
- 房间内没有换队入口，预设御魂在任务开始时于式神录应用（失败即结束任务）。
- 匹配进房后等首个队友入房（60 秒）再开打：队长位点「挑战」，成员位跟随队长
  开局；房间内没有「挑战」（成员视角）时自动按跟随处理。
- 年兽挑战次数储存上限 2 次，每日 0:00 和 12:00 各恢复 1 次，默认打满 2 次。
- 入场幂等：匹配前在大厅复核左列倒计时角标（次数用完后项名上方「N时M分」小签），
  角标可见=今日已打完，按完成收工不空匹配（机制 237 实证；年兽卡形态无实拍，
  不做卡检）。
- 战斗结束识别两条线：Battle_Finish（模板）与「点击屏幕继续」（OCR），谁先出现
  处理谁；匹配房间通常打完一场即散，散房自动回主页重新匹配，直至次数/时限兜底
  （匹配连战循环，2026-12 定版）。
- NEEDS LIVE：年兽匹配横幅/房间内部/准备页按钮均为同族框移植（御魂/石距/真蛇
  实测），首跑请留意日志与截图留证；年兽角标/卡形态无实拍（NEEDS LIVE）。"""
    FLOW_CHART = [
        ("start", "启动：日常-年兽"),
        ("step", "回主页 → 开加成 → 开启预设时式神录套御魂（失败 → return False）"),
        ("step", "底栏「组队」进大厅 → 左列选「年兽」"),
        ("step", "选中后复核倒计时角标（可见=今日已打完 → 收工）"),
        ("step", "点「自动匹配」→ 自动回主页等匹配横幅（190 排队文案+项名标题）"),
        ("loop", "轮询（匹配等待上限，默认 120s）", [
            ("step", "「协战队伍」标题出现 → 进房成功"),
            ("step", "横幅消失未进房（8s 宽限）→ 留证 return False"),
            ("step", "等待超时 → 点横幅 X 取消 → return False"),
        ]),
        ("step", "等首个队友入房（60s）→ 点房间「挑战」（队长位）→ 等准备页/战斗界面",
         "成员位跟随队长开局；等不到（120s）→ 本轮按失败处理"),
        ("step", "检测自动 → Find_finish 等结算", "失败/超时 → return False"),
        ("step", "打完散房 → 回主页重新匹配（匹配连战循环，次数/时限兜底）"),
        ("step", "打满收工：回主页（恒按完成计）"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-年兽"
        self.description = ("年兽自动匹配挂机：大厅选年兽等系统匹配路人进房开打，"
                            "无法主动创建队伍")
        # 年兽只有匹配一条路：裁掉队伍角色与邀请相关配置；多人玩法 Humanize 恒禁用
        # （TEAM_SESSION=True，humanize_allowed 恒 False，「Humanize Enable」开关零效果
        # 一并裁掉——对齐 HuntTask/GateTask 口径，审计 E-F2）。「分组名」保留：
        # 式神录套御魂经 _apply_preset_souls 消费它与队伍名配套定位分组（留空=不切
        # 分组在当前组直接找），「无消费者」旧说有误（审计 E-F3）
        self._drop_config_keys("UserStatus", "Friend 1", "Friend 2", "FindMode",
                               "Humanize Min", "Humanize Max", "Humanize Enable")
        self.default_config.update({
            "Match Wait": 120,
            # 年兽每日可挑战 2 次（0 点/12 点各恢复 1 次，用户实机口径）——默认打满
            "AttackNumber": 2,
        })
        self.config_description.update({
            "Match Wait": "匹配等待上限（秒）：点「自动匹配」后等待进房的时间，"
                          "超时自动点匹配横幅 X 取消并结束任务",
            "AttackNumber": "挑战次数：年兽挑战次数储存上限 2 次，每日 0:00 和 12:00 各恢复 1 次"
                            "（用户实机口径），默认打满 2 次；0 或留空表示不限（超出上限游戏不允许进入，脚本会自动检测并停止）",
            # 无单人模式：基类预设描述里「单人进副本选层页换队」分支不适用，覆写为本任务口径
            "Preset Enable": "预设御魂：任务开始时按「队伍名」于式神录应用御魂"
                             "（组队房间内没有换队入口，只套御魂不换出战式神），应用失败即结束任务",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空跳过御魂应用，按当前配置战斗",
            # A 类口径：分组定位消费在式神录（BaseBattleTask._apply_preset_souls），
            # 覆写基类 B 类「队伍预设分组名」措辞（审计 D-F5）
            "Group Name": "队伍预设分组名（可选）：式神录应用御魂先定位到该分组再找队伍，"
                          "留空在当前分组里直接找",
        })
        self.config_type.update({
            "Match Wait": {"min": 30, "max": 600},
        })

    # ---------- 任务入口 ----------

    def _run_impl(self):
        self.in_home_and_back()
        # 加成在主页（庭院）提前开启：匹配等待发生在主页，横幅期不再导航
        if self.open_buff(self.config.get("Buff Enable", [])):
            self.log_info("open buff")
        else:
            self.log_info("not open buff")
        # A 类口径：年兽房间没有换队入口（协战房间同族定论），预设=任务开始时在
        # 式神录套御魂，失败即收尾，绝不拿错误御魂进组队流程（应用完成后已回主页）
        if self.config.get("Preset Enable") and not self._apply_preset_souls():
            return False
        # 匹配连战循环归 _matched_room_battle（房主不开打/散房退房重配，2026-12 定版；
        # 匹配本身失败才任务失败）。on_selected 挂大厅角标幂等否决（选中后、点匹配前
        # 复核；角标机制 13-57-19 经验妖怪零态实拍，年兽角标形态 NEEDS LIVE，fail-open）
        return bool(self._matched_room_battle(
            match=lambda: self.auto_match("年兽", wait=self.config.get("Match Wait"),
                                          on_selected=lambda: self._hub_badge_veto("年兽"))))

