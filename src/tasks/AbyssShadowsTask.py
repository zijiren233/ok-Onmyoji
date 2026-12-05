import re
import time

import cv2
import numpy as np

from src.tasks.BaseBattleTask import BaseBattleTask

_TITLE_RE = re.compile('暗域')
_SELECT_TITLE_RE = re.compile('^狭间暗域$')
_ASSEMBLY_RE = re.compile('集结中')
_FINISH_RE = re.compile('挑战结束')
_REPORT_ANCHOR_RE = re.compile('怪物分布')
_TYPE_TAG_RE = re.compile('精英|副将|首领')
_GO_RE = re.compile('^前往$|^挑战$')
_REWARD_LEFT_RE = re.compile(r'奖励剩余(\d+)/(\d+)')
_SETTLE_RE = re.compile('本次伤害|刷新最高成绩')
_DAMAGE_RE = re.compile(r'\d{3,}')
_NO_REWARD_RE = re.compile('无法获得奖励')
_GOTO_RE = re.compile('是否前往.+挑战该怪物')
_GAIN_RE = re.compile('获得奖励')
_SCORE_NUM_RE = re.compile(r'^\d{1,12}$')
_HP_RE = re.compile(r'\d{4,}\s*/\s*\d{6,}')   # 战斗 HUD boss 血条「59532328/67200000」（SCENE 框）


def _seal_binary(mat):
    """「已击败」红章搜索区预处理（Abyss_Sealed 模板同款烘焙口径）：红主导像素二值化
    + GaussianBlur(5,5)。模板与搜索区同为模糊二值图后 TM_CCOEFF_NORMED 跨卡面稳定
    （真图矩阵 24/24 定版：章卡 0.821-0.949 / 活卡 ≤0.352，阈值 0.7 双侧余量真实；
    半透明红章下画透色，原色模板+mask 的 CCOEFF 不可用）。"""
    b, g, r = mat[..., 0].astype(int), mat[..., 1].astype(int), mat[..., 2].astype(int)
    m = ((r > 110) & (r - g > 40) & (r - b > 40)).astype(np.uint8) * 255
    return cv2.cvtColor(cv2.GaussianBlur(m, (5, 5), 0), cv2.COLOR_GRAY2BGR)


class AbyssShadowsTask(BaseBattleTask):
    """寮内狭间暗域：周五~周日开放（神社排期卡，会长/副会长消耗寮勋章开启）。

    流程：庭院 → 阴阳寮 → 寮神社排期卡「狭间暗域」→ 选择页（未开启按配置开启/
    切难度）→ 神龙暗域场景 → 集结期等「集结中」消失 → 战报「怪物分布」逐区逐类
    打怪：点卡片开怪物页 →（可选预设面板换队+锁阵容）→ 挑战 → 战斗内按成绩模式
    提前退出或等时间到 → 结算「本次伤害」点屏幕继续 → 下一只。个人奖励次数 =
    前 6 精英 / 4 副将 / 2 首领（按「只」计，同一只重复打成绩累计、只消耗一次）；
    「挑战结束」顶栏签出现即活动结束收工。奖励无需手动领取（活动结束自动发邮件）。
    """

    TEAM_SESSION = True  # 寮多人玩法：休息/摸鱼/抖动一律不做

    README = """## 任务说明
寮内狭间暗域：周五~周日开放，由寮会长/副会长在寮神社消耗寮勋章开启（易/普/难/极四档，
消耗 300/600/900/900）。进阴阳寮 → 寮神社排期卡「狭间暗域」→ 选择页 → 四处暗域
（神龙/孔雀/白藏主/黑豹，各 1 首领+2 副将+3 精英）→ 战报逐卡前往挑战。
## 要点
- **开启暗域**：未开启时「开启暗域」开=点「开启」按钮并确认（消耗寮勋章，开启当日
  无法挑战道馆；需开启权限，无权限会失败）；关=检测到未开启直接结束。「挑战难度」
  只在本次由本任务开启时生效（已开启的活动难度不可改）。
- **个人奖励次数**：每期前 6 只精英、4 只副将、2 只首领有奖励（按「只」计：同一只
  重复打成绩累计、只消耗一次次数）。任务按「只」计配额，单只的场次收口后即换下一只，
  不重复消耗次数打已拿满的怪。怪物页「奖励剩余」读出 0 时该类型本轮整类跳过（游戏侧
  权威，防用户手动打过或恢复重入后空打）。奖励无需手动领取（活动结束后自动发邮件）。
- **成绩模式**：①奖励挡位=按精英/副将/首领分别选奖励档位，战斗内「当前成绩」（游戏侧
  按怪累计）达到档位下界即提前退出（档位伤害需求见配置描述）；②自定义成绩=自己填各
  类型单怪目标伤害（万）；③限时打满=不提前退，每场打到战斗倒计时结束就换下一只；
  ④打死为止=反复打同一只直到「怪物分布」里盖上已击败章再换下一只（连发补打上限 3 场，
  防个别怪打不死卡住流程）。
- **战报快捷路**：全程走战报「怪物分布」点卡片直达怪物页；点「前往」不一定是切场景——
  同区远怪是走图过去后按钮变「挑战」需再点，跨区才弹确认框（照常确定）；就近怪直接
  显示「挑战」。
- **预设换队**：开启后在怪物页「队伍预设」面板按「队伍名」选队出战（同时替换御魂和
  队伍），随后点右缘「阵容」锁徽章锁定阵容（锁定后点挑战直进战斗）；换队失败即结束
  任务。出战后的「契灵已装配」确认弹窗由面板换队通用逻辑自动确认。
- 同一暗域内击败精英/副将可使更高等级战斗中同名怪血量-50%（连协），任务按
  精英→副将→首领顺序逐区推进（神龙→孔雀→白藏主→黑豹）。
- 顶栏出现「挑战结束」（全部打完或 30 分钟挑战期结束）即收工；活动结束后奖励自动
  发邮件，无需领取。任务可重入：崩溃重启后已在狭间战斗内/场景中会被识别并续打
  （配额账本内存态，恢复后按游戏侧已击败章与奖励余量重建，不会超打奖励次数）。"""

    FLOW_CHART = [
        ("start", "启动：日常-寮内-狭间暗域"),
        ("step", "回主页 → 进阴阳寮 → 寮神社排期卡「狭间暗域」"),
        ("dec", "选择页显示「开启」钮（活动未开启）?", [
            ("是", [
                ("dec", "配置「开启暗域」?", [
                    ("否", [("step", "按完成收工（活动未开启）")]),
                    ("是", [("step", "按「挑战难度」配置点难度弹层选档 → 点「开启」→ 确认弹窗点确定"),
                            ("step", "等「开启」钮消失（=书册出现进度章，开启成功）")]),
                ]),
            ]),
            ("否", []),
        ]),
        ("step", "进神龙暗域 → 集结期等「集结中」消失（顶栏「挑战结束」=活动已结束直接收工）"),
        ("loop", "逐区循环（神龙→孔雀→白藏主→黑豹）", [
            ("step", "战报「怪物分布」读 6 卡：已击败章跳过，活卡按 精英→副将→首领 与配额排程"),
            ("loop", "逐卡战斗循环", [
                ("step", "点卡片开怪物页（无前往/挑战=已死跳过）"),
                ("dec", "开启「预设换队」?", [
                    ("是", [("step", "「队伍预设」面板按「队伍名」出战（契灵确认弹窗自动确定）→ 锁阵容", "失败直接结束任务")]),
                    ("否", []),
                ]),
                ("step", "点「前往/挑战」（前往=同区走图后按钮变「挑战」再点，跨区弹窗照常确定；"
                         "零奖励弹窗勾「本次活动不再提醒」后确定）→ 战斗"),
                ("dec", "成绩模式?", [
                    ("奖励挡位/自定义成绩", [("step", "「当前成绩」（游戏侧按怪累计）达到目标 → 左上退出+确认弹窗；否则等战斗倒计时结束")]),
                    ("限时打满", [("step", "不提前退，等战斗倒计时结束就换下一只")]),
                    ("打死为止", [("step", "每场打完回战报复核已击败章，未击败再打同一只（连发上限 3 场后换下一只）")]),
                ]),
                ("step", "结算读「本次伤害」→ 点屏幕继续 → 记账（按「只」计配额）并换下一只"),
            ]),
            ("step", "切下一区（战报左列暗域条目，全灭红蛋奖励弹窗点掉）"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    # ---- 寮导航与选择页（真实帧全帧 OCR 实测）----
    BOARD_CARD_BOX = (0.0, 0.42, 1.0, 0.95)        # 神社排期板「狭间暗域」卡标题 @(0.598,0.688)
    SELECT_TITLE_BOX = (0.03, 0.01, 0.30, 0.10)    # 选择页标题「狭间暗域」@(0.168,0.05)
    OPEN_BTN_BOX = (0.85, 0.82, 0.97, 0.93)        # 未开启态右下菱形「开启」@(0.911,0.874)
    # 圆圈箭头难度钮（点后上方弹四圆标）。261/264 双帧实测：金箭头核中心 (0.569,0.934)、
    # 徽章环中心 (0.564,0.934)——旧点 (0.543,0.931) 落在极圆标与徽章之间的地板缝上点击无效
    # （离任一元素边 ≥0.021），配置难度会被静默忽略，复审计几何复测更正
    DIFF_ARROW_POINT = (0.565, 0.933)
    # 难度弹层四圆标（262 帧实测中心：易 0.573/普 0.665/难 0.763/极 0.854；点值取中心略收）
    DIFF_POINTS = {'易': (0.517, 0.570), '普': (0.517, 0.659),
                   '难': (0.516, 0.760), '极': (0.522, 0.853)}
    # 四书册点击点（中心；实测）
    BOOK_POINTS = {'神龙暗域': (0.194, 0.395), '孔雀暗域': (0.424, 0.327),
                   '白藏主暗域': (0.653, 0.373), '黑豹暗域': (0.909, 0.342)}

    # ---- 暗域场景（实测）----
    SCENE_TITLE_BOX = (0.35, 0.01, 0.65, 0.09)     # 场景标题「神龙暗域」@(0.5,0.044)
    STATUS_BOX = (0.38, 0.075, 0.65, 0.14)         # 「集结中 02:25」/「挑战结束 00:36」@(0.51,0.106)
    BTN_REPORT_BOX = (0.90, 0.54, 1.0, 0.64)       # 右缘「战报」圆钮 @(0.954,0.588)
    REGION_ARROW_POINT = (0.417, 0.052)            # 标题左圆圈箭头=区域切换总览（备用路，未接线）

    # ---- 战报「怪物分布」（实测）----
    REPORT_ANCHOR_BOX = (0.20, 0.19, 0.42, 0.28)   # 「怪物分布」@(0.305,0.236)
    SIDE_POINTS = {'神龙暗域': (0.124, 0.311), '孔雀暗域': (0.125, 0.496),
                   '白藏主暗域': (0.128, 0.679), '黑豹暗域': (0.129, 0.866)}
    # 六卡（搜索框供已击败章识别，click=卡片点击点；类型顺序=排程顺序 精英→副将→首领；
    # 切区走 SIDE_POINTS 固定点击，无需「当前」签识别）
    CARDS = [
        {'type': 'elite', 'box': (0.345, 0.585, 0.415, 0.688), 'click': (0.368, 0.635)},
        {'type': 'elite', 'box': (0.535, 0.585, 0.605, 0.688), 'click': (0.557, 0.635)},
        {'type': 'elite', 'box': (0.725, 0.585, 0.795, 0.688), 'click': (0.747, 0.635)},
        {'type': 'general', 'box': (0.403, 0.397, 0.478, 0.507), 'click': (0.432, 0.451)},
        {'type': 'general', 'box': (0.650, 0.397, 0.725, 0.507), 'click': (0.687, 0.451)},
        {'type': 'boss', 'box': (0.528, 0.202, 0.600, 0.325), 'click': (0.561, 0.262)},
    ]
    SEAL_THRESHOLD = 0.7                            # Abyss_Sealed 定版矩阵（正 ≥0.821/负 ≤0.352）

    # ---- 怪物页（实测）----
    TYPE_TAG_BOX = (0.29, 0.19, 0.37, 0.29)        # 精英/副将/首领竖签 @(0.330,0.242)（OCR 可读）
    GO_BOX = (0.84, 0.81, 0.97, 0.95)              # 菱形「前往」@(0.906,0.875)/「挑战」@(0.904,0.874)
    REWARD_LEFT_BOX = (0.80, 0.915, 0.96, 0.965)   # 「奖励剩余6/6」@(0.890,0.939)
    PRESET_LABEL_BOX = (0.665, 0.91, 0.785, 0.985)  # 底部「队伍预设」标签（与右侧式神录相邻，
    # 宽框会把两标签读成一块导致点中点落进式神录——GateTask 同教训）
    PRESET_ENTRY_POINT = (0.722, 0.895)            # 「队伍预设」图标中心（标签只做可见性校验）
    PANEL_GROUP_BOX = (0.435, 0.30, 0.515, 0.80)   # 面板左分组列（默认分组@(0.474,0.335)…分组7@0.756）
    PANEL_NAME_BOX = (0.52, 0.28, 0.84, 0.76)      # 队伍卡片列（葛叶土@(0.596,0.322)…）
    PANEL_GO_BOX = (0.62, 0.73, 0.74, 0.83)        # 面板「出战」@(0.679,0.78)
    LOCK_BOX = (0.855, 0.690, 0.925, 0.775)        # 右缘「阵容」锁徽章（Challenge_Lock 双态复用：
    # 锁定态 0.982/未锁态 0.988，负样本 ≤0.45；复用 Lock_team 既有名单零新模板）
    MONSTER_BACK_RECT = (0.014, 0.020, 0.046, 0.078)  # 怪物页左上返回（关页回场景；无确认弹窗
    # 与战斗内退出同位不同职责——若实机出现确认弹窗由关闭后复核+X 钮兜底，NEEDS LIVE）

    # ---- 战斗内/结算（实测）----
    SCORE_LABEL_BOX = (0.04, 0.11, 0.20, 0.16)     # 「当前成绩」标签 @(0.086,0.141)（战斗锚）
    SCORE_BOX = (0.04, 0.155, 0.30, 0.225)         # 成绩数字 @(0.162,0.186)
    SETTLE_BOX = (0.25, 0.50, 0.55, 0.62)          # 结算「本次伤害」@(0.361,0.557)
    DAMAGE_BOX = (0.35, 0.60, 0.70, 0.72)          # 伤害数字 64363257 @(0.508,0.657)
    # 狭间胜利横幅为异版式（Battle_Success 模板实测 MISS 0.343），结算识别走上面 OCR 锚

    # ---- 弹窗（「确定」用基类通用 POPUP_OK_BOX @(0.588,0.608)；狭间无取消路径）----
    POPUP_TEXT_BOX = (0.30, 0.36, 0.72, 0.52)      # 弹窗正文（跨域前往/零奖励/开启确认）
    # 「本次活动不再提醒」勾选框：286 帧实测 59x60px 方块中心 (0.4355,0.5036)——
    # 旧点 (0.451,0.505) 恰压框右缘（框宽仅 0.031），点击抖动下命中率不足半，
    # 复审计几何复测更正
    NO_REMEMBER_POINT = (0.436, 0.504)
    GAIN_BOX = (0.30, 0.20, 0.72, 0.36)            # 「获得奖励」弹窗标题（红蛋/一键领取）

    # 个人奖励配额（官方口径：按「只」计；怪物页「奖励剩余 6/6、4/4、2/2」实测印证）
    QUOTA = {'elite': 6, 'general': 4, 'boss': 2}
    # 奖励档位伤害下界（万；官方档位表，成绩=伤害且同怪重复打累计）
    TIER_DAMAGE = {
        'elite': (1, 437, 1748, 3058, 6116),
        'general': (1, 169, 841, 3361, 5880, 10921),
        'boss': (1, 290, 1461, 4381, 7301, 17521),
    }
    REFIGHT_CAP = 3   # 同怪连发补打上限：打死为止未击败/挡位未达标达上限即换下一只（防死循环）
    ASSEMBLY_WAIT = 240                             # 集结期兜底上限（官方 3 分钟 + 余量）

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-狭间暗域"
        # 游戏侧「奖励剩余」读出 0 的类型本轮整类跳过（游戏权威，防空打无奖励怪）
        self._type_exhausted = set()
        self.description = ("寮内狭间暗域，周五~周日开放；按奖励档位/自定义成绩/限时/打死四种模式"
                            "打满个人奖励次数；多人玩法全程不休息、不摸鱼")
        self.default_config.update({
            "Open Enable": False,
            "Difficulty": "极",
            "Score Mode": "奖励挡位",
            "Elite Tier": "5档",
            "General Tier": "6档",
            "Boss Tier": "6档",
            "Elite Score": 0,
            "General Score": 0,
            "Boss Score": 0,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_type.update({
            # 难度只在「由本任务开启」时有意义：随代开开关显隐（配置值保留，切换不丢）
            "Open Enable": {"sub_configs": {True: ["Difficulty"]}},
            "Difficulty": {"type": "drop_down", "options": ["易", "普", "难", "极"]},
            # 成绩模式按所选值显隐参数行：奖励挡位→三档位、自定义成绩→三成绩；
            # 限时打满/打死为止无参数行（框架 sub_configs 原生机制，Humanize/御魂同款）
            "Score Mode": {
                "type": "drop_down",
                "options": ["奖励挡位", "自定义成绩", "限时打满", "打死为止"],
                "sub_configs": {
                    "奖励挡位": ["Elite Tier", "General Tier", "Boss Tier"],
                    "自定义成绩": ["Elite Score", "General Score", "Boss Score"],
                },
            },
            "Elite Tier": {"type": "drop_down", "options": ["不打", "1档", "2档", "3档", "4档", "5档"]},
            "General Tier": {"type": "drop_down", "options": ["不打", "1档", "2档", "3档", "4档", "5档", "6档"]},
            "Boss Tier": {"type": "drop_down", "options": ["不打", "1档", "2档", "3档", "4档", "5档", "6档"]},
            # 队伍参数只随预设换队开关显示（空名=不换队的口径不变）
            "Preset Enable": {"sub_configs": {True: ["Team Name", "Group Name"]}},
        })
        self.config_description.update({
            "Open Enable": "活动未开启时是否由本任务开启：开=点「开启」并确认（需寮会长/副会长权限，"
                           "消耗寮勋章，开启当日无法挑战道馆）；关=检测到未开启直接结束",
            "Difficulty": "开启时选择的难度（仅「开启暗域」开启且本次由本任务开启时生效；已开启的"
                          "活动难度不可更改）。易/普/难/极消耗 300/600/900/900 寮勋章",
            "Score Mode": "成绩模式：奖励挡位=按各类型目标档位提前退出；自定义成绩=自己填目标伤害；"
                          "限时打满=每场打到战斗倒计时结束就换下一只；打死为止=反复打同一只直到"
                          "已击败（连发补打上限 3 场后换下一只）",
            "Elite Tier": "精英目标奖励档位：1档≥1万、2档≥437万、3档≥1748万、4档≥3058万、"
                          "5档≥6116万伤害（成绩按怪累计）；不打=跳过全部精英",
            "General Tier": "副将目标奖励档位：1档≥1万、2档≥169万、3档≥841万、4档≥3361万、"
                            "5档≥5880万、6档≥10921万伤害（成绩按怪累计）；不打=跳过全部副将",
            "Boss Tier": "首领目标奖励档位：1档≥1万、2档≥290万、3档≥1461万、4档≥4381万、"
                         "5档≥7301万、6档≥17521万伤害（成绩按怪累计）；不打=跳过全部首领",
            "Elite Score": "自定义成绩模式：精英单怪目标伤害（万），当前成绩（按怪累计）达到即提前退出；0=不打精英",
            "General Score": "自定义成绩模式：副将单怪目标伤害（万）；0=不打副将",
            "Boss Score": "自定义成绩模式：首领单怪目标伤害（万）；0=不打首领",
            "Preset Enable": "预设换队：怪物页「队伍预设」面板按「队伍名」选队出战（同时替换御魂和"
                             "队伍）并锁定阵容；换队失败即结束任务",
            "Team Name": "要应用的队伍预设名称（游戏内「队伍预设」里的名字）；留空跳过换队，按当前阵容战斗",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
        })
        # 单场战斗游戏侧限时 3 分钟，超时留证按失败记账；多人玩法永不伪装人类。
        # 下限 210：战斗看护 deadline=BattleTime+30，低于单场 180s 会提前判超时误报失败
        self.default_config["BattleTime"] = 240
        self.config_type["BattleTime"] = {"min": 210, "max": 300}
        self.config_description["BattleTime"] = (
            "单场战斗等待上限（秒）；游戏单场倒计时 3 分钟，正常无需调整")
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")

    # ---- 成绩目标解析 ----
    def _tier_target(self, card_type):
        """该类型单怪目标伤害（万）：挡位模式查档位下界，自定义模式读成绩配置；
        不打返回 0（限时/打死模式返回 None=不限）。"""
        mode = self.config.get("Score Mode")
        if mode == "限时打满" or mode == "打死为止":
            return None
        if mode == "自定义成绩":
            key = {'elite': 'Elite Score', 'general': 'General Score', 'boss': 'Boss Score'}[card_type]
            try:
                return int(self.config.get(key) or 0)
            except (TypeError, ValueError):
                # 手编 config.json 填非数字的防御（对齐 GreenNum 钳制口径）：按不打处理
                self.log_warning(f"自定义成绩配置 {key} 不是数字，按 0（不打）处理")
                return 0
        tier_key = {'elite': 'Elite Tier', 'general': 'General Tier', 'boss': 'Boss Tier'}[card_type]
        tier = str(self.config.get(tier_key) or '不打')
        if tier == '不打':
            return 0
        n = int(tier[:-1])
        return self.TIER_DAMAGE[card_type][n - 1]

    # ---- 入口导航 ----
    def abyss_select_page(self):
        """进阴阳寮 → 神社排期卡「狭间暗域」→ 选择页（标题复核，入口点击走
        click_entry_confirm 单源：被吞补点一次）。寮入口/神社原子步复用
        HomeNavMixin 单源（与阴界之门共用）。"""
        self.info_set("步骤", "进入阴阳寮")
        self.enter_lodge()
        if self.wait_click_ocr(match=re.compile('狭间暗域'),
                               box=self.box_of_screen(0.0, 0.10, 0.60, 0.75),
                               raise_if_not_found=False, time_out=3, after_sleep=1):
            self.log_info("寮首页找到狭间暗域入口")
            return self._to_select_page()
        # 兜底：底栏神社 → 排期板卡片（板可能在首屏未露出，先下滑一屏再找）
        if not self.enter_shrine():
            return False
        if self.wait_click_ocr(match=re.compile('狭间暗域'), box=self.box_of_screen(*self.BOARD_CARD_BOX),
                               raise_if_not_found=False, time_out=4, after_sleep=1):
            return self._to_select_page()
        self.swipe_relative(0.5, 0.75, 0.5, 0.45, duration=0.8, settle_time=1)
        if not self.wait_click_ocr(match=re.compile('狭间暗域'), box=self.box_of_screen(*self.BOARD_CARD_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_warning("神社排期板上没有狭间暗域（可能不在开放时段）", screenshot=True)
            return False
        return self._to_select_page()

    def _to_select_page(self):
        """排期卡点击 → 选择页标题复核。"""
        return self.click_entry_confirm(
            click=lambda: self.wait_click_ocr(match=re.compile('狭间暗域'),
                                              box=self.box_of_screen(*self.BOARD_CARD_BOX),
                                              raise_if_not_found=False, time_out=2, after_sleep=0.6),
            entered=lambda: bool(self.ocr(match=_SELECT_TITLE_RE,
                                          box=self.box_of_screen(*self.SELECT_TITLE_BOX))),
            window=3.0)

    # ---- 选择页状态 ----
    def select_page_state(self):
        """选择页状态：'closed'（右下「开启」钮在场）/ 'open'。"""
        if self.ocr(match=re.compile('^开启$'), box=self.box_of_screen(*self.OPEN_BTN_BOX)):
            return 'closed'
        return 'open'

    def open_activity(self):
        """按配置选难度并点「开启」→ 确认弹窗确定 → 等开启成功（「开启」钮消失）。
        失败返回 False（无权限/勋章不足等）。"""
        diff = str(self.config.get("Difficulty") or '极')
        self.log_info(f"开启狭间暗域（难度 {diff}）：点难度钮选档")
        self.click_relative(*self.DIFF_ARROW_POINT, after_sleep=1)
        point = self.DIFF_POINTS.get(diff)
        if point:
            self.click_relative(*point, after_sleep=1)
        else:
            self.log_warning(f"未知难度 {diff}，跳过切难度")
        if not self.wait_ocr(match=re.compile('^开启$'), box=self.box_of_screen(*self.OPEN_BTN_BOX),
                             raise_if_not_found=False, time_out=5):
            self.log_warning("开启按钮没等到（可能已在弹层下）", screenshot=True)
        self.click_relative(0.911, 0.874, after_sleep=1)
        # 开启确认弹窗（「是否消耗900寮勋章开启 狭间暗域·极?」）点确定
        if not self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(*self.POPUP_OK_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_warning("开启确认弹窗没出现（可能无开启权限）", screenshot=True)
            return False
        # 开启成功判据：「开启」钮消失（书册出现 0% 进度章）
        if self.wait_until(lambda: not self.ocr(match=re.compile('^开启$'),
                                                box=self.box_of_screen(*self.OPEN_BTN_BOX)),
                           time_out=10, settle_time=0, raise_if_not_found=False):
            self.log_info(f"狭间暗域已开启（{diff}）")
            return True
        self.log_warning("点了开启但按钮未消失（开启未生效）", screenshot=True)
        return False

    # ---- 场景 ----
    def enter_region(self, region, first=False):
        """进指定暗域场景并复核标题；first=True 时从选择页点书册进入。
        场景切换/进入走 click_entry_confirm 单源（转场含自动跑图，确认窗 6s）。"""
        if first:
            point = self.BOOK_POINTS.get(region)
            entered = lambda: bool(self.ocr(match=re.compile(f'^{region}$'),
                                            box=self.box_of_screen(*self.SCENE_TITLE_BOX)))
            ok = self.click_entry_confirm(
                click=lambda: self.click_relative(*point, after_sleep=0.6),
                entered=entered, window=6.0)
            if not ok:
                self.log_warning(f"点书册没进 {region} 场景", screenshot=True)
            return ok
        return self._switch_region_via_report(region)

    def _switch_region_via_report(self, region):
        """战报左列暗域条目切区（场景自动跳转）；全灭区被迫弹「获得奖励」点掉。
        走 click_entry_confirm 单源（跨区跑图数秒，确认窗 8s）。"""
        self.log_info(f"战报切区 → {region}")
        if not self._open_report():
            return False
        point = self.SIDE_POINTS.get(region)
        ok = self.click_entry_confirm(
            click=lambda: self.click_relative(*point, after_sleep=0.6),
            entered=lambda: bool(self.ocr(match=re.compile(f'^{region}$'),
                                          box=self.box_of_screen(*self.SCENE_TITLE_BOX))),
            window=8.0)
        self._dismiss_gain_popup()
        if not ok:
            self.log_warning(f"切区没到 {region}", screenshot=True)
        return ok

    def _dismiss_gain_popup(self):
        """「获得奖励」弹窗（切区路过全灭暗域被迫触发/红蛋）：点空白关闭。"""
        if self.wait_ocr(match=_GAIN_RE, box=self.box_of_screen(*self.GAIN_BOX),
                         raise_if_not_found=False, time_out=3):
            self.log_info("「获得奖励」弹窗（暗域全灭红蛋），点掉")
            self.click_rect_random((0.45, 0.88, 0.75, 0.97), after_sleep=1)
            self.click_rect_random((0.45, 0.88, 0.75, 0.97), after_sleep=1)

    def wait_assembly(self):
        """集结期等待：「集结中 mm:ss」在顶栏即等待；「挑战结束」出现返回 'finish'
        （活动已结束）；消失返回 'ready'；超时按 'ready' 放行（fail-open）。"""
        deadline = time.time() + self.ASSEMBLY_WAIT
        texts = ''
        while time.time() < deadline and self.enabled:
            status = self.ocr(box=self.box_of_screen(*self.STATUS_BOX))
            texts = ' '.join(b.name for b in (status or []))
            if _FINISH_RE.search(texts):
                return 'finish'
            if not _ASSEMBLY_RE.search(texts):
                return 'ready'
            self.sleep(2)
        # fail-open 放行留证：这是唯一「判断错误会直接错误行动」的超时分支，
        # 带上当时顶栏文本便于事后复原
        self.log_warning(f"集结期等待超时（顶栏：{texts or '无识别'}），按可挑战放行", screenshot=True)
        return 'ready'

    # ---- 战报 ----
    def _open_report(self):
        """点右缘「战报」→ 「怪物分布」锚复核。已在战报页则直通。"""
        if self.ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX)):
            return True
        if not self.wait_click_ocr(match=re.compile('^战报$'), box=self.box_of_screen(*self.BTN_REPORT_BOX),
                                   raise_if_not_found=False, time_out=5, after_sleep=1):
            self.log_warning("找不到战报按钮", screenshot=True)
            return False
        if not self.wait_ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX),
                             raise_if_not_found=False, time_out=5):
            self.log_warning("战报页没打开（没看到怪物分布）", screenshot=True)
            return False
        return True

    def _card_sealed(self, card):
        """战报卡片是否盖「已击败」章：Abyss_Sealed（预二值化模板）+ 搜索区同款
        红二值化。识别不出（无帧等）fail-open 视为未击败（会点卡开页兜底）。"""
        hit = self.find_one('Abyss_Sealed', box=self.box_of_screen(*card['box']),
                            frame_processor=_seal_binary, threshold=self.SEAL_THRESHOLD)
        return bool(hit)

    def plan_cards(self):
        """战报页读六卡：返回 (alive_cards, all_dead)。alive 按类型顺序
        （精英→副将→首领）与卡位顺序排列。"""
        alive = []
        for card in self.CARDS:
            if not self._card_sealed(card):
                alive.append(card)
        return alive, len(alive) == 0

    # ---- 怪物页与战斗 ----
    def _monster_page_open(self):
        return bool(self.ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX)))

    def _close_monster_page(self):
        """关怪物页回场景：左上返回 → 页未关补点右缘「阵容」旁的关闭（NEEDS LIVE：
        素材未见独立关闭钮口径，返回复核为准）。"""
        if not self._monster_page_open():
            return True
        self.click_rect_random(self.MONSTER_BACK_RECT, after_sleep=1)
        if not self._monster_page_open():
            return True
        self.click_rect_random(self.MONSTER_BACK_RECT, after_sleep=1)
        closed = not self._monster_page_open()
        if not closed:
            self.log_warning("怪物页关不上（左上返回两次未生效）", screenshot=True)
        return closed

    def _deploy_preset_and_lock(self):
        """怪物页预设换队（switch_team_by_page_panel 单源；出战后的契灵确认弹窗由
        其 confirm_box 两层「确定」通用逻辑覆盖）→ 右缘「阵容」锁徽章上锁
        （Challenge_Lock/Challenge_Not_Lock 既有名单复用）。任一步失败 False。"""
        name = self._preset_swap_team()
        if name is None:
            return True
        if not self.switch_team_by_page_panel(
                name, self.config.get("Group Name") or "",
                entry_box=self.PRESET_LABEL_BOX, entry_point=self.PRESET_ENTRY_POINT,
                group_box=self.PANEL_GROUP_BOX, name_box=self.PANEL_NAME_BOX,
                go_box=self.PANEL_GO_BOX, entry_text="队伍预设"):
            self.log_warning("怪物页预设换队失败")
            return False
        self.Lock_team(self.LOCK_BOX, lock=True, confirm=3)
        return True

    def _read_reward_left(self):
        """怪物页「奖励剩余 N/M」→ (N, M)；读不出返回 None（fail-open）。"""
        for b in self.ocr(box=self.box_of_screen(*self.REWARD_LEFT_BOX)):
            m = _REWARD_LEFT_RE.search(b.name)
            if m:
                return int(m.group(1)), int(m.group(2))
        return None

    def fight_card(self, card, region_key):
        """对一张活卡执行完整战斗（点卡 → 怪物页 → 换队/锁 → 挑战 → 战斗 → 结算）。

        返回 (status, damage 万)：status ∈ {'ok', 'dead', 'failed'}；damage=None
        表示本场没读到结算伤害。点卡未开页先点掉可能压场的「获得奖励」弹窗再补点
        一次，仍开不了才判死（防点击被吞/被弹窗遮蔽误判）。"""
        opened = False
        for attempt in range(2):
            self.click_relative(*card['click'], after_sleep=1.2)
            if self.wait_ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX),
                             raise_if_not_found=False, time_out=3):
                opened = True
                break
            if attempt == 0:
                self.log_info(f"卡片 {region_key} 点击未开怪物页，清弹窗后补点一次")
                self._dismiss_gain_popup()
        if not opened:
            self.log_warning(f"卡片 {region_key} 两次点击未开出怪物页（类型签未读到）→ 视为已击败跳过",
                             screenshot=True)
            self.snapshot(f"判死-{region_key}")
            self._close_monster_page()
            return 'dead', None
        tag = self.ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX))
        reward = self._read_reward_left()
        if reward and reward[0] == 0:
            # 游戏侧该类型奖励次数已耗尽（用户手动打过/恢复重入）：整类标记跳过
            self._type_exhausted.add(card['type'])
            self.log_info(f"{region_key} 显示奖励剩余 0/{reward[1]}，{card['type']} 类型本轮不再打")
        self.log_info(f"怪物页就位：{'/'.join(b.name for b in tag or [])} "
                      f"奖励剩余 {reward[0] if reward else '?'}")
        if not self._deploy_preset_and_lock():
            self._close_monster_page()
            return 'failed', None
        return self._fight_from_page(card, region_key)

    def _fight_from_page(self, card, region_key):
        """怪物页点「前往/挑战」→ 战斗 → 结算。返回 (status, damage)。"""
        # 判死是低频路径：先短等一拍再下结论，防菱形钮文字 OCR 单帧抖动把活卡误拉黑
        go = self.wait_ocr(match=_GO_RE, box=self.box_of_screen(*self.GO_BOX),
                           raise_if_not_found=False, time_out=2)
        if not go:
            # 页开着但没有前往/挑战（他人刚击杀等）：按已击败处理
            self.log_info(f"怪物页无前往/挑战按钮 → 视为已击败跳过（{region_key}）")
            self.snapshot(f"判死-无按钮-{region_key}")
            self._close_monster_page()
            return 'dead', None
        self.click_box(go[0], after_sleep=1)
        if go[0].name == '前往':
            # 点「前往」≠必定切场景（就近怪直接「挑战」；同区远怪走图后按钮变「挑战」
            # 需再点，跨区弹确认框）——统一等「挑战」出现并补点，弹窗在等待环内处理
            if not self._await_challenge(card, region_key):
                self._close_monster_page()
                return 'failed', None
        else:
            # 零奖励配额弹窗（「无法获得奖励，是否继续挑战？」）：勾「本次活动不再提醒」后确定
            if self.wait_ocr(match=_NO_REWARD_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                             raise_if_not_found=False, time_out=3):
                self.log_info("奖励次数已用尽的确认弹窗：勾选不再提醒后确定")
                self._type_exhausted.add(card['type'])
                self.click_relative(*self.NO_REMEMBER_POINT, after_sleep=0.6)
                self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(*self.POPUP_OK_BOX),
                                    raise_if_not_found=False, time_out=4, after_sleep=1)
        # 解锁阵容时点挑战会先落准备页：出现「准备」即点（锁定阵容直进战斗无此页）
        if self.wait_ocr(match=re.compile('^准备$'), box=self.box_of_screen(*self.PREP_READY_BOX),
                         raise_if_not_found=False, time_out=4):
            self.log_info("停在准备页（阵容未锁），点准备开战")
            if not self.prep_enter_battle():
                self.log_warning("准备页点准备未进战斗", screenshot=True)
                return 'failed', None
        self.change_auto()
        damage = self._battle_watch(card, region_key)
        if damage is None and not self._wait_settle_click_through():
            return 'failed', None
        return 'ok', damage

    def _await_challenge(self, card, region_key):
        """点「前往」后等走图完成（按钮变「挑战」即点）：零奖励弹窗勾选后确定、
        跨暗域确认确定后继续等（自动跳场景→按钮变「挑战」）。约 25s 内没等到 False
        （同区走图数秒/跨区跳转+走图十余秒，25s 含慢机余量）。"""
        deadline = time.time() + 25
        while time.time() < deadline and self.enabled:
            if self.wait_ocr(match=_NO_REWARD_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                             raise_if_not_found=False, time_out=1):
                self.log_info("奖励次数已用尽的确认弹窗：勾选不再提醒后确定")
                self._type_exhausted.add(card['type'])
                self.click_relative(*self.NO_REMEMBER_POINT, after_sleep=0.6)
                self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(*self.POPUP_OK_BOX),
                                    raise_if_not_found=False, time_out=4, after_sleep=1)
                continue
            if self.wait_ocr(match=_GOTO_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                             raise_if_not_found=False, time_out=1):
                self.log_warning("出现跨暗域前往确认（照常确定）", screenshot=True)
                self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(*self.POPUP_OK_BOX),
                                    raise_if_not_found=False, time_out=4, after_sleep=1)
                continue
            challenge = self.ocr(match=re.compile('^挑战$'), box=self.box_of_screen(*self.GO_BOX))
            if challenge:
                self.click_box(challenge[0], after_sleep=1)
                return True
            self.sleep(1)
        self.log_warning("前往后没等到「挑战」按钮", screenshot=True)
        self.snapshot(f"等挑战超时-{region_key}")
        return False

    _TARGET_UNSET = object()

    def _battle_watch(self, card, region_key, target=_TARGET_UNSET):
        """战斗内看护：挡位/自定义模式「当前成绩」（游戏侧按怪累计，同怪重复打累加）
        达标即左上退出+确认；限时/打死模式等到结算自然出现。返回结算伤害（万），
        读不到 None。target 显式传 None=不做成绩提前退出（崩溃恢复接管场：怪物类型
        未知）。「挑战结束」在战斗中不会出现（顶栏属场景 HUD），退出后由主循环复核。
        成绩读数即游戏侧累计值，无需任务侧再叠历史账本（本怪历史账本仅用于回页后的
        补打判定，见 _refight_needed）。"""
        if target is self._TARGET_UNSET:
            target = self._tier_target(card['type'])
        deadline = time.time() + max(60, int(self.config.get("BattleTime") or 240)) + 30
        exited = False
        while time.time() < deadline and self.enabled:
            if self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX),
                             raise_if_not_found=False, time_out=0.5):
                break
            if target is not None and not exited:
                score = self._read_score()
                if score >= target:
                    self.log_info(f"{region_key} 当前成绩 {score} 万 ≥ 目标 {target} 万，"
                                  "点左上退出提前结算")
                    if not self._exit_via_topleft_confirm():
                        self.log_warning("提前退出确认未生效，补点一次")
                        self._exit_via_topleft_confirm()
                    self._bump('retreat')
                    exited = True
                    continue
            self.sleep(1)
        else:
            self._bump('timeout_fight')
            self.log_warning("战斗等待超时未见到结算", screenshot=True)
            return None
        return self._settle_click_through()

    def _read_score(self):
        """读战斗内「当前成绩」数字（万，向下取整）；读不到返回 0。"""
        for b in self.ocr(match=_SCORE_NUM_RE, box=self.box_of_screen(*self.SCORE_BOX)):
            try:
                return int(b.name) // 10000
            except ValueError:
                continue
        for b in self.ocr(box=self.box_of_screen(*self.SCORE_BOX)):
            # 兜底读法与结算口径一致先剥逗号（'3,083,419' 不剥只抓到 '3' → 误判 0 万）
            m = re.search(r'\d+', b.name.replace(',', '').replace('，', ''))
            if m:
                return int(m.group()) // 10000
        return 0

    def _wait_settle_click_through(self):
        """等结算（本次伤害）出现并点屏幕继续（提前退出路径 _battle_watch 内已等不到
        时的兜底；也服务限时模式超时兜底）。"""
        if not self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX),
                             raise_if_not_found=False, time_out=15):
            self.log_warning("结算页没等到", screenshot=True)
            return False
        return self._settle_click_through()

    def _settle_click_through(self):
        """结算页读「本次伤害」数字 → 点屏幕继续点掉。返回伤害（万）或 None。"""
        damage = self._read_settle_damage()
        self.log_info(f"结算本次伤害 {damage if damage is not None else '?'} 万，点屏幕继续")
        self._dismiss_continue_screens(max_rounds=3, probe_time_out=4, what="狭间结算")
        return damage

    def _read_settle_damage(self):
        """结算页「本次伤害」数字（万）；读不到 None。"""
        for b in self.ocr(box=self.box_of_screen(*self.DAMAGE_BOX)):
            m = _DAMAGE_RE.search(b.name.replace(',', '').replace('，', ''))
            if m:
                return int(m.group()) // 10000
        return None

    # ---- 主流程 ----
    def run(self):
        self._humanize_reset()
        self._accum = {}
        self._type_exhausted = set()
        t0 = time.time()
        try:
            # 可恢复：已在狭间场景/战斗中（崩溃重启）直接续打，不绕主页
            resume = self._resume_state()
            if resume is None:
                self.in_home_and_back()
                if not self.abyss_select_page():
                    self.log_warning("没有进入狭间暗域选择页")
                    self._back_home_after_task()
                    return False
                if self.select_page_state() == 'closed':
                    if not self.config.get("Open Enable"):
                        self.log_info("狭间暗域未开启且配置不代开，按完成收工")
                        self._back_home_after_task()
                        return True
                    if not self.open_activity():
                        # 终局失败（无权限/勋章不足）直接推通知，省去用户翻日志
                        self.log_warning("开启狭间暗域失败（权限/勋章不足？）",
                                         screenshot=True, notify=True)
                        self._back_home_after_task()
                        return False
            return self._hunt_loop(resume)
        finally:
            self.log_summary(t0, "狭间暗域小结")

    def _resume_state(self):
        """崩溃恢复探测：返回 ('battle', 所在区名/None)——已在狭间战斗内（接管本场，
        本场不做成绩提前退出）；('scene', 所在区名)——已在暗域场景；None=不在狭间，
        走正常入口。战斗判据=「当前成绩」标签；再补战斗 HUD 血条锚（战斗中 SCENE 框
        显示 boss 血条「59532328/67200000」实测 conf 0.997；选择页/场景/怪物页该框
        均为标题或空，无误开门面）——覆盖崩溃发生在首段伤害打出前、「当前成绩」标签
        尚未出现的窗口。"""
        if self.ocr(match=re.compile('当前成绩'), box=self.box_of_screen(*self.SCORE_LABEL_BOX)):
            region = self._current_region_name()
            self.log_info(f"已在狭间战斗内（崩溃恢复），接管本场（{region or '区名未知'}）")
            return ('battle', region)
        region = self._current_region_name()
        if region:
            self.log_info(f"已在狭间暗域场景 {region}，直接续打（崩溃恢复）")
            return ('scene', region)
        if self.ocr(match=_HP_RE, box=self.box_of_screen(*self.SCENE_TITLE_BOX)):
            self.log_info("检出战斗血条（崩溃恢复），接管本场")
            return ('battle', None)
        return None

    def _current_region_name(self):
        """场景标题读当前区名；不在狭间场景返回 None。"""
        for b in self.ocr(match=_TITLE_RE, box=self.box_of_screen(*self.SCENE_TITLE_BOX)) or []:
            for name in self.BOOK_POINTS:
                if name in b.name:
                    return name
        return None

    def _hunt_loop(self, resume=None):
        """逐区逐卡主循环。resume=('battle'|'scene', 区名) 时从所在区续起（先收完
        接管中的战斗）。返回任务成败（收工恒 PASS：打满配额/挑战结束/全部打完
        均按完成收 True；导航类硬失败才 False）。

        配额按「只」计：每张卡有「完成态」（done），场次收口后不再重选，故配额
        每卡至多 +1（挡位/自定义达标、限时打满一场、打死为止封顶或已击败，任一即
        换下一只——防止未封印怪被反复重选吞掉整类配额）。"""
        quota = {'elite': 0, 'general': 0, 'boss': 0}
        fights = {}
        dead_strikes = {}
        skip_keys = set()
        done = set()      # 场次已收口的卡：达标/限时一场/封顶/已击败，不再重选
        finish_reason = None
        self._accum = getattr(self, '_accum', {}) or {}
        start_idx = 0
        resumed_battle = False
        if resume:
            region = resume[1] or next(iter(self.BOOK_POINTS))
            start_idx = list(self.BOOK_POINTS).index(region)
            resumed_battle = resume[0] == 'battle'
        try:
            for r_idx, region in enumerate(self.BOOK_POINTS):
                if finish_reason:
                    break
                if r_idx < start_idx:
                    continue
                if r_idx == start_idx:
                    if resumed_battle:
                        # 接管崩溃残留战斗：怪物类型未知，不做成绩提前退出
                        self.log_info("收完接管中的战斗")
                        damage = self._battle_watch({'type': 'elite'}, '恢复场', target=None)
                        if damage is None and not self._wait_settle_click_through():
                            self.log_warning("恢复场战斗收尾失败，交 Back_Home 兜底",
                                             screenshot=True, notify=True)
                            return False
                    else:
                        if resume is None:
                            # 正常入口：选择页点书册进场
                            if not self.enter_region(region, first=True):
                                return False
                        # 场景恢复（resume scene）：已在场内不重复进；集结照常等
                        state = self.wait_assembly()
                        if state == 'finish':
                            finish_reason = '挑战结束'
                            break
                else:
                    if not self.enter_region(region):
                        return False
                self.info_set("步骤", f"{region}（区 {r_idx + 1}/4）")
                if not self._open_report():
                    return False
                while self.enabled and not finish_reason:
                    alive, _ = self.plan_cards()
                    alive = [c for c in alive
                             if (region, self.CARDS.index(c)) not in skip_keys
                             and (region, self.CARDS.index(c)) not in done]
                    card = self._pick_card(alive, quota)
                    if card is None:
                        break
                    idx = self.CARDS.index(card)
                    key = (region, idx)
                    status, damage = self.fight_card(card, f"{region}#{idx + 1}")
                    if status == 'failed':
                        return False
                    if status == 'dead':
                        # 点卡两连死（章漏判但页打不开）→ 拉黑防死循环；单次判死仅跳过本轮
                        dead_strikes[key] = dead_strikes.get(key, 0) + 1
                        if dead_strikes[key] >= 2:
                            self.log_info(f"{region}#{idx + 1} 连续判死，拉黑跳过")
                            self.snapshot(f"拉黑-{region}#{idx + 1}")
                            skip_keys.add(key)
                        continue
                    quota[card['type']] += 1   # done 态保证每卡只到这一次（按「只」计）
                    fights[key] = fights.get(key, 0) + 1
                    if damage is not None:
                        self._accum[key] = self._accum.get(key, 0) + damage
                    self._bump('win')
                    self.info_set("步骤", f"{region} 第 {idx + 1} 只｜精英 {quota['elite']}/6 · "
                                          f"副将 {quota['general']}/4 · 首领 {quota['boss']}/2")
                    self._close_monster_page()   # 结算后若落怪物页先关页，防页上叠开战报
                    if not self._open_report():
                        return False
                    # 打死为止：同怪未击败再打；挡位/自定义：累计未达标且未打死可补打
                    while self.enabled and self._refight_needed(card, key, fights):
                        alive2, _ = self.plan_cards()
                        if card not in alive2:
                            self.log_info(f"{region} 该怪已击败，停止补打")
                            break
                        status, damage = self.fight_card(card, f"{region}#{idx + 1}")
                        if status != 'ok':
                            break
                        fights[key] += 1
                        if damage is not None:
                            self._accum[key] = self._accum.get(key, 0) + damage
                        self._bump('win')
                        self._close_monster_page()
                        if not self._open_report():
                            return False
                    done.add(key)   # 本卡场次收口：达标/限时一场/封顶/已击败 → 换下一只
                    if self.ocr(match=_FINISH_RE, box=self.box_of_screen(*self.STATUS_BOX)):
                        finish_reason = '挑战结束'
                if finish_reason:
                    break
                self.log_info(f"{region} 配额内活卡已打完（精英 {quota['elite']}/副将 "
                              f"{quota['general']}/首领 {quota['boss']}）")
            if finish_reason:
                self.log_info(f"{finish_reason}：收工")
            else:
                self.log_info("四处暗域配额内目标已打完，收工")
            return True
        finally:
            self._close_report_if_open()
            self._back_home_after_task()

    def _pick_card(self, alive, quota):
        """从活卡里挑下一只：类型未打满配额、不在游戏侧已耗尽名单（奖励剩余 0）、
        且目标>0（不打跳过）；限时/打死模式目标为 None 恒可选。"""
        for card in alive:
            if quota[card['type']] >= self.QUOTA[card['type']]:
                continue
            if card['type'] in self._type_exhausted:
                continue
            if self._tier_target(card['type']) == 0:
                continue
            return card
        return None

    def _refight_needed(self, card, key, fights):
        """补打判定（fight 回到战报页后调用）：打死为止=该怪仍活就再打；挡位/自定义=
        累计未达目标且补打未超上限且该怪仍活。限时打满=从不补打。"""
        mode = self.config.get("Score Mode")
        if mode == "限时打满":
            return False
        if fights.get(key, 0) >= self.REFIGHT_CAP:
            return False
        target = self._tier_target(card['type'])
        if target is not None and self._accum.get(key, 0) >= target:
            return False
        if mode == "打死为止":
            return True
        return target is not None and self._accum.get(key, 0) < target

    def _close_report_if_open(self):
        """收尾关战报页（左上返回），失败不阻塞 Back_Home。"""
        if self.ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX)):
            self.click_rect_random(self.MONSTER_BACK_RECT, after_sleep=1)
