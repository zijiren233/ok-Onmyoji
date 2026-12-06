import re
import time

from ok import TaskDisabledException

from src.tasks import abyss_guide
from src.tasks.abyss_ledger import AbyssLedger
from src.tasks.abyss_vision import bar_max_hp, hp_fill_ratio, region_label_selected, report_card_hp, seal_binary
from src.tasks.BaseBattleTask import BaseBattleTask

_TITLE_RE = re.compile('暗域')
_SELECT_TITLE_RE = re.compile('^狭间暗域$')
_SELECT_RE = re.compile('狭间暗域')
_REPORT_BTN_RE = re.compile('^战报$')
_OK_RE = re.compile('^确定$')
_ASSEMBLY_RE = re.compile('集结中')
_FINISH_RE = re.compile('挑战结束')
_ATTACK_TIMER_RE = re.compile(r'(?:^|\s)进攻中\s*([0-9]{2})\s*[:：]\s*([0-5][0-9])(?:\s|$)')
_REPORT_ANCHOR_RE = re.compile('怪物分布')
_TYPE_TAG_RE = re.compile('精英|副将|首领')
_GO_RE = re.compile('^前往$|^挑战$')
_REWARD_LEFT_RE = re.compile(r'奖励剩余(\d+)/(\d+)')
_SETTLE_RE = re.compile('本次伤害|刷新最高成绩')
_NO_REWARD_RE = re.compile('无法获得奖励')
_CHALLENGE_BTN_RE = re.compile('^挑战$')
_CHALLENGE_NOTICE_RE = re.compile(r'频繁点击|挑战阶段已.{0,2}束')
_GOTO_RE = re.compile('是否前往.+挑战该怪物')
_SCORE_NUM_RE = re.compile(r'^\d{1,12}$')
# 血量保留小数，避开「同名怪物血量减少50%」。
_HP_PCT_RE = re.compile(r'(\d{1,3}\.\d{1,2})\s*%')
_REGION_DONE_ZH = {'egg': '红蛋，奖励未领', 'sealed': '已封印，奖励已领'}


def _tier_estimates(bounds, multiplier):
    return [1, *(max(1, round(value * multiplier)) for value in bounds[1:])]


def _tier_lines(bounds):
    return '、'.join(f'{i} 档 {value}' for i, value in enumerate(bounds, 1))


def _tier_tables(damage, rewards, type_zh, extreme, defaults):
    rows = []
    for key, zh in type_zh.items():
        reference = damage[key]
        extreme_targets = _tier_estimates(reference, extreme)
        rows.append([zh])
        for i, (gold, soul, draws) in enumerate(rewards[key]):
            rows.append([f'{i + 1}档', str(reference[i]), str(extreme_targets[i]),
                         str(gold), str(soul), str(draws)])
    target = '、'.join(f"{zh} {defaults[key][:-1]} 档" for key, zh in type_zh.items())
    return [{
        'title': '单只怪物的成绩目标与参考奖励',
        'columns': ['档位', '难·成绩（万）', '极·估算目标（万）', '金币', '御魂', '随机奖励次数'],
        'rows': rows,
        'note': '「难」列采用玩家提供的难模式奖励表。「普」「易」按「难」的 66%、33% 估算。'
                '「极」列按双倍血量场次估算；其中精英 874 万、副将 1682 万可拿两次随机奖励。各难度的首档目标均为 1 万。'
                f'默认选择{target}。本寮血量升高后，可按实得奖励调整自定义成绩。',
    }]


class AbyssShadowsTask(BaseBattleTask):
    """按个人奖励名额和成绩目标调度各暗域的挑战。"""

    TEAM_SESSION = True

    README = abyss_guide.README
    FLOW_CHART = abyss_guide.FLOW_CHART

    # 寮神社与活动选择页
    BOARD_CARD_BOX = (0.0, 0.42, 1.0, 0.95)        # 神社排期板「狭间暗域」卡标题 @(0.598,0.688)
    SELECT_TITLE_BOX = (0.03, 0.01, 0.30, 0.10)    # 选择页标题「狭间暗域」@(0.168,0.05)
    OPEN_BTN_BOX = (0.85, 0.82, 0.97, 0.93)        # 未开启态右下菱形「开启」@(0.911,0.874)
    # 点击难度徽章中心打开选择面板。
    DIFF_ARROW_POINT = (0.565, 0.933)
    DIFF_POINTS = {'易': (0.517, 0.570), '普': (0.517, 0.659),
                   '难': (0.516, 0.760), '极': (0.522, 0.853)}
    # 四书册点击点（中心；实测）
    BOOK_POINTS = {'神龙暗域': (0.194, 0.395), '孔雀暗域': (0.424, 0.327),
                   '白藏主暗域': (0.653, 0.373), '黑豹暗域': (0.909, 0.342)}

    # ---- 暗域场景（实测）----
    SCENE_TITLE_BOX = (0.35, 0.01, 0.65, 0.09)     # 场景标题「神龙暗域」@(0.5,0.044)
    STATUS_BOX = (0.38, 0.075, 0.65, 0.14)         # 「集结中 02:25」/「挑战结束 00:36」@(0.51,0.106)
    BTN_REPORT_BOX = (0.90, 0.54, 1.0, 0.64)       # 右缘「战报」圆钮 @(0.954,0.588)

    # ---- 战报「怪物分布」（实测）----
    REPORT_ANCHOR_BOX = (0.20, 0.19, 0.42, 0.28)   # 「怪物分布」@(0.305,0.236)
    SIDE_POINTS = {'神龙暗域': (0.124, 0.311), '孔雀暗域': (0.125, 0.496),
                   '白藏主暗域': (0.128, 0.679), '黑豹暗域': (0.129, 0.866)}
    # 红蛋会轻微摆动，保留颜色后仍可区别于四个暗域的头像。
    REGION_ICON_BOXES = {'神龙暗域': (0.075, 0.136, 0.182, 0.335),
                         '孔雀暗域': (0.069, 0.335, 0.181, 0.519),
                         '白藏主暗域': (0.078, 0.519, 0.183, 0.705),
                         '黑豹暗域': (0.079, 0.705, 0.184, 0.896)}
    REGION_DONE_TEMPLATES = {'Abyss_Region_Sealed': ('sealed', 0.7), 'Abyss_Red_Egg': ('egg', 0.48)}
    # 搜索框覆盖印章，点击点位于怪物卡片中央。
    CARDS = [
        {'idx': 0, 'type': 'elite', 'box': (0.345, 0.585, 0.415, 0.688), 'click': (0.368, 0.635)},
        {'idx': 1, 'type': 'elite', 'box': (0.535, 0.585, 0.605, 0.688), 'click': (0.557, 0.635)},
        {'idx': 2, 'type': 'elite', 'box': (0.725, 0.585, 0.795, 0.688), 'click': (0.747, 0.635)},
        {'idx': 3, 'type': 'general', 'box': (0.403, 0.397, 0.478, 0.507), 'click': (0.432, 0.451)},
        {'idx': 4, 'type': 'general', 'box': (0.650, 0.397, 0.725, 0.507), 'click': (0.687, 0.451)},
        {'idx': 5, 'type': 'boss', 'box': (0.528, 0.202, 0.600, 0.325), 'click': (0.561, 0.262)},
    ]
    SEAL_THRESHOLD = 0.7

    # ---- 怪物页（实测）----
    CHALLENGE_NOTICE_BOX = (0.406, 0.285, 0.605, 0.380)
    TYPE_TAG_BOX = (0.29, 0.19, 0.37, 0.29)        # 精英/副将/首领竖签 @(0.330,0.242)（OCR 可读）
    GO_BOX = (0.84, 0.81, 0.97, 0.95)              # 菱形「前往」@(0.906,0.875)/「挑战」@(0.904,0.874)
    REWARD_LEFT_BOX = (0.80, 0.915, 0.96, 0.965)   # 「奖励剩余6/6」@(0.890,0.939)
    # 覆盖完整血量文字，避开上方的同名怪物提示。
    HP_BOX = (0.30, 0.722, 0.70, 0.778)
    # 两个相邻标签容易被 OCR 合并，仅裁取「队伍预设」。
    PRESET_LABEL_BOX = (0.665, 0.91, 0.785, 0.985)
    PRESET_ENTRY_POINT = (0.722, 0.895)            # 「队伍预设」图标中心（标签只做可见性校验）
    PANEL_GROUP_BOX = (0.435, 0.30, 0.515, 0.80)   # 面板左分组列（默认分组@(0.474,0.335)…分组7@0.756）
    PANEL_NAME_BOX = (0.52, 0.28, 0.84, 0.76)      # 队伍卡片列（葛叶土@(0.596,0.322)…）
    PANEL_GO_BOX = (0.62, 0.73, 0.74, 0.83)        # 面板「出战」@(0.679,0.78)
    LOCK_BOX = (0.855, 0.690, 0.925, 0.775)

    # 红叉才会关闭覆盖在场景上的弹窗。
    MONSTER_CLOSE_BOX = (0.74, 0.10, 0.85, 0.22)  # 怪物页红叉 @(0.796,0.158)（五帧 0.988-0.991）
    REPORT_CLOSE_BOX = (0.86, 0.10, 0.97, 0.22)   # 战报页红叉 @(0.914,0.158)（四帧 0.890-0.896）

    # ---- 战斗内/结算（实测）----
    SCORE_BOX = (0.04, 0.155, 0.30, 0.225)         # 成绩数字 @(0.162,0.186)
    # 框比场景标题宽，避免把血量斜杠裁读成数字。
    BOSS_HP_BOX = (0.25, 0.0, 0.75, 0.10)
    SETTLE_BOX = (0.25, 0.50, 0.55, 0.62)          # 结算「本次伤害」@(0.361,0.557)
    DAMAGE_BOX = (0.35, 0.60, 0.70, 0.72)          # 伤害数字 64363257 @(0.508,0.657)
    # 狭间胜利横幅为异版式（Battle_Success 模板实测 MISS 0.343），结算识别走上面 OCR 锚

    # ---- 弹窗（「确定」用基类通用 POPUP_OK_BOX @(0.588,0.608)；狭间无取消路径）----
    POPUP_TEXT_BOX = (0.30, 0.36, 0.72, 0.52)      # 弹窗正文（跨域前往/零奖励/开启确认）
    # 「本次活动不再提醒」勾选框中心。
    NO_REMEMBER_POINT = (0.436, 0.504)
    # 奖励弹窗点底部空白关闭，避开下层战报的暗域条目。
    GAIN_TAP_RECT = (0.45, 0.88, 0.75, 0.97)

    # 个人奖励配额（官方口径：按「只」计；怪物页「奖励剩余 6/6、4/4、2/2」实测印证）
    QUOTA = {'elite': 6, 'general': 4, 'boss': 2}
    # 玩家提供的难模式奖励表。任务按万读取成绩，首档目标取 1 万。
    TIER_DAMAGE = {
        'elite': (1, 437, 1748, 3058, 6116),
        'general': (1, 169, 841, 3361, 5880, 10921),
        'boss': (1, 290, 1461, 4381, 7301, 17521),
    }
    TIER_REWARDS = {         # 金币、御魂、随机奖励次数
        'elite': ((2000, 2, 1), (4000, 4, 2), (6000, 6, 2), (8000, 8, 2), (10000, 10, 3)),
        'general': ((2000, 2, 1), (3000, 2, 1), (6000, 4, 2), (9000, 6, 2), (12000, 8, 3),
                    (15000, 10, 3)),
        'boss': ((2000, 2, 2), (5000, 2, 2), (10000, 4, 2), (15000, 6, 3), (20000, 8, 3),
                 (25000, 10, 3)),
    }
    # 固定的成绩目标估值。「极」参考双倍血量场次的玩家攻略。
    TIER_ESTIMATE_SCALE = {'极': 2.0, '难': 1.0, '普': 0.66, '易': 0.33}
    TYPE_ZH = {'elite': '精英', 'general': '副将', 'boss': '首领'}
    TIER_KEYS = {'elite': 'Elite Tier', 'general': 'General Tier', 'boss': 'Boss Tier'}
    SCORE_KEYS = {'elite': 'Elite Score', 'general': 'General Score', 'boss': 'Boss Score'}
    # 三个默认档位在原表中均有两次随机奖励。
    DEFAULT_TIERS = {'elite': '2档', 'general': '3档', 'boss': '3档'}
    # 「流程」页签的奖励档位表（与上面的档位数据、默认档位同源，见 _tier_tables）
    FLOW_TABLES = _tier_tables(TIER_DAMAGE, TIER_REWARDS, TYPE_ZH, TIER_ESTIMATE_SCALE['极'], DEFAULT_TIERS)
    TYPE_ORDERS = ['首领→副将→精英', '首领→精英→副将', '副将→首领→精英',
                   '副将→精英→首领', '精英→副将→首领', '精英→首领→副将']
    COOP_ORDER = ('elite', 'general', 'boss')         # 帮打固定连协顺序（先低级后高级）
    AFTER_ROUND_OPTIONS = ['退出', '回打达标', '帮打', '回打达标后帮打']
    LOW_HP_TACTICS = ['延后补打', '摸一下']            # 低血量怪最终怎么打（摸一下=出成绩即退）
    TARGET_OPTIONS = ('按卡位', '区内优先高血量', '跨区优先高血量')
    DEFAULT_CROSS_REGION_HP = 80
    CONFIG_ORDER = ("Open Enable", "Score Mode", "Low HP Skip", "Challenge Order", "Region Order",
                    "Target Selection", "After Round", "Preset Enable")
    ASSEMBLY_WAIT = 240                             # 集结期兜底上限（官方 3 分钟 + 余量）
    STALL_GIVEUP = 3                                # 回打连续 N 场无有效伤害即放弃该怪
    # 活动结束时正在进行的挑战也会结算，只需预留进场和首轮出手时间。
    CHALLENGE_SECS = 30 * 60
    WALK_TIMEOUT = 8
    FIGHT_RESERVE = 45                              # 开新场所需剩余秒数（进场导航 10-30s + 首轮出手）
    ENDING_SLACK = 60                               # 收尾窗口=截止前 FIGHT_RESERVE+本值，其内进场失败按收工

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-狭间暗域"
        # 游戏侧「奖励剩余」读出 0 的类型本轮整类跳过（游戏权威，防空打无奖励怪）
        self._type_exhausted = set()
        # 个人账本（_hunt_loop 入口按需从磁盘载入当日的那一份）
        self._ledger = AbyssLedger()
        self._ledger_fresh = False     # 本任务刚开启活动：账本从空起步
        self._reopen = False           # 名额被按游戏侧重建：回头补一轮
        self._finish = False           # 顶栏「挑战结束」
        self._deadline = None
        self._regions = list(self.BOOK_POINTS)
        self._fought_run = set()       # 本次运行已打过的怪（账本身份作废时仍可防止同一只重复占名额）
        self._skip_keys = set()        # 两连判死拉黑的卡
        self._dead_strikes = {}
        self._ghost_g = {}             # 名额重建时游戏侧已用数（识别「重建后空打」）
        self._ghost_miss = {}
        self.description = "按设定的成绩目标挑战狭间暗域，优先拿个人奖励。各模式见「流程」。"
        self.default_config.update({
            "Open Enable": False,
            "Difficulty": "极",
            "Score Mode": "奖励挡位",
            "Elite Tier": self.DEFAULT_TIERS['elite'],
            "General Tier": self.DEFAULT_TIERS['general'],
            "Boss Tier": self.DEFAULT_TIERS['boss'],
            "Elite Score": 0,
            "General Score": 0,
            "Boss Score": 0,
            "Refight Cap": 0,
            "Tier Difficulty": "跟随挑战难度",
            "Low HP Tactic": "延后补打",
            "Low HP Skip": 30,
            "Challenge Order": self.TYPE_ORDERS[0],
            "Region Order": "",
            "Target Selection": self.TARGET_OPTIONS[0],
            "Cross Region HP": self.DEFAULT_CROSS_REGION_HP,
            "After Round": "回打达标后帮打",
            "Help Low HP First": False,
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_type.update({
            # 难度只在「由本任务开启」时有意义：随代开开关显隐（配置值保留，切换不丢）
            "Open Enable": {"sub_configs": {True: ["Difficulty"]}},
            "Difficulty": {"type": "drop_down", "options": ["易", "普", "难", "极"]},
            "Score Mode": {
                "type": "drop_down",
                "options": ["奖励挡位", "自定义成绩", "限时打满", "打死为止"],
                "sub_configs": {
                    "奖励挡位": ["Elite Tier", "General Tier", "Boss Tier", "Refight Cap",
                                 "Tier Difficulty", "Low HP Tactic"],
                    "自定义成绩": ["Elite Score", "General Score", "Boss Score", "Refight Cap",
                                   "Low HP Tactic"],
                    "限时打满": ["Refight Cap"],
                    "打死为止": ["Refight Cap"],
                },
            },
            "Refight Cap": {"min": 0, "max": 99},
            "Tier Difficulty": {"type": "drop_down",
                                "options": ["跟随挑战难度", "极", "难", "普", "易"]},
            "After Round": {"type": "drop_down", "options": list(self.AFTER_ROUND_OPTIONS),
                            "sub_configs": {stage: ["Help Low HP First"]
                                            for stage in ("帮打", "回打达标后帮打", "回打达标")}},
            "Challenge Order": {"type": "drop_down", "options": list(self.TYPE_ORDERS)},
            "Target Selection": {"type": "drop_down", "options": list(self.TARGET_OPTIONS),
                                 "sub_configs": {"跨区优先高血量": ["Cross Region HP"]}},
            "Cross Region HP": {"min": 0, "max": 100},
            "Low HP Skip": {"min": 0, "max": 100},
            "Low HP Tactic": {"type": "drop_down", "options": list(self.LOW_HP_TACTICS)},
            # 档位下拉的档数跟随档位表数据（精英 5 档、副将/首领 6 档），不另抄一份
            **{key: {"type": "drop_down", "options": self._tier_options(t)}
               for t, key in self.TIER_KEYS.items()},
            # 队伍参数只随预设换队开关显示（空名=不换队的口径不变）
            "Preset Enable": {"sub_configs": {True: ["Team Name", "Group Name"]}},
        })
        self.config_description.update({
            "Open Enable": "会长或副会长可代开活动。开启会消耗寮勋章，当天无法再打道馆。",
            "Difficulty": "代开时使用。易、普、难、极分别消耗 300、600、900、900 寮勋章。",
            "Score Mode": "选择达标结算、打满单场时间或连打至击败。各模式适用场景见「流程」。",
            **{
                key: f"极难度双倍血量时，单只{self.TYPE_ZH[card_type]}的估算目标（万）为"
                     f"{_tier_lines(_tier_estimates(self.TIER_DAMAGE[card_type], self.TIER_ESTIMATE_SCALE['极']))}。"
                     "选「不打」可跳过该类型。"
                for card_type, key in self.TIER_KEYS.items()
            },
            **{
                key: f"单只{self.TYPE_ZH[card_type]}的目标伤害（万）。填 0 跳过该类型。"
                for card_type, key in self.SCORE_KEYS.items()
            },
            "Refight Cap": "活动中同一只怪最多挑战几场。回打和帮打共用该上限，0 表示不限。",
            "Tier Difficulty": "难模式使用奖励表原值。极模式参考双倍血量场次，本寮血量升高后可使用自定义成绩。",
            "Low HP Tactic": "「延后补打」使用原目标。「摸一下」达到 1 万即结算，之后跳过该怪的回打。",
            "Low HP Skip": "低于此血量百分比的怪留到各区首轮扫完后再打。填 0 关闭。",
            "Challenge Order": "首轮奖励怪的类型顺序。「打死为止」和帮打按精英、副将、首领排序。",
            "Region Order": "按优先顺序填写暗域名称，例如孔雀→神龙→白藏主→黑豹。未填写的暗域按书册顺序补在末尾，留空时从当前暗域开始。",
            "Target Selection": "同一类型中，按卡位或按战报血量选怪。跨区时按区域顺序查找，均未达到开打血量时选血量最高的怪。",
            "Cross Region HP": "血量达到此百分比就开打。填 100 总是选同类中血量最高的怪，填 0 选首个能读到血量的暗域。",
            "After Round": "首轮打完后可退出、补成绩或帮打。限时和打死模式中的回打按帮打执行。",
            "Help Low HP First": "帮打仍按精英、副将、首领的顺序。在当前暗域内先打同类中血量最低的怪，血量未知时排在同类末尾。",
            "Preset Enable": "开打前应用队伍预设并锁定阵容。换队失败会结束任务。",
            "Team Name": "填写游戏中的队伍预设名称。留空时沿用当前阵容。",
            "Group Name": "填写队伍预设所在的分组。留空时在当前分组内查找。",
        })
        self.default_config["BattleTime"] = 240
        self.config_type["BattleTime"] = {"min": 210, "max": 300}
        self.config_description["BattleTime"] = (
            "单场等待时间（秒）。任务另留 30 秒处理结算。")
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")
        rank = {key: i for i, key in enumerate(self.CONFIG_ORDER)}
        ordered = sorted(self.default_config.items(), key=lambda kv: rank.get(kv[0], len(rank)))
        self.default_config.clear()
        self.default_config.update(ordered)

    # ---- 成绩目标解析 ----
    @classmethod
    def _tier_options(cls, card_type):
        """档位下拉选项：不打 + 各档（档数跟随档位表数据，不另抄一份）。"""
        return ['不打'] + [f'{i}档' for i in range(1, len(cls.TIER_DAMAGE[card_type]) + 1)]

    def _tier_bounds(self, card_type):
        """所选难度下各档使用的成绩目标（万）。"""
        diff = str(self.config.get("Tier Difficulty") or "跟随挑战难度")
        if diff == "跟随挑战难度":
            diff = str(self.config.get("Difficulty") or "极")
        multiplier = self.TIER_ESTIMATE_SCALE.get(diff, self.TIER_ESTIMATE_SCALE['极'])
        return _tier_estimates(self.TIER_DAMAGE[card_type], multiplier)

    def _tier_target(self, card_type):
        """单怪成绩目标（万）。0 跳过该类型，None 表示打满。"""
        mode = self.config.get("Score Mode")
        if mode == "限时打满" or mode == "打死为止":
            return None
        if mode == "自定义成绩":
            return self._int_config(self.SCORE_KEYS[card_type])
        n = self._tier_index(card_type)
        if not n:
            tier = str(self.config.get(self.TIER_KEYS[card_type]) or '不打')
            if tier != '不打':
                self.log_warning(f"{self.TYPE_ZH[card_type]}目标档位 {tier!r} 无效，跳过该类型")
            return 0
        return self._tier_bounds(card_type)[n - 1]

    def _tier_index(self, card_type):
        """挡位配置解析成档序（1 起）；不打/非法返回 0。"""
        tier = str(self.config.get(self.TIER_KEYS[card_type]) or '不打').strip()
        try:
            n = int(tier[:-1]) if tier.endswith('档') else 0
        except ValueError:
            n = 0
        return n if 0 < n <= len(self.TIER_DAMAGE[card_type]) else 0

    def _fight_target(self, card_type, early_exit=True, tap=False):
        """帮打等自然结算，摸一下打到 1 万，其他场次按该类型的成绩目标结算。"""
        if not early_exit:
            return None
        if tap:
            return 1
        return self._tier_target(card_type)

    # ---- 入口导航 ----
    def abyss_select_page(self):
        """从寮神社排期卡进入活动选择页。"""
        return self.enter_lodge_schedule_card(_SELECT_RE, self.BOARD_CARD_BOX,
                                              self._to_select_page, scroll_board=True)

    def _to_select_page(self):
        """排期卡点击 → 选择页标题复核。"""
        return self.click_entry_confirm(
            click=lambda: self.wait_click_ocr(match=_SELECT_RE,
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
        """设置难度并确认开启，以「开启」按钮消失为准。"""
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
        if not self.wait_click_ocr(match=_OK_RE, box=self.box_of_screen(*self.POPUP_OK_BOX),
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
    def enter_region(self, region):
        """从活动选择页点击书册，确认进入对应暗域。"""
        ok = self.click_entry_confirm(
            click=lambda: self.click_relative(*self.BOOK_POINTS[region], after_sleep=0.6),
            entered=lambda: self._current_region_name() == region, window=6.0)
        if not ok:
            self.log_warning(f"点书册没进 {region} 场景", screenshot=True)
        return ok

    def _switch_region_via_report(self, region):
        """打开指定分区的怪物列表。角色仍可在另一个暗域。"""
        if not self._open_report():
            return False
        state = None

        def selected_or_cleared():
            nonlocal state
            state = self.region_state(region)
            return state or self._report_region_selected(region)

        ok = self.click_entry_confirm(
            click=lambda: self.click_relative(*self.SIDE_POINTS[region], after_sleep=0.6),
            entered=selected_or_cleared, window=3.0)
        if ok and state:
            if self._dismiss_gain_popup() is False:
                return False
            self.log_info(f"{region} 已全部击败（{_REGION_DONE_ZH[state]}），跳过")
            return 'done'
        if ok:
            return True
        if self._open_report() and self.region_state(region):
            self.log_warning(f"{region} 的红蛋/「封」漏判，切区没进入：该区已全部打完，跳过",
                             screenshot=True)
            return 'done'
        self.log_warning(f"战报未选中{region}", screenshot=True)
        return False

    def _report_region_selected(self, region):
        return region_label_selected(self.frame, self.SIDE_POINTS[region][1])

    def _dismiss_gain_popup(self):
        """点击战报条目意外打开的奖励弹窗时，点底部空白关闭。"""
        shown = self.dismiss_reward_scroll(tap_rect=self.GAIN_TAP_RECT, what="暗域获得奖励弹窗")
        if shown:
            self.log_info("「获得奖励」弹窗（暗域奖励），点掉")
        return shown

    def _read_event_status(self):
        """读取顶栏，并按「进攻中」的剩余时间校正本次活动的截止时刻。"""
        hits = self.ocr(box=self.box_of_screen(*self.STATUS_BOX))
        text = ' '.join(b.name for b in (hits or []))
        timer = _ATTACK_TIMER_RE.search(text)
        if timer:
            minutes, seconds = map(int, timer.groups())
            remaining = minutes * 60 + seconds
            if remaining <= self.CHALLENGE_SECS:
                deadline = time.time() + remaining
                if self._deadline is None or deadline < self._deadline:
                    self._deadline = deadline
        return text

    def wait_assembly(self):
        """连续两帧没有集结提示才放行。活动已结束时返回 finish。"""
        deadline = time.time() + self.ASSEMBLY_WAIT
        texts = ''
        clear = 0
        while time.time() < deadline and self.enabled:
            texts = self._read_event_status()
            if _FINISH_RE.search(texts):
                return 'finish'
            if _ASSEMBLY_RE.search(texts):
                clear = 0
            else:
                clear += 1
                if clear >= 2:
                    return 'ready'
            self.sleep(2)
        if clear:
            return 'ready'        # 超时前最后一拍已不见「集结中」：够用，不算超时
        # fail-open 放行留证：这是唯一「判断错误会直接错误行动」的超时分支，
        # 带上当时顶栏文本便于事后复原
        self.log_warning(f"集结期等待超时（顶栏：{texts or '无识别'}），按可挑战放行", screenshot=True)
        return 'ready'

    # ---- 战报 ----
    def _open_report(self):
        """打开战报，以「怪物分布」作为页面标题。"""
        if self.click_entry_confirm(
                click=lambda: self.wait_click_ocr(match=_REPORT_BTN_RE,
                                                  box=self.box_of_screen(*self.BTN_REPORT_BOX),
                                                  raise_if_not_found=False, time_out=3, after_sleep=1),
                entered=lambda: bool(self.ocr(match=_REPORT_ANCHOR_RE,
                                              box=self.box_of_screen(*self.REPORT_ANCHOR_BOX))),
                window=4.0):
            # 奖励遮罩下仍能读到底层标题，须先关闭遮罩才能点分区或怪物。
            return self._dismiss_gain_popup() is not False
        self.log_warning("战报页打不开（点「战报」后没看到怪物分布）", screenshot=True)
        return False

    def region_state(self, region):
        """在战报中识别已清空的暗域。返回 egg、sealed 或 None。"""
        box = self.REGION_ICON_BOXES.get(region)
        if not box:
            return None
        icon = self.box_of_screen(*box)
        for name, (state, threshold) in self.REGION_DONE_TEMPLATES.items():
            if self.find_one(name, box=icon, threshold=threshold):
                return state
        return None

    def _card_sealed(self, card):
        """用与模板相同的二值化方法识别卡片红章。"""
        hit = self.find_one('Abyss_Sealed', box=self.box_of_screen(*card['box']),
                            frame_processor=seal_binary, threshold=self.SEAL_THRESHOLD)
        return bool(hit)

    def plan_cards(self):
        """按卡位返回可挑战的怪物以及本区是否已清空。"""
        alive = []
        for card in self.CARDS:
            if not self._card_sealed(card):
                alive.append(card)
        return alive, len(alive) == 0

    def _report_card_hp(self, card):
        return report_card_hp(self.frame, card)

    # ---- 怪物页与战斗 ----
    def _monster_page_open(self):
        return bool(self.ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX)))

    def _close_monster_page(self):
        """点击右上红叉。左上返回箭头属于弹窗下方的场景。"""
        if not self._monster_page_open():
            return True
        for _ in range(2):
            self.wait_click_feature('Daily_New_Cancel', threshold=0.8,
                                    box=self.box_of_screen(*self.MONSTER_CLOSE_BOX),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
            if not self._monster_page_open():
                return True
        self.log_warning("怪物页关不上（右上红叉两次未生效）", screenshot=True)
        return False

    def _deploy_preset_and_lock(self):
        """需要换队时，应用预设后锁定阵容。"""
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
        """返回游戏内的剩余名额和总名额。读不到时返回 None。"""
        for b in self.ocr(box=self.box_of_screen(*self.REWARD_LEFT_BOX)):
            m = _REWARD_LEFT_RE.search(b.name)
            if m:
                left, total = map(int, m.groups())
                if total > 0 and left <= total:
                    return left, total
        return None

    def fight_card(self, card, key, defer_hp=False, early_exit=True, require_reward=False):
        """从战报进入怪物页并挑战。返回状态和本场伤害，延后时返回血量。"""
        region = key.rsplit('#', 1)[0]
        for attempt in range(2):
            selected = self._switch_region_via_report(region)
            if selected == 'done':
                return 'dead', None
            if not selected:
                return 'failed', None
            self.click_relative(*card['click'], after_sleep=1.2)
            tag = self.wait_ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX),
                                raise_if_not_found=False, time_out=3)
            if tag:
                break
            if attempt == 0:
                self.log_info(f"卡片 {key} 点击未开怪物页，清弹窗后补点一次")
                self._dismiss_gain_popup()
        else:
            self.log_warning(f"卡片 {key} 两次点击未开出怪物页（类型签未读到）→ 视为已击败跳过",
                             screenshot=True)
            self.snapshot(f"判死-{key}")
            self._close_monster_page()
            return 'dead', None
        expected_type = self.TYPE_ZH[card['type']]
        if not any(expected_type in hit.name for hit in tag):
            actual_type = '/'.join(hit.name for hit in tag)
            self.log_warning(f"战报卡片类型为{expected_type}，怪物页识别为{actual_type}，停止挑战",
                             screenshot=True)
            self._close_monster_page()
            return 'failed', None
        reward = self._read_reward_left()
        hp = self._read_hp()
        rec = self._ledger.rec(key, card['type'])
        if hp is not None:
            rec['hp'] = hp
        if reward:
            self._note_reward_left(card['type'], reward)
            if require_reward and reward[0] == 0:
                self._ledger_save()
                return ('no_reward' if self._close_monster_page() else 'failed'), None
        self.log_info(f"怪物页就位：{'/'.join(b.name for b in tag or [])} "
                      f"奖励剩余 {reward[0] if reward else '?'} "
                      f"血量 {f'{hp:g}%' if hp is not None else '?'}")
        threshold = self._low_hp_threshold()
        if defer_hp and self._is_low_hp(hp):
            self.log_info(f"{key} 血量 {hp:g}% 低于延后阈值 {threshold}%，先不打"
                          "（所有区域都没得打再回头打）")
            self._close_monster_page()
            return 'deferred', hp
        if not self._deploy_preset_and_lock():
            self._close_monster_page()
            return 'failed', None
        # 摸一下（仅成绩达标即退的场）：残血怪只为占名额拿最低档，一出成绩就退
        tap = self._tap_low_hp() and early_exit and self._is_low_hp(hp)
        if tap:
            self.log_info(f"{key} 血量 {hp:g}%：摸一下（一出成绩就退，只占名额不追档位）")
        return self._fight_from_page(card, key, early_exit=early_exit, tap=tap)

    def _read_hp(self):
        """优先读取怪物页的血量文字，读不到时计算血条填充比例。"""
        for b in self.ocr(box=self.box_of_screen(*self.HP_BOX)):
            m = _HP_PCT_RE.search(b.name)
            if m:
                try:
                    return float(m.group(1))
                except ValueError:
                    continue
        try:
            return hp_fill_ratio(self.frame)
        except Exception:
            return None

    def _note_reward_left(self, card_type, reward):
        """名额以游戏显示为准。账本偏差时重建该类型，连续空打两次则停打。"""
        n, m = reward
        quota = self.QUOTA[card_type]
        total = m if m and m > 0 else quota
        if total != quota:
            self.log_warning(f"游戏侧{self.TYPE_ZH[card_type]}奖励名额 {m} 与内置 {quota} 不一致，"
                             f"按游戏侧 {m} 执行")
        self._ledger.set_total(card_type, total)
        if n <= 0:
            self._close_type(card_type, f"奖励剩余 0/{m}")
            return
        used = self._ledger.used(card_type)
        if n == total - used:
            self._ghost_g.pop(card_type, None)
            self._ghost_miss.pop(card_type, None)
            return
        game_used = total - n
        self.log_warning(f"{self.TYPE_ZH[card_type]}奖励剩余 {n}/{m} 与账本不符（账本已用 {used}），"
                         f"按游戏侧已用 {game_used} 重建该类型名额", screenshot=True)
        if self._ghost_g.get(card_type) == game_used:
            self._ghost_miss[card_type] = self._ghost_miss.get(card_type, 0) + 1
        self._ghost_g[card_type] = game_used
        self._ledger.identity_lost(card_type, game_used)
        self._reopen = True
        if self._ghost_miss.get(card_type, 0) >= 2:
            self._close_type(card_type, "名额对不上号且连续空打")

    def _close_type(self, card_type, why):
        """将该类型的奖励名额标为用完。"""
        self._type_exhausted.add(card_type)
        self._ledger.close_type(card_type, self.QUOTA[card_type])
        self.log_info(f"{self.TYPE_ZH[card_type]}名额已用完（{why}），本轮不再为奖励打{self.TYPE_ZH[card_type]}")

    def _fight_from_page(self, card, region_key, early_exit=True, tap=False):
        """在怪物页开始挑战并返回结算状态和伤害。"""
        # 判死是低频路径：先短等一拍再下结论，防菱形钮文字 OCR 单帧抖动把活卡误拉黑
        go = self.wait_ocr(match=_GO_RE, box=self.box_of_screen(*self.GO_BOX),
                           raise_if_not_found=False, time_out=2)
        if not go:
            # 页开着但没有前往/挑战（他人刚击杀等）：按已击败处理
            self.log_info(f"怪物页无前往/挑战按钮 → 视为已击败跳过（{region_key}）")
            self.snapshot(f"判死-无按钮-{region_key}")
            self._close_monster_page()
            return 'dead', None
        if go[0].name == '前往':
            self.click_box(go[0], after_sleep=0)
            button = self._await_challenge(card, region_key)
            if not button:
                self._close_monster_page()
                return 'failed', None
        else:
            button = go[0]
        entry = self._start_challenge(button, card['type'])
        if entry in ('failed', 'finish'):
            self._close_monster_page()
            return entry, None
        if entry == 'settlement':
            settled, damage = self._settle_click_through()
            return ('ok', damage) if settled else ('failed', None)
        if entry == 'prepare':
            self.log_info("停在准备页（阵容未锁），点准备开战")
            if not self.prep_enter_battle():
                self.log_warning("准备页点准备未进战斗", screenshot=True)
                return 'failed', None
        self.change_auto()
        target = self._fight_target(card['type'], early_exit=early_exit, tap=tap)
        settled, damage = self._battle_watch(card, region_key, target=target)
        return ('ok', damage) if settled else ('failed', None)

    def _challenge_notice(self):
        """读取怪物详情中央的拒战提示。"""
        hits = self.ocr(match=_CHALLENGE_NOTICE_RE, box=self.box_of_screen(*self.CHALLENGE_NOTICE_BOX))
        if hits:
            return 'finish' if '挑战阶段已' in hits[0].name else 'busy'
        return None

    def _challenge_reply(self):
        notice = self._challenge_notice()
        if notice:
            return notice
        if self.ocr(match=_NO_REWARD_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX)):
            return 'no_reward'
        if self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX)):
            return 'settlement'
        if self.ocr(match=re.compile('^准备$'), box=self.box_of_screen(*self.PREP_READY_BOX)):
            return 'prepare'
        if self._battle_hp_visible():
            return 'battle'
        return None

    def _wait_challenge_reply(self, seconds, after_confirm=False):
        def reply():
            state = self._challenge_reply()
            return None if state == 'no_reward' and after_confirm else state

        state = self.wait_until(reply, time_out=seconds, settle_time=0, raise_if_not_found=False)
        if state is None and not self._monster_page_open():
            state = self.wait_until(reply, time_out=12, settle_time=0, raise_if_not_found=False)
        return state

    def _start_challenge(self, button, card_type):
        """点挑战后短暂观察提示。遇到限频时等待一次，再核对怪物页与活动时间。"""
        for attempt in range(2):
            self._check_finish()
            if self._finish:
                return 'finish'
            self.click_box(button, after_sleep=0.2)
            reply = self._wait_challenge_reply(3)
            if reply == 'no_reward':
                if not self._accept_no_reward(card_type):
                    return 'failed'
                reply = self._wait_challenge_reply(3, after_confirm=True)
            if reply == 'finish':
                self.log_info("挑战阶段已结束，停止开新场")
                return 'finish'
            if reply in ('battle', 'prepare', 'settlement'):
                return reply
            if reply != 'busy':
                self.log_warning("挑战后未看到准备、战斗或结算画面")
                return 'failed'
            if attempt:
                break
            self.sleep(3)
            reply = self._challenge_reply()
            if reply in ('finish', 'battle', 'prepare', 'settlement'):
                return reply
            if reply:
                break
            hits = self.ocr(match=_CHALLENGE_BTN_RE, box=self.box_of_screen(*self.GO_BOX))
            if not hits or not self._monster_page_open():
                reply = self._wait_challenge_reply(3)
                if reply in ('finish', 'battle', 'prepare', 'settlement'):
                    return reply
                self.log_warning("限频后未能确认挑战结果")
                return 'failed'
            button = hits[0]
        self.log_warning("挑战仍受限频，结束本次任务")
        return 'failed'

    def _accept_no_reward(self, card_type):
        self.log_info("奖励次数已用尽的确认弹窗：勾选不再提醒后确定")
        self._close_type(card_type, "零奖励确认弹窗")
        self.click_relative(*self.NO_REMEMBER_POINT, after_sleep=0.6)
        return bool(self.wait_click_ocr(match=_OK_RE, box=self.box_of_screen(*self.POPUP_OK_BOX),
                                        raise_if_not_found=False, time_out=4, settle_time=0, after_sleep=0))

    def _await_challenge(self, card, region_key):
        """从前往或弹窗确认开始等走图，挑战按钮出现即返回。"""
        confirmed = set()
        prompt_box = self.box_of_screen(*self.POPUP_TEXT_BOX)
        button_box = self.box_of_screen(*self.GO_BOX)
        ok_box = self.box_of_screen(*self.POPUP_OK_BOX)

        def next_action():
            # 弹窗后仍可看见底层按钮。弹窗消失之前只处理弹窗，每种只确认一次。
            for line in self.ocr(box=prompt_box):
                for prompt in (_GOTO_RE, _NO_REWARD_RE):
                    if prompt.search(line.name):
                        return None if prompt in confirmed else (prompt, None)
            hits = self.ocr(match=_CHALLENGE_BTN_RE, box=button_box)
            if hits and not self.ocr(match=_OK_RE, box=ok_box):
                return None, hits[0]
            return None

        while self.enabled:
            action = self.wait_until(next_action, time_out=self.WALK_TIMEOUT, settle_time=0)
            if not action:
                break
            prompt, button = action
            if button is not None:
                return button
            if prompt is _GOTO_RE:
                self.log_info("确认跨区前往目标怪物")
                accepted = self.wait_click_ocr(match=_OK_RE, box=ok_box,
                                               time_out=4, settle_time=0, after_sleep=0)
            else:
                accepted = self._accept_no_reward(card['type'])
            if not accepted:
                self.log_warning("前往途中的确认弹窗未能关闭", screenshot=True)
                return False
            confirmed.add(prompt)
        self.log_warning("前往后没等到「挑战」按钮", screenshot=True)
        self.snapshot(f"等挑战超时-{region_key}")
        return False

    _TARGET_UNSET = object()

    def _battle_watch(self, card, region_key, target=_TARGET_UNSET):
        """等待结算或达到累计成绩时提前退出。伤害读不到时仍返回结算成功。"""
        if target is self._TARGET_UNSET:
            target = self._fight_target(card['type'])
        deadline = time.time() + max(60, self.BattleTime) + 30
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
            self.log_warning("战斗等待超时未见到结算，再补等一轮", screenshot=True)
            # 超时兜底：慢机转场/结算页渲染迟时再给一小段，仍没有才按失败收
            if not self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX),
                                 raise_if_not_found=False, time_out=15):
                self.log_warning("补等后仍未见结算页", screenshot=True)
                return False, None
        return self._settle_click_through()

    def _read_score(self):
        """读战斗内「当前成绩」数字（万，向下取整）；读不到返回 0。"""
        hits = self.ocr(box=self.box_of_screen(*self.SCORE_BOX))
        for b in hits:
            if _SCORE_NUM_RE.fullmatch(b.name):
                return int(b.name) // 10000
        for b in hits:
            n = self._first_int(b.name)
            if n is not None:
                return n // 10000
        return 0

    def _settle_click_through(self):
        """读取本场伤害（万），返回是否已离开结算页及伤害读数。"""
        damage = self._read_settle_damage()
        self.log_info(f"结算本次伤害 {damage if damage is not None else '?'} 万，点屏幕继续")
        closed = self._dismiss_continue_screens(max_rounds=3, probe_time_out=4, what="狭间结算")
        if closed:
            closed = bool(self.wait_until(
                lambda: not self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX)),
                time_out=2, raise_if_not_found=False))
            if not closed:
                self.log_warning("结算页仍显示本次伤害", screenshot=True)
        return closed, damage

    def _read_settle_damage(self):
        """读取本次伤害（万），忽略不足三位的误读。"""
        for b in self.ocr(box=self.box_of_screen(*self.DAMAGE_BOX)):
            n = self._first_int(b.name)
            if n is not None and n >= 100:
                return n // 10000
        return None

    # ---- 主流程 ----
    def run(self):
        self._humanize_reset()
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
                    # 本任务刚开启=新一场活动：账本从空起步（不沿用同日旧账）
                    self._ledger_fresh = True
            return self._hunt_loop(resume)
        finally:
            self.log_summary(t0, "狭间暗域小结")

    def _resume_state(self):
        """按暗域名称、主怪血量或结算页识别恢复位置。"""
        region = self._current_region_name()
        if region:
            self.log_info(f"已在狭间暗域场景 {region}，直接续打（崩溃恢复）")
            return ('scene', region)
        if self._battle_hp_visible():
            self.log_info("检出狭间暗域战斗血条（崩溃恢复），接管本场")
            return ('battle', None)
        if (self.ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX))
                and self.ocr(match=self.CONTINUE_TIP_RE, box=self.box_of_screen(*self.CONTINUE_TIP_BOX))):
            return ('settlement', None)
        return None

    def _battle_hp_visible(self):
        texts = [hit.name for hit in self.ocr(box=self.box_of_screen(*self.BOSS_HP_BOX))]
        return any(bar_max_hp(texts, card_type) is not None for card_type in self.TYPE_ZH)

    def _current_region_name(self):
        """场景标题读当前区名；不在狭间场景返回 None。"""
        for b in self.ocr(match=_TITLE_RE, box=self.box_of_screen(*self.SCENE_TITLE_BOX)) or []:
            for name in self.BOOK_POINTS:
                if name in b.name:
                    return name
        return None

    def _region_order(self, start=None):
        regions = list(self.BOOK_POINTS)
        names = str(self.config.get("Region Order") or "")
        aliases = {region.removesuffix("暗域"): region for region in regions}
        chosen = [aliases[name] for word in re.split(r'[\s,，、;；→>\-/|]+', names)
                  if (name := word.removesuffix("暗域")) in aliases]
        if chosen:
            return list(dict.fromkeys(chosen + regions))
        index = regions.index(start) if start in regions else 0
        return regions[index:] + regions[:index]

    def _hunt_loop(self, resume=None):
        """从当前暗域开始，先打各只奖励怪，再按配置回打或帮打。"""
        self._ledger_load()
        self._skip_keys = set()
        self._dead_strikes = {}
        self._fought_run = set()
        self._ghost_g = {}
        self._ghost_miss = {}
        self._reopen = False
        self._finish = False
        self._deadline = None
        start = resume[1] if resume and resume[1] else self._region_order()[0]
        try:
            if resume and resume[0] in ('battle', 'settlement'):
                if resume[0] == 'settlement':
                    settled, _ = self._settle_click_through()
                else:
                    # 接续已经打开的退出确认，其余战斗等自然结算。
                    if self.ocr(match=re.compile('确认退出战斗'), box=self.box_of_screen(*self.POPUP_TEXT_BOX)):
                        if not self.wait_click_ocr(match=_OK_RE, box=self.box_of_screen(*self.POPUP_OK_BOX),
                                                   time_out=3, raise_if_not_found=False, after_sleep=1):
                            return False
                    settled, _ = self._battle_watch({'type': 'elite'}, '恢复场', target=None)
                if not settled:
                    self.log_warning("恢复战斗时未能离开结算画面", screenshot=True, notify=True)
                    return False
                region = self._current_region_name()
                if region:
                    start = region
                elif not resume[1]:
                    self.log_info(f"结算后未识别到暗域名称，从战报定位到{start}再开始记账")
                self._check_finish()
            else:
                if resume is None:
                    # 正常入口：选择页点书册进场
                    if not self.enter_region(start):
                        return False
                elif self._monster_page_open():
                    notice = self._challenge_notice()
                    if not self._close_monster_page():
                        return False
                    if notice == 'finish':
                        self._finish = True
                        self.log_info("怪物详情提示挑战阶段已结束，收工")
                        return True
                # 已在场内不重复进；集结照常等（顶栏「挑战结束」=活动已结束直接收工）
                state = self.wait_assembly()
                if state == 'finish':
                    self._finish = True
                elif resume is None and self._deadline is None:
                    # 倒计时被遮住时，进场后的活动时长给出截止上界。
                    self._deadline = time.time() + self.CHALLENGE_SECS
            self._regions = self._region_order(start)
            for _ in range(3):
                if not self.enabled:
                    raise TaskDisabledException()
                if not self._finish and not self._ledger.data.get('p1_done'):
                    if not self._first_round():
                        return False
                self._reopen = False
                if not self._finish and not self._after_round():
                    return False
                if not self.enabled:
                    raise TaskDisabledException()
                if self._finish or not self._reopen:
                    break
                # 游戏侧「奖励剩余」揭示账本失真（同实例换号/当天第二场）：名额已按游戏侧
                # 重建，回头把空出来的名额补一轮
                self.log_info("奖励名额与账本不符，已按游戏侧余量重建，回头补一轮")
                self._ledger.data['p1_done'] = False
            if self._finish:
                self.log_info("挑战结束：收工")
            else:
                self.log_info("狭间暗域本次目标已打完，收工")
            return True
        finally:
            if self.enabled:
                self._close_report_if_open()
                self._back_home_after_task()

    # ---- 账本 ----
    def _ledger_load(self):
        """读取当日账本。新开的活动从空账本开始。"""
        self._ledger_day = self._game_day()
        data = None
        if not self._ledger_fresh:
            data = self.load_day_state(self.day_state_path('abyss_ledger.json'), self._ledger_day,
                                       version=AbyssLedger.VERSION)
        self._ledger_fresh = False
        self._ledger = AbyssLedger(data)
        if not data:
            return
        used = sum(self._ledger.used(t) for t in self.QUOTA)
        self.log_info(f"载入今日狭间账本：奖励名额已用 {used}，"
                      f"{'直接进入回打/帮打' if self._ledger.data['p1_done'] else '继续打一轮'}")

    def _ledger_save(self):
        """保存本次进度。写入失败时继续使用内存中的账本。"""
        try:
            self.save_day_state(self.day_state_path('abyss_ledger.json'), self._ledger.data,
                                self._ledger_day)
        except Exception as e:
            self.log_warning(f"写入狭间账本失败，本次运行继续按内存账本执行: {e}")

    # ---- 两阶段主循环 ----
    def _first_round(self):
        """先打血量充足的奖励怪，再补因低血量跳过的怪。"""
        for _ in range(3):
            self._reopen = False
            deferred = set()
            if not self._round_pass(True, deferred):
                return False
            if deferred and not self._finish:
                self.log_info("回头补打此前因低血量延后的奖励怪")
                if not self._round_pass(False, deferred):
                    return False
            if self._finish or not self._reopen:
                break
            self.log_info("奖励名额已按游戏侧重建，再扫一轮补空出的名额")
        if not self.enabled:
            raise TaskDisabledException()
        self._ledger.data['p1_done'] = True
        self._ledger_save()
        return True

    def _round_pass(self, defer_hp, deferred):
        if self.config.get("Target Selection") != "跨区优先高血量":
            return self._pass_regions(lambda region: self._round_visit((region,), defer_hp, deferred))
        for card_type in self._type_order(coop=self._kill_mode()):
            if self._round_visit(self._regions, defer_hp, deferred, card_type) is False:
                return False
        return True

    def _round_visit(self, regions, defer_hp, deferred, card_type=None):
        """逐场重看战报。跨区模式先打完当前类型，再查找下一类。"""
        threshold = self._cross_region_hp() if card_type else None
        while self.enabled and not self._finish:
            if card_type and not self._type_open(card_type):
                return
            best = None
            for region in self._active_regions(regions) if card_type else regions:
                alive = self._alive_cards(region)
                if alive is None:
                    return False
                if card_type:
                    alive = [card for card in alive if card['type'] == card_type]
                candidates = self._pick_first_round(alive, region, defer_hp, deferred)
                if not candidates:
                    continue
                hp, card = self._preferred_card(candidates)
                if best is None or hp > best[0]:
                    best = (hp, region, card)
                if threshold is not None and hp >= threshold:
                    break
            if best is None:
                return
            if card_type:
                self._check_finish()
            if self._finish or not self.enabled:
                return
            _, region, card = best
            res = self._fight_once(region, card, defer_hp=defer_hp, require_reward=True)
            if res is False:
                return False
            if res == 'deferred':
                deferred.add(self._key(region, card))
            elif res is None and self._kill_mode() and self._focus(region, card) is False:
                return False

    def _preferred_card(self, candidates):
        best_hp, best_card = -1, candidates[0]
        if self.config.get("Target Selection") not in self.TARGET_OPTIONS[1:]:
            return best_hp, best_card
        # 未识别血量排在已知血量之后。相同血量保留卡位顺序。
        for card in candidates:
            if card['type'] != best_card['type']:
                break
            hp = self._report_card_hp(card)
            if hp is not None and hp > best_hp:
                best_hp, best_card = hp, card
        return best_hp, best_card

    def _after_round(self):
        """阶段二：「打满一轮后」配置——退出/回打达标/帮打/回打达标后帮打。"""
        after = str(self.config.get("After Round") or "退出")
        stages = []
        if after in ("回打达标", "回打达标后帮打"):
            # 没有成绩目标的模式（限时/打死）「回打达标」等同帮打
            stages.append("refight" if self._tier_target('elite') is not None else "help")
        if after in ("帮打", "回打达标后帮打") and "help" not in stages:
            stages.append("help")
        for stage in stages:
            if self._finish or not self.enabled:
                break
            if not self._stage(stage):
                return False
        return True

    def _stage(self, stage):
        if stage == "refight":
            return self._refight_stage()
        return self._help_stage()

    def _refight_stage(self):
        """按各区中距下一档最近的顺序回打，直到没有候选怪。"""
        self.log_info("开始回打：奖励怪成绩未到目标的继续打，优先离下一档最近的")
        state = {'fought': 0}

        def visit(region):
            while self.enabled and not self._finish:
                alive = self._alive_cards(region)
                if alive is None:
                    return False
                cands = self._pick_refight(alive, region)
                if not cands:
                    return
                card = cands[0]
                key = self._key(region, card)
                before = AbyssLedger.total(self._ledger.rec(key, card['type']))
                res = self._fight_once(region, card, can_claim=False)
                if res is False:
                    return False
                if res is None:
                    state['fought'] += 1
                    rec = self._ledger.rec(key, card['type'])
                    rec['stall'] = 0 if AbyssLedger.total(rec) > before else rec['stall'] + 1
                    if rec['stall'] >= self.STALL_GIVEUP:
                        self.log_warning(f"{key} 回打连续 {self.STALL_GIVEUP} 场没有有效伤害，放弃该怪")
                    self._ledger_save()

        ok = self._pass_regions(visit)
        if state['fought']:
            self.log_info(f"回打结束：补打 {state['fought']} 场，奖励怪均已达标/击败/放弃")
        return ok

    def _help_stage(self):
        """按连协顺序轮流挑战，直到活动结束或没有候选怪。"""
        self.log_info("开始帮打：还活着的怪轮流打到活动结束")
        while self.enabled and not self._finish:
            state = {'fought': 0}

            def visit(region):
                alive = self._alive_cards(region)
                if alive is None:
                    return False
                attempted = set()
                candidates = self._pick_help(alive, region)
                while candidates and self.enabled and not self._finish:
                    card = candidates.pop(0)
                    attempted.add(card['idx'])
                    res = self._fight_once(region, card, early_exit=False)
                    if res is False:
                        return False
                    if res is None:
                        state['fought'] += 1
                        if self._kill_mode() and self._focus(region, card) is False:
                            return False
                    if (candidates and self.config.get("Help Low HP First")
                            and self.enabled and not self._finish):
                        alive = self._alive_cards(region)
                        if alive is None:
                            return False
                        candidates = self._pick_help([c for c in alive if c['idx'] not in attempted], region)

            if not self._pass_regions(visit):
                return False
            if not state['fought']:
                self.log_info("没有还能打的怪了")
                break
        return True

    def _focus(self, region, card):
        """打死为止：同怪连打到已击败或「同怪连打上限」（0=不限）。"""
        key = self._key(region, card)
        while self.enabled and not self._finish:
            alive = self._alive_cards(region)
            if alive is None:
                return False
            if card not in alive:
                self.log_info(f"{key} 已击败，换下一只")
                return
            if self._capped(key):
                self.log_info(f"{key} 已达同怪连打上限，换下一只")
                return
            res = self._fight_once(region, card, early_exit=False, can_claim=False)
            if res is False:
                return False
            if res == 'dead':
                return

    def _active_regions(self, regions):
        for i, region in enumerate(regions):
            self._check_finish()
            if self._finish or not self.enabled:
                return
            self.info_set("步骤", f"{region}（区 {i + 1}/{len(regions)}）")
            yield region

    def _pass_regions(self, visit):
        """逐区排卡，每次读取怪物前由 _alive_cards 确认分区。"""
        return all(visit(region) is not False for region in self._active_regions(self._regions))

    def _fight_once(self, region, card, early_exit=True, defer_hp=False, can_claim=True, require_reward=False):
        """结算后记账并返回 None，进场失败返回 False。跳过或活动结束时返回对应状态。"""
        key = self._key(region, card)
        t = card['type']
        status, damage = self.fight_card(card, key, defer_hp=defer_hp, early_exit=early_exit,
                                         require_reward=require_reward)
        if status == 'finish':
            self._finish = True
            return 'finish'
        if status == 'failed':
            if self._ending():
                # 多为跑图途中挑战期结束、点挑战无效：活动已到收尾，按结束收工而非任务失败
                self.log_info(f"{key} 进场失败时挑战期已到收尾，按活动结束收工")
                self._finish = True
                return 'finish'
            return False
        if status in ('deferred', 'no_reward'):
            return status
        if status == 'dead':
            # 点卡两连死（章漏判但页打不开）→ 拉黑防死循环；单次判死仅跳过本轮
            self._dead_strikes[key] = self._dead_strikes.get(key, 0) + 1
            if self._dead_strikes[key] >= 2:
                self.log_info(f"{key} 连续判死，拉黑跳过")
                self.snapshot(f"拉黑-{key}")
                self._skip_keys.add(key)
            return 'dead'
        reward = (can_claim and key not in self._fought_run
                  and not self._ledger.rec(key, t)['rw'] and self._type_open(t))
        if reward:
            self._fought_run.add(key)
        self._ledger.fought(key, t, damage, reward=reward)
        self._bump('win')
        self._progress(region)
        self._ledger_save()
        self._check_finish()
        return None

    def _check_finish(self):
        """根据顶栏提示和已知截止时间判断是否停止挑战。"""
        if self._finish:
            return
        if _FINISH_RE.search(self._read_event_status()):
            self._finish = True
            self.log_info("顶栏出现「挑战结束」，活动已结束")
            return
        if self._deadline and time.time() > self._deadline - self.FIGHT_RESERVE:
            self._finish = True
            self.log_info(f"挑战期剩余不足 {self.FIGHT_RESERVE} 秒，不再开新场，收工")

    def _ending(self):
        """临近截止时的进场失败按活动结束处理。"""
        return bool(self._deadline and
                    time.time() > self._deadline - self.FIGHT_RESERVE - self.ENDING_SLACK)

    def _progress(self, region):
        slots = [
            f"{self.TYPE_ZH[card_type]} {self._ledger.used(card_type)}/"
            f"{self._ledger.total_slots(card_type, quota)}"
            for card_type, quota in self.QUOTA.items()
        ]
        self.info_set("步骤", f"{region}｜奖励名额 {' · '.join(slots)}")

    # ---- 调度（纯逻辑：账本 + 配置 → 候选顺序）----
    @staticmethod
    def _key(region, card):
        """账本键 '区名#卡位'（卡位从 1 计，同日志标签）。"""
        return f"{region}#{card['idx'] + 1}"

    def _alive_cards(self, region):
        """重开战报后重新核对分区，再读取该区的活卡。"""
        selected = self._switch_region_via_report(region)
        if not selected:
            return None
        if selected == 'done':
            return []
        alive, _ = self.plan_cards()
        return [c for c in alive if self._key(region, c) not in self._skip_keys]

    def _kill_mode(self):
        return self.config.get("Score Mode") == "打死为止"

    def _int_config(self, key):
        """非负整数配置项（万/场/%）；留空或手编成非数字、负数一律按 0（_num_config 容错）。"""
        return max(0, int(self._num_config(key, 0)))

    def _refight_cap(self):
        """「同怪连打上限」（场），0=不限。"""
        return self._int_config("Refight Cap")

    def _low_hp_threshold(self):
        """「低血量延后阈值」（%），0=不启用。"""
        return self._int_config("Low HP Skip")

    def _cross_region_hp(self):
        raw = self.config.get("Cross Region HP", self.DEFAULT_CROSS_REGION_HP)
        try:
            threshold = int(raw)
        except (TypeError, ValueError, OverflowError):
            return self.DEFAULT_CROSS_REGION_HP
        return max(0, min(100, threshold))

    def _is_low_hp(self, hp):
        """血量是否低于「低血量延后」阈值；阈值 0（未启用）或读不出（None）恒 False。"""
        threshold = self._low_hp_threshold()
        return threshold > 0 and hp is not None and hp < threshold

    def _tap_low_hp(self):
        """检查残血场是否使用「摸一下」。仅用于有成绩目标的模式。"""
        return (self.config.get("Low HP Tactic") == "摸一下"
                and self.config.get("Score Mode") in ("奖励挡位", "自定义成绩"))

    def _capped(self, key):
        """该怪场次是否已达「同怪连打上限」（0=不限）。"""
        cap = self._refight_cap()
        rec = self._ledger.monsters.get(key)
        return cap > 0 and rec is not None and rec['fights'] >= cap

    def _type_open(self, card_type):
        """该类型还有奖励名额可占：名额未满、游戏侧未耗尽、且不是「不打」。"""
        return (self._ledger.open_slots(card_type, self.QUOTA[card_type]) > 0
                and card_type not in self._type_exhausted
                and self._tier_target(card_type) != 0)

    def _type_order(self, coop=False):
        if coop:
            return self.COOP_ORDER
        names = str(self.config.get("Challenge Order") or self.TYPE_ORDERS[0]).split('→')
        rank = {name: i for i, name in enumerate(names)}
        return sorted(self.TYPE_ZH, key=lambda t: rank.get(self.TYPE_ZH[t], len(rank)))

    def _ordered(self, cards, coop=False):
        """按配置的类型顺序和卡位排序。帮打和清场采用连协顺序。"""
        rank = {t: i for i, t in enumerate(self._type_order(coop))}
        return sorted(cards, key=lambda c: (rank[c['type']], c['idx']))

    def _pick_first_round(self, alive, region, defer_hp, deferred=None):
        """选择尚未打过、还有奖励名额的怪。首扫跳过已知残血怪。"""
        out = []
        if deferred is None:
            deferred = set()
        # 打死为止目的是清场：固定连协顺序（先低级后高级）
        for card in self._ordered(alive, coop=self._kill_mode()):
            t = card['type']
            key = self._key(region, card)
            rec = self._ledger.rec(key, t)
            if not self._type_open(t) or key in self._fought_run or rec['rw']:
                continue
            if defer_hp and (key in deferred or self._is_low_hp(rec['hp'])):
                deferred.add(key)
                continue
            out.append(card)
        return out

    def _refight_bounds(self, card_type):
        """回打关心的成绩门槛（万，升序）：挡位=目标档位及以下各档下界；自定义=目标。"""
        target = self._tier_target(card_type)
        if target is None:
            return None
        if self.config.get("Score Mode") == "奖励挡位":
            n = self._tier_index(card_type)
            return self._tier_bounds(card_type)[:n] if n else None
        return [target]

    def _pick_refight(self, alive, region):
        """从仍可挑战的奖励怪中，按距下一档或目标的差额排序。"""
        out = []
        for order, card in enumerate(self._ordered(alive)):
            t = card['type']
            bounds = self._refight_bounds(t)
            key = self._key(region, card)
            rec = self._ledger.monsters.get(key)
            if not bounds or not rec or not rec['rw'] or self._capped(key):
                continue
            if rec['stall'] >= self.STALL_GIVEUP:
                continue
            if self._tap_low_hp() and self._is_low_hp(rec['hp']):
                continue    # 摸一下的残血怪：目标就是占名额拿最低档，不回打
            total = AbyssLedger.total(rec)
            gap = next((b - total for b in bounds if b > total), None)
            if gap is not None:
                out.append((gap, order, card))
        return [c for _, _, c in sorted(out, key=lambda x: (x[0], x[1]))]

    def _pick_help(self, alive, region):
        """按连协顺序帮打，跳过禁打类型和已达连打上限的怪。"""
        candidates = [c for c in alive if self._tier_target(c['type']) != 0
                      and not self._capped(self._key(region, c))]
        if not self.config.get("Help Low HP First"):
            return self._ordered(candidates, coop=True)

        def priority(card):
            hp = self._report_card_hp(card)
            return self.COOP_ORDER.index(card['type']), hp if hp is not None else 101, card['idx']

        return sorted(candidates, key=priority)

    def _close_report_if_open(self):
        """收尾时点战报右上红叉，关闭失败仍继续返回庭院。"""
        if self.ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX)):
            self.wait_click_feature('Daily_New_Cancel', threshold=0.8,
                                    box=self.box_of_screen(*self.REPORT_CLOSE_BOX),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
