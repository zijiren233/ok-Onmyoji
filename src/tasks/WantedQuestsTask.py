import re
import time

import cv2
import numpy as np
from ok import communicate

from src.tasks.BaseBattleTask import BaseBattleTask


class WantedQuestsTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动（按悬赏清单），移除无效的「挑战时限」选项
    # ── 几何（悬赏封印改版后 UI）──
    # 列表四张卡的点击横带
    CARD_ROWS = {
        1: (0.07, 0.30, 0.28, 0.60),
        2: (0.31, 0.30, 0.49, 0.60),
        3: (0.52, 0.30, 0.70, 0.60),
        4: (0.73, 0.30, 0.91, 0.60),
    }
    # 目标详情页线索行几何：类型标签列 x 0.501-0.582，行 y 中心
    # 0.417/0.523/0.629/0.732（行距 0.105），「前往」列 x 0.826-0.901——扫描框见 _shard_row_center
    # ── 碎片副本页「队伍预设」面板（与 74 狩猎详情页同族骨架只量偏移）──
    # 入口搜索框必须罩住整行合并标签（实机 OCR 把「阴阳术队伍预设式神录」读成一行
    # conf 1.00，窄框会从中间切断导致正则匹配不到）
    _PRESET_ENTRY_BOX = (0.60, 0.92, 0.88, 1.0)     # 底部图标行整排文字
    _PRESET_ENTRY_POINT = (0.742, 0.90)             # 入口图标中心（OCR 框偏低，点图标不点文字框）
    _PRESET_GROUP_BOX = (0.435, 0.21, 0.52, 0.90)   # 面板左栏分组列（默认分组~分组7 整列）
    _PRESET_NAME_BOX = (0.54, 0.19, 0.67, 0.78)     # 预设卡片名称列（右界避开人数/菜单图标列；下界含第 4 位卡名）
    _PRESET_GO_BOX = (0.66, 0.765, 0.75, 0.845)     # 面板底部「出战」按钮
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
自动完成悬赏封印：进「悬赏封印」列表后逐张点卡片，在目标详情里找「式神碎片」类
线索行点「前往」打完对应碎片副本；神秘妖怪类卡片认「秘闻」行带推荐角标的，按
「数量」算好场次连打秘闻副本（如剩余 6 只、数量 2 → 打 3 场）；结束后把进度已满
的可领取奖励一并领取。协作任务（卡面有「好友击败/自己击败」进度文案＝已开始）
照常代打自己击败部分；还没开始邀请好友的协作不代打，检测到时推送提示请手动处理。
## 要点
- 悬赏清单每天 5 点和 18 点刷新，任务每次运行按当时列表处理。
- 列表页可领取的卡（红色「领取」圆标）先进度收掉再开打；已封印的卡点不开详情，自动跳过。
- 列表横向可翻页（不止 4 张卡）：本屏处理完，右缘「»」箭头存在就点击右翻继续，已打过的卡翻回来变已封印被快进；末屏箭头消失即结束。
- 协作卡：卡面读出「好友击败/自己击败」＝已开始，照常打；勾协模板命中但无进度文案＝还没开始邀请，推送提示跳过。
- 秘闻推荐：多个推荐行取「数量」最大的（场次最少）；点「前往」后游戏自动选中对应秘闻副本和层数。普通秘闻没有锁定/自动准备（那是竞速秘闻专属）：每场点「挑战」后在准备页点「准备」开战，战后回副本页或直接回准备页都能续打，打完场次自动退回列表。只认带推荐角标的秘闻行，妖气/无推荐不自动。
- 秘闻战斗失败＝当前阵容打不过该推荐：弃卡回列表继续下一张，不重试该卡；战斗超时仍按任务失败收尾（落点不可控不弃卡）。碎片行战斗失败/超时直接结束任务。
- 未解锁的神秘妖怪（一只都没击败过，详情页只有线索提示「击败1次后显示发现地点」）出不了可前往的推荐，两级跳过：列表卡「描述=线索 + 进度 0/N」双条件直接跳过不点进；万一进了详情（进度读数失败等）按提示行单帧识别立即关闭。进度≥1 的神秘妖怪可能带推荐秘闻，照常点进。
- 秘闻换装两段式：预设换队开启且填了秘闻队伍名时，进副本先在页内「式神录」套御魂（每张卡重套，碎片面板换队会覆盖御魂），每场准备页再在左下「预设」面板选同名队伍换出战式神（点出战无提示直接关闭，只换式神不换御魂）。
- 可选预设换队：每场开打前在碎片副本页底部「队伍预设」面板按队伍名选队出战（同时替换御魂和队伍），留空队伍名则跳过换队；换队失败直接结束，不拿当前阵容硬打。
- 秘闻队伍名（可选）：预设换队开启时，秘闻推荐用同名队伍完成两段换装——进副本页内式神录套御魂 + 每场准备页预设面板换式神；留空跳过，失败直接结束任务。
- 每场开战前锁定阵容；首场检测自动，后续点绿标集火。
- 碎片行战斗失败/超时直接结束任务；秘闻推荐战斗失败弃卡回列表继续（见上）；打完回主页收尾。"""
    FLOW_CHART = [
        ("start", "启动：日常-悬赏封印"),
        ("step", "回主页 → 点「悬赏封印」入口（双模板兜底，点击→2秒确认窗→被吞补点一次）→ OCR 标题验证列表页"),
        ("loop", "逐张悬赏卡（每屏 4 张，处理完按右缘「»」箭头翻页继续）", [
            ("step", "先收「领取」圆标已亮的可领奖励"),
            ("dec", "卡面描述=「线索」且进度 0/N（未解锁神秘妖怪预判）?", [
                ("是", [("note", "列表级预判跳过，不点进（进度0 详情必无地点/推荐行）")]),
                ("否", [
                    ("dec", "协作未开始（勾协模板命中且无进度文案）?", [
                        ("是", [("step", "推送提示，跳过该张（代打也无法完成）")]),
                        ("否", [
                            ("dec", "点卡打开目标详情?", [
                                ("否（已封印等）", [("note", "跳过该张")]),
                                ("是", [
                                    ("dec", "线索行里有「式神碎片」类?", [
                                        ("是", [("step", "点该行「前往」→ 章节页点「式神碎片」→ 挑战副本")]),
                                        ("否", [
                                            ("dec", "秘闻行带推荐角标（按数量取最大）?", [
                                                ("是", [("step", "按剩余/数量算场次 → 前往自动选中的秘闻副本 →（预设换队开且填了秘闻队伍名：页内式神录套御魂，失败 → 结束任务）→ 每场挑战后准备页预设面板换式神再点准备连打 → 退回列表（战斗失败=打不过，弃卡回列表继续下一张）")]),
                                                ("否", [("step", "关闭详情，跳过（探索/妖气/无推荐秘闻不自动；未解锁神秘妖怪按提示行单帧识别同此跳过）")]),
                                            ]),
                                        ]),
                                    ]),
                                ]),
                            ]),
                            ("step", "预设换队（可选，碎片副本页面板）→ 锁定阵容 → 点开战", "首场检测自动，后续点绿标"),
                            ("step", "等结算", "失败/超时 → return False"),
                            ("step", "返回主页 → 重进悬赏继续下一张"),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("step", "收尾领取 + Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-悬赏封印"
        self.description = ("自动完成悬赏封印；已开始的协作（卡面有好友击败/自己击败进度文案）照常代打，"
                            "还没开始邀请好友的协作不代打，仅推送提示；悬赏清单每天 5 点和 18 点刷新")
        # 悬赏按 4 张悬赏卡固定打完，次数/时限不由配置驱动；预设换队可选（碎片副本页面板）
        self._drop_config_keys("AttackNumber", "Time Limit")
        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
            "Secret Team Name": "",
            "Secret Group Name": "",
        })
        self.config_description.update({
            "Preset Enable": "预设换队总开关：开启后每场碎片副本开打前在底部「队伍预设」面板按「队伍名」选队出战"
                             "（同时替换御魂和队伍，可选先切「分组名」），打秘闻推荐进入秘闻副本后亦按「秘闻队伍名」"
                             "在页内式神录套御魂、每场准备页在预设面板换式神；换队/应用失败直接结束任务，"
                             "不按当前阵容硬打；对应队伍名留空则该路跳过换队",
            "Team Name": "要应用的队伍预设名称（开启预设换队后按此名字在「队伍预设」面板选队并出战；"
                         "留空跳过换队，按当前阵容战斗）",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
            "Secret Team Name": "秘闻队伍名（可选）：打「秘闻推荐」悬赏（神秘妖怪类线索行带推荐角标）时，"
                                "进入秘闻副本后在页内「式神录」按此队伍名套御魂，每场准备页再在「预设」面板"
                                "选同名队伍换出战式神（点出战无提示直接关闭）；留空或关闭预设换队则不换队"
                                "按当前阵容打，失败直接结束任务",
            "Secret Group Name": "秘闻队伍分组名（可选）：页内式神录套御魂和每场准备页「预设」面板"
                                 "都先定位到该分组再找队伍，留空在当前分组里直接找",
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            # 秘闻队伍御魂在进入秘闻副本后于页内式神录应用（实测同版式）；
            # 没有神秘妖怪卡的悬赏不再白跑一趟式神录
            if not self.wanted_page():
                self.log_warning("找不到悬赏封印页面")
                return False
            if not self.wanted_battle():
                self.log_warning("悬赏失败")
                return False
            return True
        finally:
            self.log_summary(t0, "悬赏小结")
    def wanted_page(self):
        """主页 → 悬赏封印列表页；页验=OCR 标题「悬赏/悬賞」（ (0.447,0.064,0.554,0.129)）。
        入口点击按困28点怪同款「点击→确认窗→被吞补点」口径（任务开始与战斗后重进共用）：
        点击后 2 秒确认窗内 0.2s 一帧轮询——标题出现=已进入，入口模板仍在=点击被吞
        （列表页动画吞点/落点偏移），补点一次再给同长确认窗。模板 3 秒找不到（Back_Home
        落点异常或已在列表页）直接落标题判据。"""
        entry_box = self.box_of_screen(0.15, 0.17, 0.27, 0.6)
        title_box = self.box_of_screen(0.43, 0.05, 0.57, 0.14)
        for attempt in (1, 2):
            if not self.wait_click_feature(['Wanted', 'Wanted2'], threshold=0.7, box=entry_box,
                                           raise_if_not_found=False, time_out=3):
                break   # 模板不在（已在列表页/落点异常）：交给下方标题判据
            self.log_info('点击悬赏封印')
            entered = False
            deadline = time.time() + 2
            while time.time() < deadline:
                if self.wait_ocr(match=re.compile('悬赏|悬賞'), box=title_box,
                                 raise_if_not_found=False, time_out=0.3):
                    entered = True
                    break
                self.sleep(0.2)
            if entered:
                break
            if attempt == 1:
                self.log_info("悬赏入口首点未生效（按钮仍在），补点一次")
        # 框架 wait_click_feature 默认 after_sleep=0：确认窗已按信号等待，最终 3s 标题窗
        # 只兜「补点后转场稍慢」的尾差
        if not self.wait_ocr(match=re.compile('悬赏|悬賞'), box=title_box,
                             raise_if_not_found=False, time_out=3):
            self.log_warning("找不到悬赏封印列表页", screenshot=True)
            return False
        self.log_info("进入悬赏")
        return True

    def close_target_page(self):
        """关闭目标详情页回列表页：右上角粉色 X（ (0.905,0.155,0.955,0.215)，
        与 81 号 (0.91,0.10,0.96,0.15) 两个位置轮换点）；以详情标题（悬赏目标/自己击败，
        协作卡是后者）消失为关闭判据——列表页与详情页顶部都有「悬赏封印」标题，
        不能用它判定（曾误判已关闭）。"""
        for attempt in range(4):
            self.click_rect_random((0.90, 0.14, 0.97, 0.22) if attempt % 2 == 0
                                   else (0.90, 0.09, 0.97, 0.16))
            self.sleep(0.8)
            if not self.wait_ocr(match=self._DETAIL_TITLE_RE,
                                 box=self.box_of_screen(0.48, 0.225, 0.79, 0.275),
                                 raise_if_not_found=False, time_out=0.8):
                return True
        self.log_warning("关闭目标详情后未回到列表页")
        return False

    # 详情页线索类型词（四类 + 勾协）：类型列读出任一即证明页面渲染完成
    _CLUE_TYPE_RE = re.compile('探索|秘闻|妖气|勾玉|碎片')
    # 未解锁神秘妖怪页的独有提示行（实机 18:32：该页只有线索标题与
    # 「击败1次神秘妖怪后显示该妖怪的发现地点」提示，没有任何类型标签行，
    # 也出不了推荐角标）——命中即单帧定论跳过，不再按「页面异常」空转重试
    _LOCKED_MYSTERY_RE = re.compile('击败\\s*1\\s*次神秘妖怪后')
    # 列表卡位描述行+进度带（实机 18:33 实测：描述 y 0.627-0.664、进度 y 0.660-0.687，
    # 同带一次 OCR，x 用 CARD_ROWS 槽位）；普通卡描述=「击败N个X」，神秘卡=「线索：…」
    _LIST_CARD_CLUE_BAND = (0.61, 0.70)

    def _locked_mystery_precheck(self, slot):
        """列表级未解锁神秘妖怪预判（实机 18:33 双条件）：描述行以「线索」开头且
        进度读数为 0/N。提示行「击败1次神秘妖怪后显示该妖怪的发现地点」保证进度 0
        时详情必无地点行/推荐行，可安全跳过不点进；进度≥1（已解锁，可能带推荐秘闻）
        或任一条件读不到=不预判，照常点进详情（详情级单帧识别兜底）。"""
        texts = self.ocr(box=self.box_of_screen(slot[0], self._LIST_CARD_CLUE_BAND[0],
                                                slot[2], self._LIST_CARD_CLUE_BAND[1]),
                         threshold=0.05) or []
        if not any(b.name.strip().startswith('线索') for b in texts):
            return False
        prog = next((b.name.strip() for b in texts
                     if re.fullmatch(r'\d+\s*/\s*\d+', b.name.strip())), None)
        if prog is None:
            return False
        m = re.fullmatch(r'(\d+)\s*/\s*\d+', prog)
        return int(m.group(1)) == 0
    # 详情页标题：普通卡=「悬赏目标：击败N个X」；协作卡=「自己击败XXX」（无悬赏目标，
    # 21:42 实机——开卡判据与关闭判据都要带它）
    _DETAIL_TITLE_RE = re.compile('悬赏目标|自己击败|好友击败')

    # 线索行类型词全表（类型列各标签独立成行无合并）：碎片行走章节副本，
    # 秘闻行认推荐角标，妖气/探索/勾玉不自动
    _ROW_TYPE_RE = re.compile(r'^(?:式神碎片|秘闻|妖气|探索|勾玉)$')
    _QTY_RE = re.compile(r'数量[:：](\d+)')
    # 秘闻行内容如「烽火寄情·叁(数量:2)」：副本名 = 分隔符前缀，用于前往后的
    # 副本页标题核对（实测标题与行名前缀一致，conf≥0.999）
    _LAYER_SEP_RE = re.compile(r'[·.．•]')

    def _parse_clue_rows(self):
        """目标详情页线索行单帧解析（214/215 真实引擎实测，各项 conf≥0.988）：宽区
        (0.46,0.34,0.93,0.82) 一帧读出全部行——类型标签中心 x≈0.523（行 y
        0.417/0.523/0.628/0.732，行距 0.105）、行内容与标签同 y、推荐角标中心
        (0.89, 行中心−0.034)、前往按钮 x≈0.861（右界 0.93 必须罩住角标，旧碎片
        口径的 0.80 会把它裁出框外）。返回 (rows, conclusive, locked_mystery)，rows
        每行 {type, name, qty, recommended, y, confidence} 按 y 升序；conclusive=
        读到任一类型词（页面渲染完成的证明，此时解析不出行是确定结论——21:38
        实机无碎片卡曾空转 7 秒的教训）；locked_mystery=读到未解锁神秘妖怪的独有
        提示行（同属渲染完成证明，单帧定论——该页永远出不了类型行，重试与补扫
        全是空转）。一帧两者皆无（页面未渲染完/窗口被遮挡抓帧异常）隔 0.8s 重读，
        5 轮仍无按不可判定处理（沿用旧 _shard_row_center 的重试与 conclusive 口径）。"""
        wide = self.box_of_screen(0.46, 0.34, 0.93, 0.82)
        for attempt in range(5):
            texts = self.ocr(box=wide, threshold=0.05) or []
            rows = self._cluster_clue_rows(texts)
            conclusive = any(self._CLUE_TYPE_RE.search(b.name) for b in texts)
            if rows or conclusive:
                return rows, conclusive, False
            if any(self._LOCKED_MYSTERY_RE.search(b.name) for b in texts):
                return [], True, True
            if attempt < 4:
                self.sleep(0.8)
        return [], False, False

    def _cluster_clue_rows(self, texts):
        """把一帧 OCR 项聚成线索行：类型标签定行 y（x 0.47-0.635 窄带 + 全等类型词）；
        行内容取同行（|Δy|<0.035）x 0.58-0.80 的项并抽「数量:N」——前往按钮
        （x≈0.861）与推荐角标（x≈0.89）都在该带外，不会混入；推荐角标按
        |Δy|<0.055 归最近行（实测角标在行中心上方 0.034，到相邻行 0.071 不会串行）。"""
        h, w = self.frame.shape[:2]
        centers = [(b, (b.x + b.width / 2) / w, (b.y + b.height / 2) / h) for b in texts]
        rows = []
        for b, cx, cy in centers:
            m = self._ROW_TYPE_RE.fullmatch(b.name.strip())
            if m and 0.47 <= cx <= 0.635:
                rows.append({'type': m.group(0), 'name': '', 'qty': 0, 'recommended': False,
                             'y': cy, 'confidence': b.confidence})
        if not rows:
            return []
        for b, cx, cy in centers:
            name = b.name.strip()
            if not name or self._ROW_TYPE_RE.fullmatch(name):
                continue
            if 0.58 <= cx <= 0.80:   # 行内容（副本名·层数(数量:N)）在类型列右侧同行
                row = min(rows, key=lambda r: abs(r['y'] - cy))
                if abs(row['y'] - cy) < 0.035:
                    row['name'] = name
                    if m := self._QTY_RE.search(name):
                        row['qty'] = int(m.group(1))
            elif name == '推荐' and cx >= 0.84:   # 推荐角标，归属最近行
                row = min(rows, key=lambda r: abs(r['y'] - cy))
                if abs(row['y'] - cy) < 0.055:
                    row['recommended'] = True
        rows.sort(key=lambda r: r['y'])
        return rows

    def _wanted_remaining(self):
        """详情页目标剩余数：进度「0/6」@(0.702,0.299)（214/215 conf 0.999，独立一行）
        读 分母−分子；读不到退标题「击败N个」。协作卡标题无数量（「自己击败XXX」），
        两处都读不到返回 None（调用方按跳过处理，绝不瞎猜场次）。"""
        prog = self.ocr(match=re.compile(r'\d+\s*/\s*\d+'),
                        box=self.box_of_screen(0.63, 0.27, 0.79, 0.33))
        if prog:
            if m := re.search(r'(\d+)\s*/\s*(\d+)', prog[0].name):
                return max(0, int(m.group(2)) - int(m.group(1)))
        title = self.ocr(match=re.compile(r'击败\d+个'),
                         box=self.box_of_screen(0.48, 0.21, 0.79, 0.28))
        if title:
            if m := re.search(r'击败(\d+)个', title[0].name):
                return int(m.group(1))
        return None

    # 秘闻副本页（实测）：标题 conf≥0.999 @(0.497,0.110)；挑战 conf 1.0
    # @(0.863,0.820)，其下 x3 角标 @(0.872,0.872) 不会匹配 ^挑战$；右上 X 关闭钮；
    # 右栏「式神录」入口 conf 1.0 @(0.920,0.643)（左邻「特典」x≈0.826 被框排除）。
    # 准备页（实测，普通秘闻点「挑战」后落此，无锁定/自动准备——那是竞速秘闻
    # 专属）：鼓形「准备」conf 0.999 @(0.918,0.815)，左下「预设/加成」为禁手区不碰；
    # 返回箭头盲点区用基类 PREP_BACK_RECT（准备页 Back 模板真 MISS 0.544，审计 C 复测）
    _SECRET_TITLE_BOX = (0.36, 0.07, 0.64, 0.15)
    _SECRET_CHALLENGE_BOX = (0.78, 0.76, 0.95, 0.865)
    _SECRET_CLOSE_RECT = (0.905, 0.12, 0.952, 0.20)
    _SECRET_RECORD_BOX = (0.87, 0.59, 0.99, 0.70)
    # 「挑战」钮右下 xN 剩余次数角标（实测 conf 0.96 @(0.873,0.873)，
    # bbox (0.858,0.853,0.888,0.894)；xN=该秘闻剩余挑战次数——详情卡「数量」是每场
    # 产出（221 详情卡口径），ceil(剩余/数量) 的计划场次不得超过它）
    _SECRET_CHALLENGE_LEFT_BOX = (0.852, 0.848, 0.898, 0.902)
    _CHALLENGE_LEFT_RE = re.compile(r'[xX×]\s*(\d+)')

    def _secret_wait_next_round(self):
        """等战后回落地：副本页（「挑战」回现）或直接回到准备页（「准备」在场）。
        返回 'dungeon'/'ready'；超时返回 None（调用方取消剩余场次）。"""
        def landed():
            if self.ocr(match=re.compile('^挑战$'),
                        box=self.box_of_screen(*self._SECRET_CHALLENGE_BOX)):
                return 'dungeon'
            if self.ocr(match=re.compile('^准备$'),
                        box=self.box_of_screen(*self.PREP_READY_BOX)):
                return 'ready'
            return False
        return self.wait_until(landed, time_out=10, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3)) or None

    def _secret_challenge_left(self):
        """读副本页「挑战」角标剩余次数（xN）：读不到返回 None（不封顶，按计划场次）；
        0=该秘闻挑战次数已用尽。"""
        hits = self.ocr(match=re.compile(r'[xX×]\s*\d+'),
                        box=self.box_of_screen(*self._SECRET_CHALLENGE_LEFT_BOX)) or []
        if not hits:
            return None
        m = self._CHALLENGE_LEFT_RE.search(hits[0].name or '')
        return int(m.group(1)) if m else None

    def _secret_preset_team(self):
        """秘闻推荐换队门控（开关+空名双门）：None=不换队按当前阵容开打。"""
        if not self.config.get("Preset Enable"):
            return None
        name = str(self.config.get("Secret Team Name") or "").strip() or None
        if not name:
            self.log_info("开启了预设换队但未填秘闻队伍名，跳过换装，按当前阵容战斗")
        return name

    def _apply_souls_from_secret_page(self, team_name, dungeon, group_name=""):
        """秘闻副本页内换御魂（实测：页内式神录与主页完全同版式，预设页签可应用）：
        右栏「式神录」入口 → 复用 _preset_tab_apply_souls 搜索/应用核心（group_name
        可选先定位分组）→ 盲点左上箭头回副本页（以副本标题复验，必要时补点）。
        返回 True=已应用且回到副本页；False=应用失败（入口/页签/找不到分组或队伍，
        配置类问题，调用方按失败收尾）；None=已应用但回不到副本页（已回列表取证，
        调用方跳过该卡——御魂已生效，进度未动，下轮再打）。"""
        if not self.wait_click_ocr(match='式神录',
                                   box=self.box_of_screen(*self._SECRET_RECORD_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_warning("秘闻副本页找不到「式神录」入口", screenshot=True)
            return False
        self.log_info("进入副本页式神录")
        found = self._preset_tab_apply_souls(team_name, group_name)
        if not found:
            # 应用失败（页签/分组/队伍，配置类问题失败即败）：仍要退回副本页交调用方
            # 统一收尾——盲点箭头+副本标题复验两轮，与成功分支同口径；
            # 两轮都验不上也返回 False，调用方 _exit_secret_page 的 Back_Home 兜底恢复
            for _attempt, time_out in ((1, 4), (2, 3)):
                self.click_rect_random(self.SHIKIGAMI_BACK_RECT, after_sleep=1)
                if self.wait_ocr(match=re.compile(re.escape(dungeon)),
                                 box=self.box_of_screen(*self._SECRET_TITLE_BOX),
                                 raise_if_not_found=False, time_out=time_out):
                    break
                self.log_info("返回后未见副本标题，补点返回一次")
            return False
        # 返回键回副本页：盲点箭头 + 标题复验；两轮都验不上走 Back_Home 重进兜底
        for _attempt, time_out in ((1, 4), (2, 3)):
            self.click_rect_random(self.SHIKIGAMI_BACK_RECT, after_sleep=1)
            if self.wait_ocr(match=re.compile(re.escape(dungeon)),
                             box=self.box_of_screen(*self._SECRET_TITLE_BOX),
                             raise_if_not_found=False, time_out=time_out):
                self.log_info("已返回秘闻副本页")
                return True
            self.log_info("返回后未见副本标题，补点返回一次")
        self.log_warning("御魂已应用但回不到秘闻副本页，回列表取证并跳过该卡", screenshot=True)
        if not self._back_to_wanted():
            return False
        return None

    def _secret_recommended_battle(self, pick):
        """秘闻推荐流程（实测）：
        场次=ceil(剩余/数量)，进副本后受挑战钮 xN 剩余次数角标封顶（x0=次数用尽
        跳过该卡）；点推荐行「前往」→ 游戏自动选中对应秘闻副本和层数
        （副本页标题=行名分隔符前缀，作为进页判据）→ 进副本先在页内式神录套御魂
        （只换御魂）→ 每场点「挑战」进准备页，预设面板换式神后点「准备」开战
        （普通秘闻无锁定/自动准备），战后回副本页或直接回准备页均可续打；打完
        右上 X 退出必落探索侧秘闻列表页，点主页按钮回主页再重进悬赏
        （停在准备页则先点左上返回）。
        返回 True=打完已回列表；None=前往失败/算不出场次/御魂已应用但回不到副本页/
        战斗失败弃卡——均已回列表跳过该卡（详情关不掉会先走 Back_Home 重进，失败则
        升级 False）；'stamina'=体力门禁触发已退出副本页；False=战斗超时（落点不可控
        不弃卡）/退出兜底失败（任务失败收尾）。"""
        remaining = self._wanted_remaining()
        if remaining is None:
            self.log_warning("目标剩余数读不到（进度与标题都没读出），无法计算场次，跳过该卡",
                             screenshot=True)
            if not self._close_detail_or_back():
                return False
            return None
        qty = pick['qty']
        runs = -(-remaining // qty)   # ceil(remaining/qty)
        dungeon = self._LAYER_SEP_RE.split(pick['name'].split('(')[0], 1)[0].strip()
        self.log_info(f"秘闻推荐「{pick['name']}」：剩余 {remaining}，每场 {qty} 只，打 {runs} 场")
        # 点该行「前往」，以副本页标题为进页判据，未进重定位再点（同碎片行口径最多 3 次）
        entered = False
        for _try in range(3):
            go = self.wait_ocr(match=re.compile('^前往$'),
                               box=self.box_of_screen(0.78, pick['y'] - 0.05, 0.96, pick['y'] + 0.05),
                               raise_if_not_found=False, time_out=3)
            if not go:
                break
            self.click_box(go[0], after_sleep=1)
            self.log_info(f"点击「前往」进秘闻副本（{dungeon}）")
            if self.wait_ocr(match=re.compile(re.escape(dungeon)),
                             box=self.box_of_screen(*self._SECRET_TITLE_BOX),
                             raise_if_not_found=False, time_out=6):
                entered = True
                break
            self.log_info("点了「前往」但未进秘闻副本页，重试")
        if not entered:
            self.log_warning("前往秘闻副本失败（点「前往」无响应），跳过该卡", screenshot=True)
            if not self._close_detail_or_back():
                return False
            return None
        # 挑战次数角标封顶（挑战钮右下 xN=剩余挑战次数，实测）：计划场次
        # 不得超过它——如剩 10 只×每场 3 只=4 场 > 剩 3 次，按 3 场打完收卡（进度
        # 保留，下轮再打）；角标读不到不封顶。x0=次数用尽，跳过该卡
        left = self._secret_challenge_left()
        if left is not None:
            if left <= 0:
                self.log_warning("该秘闻挑战次数已用尽（角标 x0），跳过该卡", screenshot=True)
                if not self._exit_secret_page(False):
                    return False
                return None
            if left < runs:
                self.log_info(f"秘闻挑战次数仅剩 {left}，本场计划 {runs}→{left} 场")
                runs = left
        # 进副本后在页内式神录套御魂（实测同版式）。每张秘闻卡进入时都重新应用
        # 一次：碎片面板换队会覆盖御魂，重应用保证秘闻场次吃到的一定是秘闻队伍的
        # 配置；出战式神则由每场准备页的预设面板换（实测只换式神）。
        # 开关关或秘闻队伍名空=不换队直接打
        if team_name := self._secret_preset_team():
            applied = self._apply_souls_from_secret_page(
                team_name, dungeon, str(self.config.get("Secret Group Name") or "").strip())
            if applied is False:
                self.log_warning("秘闻队伍御魂应用失败（找不到队伍或式神录未响应），结束悬赏封印")
                # 仍在副本页：先退出回列表再收尾，别把 Back_Home 留在副本页死角
                self._exit_secret_page(False)
                return False
            if applied is None:
                return None   # 已回列表取证：跳过该卡，剩余场次下轮再打
        stamina = False
        on_prep = False   # 战后是否直接落回准备页（不经过副本页）
        for i in range(1, runs + 1):
            if self._stamina_recent():
                # 秘闻挑战若耗体力：门禁已关弹窗，按已打场次收场（进度保留，下轮再打）
                self._stamina_quit("悬赏秘闻推荐")
                stamina = True
                break
            if not on_prep:
                fight = self.wait_ocr(match=re.compile('^挑战$'),
                                      box=self.box_of_screen(*self._SECRET_CHALLENGE_BOX),
                                      raise_if_not_found=False, time_out=6)
                if not fight:
                    self.log_warning("秘闻副本页找不到「挑战」，取消剩余场次", screenshot=True)
                    break
                self.click_box(fight[0], after_sleep=1)
            if team_name and not self.prep_panel_swap(
                    team_name, str(self.config.get("Secret Group Name") or "").strip()):
                # 每场都在准备页换一次式神（面板记住上次位置，重选幂等；御魂已套不重套）
                if self._stamina_recent():
                # 「挑战」点击被体力弹窗挡下（门禁已关窗，未进准备页故「预设」入口不在）：
                # 面板自然找不到，按体力收场而非任务失败
                    self._stamina_quit("悬赏秘闻推荐")
                    if not self._exit_secret_page(True):
                        return False
                    return 'stamina'
                self.log_warning("准备页「预设」面板换队失败（找不到队伍或面板未响应），结束悬赏封印")
                # 仍在准备页：先点左上箭头退副本页再走 X 退出，别把 Back_Home 留在
                # 准备页死角（Back_Home 穿不透准备页）
                self._exit_secret_page(True)
                return False
            if not self.prep_enter_battle():
                if self._stamina_recent():
                    self._stamina_quit("悬赏秘闻推荐")
                    if not self._exit_secret_page(True):
                        return False
                    return 'stamina'
                if self.ocr(match=re.compile('^挑战$'),
                            box=self.box_of_screen(*self._SECRET_CHALLENGE_BOX)):
                    # 仍在副本页=点击未生效，取消剩余场次（战斗未开始，无弃场代价）
                    self.log_warning("未能进入战斗（准备页未响应），取消剩余场次", screenshot=True)
                    break
                if self.ocr(match=re.compile('^准备$'),
                            box=self.box_of_screen(*self.PREP_READY_BOX)):
                    # 补点后「准备」仍在=准备页卡死：退回副本页取消剩余场次
                    self.log_warning("点「准备」未进战斗且准备页未响应，退回副本页取消剩余场次",
                                     screenshot=True)
                    self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
                    break
                # 副本页/准备页都不在：多半是已开战的加载转场，按已进战
                # 交 change_auto/Find_finish 接管，不弃场
                self.log_info("准备页已过且副本页未见，按已进战处理")
            self.log_info(f"第 {i}/{runs} 场开打")
            if self.trigger_count == 1:
                self.log_info("检测是否为自动")
                self.change_auto()
            else:
                self.click_green()
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                # 秘闻战斗失败=当前阵容打不过该推荐：弃卡回列表继续下一张，不重试
                # （碎片行战斗失败仍按任务失败口径；超时落点不可控同样不在此弃卡）
                self.log_warning("秘闻战斗失败，判定当前阵容打不过该推荐，弃卡回列表继续下一张",
                                 screenshot=True)
                landing = self._secret_wait_next_round()
                if not self._exit_secret_page(on_prep=landing == 'ready'):
                    return False
                return None
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self.trigger_count += 1
            if i < runs:
                landing = self._secret_wait_next_round()
                if landing is None:
                    # 战后落点异常：接受已打场次不硬等
                    self.log_warning("战后未回到副本页/准备页，剩余场次取消", screenshot=True)
                    break
                on_prep = landing == 'ready'
        # 末场后同样等回落地，退出按实际所在页面走
        landing = self._secret_wait_next_round()
        on_prep = landing == 'ready'
        if landing is None:
            # 落点异常：先补一拍准备页返回盲点再走 X——若异常落点实为准备页（渲染
            # 死角读不出「准备」），跳过这拍会让 X 落空、Back_Home 穿不透准备页
            # 两页均安全（准备页→退副本页，副本页左上为纯场景像素实证）
            self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
            self.log_warning("战后未回到副本页/准备页，走兜底退出", screenshot=True)
        if not self._exit_secret_page(on_prep):
            return False
        return 'stamina' if stamina else True

    def _exit_secret_page(self, on_prep=False):
        """秘闻副本页退出回悬赏列表（实跑验证）：右上 X（实测）→
        可能的确认弹窗（全游戏同版式，有「确定/确认」就点掉）→ 必落探索侧秘闻列表页
        （标题复验；该页左上有主页按钮，Home_Button 模板离线实测命中 0.958）→
        Back_Home 点主页按钮回主页 → wanted_page 重进悬赏封印。
        on_prep=战后停在准备页：先盲点左上返回箭头（PREP_BACK_RECT，实测；
        Back 模板在准备页实测 MISS）回副本页再走 X。
        标题验不上（落地异常）也走同一兜底链（Back_Home 从任何页面都能恢复）。
        返回 False=兜底也失败（调用方按失败收尾）。"""
        if on_prep:
            self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
        self.click_rect_random(self._SECRET_CLOSE_RECT, after_sleep=1)
        # 退出确认弹窗多数时候不存在：短窗探测，命中点掉（弹窗消失后过渡留 0.6s）
        self.ocr_and_click(['确定', '确认'], sleep=0.6, time_out=1.5,
                           box=self.B('ocr_confirm_dialog'))
        if self.wait_ocr(match=re.compile('秘闻|副本'),
                         box=self.box_of_screen(0, 0, 0.25, 0.12),
                         raise_if_not_found=False, time_out=4):
            self.log_info("已退到秘闻列表页，点主页按钮回主页再进悬赏")
        else:
            self.log_warning("X 退出未见秘闻列表页标题（落地异常），走 Back_Home 重进兜底",
                             screenshot=True)
        return self._back_to_wanted()

    def _claim_ready(self):
        """领取进度已满的悬赏奖励：卡上红色「领取」圆标（85 号 (0.375,0.552,0.423,0.601)），
        点击后弹「获得奖励」面板（86 号标题 (0.40,0.28,0.60,0.39)），点面板外空白关闭。
        单帧扫描无可领立即返回（避免空等）。"""
        claimed = False
        for _ in range(4):
            hits = self.ocr(match=re.compile('领取'),
                            box=self.box_of_screen(0.06, 0.52, 0.93, 0.63))
            if not hits:
                break
            self.click_box(hits[0], after_sleep=1)
            claimed = True
            self.log_info("领取悬赏奖励")
            self.wait_ocr(match=re.compile('获得奖励'),
                          box=self.box_of_screen(0.35, 0.26, 0.65, 0.42),
                          raise_if_not_found=False, time_out=3)
            self.click_rect_random((0.10, 0.13, 0.30, 0.20))
            self.sleep(1)
        return claimed

    @staticmethod
    def _sealed_stamp_mask(mat):
        """「已封印」印章金色掩码：印章内部半透明、卡面原画会透出来（随卡变化），
        仅保留金色描边与字符笔画参与模板匹配，屏蔽半透明内部与外围卡面。
        阈值取亮金档（r>170 & g>130 & r-b>60 & r-g>15）：宽档会把透出的锦鲤等
        暖色原画一并放进掩码，异卡面上这些像素会变（突破页阵容锁菱形掩码；
        双真实样本复验：87/90 两页跨卡面 0.92-0.95，负样本最高 0.17）。"""
        b, g, r = (mat[:, :, i].astype(np.int16) for i in range(3))
        gold = (r > 170) & (g > 130) & (r >= b + 60) & (g >= b + 20) & (r >= g + 15)
        mask = np.zeros(mat.shape[:2], np.uint8)
        mask[gold] = 255
        return cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)

    def _coop_card_intercept(self, index):
        """协作卡闸口（每张卡都查）：
        - 卡面读出「好友击败/自己击败」进度文案＝协作已开始（已接受邀请），
          剩余的自己击败部分与普通卡同构，**照常代打**返回 False；
        - 勾协模板命中但读不到进度文案＝协作还没开始邀请人，代打也无法完成，
          推送提示手动处理，返回 True；
        - 两者皆无＝普通卡，返回 False。"""
        slot = self.CARD_ROWS[index]
        box = self.box_of_screen(slot[0], 0.20, slot[2], 0.80)
        texts = self.ocr(box=box, threshold=0.2) or []
        if any('好友击败' in b.name or '自己击败' in b.name for b in texts):
            self.log_info(f"第 {index} 张为已开始的协作卡，照常代打自己击败部分")
            return False
        jade = self.find_one(["Home_WantedQuests_Jade"], threshold=0.75, box=box)
        friend = self.find_one(["Home_WantedQuests_Friend", "Home_WantedQuests_Friend2"],
                               threshold=0.75, box=box)
        if jade or friend:
            communicate.notification.emit('有勾协请手动处理', '提示', False, True, None, None)
            self.log_warning(f"第 {index} 张协作卡还没开始邀请好友，代打无法完成，请手动处理")
            return True
        return False

    def _back_to_wanted(self):
        """战斗后从章节页回到悬赏封印列表页：Back_Home 多级返回到主页再重进。"""
        self.Back_Home()
        return self.wanted_page()

    def _close_detail_or_back(self):
        """关闭目标详情回列表；连续点 X 未生效时走 Back_Home 重进兜底——详情页不关
        就点下一张卡会误触「前往」列。"""
        if self.close_target_page():
            return True
        self.log_info("关闭详情未生效，走 Back_Home 重进兜底")
        return self._back_to_wanted()

    def _open_card_detail(self, index, slot):
        """点卡打开详情页。战斗后刚重进列表页时页面可能仍在过渡，单次点击
        等 3 秒会被当成「已封印/异常」跳过（21:20 实机：第 4 张是全页唯一未封卡被跳过）。
        标题正则含「自己击败/好友击败」：协作卡详情没有「悬赏目标」标题（21:42 实机）。
        未点开时先复核印章模板排除真封印，再补点一次；补点前复查标题防止详情只是
        开得慢（详情页上补点会误触「前往」列）。返回 True 表示详情页已打开。"""
        title = self.box_of_screen(0.48, 0.21, 0.79, 0.28)
        for attempt, wait in ((1, 3), (2, 4)):
            if attempt == 2:
                # 首次点击可能只是开得慢：复查到标题就不要再点卡
                if self.wait_ocr(match=self._DETAIL_TITLE_RE, box=title,
                                 raise_if_not_found=False, time_out=1.5):
                    self.log_info("详情页延迟打开，继续")
                    return True
                self.log_info("详情未打开且卡面无封印，补点一次")
            self.click_rect_random(self.CARD_ROWS[index])
            self.log_info(f"打开第 {index} 张悬赏卡" + ("（补点）" if attempt == 2 else ""))
            if self.wait_ocr(match=self._DETAIL_TITLE_RE, box=title,
                             raise_if_not_found=False, time_out=wait):
                return True
            # 复核印章：真封印卡点不开是预期，直接跳过；未封印才值得补点
            # 阈值 0.62：147 槽1「感谢好友」浮条遮挡印章下部时掩码分 0.719，未封印负样本槽内最高 0.166
            if self.find_one('Wanted_Sealed', threshold=0.62,
                             box=self.box_of_screen(slot[0], 0.28, slot[2], 0.73),
                             mask_function=self._sealed_stamp_mask):
                self.log_info(f"第 {index} 张已封印（点击后复核），跳过")
                return False
        self.log_warning("详情页始终未打开（页面过渡或响应异常），跳过该卡", screenshot=True)
        return False

    def wanted_battle(self):
        self.count = 1          # 打到第几张卡
        self.trigger_count = 1  # 战斗了几次
        scrolls = 0             # 已右翻次数（列表横滑不止 4 张卡，91/92 实机）

        while True:
            # 本屏 4 张处理完：右缘有 » 箭头（Wanted_Page_Next，
            # (0.903-0.947, 0.489-0.543)，只在还有更多卡时出现，末屏消失）就点击
            # 右翻继续扫新屏——已打过的卡翻回来会变已封印被预判快进跳过；
            # 没箭头或翻页次数到顶（防滚死）才收尾
            if self.count > 4:
                if scrolls >= 8 or not self.find_one('Wanted_Page_Next', threshold=0.7,
                                                     box=self.box_of_screen(0.88, 0.44, 0.99, 0.62)):
                    break
                scrolls += 1
                self.log_info("本屏处理完，右翻查看更多悬赏卡")
                self.click_rect_random((0.908, 0.492, 0.945, 0.545), after_sleep=1.2)
                self.count = 1

            # 进度已满的卡先领奖励（领取后会变成已封印，不会再占点击）
            self._claim_ready()

            # 已封印卡点不开详情：先用 Wanted_Sealed 印章模板（灰白卡面实测裁整框，
            # 归一化高 0.341；常规已封印 0.915-1.000，147 槽1 带「感谢好友」遮挡 0.719，
            # 槽内未封印负样本最高 0.166，故阈值取 0.62 兼顾协作已封印遮挡态）
            # 在卡位上预判，命中直接跳过，不再白点一次等 3 秒超时；搜索框高度必须
            # ≥ 模板高（FeatureSet 对模板大于搜索区会静默返回空——首次上线即踩此坑）。
            slot = self.CARD_ROWS[self.count]
            if self.find_one('Wanted_Sealed', threshold=0.62,
                             box=self.box_of_screen(slot[0], 0.28, slot[2], 0.73),
                             mask_function=self._sealed_stamp_mask):
                self.log_info(f"第 {self.count} 张已封印，跳过")
                self.count += 1
                continue

            # 未解锁神秘妖怪列表级预判（描述=线索 + 进度 0/N 双条件，进度 0 时详情
            # 必无地点/推荐行）：命中直接跳过不点进；进度≥1 可能带推荐照常点进
            if self._locked_mystery_precheck(slot):
                self.log_info(f"第 {self.count} 张未解锁神秘妖怪（线索+进度0 列表预判），跳过")
                self.count += 1
                continue

            # 协作闸口放在封印预判之后：已封印的卡不可能是待打协作，省一次扫描
            if self._coop_card_intercept(self.count):
                self.count += 1
                continue

            if not self._open_card_detail(self.count, slot):
                self.count += 1
                continue

            rows, conclusive, locked_mystery = self._parse_clue_rows()
            if not conclusive:
                # 扫描不可判定（详情页未渲染完/窗口被遮挡抓帧异常——实机 19:20 案例）：
                # 隔 1.5 秒宽区补扫一次，解析出行继续，仍读不到按无线索跳过并取证
                self.sleep(1.5)
                texts = self.ocr(box=self.box_of_screen(0.46, 0.34, 0.93, 0.82),
                                 threshold=0.05) or []
                rows = self._cluster_clue_rows(texts)
                conclusive = any(self._CLUE_TYPE_RE.search(b.name) for b in texts)
                locked_mystery = locked_mystery or any(
                    self._LOCKED_MYSTERY_RE.search(b.name) for b in texts)
            shard_rows = [r for r in rows if r['type'] == '式神碎片']
            secret_rows = [r for r in rows if r['type'] == '秘闻' and r['recommended']
                           and r['qty'] > 0 and r['name']]
            if not shard_rows and not secret_rows:
                if locked_mystery:
                    self.log_info("未解锁的神秘妖怪（击败1次后才显示发现地点，出不了可前往的"
                                  "推荐），关闭详情跳过")
                elif conclusive:
                    stale = [r for r in rows if r['type'] == '秘闻' and r['recommended']
                             and (not r['name'] or r['qty'] <= 0)]
                    note = f"（另有 {len(stale)} 行推荐秘闻因数量/名称未读出被跳过）" if stale else ""
                    self.log_info("线索里没有「式神碎片」或带推荐的秘闻行（勾协/探索/妖气/无推荐不自动）"
                                  f"{note}，关闭详情跳过", screenshot=True)
                else:
                    self.log_warning("线索区始终未读出任何类型标签（页面异常），按无线索跳过",
                                     screenshot=True)
                if not self._close_detail_or_back():
                    return False
                self.count += 1
                continue

            if not shard_rows:
                # 神秘妖怪类卡：只认带推荐角标的秘闻行，数量最大者场次最少（同数量取靠上行）
                pick = max(secret_rows, key=lambda r: (r['qty'], -r['y']))
                res = self._secret_recommended_battle(pick)
                if res is False:
                    return False
                if res == 'stamina':
                    # 体力门禁已关弹窗并退出副本页回列表：收工，剩余卡下轮再打
                    break
                self.count += 1
                continue

            row = max(shard_rows, key=lambda r: r['confidence'])['y']

            # 点该行「前往」：OCR 定位按钮本体点其中心（按钮 x 0.826-0.901、行中心
            # 与常量偏差 ~0.01，固定矩形随机点约两成概率落到按钮外/「推荐」标签上点空）；
            # 以章节页「式神碎片」入口出现为点击生效判据，未进则重新定位再点，最多 3 次
            entry = None
            for _try in range(3):
                go = self.wait_ocr(match=re.compile('^前往$'),
                                   box=self.box_of_screen(0.78, row - 0.05, 0.96, row + 0.05),
                                   raise_if_not_found=False, time_out=3)
                if not go:
                    break
                self.click_box(go[0], after_sleep=1)
                self.log_info("点击「前往」进碎片副本")
                entry = self.wait_ocr(match=re.compile('式神碎片'),
                                      box=self.box_of_screen(0.01, 0.58, 0.17, 0.67),
                                      raise_if_not_found=False, time_out=6)
                if entry:
                    break
                self.log_info("点了「前往」但未进入章节页，重试")
            if not entry:
                self.log_warning("前往碎片副本失败（点「前往」无响应），跳过该卡")
                self.close_target_page()
                self.count += 1
                continue
            self.click_box(entry[0], after_sleep=1)

            if not self.wait_ocr(match=re.compile('挑战'),
                                 box=self.box_of_screen(0.83, 0.79, 0.94, 0.90),
                                 raise_if_not_found=False, time_out=5):
                self.log_warning("碎片副本页未出现「挑战」，跳过该卡")
                self._back_to_wanted()
                self.count += 1
                continue
            if self._stamina_recent():
                # 碎片副本耗体力：门禁已关购买弹窗，收工（已打卡数保留，剩余卡下轮再打）
                self._stamina_quit("悬赏碎片副本")
                self._back_to_wanted()
                break
            self.sleep(1)
            team_name = self._preset_swap_team()
            if team_name:
                # 碎片副本页底部「队伍预设」面板换队出战（同时替换御魂和队伍）；
                # 失败按失败收尾，绝不按当前阵容硬打（未开开关/未填名=不换队直接打）
                group_name = str(self.config.get("Group Name") or "").strip()
                if not self.switch_team_by_page_preset(team_name, group_name=group_name):
                    self.log_warning("碎片副本页「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                    return False
            # 后续轮次重新上锁，避免停在准备界面等人工开战（83 号：阵容锁 (0.838,0.696,0.914,0.759)）
            self.Lock_team((0.82, 0.66, 0.96, 0.8))
            self.sleep(1)
            self.click_rect_random((0.83, 0.80, 0.93, 0.89))  # 挑战

            if self.trigger_count == 1:
                self.log_info("检测是否为自动")
                self.change_auto()
            else:
                self.click_green()
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self.trigger_count += 1
            self.count += 1
            # 打完必回列表（翻页后 slot 编号与屏位置解耦，下一屏还要靠封印预判快进）
            if not self._back_to_wanted():
                return False

        # 全部处理完，收尾再领一轮奖励
        self._claim_ready()
        self.Back_Home()
        return True







