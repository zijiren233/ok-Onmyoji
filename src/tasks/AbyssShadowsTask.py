import re
import time

import cv2
import numpy as np

from src.tasks.BaseBattleTask import BaseBattleTask

_TITLE_RE = re.compile('暗域')
_SELECT_TITLE_RE = re.compile('^狭间暗域$')
_SELECT_RE = re.compile('狭间暗域')
_REPORT_BTN_RE = re.compile('^战报$')
_OK_RE = re.compile('^确定$')
_ASSEMBLY_RE = re.compile('集结中')
_FINISH_RE = re.compile('挑战结束')
_REPORT_ANCHOR_RE = re.compile('怪物分布')
_TYPE_TAG_RE = re.compile('精英|副将|首领')
_GO_RE = re.compile('^前往$|^挑战$')
_REWARD_LEFT_RE = re.compile(r'奖励剩余(\d+)/(\d+)')
_SETTLE_RE = re.compile('本次伤害|刷新最高成绩')
_NO_REWARD_RE = re.compile('无法获得奖励')
_GOTO_RE = re.compile('是否前往.+挑战该怪物')
_SCORE_NUM_RE = re.compile(r'^\d{1,12}$')
_BATTLE_BAR_RE = re.compile(r'\d{14,}|\d{4,}\s*/\s*\d{6,}')   # 战斗 HUD 顶栏 boss 血条「59532328/67200000」
# （仅作「在战斗中」的识别锚：它只是 boss 自身血量，成绩另含小怪伤害，不代表可打伤害上限；
#  SCENE 框裁剪 OCR 约 2/3 帧把斜杠读成 7 得 16-17 位数字串，两种形态都认）
_HP_PCT_RE = re.compile(r'(\d{1,3}\.\d{1,2})\s*%')     # 怪物页血量百分比「100.00%」（必须带小数点：
# 宽松写法会误吃上方提示行「同名怪物血量减少50%」)
_BAR_SPLIT_RE = re.compile(r'(\d{1,9})\s*[/|lI]\s*(\d{7,9})')    # 战斗顶栏主怪血条「当前/上限」
_BAR_FUSED_RE = re.compile(r'\d{13,}')              # 斜杠被 OCR 读成 7 后粘成的长数字串

# 战报左列条目的「区域已打完」两态（模板 Abyss_Red_Egg / Abyss_Region_Sealed）→ 日志用中文
_REGION_DONE_ZH = {'egg': '红蛋，奖励未领', 'sealed': '已封印，奖励已领'}

# 主怪血量（万）：精英 易 1108.8 / 普 2217.6 / 难 3360（攻略口径），副将 ×2、首领 ×4
# （极基础 13440/26880 同比）；极 = 难 ×2 × 倍率（倍率随通关用时每次约 ±0.2、不低于 1）
_HP_WAN = (1108.8, 2217.6, 3360.0)                  # 精英：易 / 普 / 难
_HP_RATIO = {'elite': 1.0, 'general': 2.0, 'boss': 4.0}


def _hp_base(card_type):
    """该类型主怪在「难」（档位表口径难度）下的血量。"""
    return int(round(_HP_WAN[2] * _HP_RATIO[card_type] * 10000))


def _bar_max_hp(texts, card_type):
    """战斗顶栏主怪血条读数 → 主怪最大血量；不是血条、或对不上该类型任何已知血量时
    返回 None。带斜杠的「当前/上限」直接取上限；裁剪 OCR 会把斜杠读成 7 粘成一长串
    数字（真实帧形态），这时按已知血量的数字串做后缀匹配（上限恒定、位于串尾）。
    已知血量 = 易/普/难三档，外加不低于难 2 倍的任意值（极 = 难 ×2 × 倍率，不封顶）。"""
    base = _hp_base(card_type)
    fixed = [int(round(base * s)) for s in (0.33, 0.66, 1.0)]
    known = fixed + [int(round(base * 2 * k / 5)) for k in range(5, 26)]
    texts = [str(t).replace(',', '') for t in texts]
    for t in texts:
        m = _BAR_SPLIT_RE.search(t)
        if m:
            hp = int(m.group(2))
            ok = hp >= base * 1.95 or any(abs(hp - k) <= k * 0.015 for k in fixed)
            return hp if ok else None
    for t in texts:
        m = _BAR_FUSED_RE.search(t)
        if not m:
            continue
        digits = m.group()
        hit = {k for k in known if digits.endswith(str(k)) and len(digits) >= len(str(k)) + 5}
        if len(hit) == 1:
            return hit.pop()
    return None


def _tier_lines(bounds, mul=1):
    """设置页行描述用的档位线清单：'1档 1/2档 874/3档 3496…'（数据同 TIER_DAMAGE，mul=难度倍率；
    1 档下界恒为 1 万）。"""
    return '/'.join(f'{i}档 {v if i == 1 else max(1, round(v * mul))}'
                    for i, v in enumerate(bounds, 1))


def _tier_tables(damage, rewards, type_zh, extreme, defaults):
    """「流程」页签的奖励档位表：与调度用的档位数据、默认档位同源（改常量这里跟着变）。
    伤害列给「难」（档位表原值）与「极」（×2、按血量倍率 1 计）两档口径，闭开区间。标题、
    「极」列表头与备注开头都点明原表是「难」口径、极列是换算值——拿原表数字直接打「极」
    会差一倍。"""
    def span(bounds, i, mul):
        ends = [max(1, round(v * mul)) for v in bounds[i:i + 2]]
        if i == 0:
            ends[0] = 1                               # 1 档下界恒为 1 万=有伤害即算
        return '–'.join(str(v) for v in ends) + ('' if len(ends) == 2 else ' 以上')

    rows = []
    for key, zh in type_zh.items():
        bounds = damage[key]
        rows.append([zh])
        for i, (gold, soul, draws) in enumerate(rewards[key]):
            rows.append([f'{i + 1}档', span(bounds, i, 1), span(bounds, i, extreme),
                         str(gold), str(soul), str(draws)])
    # 默认档位那一句由数据生成：'精英 2 档、副将 3 档、首领 3 档' + 各档的随机奖励次数
    tiers = {key: int(defaults[key][:-1]) for key in type_zh}
    target = '、'.join(f"{zh} {tiers[key]} 档" for key, zh in type_zh.items())
    counts = {key: rewards[key][tiers[key] - 1][2] for key in type_zh}
    how = (f'各拿 {next(iter(counts.values()))} 次随机奖励' if len(set(counts.values())) == 1 else
           '随机奖励 ' + '、'.join(f"{zh} {counts[key]} 次" for key, zh in type_zh.items()))
    return [{
        'title': '奖励档位表（「难」难度口径）：每只怪的累计伤害 ↔ 档位与奖励',
        'columns': ['档位', '伤害·难（万）', '伤害·极（按难×2 换算）', '金币', '御魂', '奖励随机次数'],
        'rows': rows,
        'note': '本表转写自一张「难」难度的玩家攻略图（非官方数据），「极」不能直接套用：极的档位线'
                '是表中的 2 倍，「伤害·极」一列即按此换算、不是原图的数据；极的主怪血量还带倍率'
                '（随通关用时每次增减约 0.2），档位线随之等比浮动，该列按倍率 1 计，任务开打后'
                '读战斗顶栏的主怪血量自动校准，读不到才按配置推算。「普」约为「难」的 2/3、'
                '「易」约 1/3，是按血量比例推算的近似值。是否随版本变动没有保证，最终以游戏内'
                '「奖励」页显示的档位为准。随机奖励次数按档位跳：精英 1 档 1 次、2 档到 4 档 2 次、'
                '5 档 3 次；副将 2 档内 1 次、3 档起 2 次、5 档起 3 次；首领最低就 2 次、4 档起 3 次。'
                f'默认目标{target}，{how}。各怪最高档的伤害线高于主怪总血量（按已知血量推算），'
                '要靠小怪伤害补。',
    }]


def _seal_binary(mat):
    """「已击败」红章搜索区预处理（Abyss_Sealed 模板同款烘焙口径）：红主导像素二值化
    + GaussianBlur(5,5)。模板与搜索区同为模糊二值图后 TM_CCOEFF_NORMED 跨卡面稳定
    （真图矩阵 24/24 定版：章卡 0.821-0.949 / 活卡 ≤0.352，阈值 0.7 双侧余量真实；
    半透明红章下画透色，原色模板+mask 的 CCOEFF 不可用）。"""
    b, g, r = mat[..., 0].astype(int), mat[..., 1].astype(int), mat[..., 2].astype(int)
    m = ((r > 110) & (r - g > 40) & (r - b > 40)).astype(np.uint8) * 255
    return cv2.cvtColor(cv2.GaussianBlur(m, (5, 5), 0), cv2.COLOR_GRAY2BGR)


def _hp_fill_ratio(mat, roi=(0.26, 0.71, 0.74, 0.79)):
    """怪物页血条红色填充占比（百分数 0-100），条上文字被特效/伤害数字遮挡致 OCR 失败时的
    兜底；定位不到血条返回 None。真实帧实测与条上文字读数一致（误差 ≤1px；五帧
    100.00×3/81.35%/11.50% ↔ 填充比 1.0000/0.8135/0.1149），非怪物页 15 帧恒定位不到。
    结构（1080p）：[金芯] [暗线] [内轨 x576..1358] [暗线] [金芯]，填充右缘为 1px 竖直突变；
    空轨 BGR≈(20,17,38)，金边 BGR≈(95,159,196)，填充色左右段色相略异（跨 0/180）。"""
    ih, iw = mat.shape[:2]
    x0, y0 = int(roi[0] * iw), int(roi[1] * ih)
    crop = mat[y0:int(roi[3] * ih), x0:int(roi[2] * iw)]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    reddish = (h <= 5) | (h >= 172)                       # 红色跨 0/180
    red = reddish & (s >= 170) & (v >= 120)               # 填充：S188-205 V152-200
    empty = reddish & (s >= 100) & (s <= 165) & (v <= 70)  # 空轨：S141 V38
    gold = (h >= 12) & (h <= 26) & (s >= 100) & (v >= 150)  # 金芯：H19 S131 V196
    track = red | empty
    # 中心行 = 金色横向跨度最大的那些行（容差内）的中位；最大跨度不足即没有血条
    ch, cw = crop.shape[:2]
    # ndarray.ptp 在 numpy 2.x 已移除：用 max-min 求金色横向跨度
    spans = np.array([(int(np.nonzero(gold[y])[0].max() - np.nonzero(gold[y])[0].min())
                      if gold[y].any() else -1) for y in range(ch)])
    mx = int(spans.max())
    if mx < 40 * iw / 1920.0:
        return None
    yc = int(np.median(np.nonzero(spans >= mx - max(2, mx * 0.005))[0]))
    # 中心 ±band 行逐行量内轨占比，取中位（band 按分辨率缩放）
    band = max(1, int(round(3 * ih / 1080.0)))
    run = max(20, int(20 * iw / 1920.0))
    ratios = []
    for y in range(yc - band, yc + band + 1):
        tr = np.nonzero(track[y])[0]
        if not len(tr):
            continue
        starts = [x for x in tr if track[y, x:x + run].sum() >= 15]   # 跳过装饰尖角零星像素
        if not starts:
            continue
        l0 = starts[0]
        left = [x for x in range(l0 - 1, -1, -1) if gold[y, x]]
        right = [x for x in range(l0 + 1, cw) if gold[y, x]]
        if not left or not right or right[0] - left[0] < 0.5 * mx:
            continue
        xl, xr = left[0], right[0]
        # 结构校验：内轨端点须为轨道色且其外 1px 为暗线；否则内缩一位再试
        ln = xl + 3 if track[y, xl + 3] and v[y, xl + 2] < 80 else xl + 2
        en = xr - 3 if track[y, xr - 3] and v[y, xr - 2] < 80 else xr - 2
        if not track[y, ln] or not track[y, en] or en <= ln:
            continue
        r = np.nonzero(red[y, ln:en + 1])[0]
        ratios.append((int(r.max()) + 1) / (en - ln + 1) if len(r) else 0.0)
    return float(np.median(ratios)) * 100 if ratios else None


class _AbyssLedger:
    """狭间暗域个人账本：纯数据容器，不碰框架（落盘/读盘由任务经基类按日状态文件单源完成，
    文件 <配置目录>/abyss_ledger.json，与寮突破失败名单同一套机制）。

    多开隔离：配置目录按实例分（configs / configs/instance_N，多开助手一实例一窗口），
    账本只认同日的那一份，隔日从空账本起步；运行中再以游戏侧怪物页「奖励剩余 N/M」
    校验名额，不符（同一个窗口换了号、当天第二场）即按游戏侧余量重建（见任务
    _note_reward_left）。记录粒度=每只怪（键 '区名#卡位'）：场次、逐场伤害（万）、最近
    血量、是否已计入奖励名额；slots 记各类型奖励名额 used/total。
    """

    VERSION = 1     # 存档结构版本：结构变更时递增，旧版存档按无效处理

    def __init__(self, data=None):
        self.data = data or {'version': self.VERSION, 'monsters': {}, 'slots': {},
                             'p1_done': False}

    # ---- 奖励名额 ----
    def rec(self, key, card_type):
        """取/建单怪记录。"""
        monsters = self.data['monsters']
        if key not in monsters:
            monsters[key] = {'type': card_type, 'fights': 0, 'dmg': [], 'hp': None,
                             'rw': False, 'stall': 0}
        return monsters[key]

    @property
    def monsters(self):
        return self.data['monsters']

    def slots(self, card_type):
        return self.data['slots'].setdefault(card_type, {})

    def used(self, card_type):
        return int(self.slots(card_type).get('used') or 0)

    def open_slots(self, card_type, quota):
        """该类型剩余奖励名额（游戏侧 M 与内置配额不一致时以游戏侧为准）。"""
        s = self.slots(card_type)
        return max(0, int(s.get('total') or quota) - self.used(card_type))

    def fought(self, key, card_type, damage, reward):
        """记一场：fights+1、伤害入账；reward=True 且该怪此前未计入名额 → 计入并 used+1。"""
        r = self.rec(key, card_type)
        r['fights'] += 1
        if damage:
            r['dmg'].append(int(damage))
        if reward and not r['rw']:
            r['rw'] = True
            self.slots(card_type)['used'] = self.used(card_type) + 1
            return True
        return False

    @staticmethod
    def total(rec):
        """该怪累计成绩（万）。"""
        return int(sum(rec.get('dmg') or []))

    def set_total(self, card_type, total):
        self.slots(card_type)['total'] = int(total)

    def close_type(self, card_type, quota):
        """游戏侧该类型名额已用完：used 置满（total 未被游戏侧覆盖时用内置配额）。"""
        s = self.slots(card_type)
        s['total'] = int(s.get('total') or quota)
        s['used'] = s['total']

    def identity_lost(self, card_type, used):
        """该类型账本与游戏侧对不上：丢弃其全部单怪记录（哪几只打过已不可信），
        名额按游戏侧已用数重建。"""
        self.data['monsters'] = {k: v for k, v in self.data['monsters'].items()
                                 if v.get('type') != card_type}
        self.data['slots'][card_type] = dict(self.slots(card_type), used=int(used))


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
寮内狭间暗域（周五~周日开放）：进阴阳寮 → 寮神社「狭间暗域」→ 四处暗域（神龙/孔雀/白藏主/
黑豹），按你选的成绩模式打满个人奖励名额——前 6 只精英、4 只副将、2 只首领有奖励，同一只
重复打成绩累计、只占一个名额。活动 3 分钟集结 + 30 分钟挑战，任务自动等集结结束、挑战期
结束前收工；奖励在活动结束后邮件自动发放，不用手动领。
## 怎么选（按你的情况）
- **不想琢磨**：全部保持默认即可——每只怪打到有 2 次随机奖励的档位就换下一只（精英 2 档、
  副将 3 档、首领 3 档），这三条线都只有主怪血量的一成上下，先把 12 个名额各拿一遍，余下时间
  帮打。
- **会长/副会长、活动还没开**：打开《开启暗域》并选好《挑战难度》，任务会代为开启；活动
  已由别人开好就不要开这项。
- **输出高、想多拿**：把三项目标档位调高，按「一场 3 分钟内能打到的线」来选，并留够 12 场
  进出战场的时间。精英 3 档、副将 4 档的线约为主怪血量的一半，随机奖励仍是 2 次，金币和
  御魂更多；想拿第 3 次随机奖励要精英 5 档、副将 5 档、首领 4 档，其中精英 5 档比主怪总
  血量还高（靠小怪伤害补）、副将 5 档近九成，一场基本要打满，一轮多半打不完、排在后面的
  名额会丢。《打满一轮后》选回打达标或回打达标后帮打。
- **输出一般**：默认的线不高，一般都够得着；仍打不到就改用《自定义成绩》，填一个一场
  够得着的伤害。成绩按怪累计，分几场打够也一样。
- **小寮、没人抢怪**：《成绩模式》选《限时打满》，每场打满 3 分钟最省心；《低血量延后》
  可以关掉。
- **低难度、寮里限伤、想精确控制**：《自定义成绩》，自己填每种怪的目标伤害。
- **只想帮寮把怪清完**：《打死为止》加《帮打》，同一只怪连打到击败。
## 成绩模式（每场打多久）
- **《奖励挡位》**（默认）：为每种怪选一个目标档位，战斗里成绩一到就提前退出、换下一只。
  适合大中寮抢伤害：把有限的时间花在更多怪身上。各档的伤害线与奖励见本页下方的
  「奖励档位表」。
- **《自定义成绩》**：同样是达标即退，只是目标改为自己填伤害（万）。适合低难度、寮里
  限伤、或想精确到具体数值的场合。
- **《限时打满》**：不看成绩，每场打满 3 分钟。适合小寮、僵尸寮——没人抢怪，打满就是最优。
- **《打死为止》**：同一只反复打到被击败才换下一只。适合想帮寮清场、封印暗域的人；个人
  档位不是它的目标。
## 打满一轮后（12 个名额都打过之后干什么）
- **《退出》**：直接收工。时间紧、或只想稳拿一轮奖励时用。
- **《回打达标》**：把已占名额但成绩没到目标的怪补到达标，离下一档最近的先补，达标即换。
  适合追求档位收益的大中寮。
- **《帮打》**：不看目标，把还活着的怪按连协顺序轮流打到活动结束。适合想帮寮快速清场、
  或剩余时间不想闲着的人。
- **《回打达标后帮打》**（默认）：先把奖励怪补到达标，再帮打。《限时打满》《打死为止》
  没有成绩目标，此时回打达标等同帮打。
## 挑怪与残血怪
- **《挑战顺序》**：同一区域里先打哪种怪。默认《首领→副将→精英》：首领名额最少、单档
  价值最高，大寮要抢先打。《精英→副将→首领》适合小寮或想快速清场：先击败低级怪，高级
  战斗里的同名小怪血量减半。
- **《低血量延后》**：怪物页血量低于这个百分比的怪先跳过，所有区域都没得打时再回头补。
  默认 30%，0=不启用。被别人打残的怪能打出的成绩少，所以先打血多的；但人多的寮里残血怪
  常在你回头前就被打死，阈值宜调低。
- **《低血量打法》**：轮到残血怪时怎么打，只在《奖励挡位》《自定义成绩》下、且
  《低血量延后》大于 0 时生效。默认《延后补打》：照常打到目标或时间到；《摸一下》：
  一出成绩就退、之后不再回打，用这只怪的档位换时间，适合输出低、时间不够的号。
- **《同怪连打上限》**：同一只怪整个活动最多打几场，默认 0=不限。防止一只怪总打不死、
  把时间全耗在它身上；帮打轮换同样受限（各成绩模式下都生效）。
## 档位与活动开启
- **《精英目标档位》《副将目标档位》《首领目标档位》**：每种怪打到第几档就换下一只，
  选《不打》则整个活动不碰这类怪。默认精英 2 档、副将 3 档、首领 3 档：各拿 2 次随机
  奖励，伤害线都只有主怪血量的一成上下，一轮很快打完。精英、副将取的是有 2 次随机奖励的
  最低一档；首领每档都有 2 次，取 3 档是因为这条线同样很低，而金币是 1 档的 5 倍。各档线
  见下方「奖励档位表」。
- **《精英目标成绩(万)》《副将目标成绩(万)》《首领目标成绩(万)》**：《自定义成绩》下
  每种怪的目标伤害，0=不碰这类怪。
- **《档位表难度》**：开打前按哪个难度推算档位线。档位表本身是《难》的口径，《极》是它
  的 2 倍、《普》约 2/3、《易》约 1/3；默认《跟随挑战难度》。活动由别人开启、或
  《挑战难度》与实际不符时在这里改。开打后任务会读战斗顶栏的主怪血量自动校准，这一项
  只影响开打前的估计。
- **《开启暗域》**：活动没开时由本任务点「开启」并确认，需要会长/副会长权限、消耗
  寮勋章，且当天不能再打道馆。没权限的成员保持关闭：检测到未开启就按完成结束。
- **《挑战难度》**：代开时选哪档（易/普/难/极，消耗 300/600/900/900 寮勋章）；只在由
  本任务开启时生效，已开启的活动改不了。
## 奖励档位表（来源与可信度）
- **档位表就在本页说明的下方**：每只怪的累计伤害对应哪个档位、给多少金币/御魂/几次随机
  奖励，一张表全列出；设置页的三个目标档位就是从这张表里选。
- **这张表是《难》难度的数据，《极》不能直接套用**：《极》的主怪血量和档位线都是《难》
  的 2 倍——实机《极》精英打出 6436 万、奖励页只记 4 档，按「伤害·难」一列本该是 5 档，
  按 2 倍换算正好是 4 档。表里「伤害·极」一列就是按 2 倍换算出来的，不是原图上的数字。
  《普》《易》的线按血量比例推算，没有实测。
- **它是一张玩家攻略图，不是官方数据**：各档伤害线与奖励逐格转写，是否随版本变动没有
  保证。拿不准时以游戏内「奖励」页显示的档位为准，也可以改用《自定义成绩》自己控制。
- **《极》难度的线会浮动**：《极》主怪血量=基础值×倍率，倍率随通关用时每次增减约 0.2
  （不低于 1），档位线跟着血量等比变。任务开打后读战斗顶栏的主怪血量换算，连续三次读数
  一致才采用；读不到就按配置推算（倍率按 1 计）。
- **随机奖励次数按档位跳**：精英 1 档 1 次、2 档到 4 档 2 次、5 档 3 次；副将 2 档内 1 次、
  3 档起 2 次、5 档起 3 次；首领最低就 2 次、4 档起 3 次。默认目标取的正是各怪拿到
  2 次的档位。
- **各怪最高档的伤害线高于主怪总血量**：精英 5 档、副将 6 档、首领 6 档都是——光把主怪
  打死不够，还要靠小怪伤害补（按已知血量推算，未经实测）；精英的 3 次随机奖励恰好在
  它的最高档上。
## 阵容
- **《预设换队》**：打之前在怪物页用「队伍预设」按《队伍名》换队并锁定阵容（同时替换
  御魂和队伍），换队失败即结束任务。当前阵容够用就不用开。出战后的「契灵已装配」确认
  弹窗自动确认。
- **《队伍分组名》**：可选。队伍预设放在别的分组时填上，任务会先切到该分组再找队。
## 账本、多开与收尾
- 进度（每只怪的场次/伤害/血量、各类型已占名额）记在**配置目录**下的 abyss_ledger.json，
  崩溃或停止后重启接着算，隔日自动失效。
- 多开时每个窗口（在「多开助手」里起的名字）各有一份配置目录和账本，一个账号固定用
  一个窗口即可。同一个窗口当天换号：账本会被「奖励剩余」校验并按实际余量重建，但
  逐怪成绩记的还是前一个号的，回打目标可能因此偏低。
- 运行中用怪物页的「奖励剩余」校验账本，对不上就按游戏侧余量重建并回头补打，不会超打
  或漏打名额（重复打同一只怪，「奖励剩余」不会减少）。
- 任务可重入：崩溃重启后已在狭间战斗内/场景中会被识别并续打。
- **活动收尾**：顶栏出现「挑战结束」即收工。任务亲历集结结束的，还会按 30 分钟挑战期
  推算截止，最后 45 秒不再开新场——挑战期在战斗中结束也照常结算，最后一场被打断属正常。
## 玩法要点（为什么这样选）
- **奖励=名额+档位**：档位看该怪的**累计伤害**，活动结束时没跨过档位线的进度不算数，
  所以高价值怪要一次打够。
- **怪物血量全寮共享**：别人也在打同一只怪，血量实时变动；怪被别人打死时你这一场会立即
  结算（成绩照算）。人多的寮要抢先打满血、高价值的怪。
- **成绩含小怪伤害、受剩余血量限制**：战斗顶栏只是首领血条，打小怪也算成绩；但怪死了
  战斗就结束，所以残血怪能拿到的成绩有限。
- **连协**：同暗域内击败精英/副将，高级战斗里的同名小怪血量减半。官方说明这不影响奖励
  结算，它是为了更快清场，不是先打精英抢伤害的理由。
- **一场上限 3 分钟**：每场都打满的话，30 分钟挑战期算上跑图换阵只有 8-9 场，覆盖不了
  12 个名额，所以任务分两阶段——先用够得着的目标把每只奖励怪打一轮（名额先全部拿到
  手），再按《打满一轮后》回打达标或帮打。
## 流程要点
- **战报快捷路**：全程走战报「怪物分布」点卡片直达怪物页。点「前往」不一定是切场景——
  同区远怪是走图过去后按钮变「挑战」需再点，跨区才弹确认框，就近怪直接显示「挑战」。
- **打完的区不进去**：战报左列的暗域条目变成红蛋（奖励未领）或「封」（已领），就表示
  该区已全部打完，任务直接跳过、不切进去。点红蛋只是领奖并把人挪去别的区域，并不会进入
  该区；奖励在活动结束后邮件自动发放，不用手动领。
- 「无法获得奖励」弹窗自动勾选「本次活动不再提醒」并确定继续。
- 怪物页「N人在挑战」、战报「×N人」（正在打这只怪的人数）不参与调度：重开一场更耗时，
  避开人流意义不大。"""

    FLOW_CHART = [
        ("start", "启动：日常-寮内-狭间暗域"),
        ("dec", "已在狭间战斗内/场景中（崩溃恢复）?", [
            ("是", [("step", "接管本场战斗收尾 → 载入今日账本，从所在区环形续算")]),
            ("否", [
                ("step", "回主页 → 进阴阳寮 → 寮神社排期卡「狭间暗域」"),
                ("dec", "选择页显示「开启」钮（活动未开启）?", [
                    ("是", [
                        ("dec", "配置「开启暗域」?", [
                            ("否", [("step", "按完成收工（活动未开启）")]),
                            ("是", [("step", "按「挑战难度」配置点难度弹层选档 → 点「开启」→ 确认弹窗点确定"),
                                    ("step", "等「开启」钮消失（=书册出现进度章，开启成功）→ 账本从空起步")]),
                        ]),
                    ]),
                    ("否", []),
                ]),
            ]),
        ]),
        ("step", "进所在暗域 → 集结期等「集结中」消失（顶栏「挑战结束」=活动已结束直接收工）"),
        ("note", "此后每次切区落地、每场战后都复查顶栏「挑战结束」；任务亲历集结结束的，"
                 "另按 30 分钟挑战期推算截止，最后 45 秒不再开新场"),
        ("loop", "阶段一：每只奖励怪先打一轮（逐区环形推进）", [
            ("loop", "本区还有未占名额的奖励怪?", [
                ("step", "按「挑战顺序」挑怪 → 点卡片开怪物页（打不开=已击败跳过）"),
                ("step", "读怪物页「奖励剩余 N/M」校验账本、「血量%」（低于「低血量延后」阈值先关页跳过）"),
                ("dec", "开启「预设换队」?", [
                    ("是", [("step", "「队伍预设」面板按「队伍名」出战（契灵确认弹窗自动确定）→ 锁阵容", "失败直接结束任务")]),
                    ("否", []),
                ]),
                ("step", "点「前往/挑战」（前往=同区走图后按钮变「挑战」再点，跨区弹窗照常确定；"
                         "零奖励弹窗勾「本次活动不再提醒」后确定）→ 战斗"),
                ("dec", "成绩模式?", [
                    ("奖励挡位/自定义成绩", [("step", "奖励挡位：先读顶栏主怪血条校准档位线（读不到按配置推算）→ "
                                              "「当前成绩」（游戏侧按怪累计）达到目标 → 左上退出+确认弹窗；"
                                              "否则等战斗倒计时结束（「低血量打法」=摸一下的残血怪一出成绩就退）")]),
                    ("限时打满", [("step", "不提前退，等战斗倒计时结束")]),
                    ("打死为止", [("step", "同怪连打到已击败或「同怪连打上限」")]),
                ]),
                ("step", "结算读「本次伤害」→ 点屏幕继续 → 记账本（占一个奖励名额）→ 回战报"),
            ]),
            ("step", "切下一区：先看战报左列条目，红蛋/「封」=该区已全部打完直接跳过；"
                     "其余点条目切区"),
            ("dec", "有因低血量延后的怪?", [
                ("是", [("step", "回头补扫一遍（不再延后）")]),
                ("否", []),
            ]),
        ]),
        ("step", "标记「一轮已打完」并存盘"),
        ("dec", "「打满一轮后」配置?", [
            ("退出", [("step", "收工")]),
            ("回打达标", [("loop", "还有成绩未到目标的奖励怪?", [
                ("step", "距下一档最近的先补 → 打一场 → 达标/击败/放弃即换下一只"),
            ])]),
            ("帮打", [("loop", "还有活着的怪且活动未结束?", [
                ("step", "按连协顺序（精英→副将→首领）轮流打一场，直到没有能打的怪"),
            ])]),
            ("回打达标后帮打", [("step", "先按「回打达标」补到达标"),
                                 ("step", "再按「帮打」轮流打到活动结束")]),
        ]),
        ("step", "回主页"),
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
    # 左列四条目的头像圆盘搜索框（1080p 金环外沿三帧量取相差 5px 内；相邻框以两盘间隙的
    # 中线为界正好相接——一个命中只属于一个区）。全区打完时圆盘变红蛋（奖励未领），领过
    # 变金色「封」字盘：两态都=该区已全部打完，切区前先读、读到即跳过（点红蛋只是领奖
    # 并把人挪去别的区域，并不进入该区）。蛋裁片取蛋身左侧避开右上「当前」签；封裁片取自
    # 被奖励弹窗压暗的帧——一律灰度匹配，整帧等比压暗不影响
    REGION_ICON_BOXES = {'神龙暗域': (0.075, 0.136, 0.182, 0.335),
                         '孔雀暗域': (0.069, 0.335, 0.181, 0.519),
                         '白藏主暗域': (0.078, 0.519, 0.183, 0.705),
                         '黑豹暗域': (0.079, 0.705, 0.184, 0.896)}
    REGION_DONE_TEMPLATES = ['Abyss_Red_Egg', 'Abyss_Region_Sealed']
    REGION_DONE_THRESHOLD = 0.7      # 灰度矩阵：正 ≥0.970/负 ≤0.377
    # 六卡（idx=卡位序 0-5；账本键 '区名#卡位' 从 1 计；搜索框供已击败章识别，click=卡片点击点；
    # 类型顺序=排程顺序 精英→副将→首领；切区走 SIDE_POINTS 固定点击，无需「当前」签识别）
    CARDS = [
        {'idx': 0, 'type': 'elite', 'box': (0.345, 0.585, 0.415, 0.688), 'click': (0.368, 0.635)},
        {'idx': 1, 'type': 'elite', 'box': (0.535, 0.585, 0.605, 0.688), 'click': (0.557, 0.635)},
        {'idx': 2, 'type': 'elite', 'box': (0.725, 0.585, 0.795, 0.688), 'click': (0.747, 0.635)},
        {'idx': 3, 'type': 'general', 'box': (0.403, 0.397, 0.478, 0.507), 'click': (0.432, 0.451)},
        {'idx': 4, 'type': 'general', 'box': (0.650, 0.397, 0.725, 0.507), 'click': (0.687, 0.451)},
        {'idx': 5, 'type': 'boss', 'box': (0.528, 0.202, 0.600, 0.325), 'click': (0.561, 0.262)},
    ]
    SEAL_THRESHOLD = 0.7                            # Abyss_Sealed 定版矩阵（正 ≥0.821/负 ≤0.352）

    # ---- 怪物页（实测）----
    TYPE_TAG_BOX = (0.29, 0.19, 0.37, 0.29)        # 精英/副将/首领竖签 @(0.330,0.242)（OCR 可读）
    GO_BOX = (0.84, 0.81, 0.97, 0.95)              # 菱形「前往」@(0.906,0.875)/「挑战」@(0.904,0.874)
    REWARD_LEFT_BOX = (0.80, 0.915, 0.96, 0.965)   # 「奖励剩余6/6」@(0.890,0.939)
    # 怪物页血量条上百分比「100.00%」@(0.502,0.750)（全寮共享血池剩余；真实帧 5/5：100.00×3/
    # 81.35%/11.50%，conf≥0.9999；框 y 必须罩 0.731-0.769 的字形，偏到 0.755 起会读不出）
    HP_BOX = (0.30, 0.722, 0.70, 0.778)
    PRESET_LABEL_BOX = (0.665, 0.91, 0.785, 0.985)  # 底部「队伍预设」标签（与右侧式神录相邻，
    # 宽框会把两标签读成一块导致点中点落进式神录——GateTask 同教训）
    PRESET_ENTRY_POINT = (0.722, 0.895)            # 「队伍预设」图标中心（标签只做可见性校验）
    PANEL_GROUP_BOX = (0.435, 0.30, 0.515, 0.80)   # 面板左分组列（默认分组@(0.474,0.335)…分组7@0.756）
    PANEL_NAME_BOX = (0.52, 0.28, 0.84, 0.76)      # 队伍卡片列（葛叶土@(0.596,0.322)…）
    PANEL_GO_BOX = (0.62, 0.73, 0.74, 0.83)        # 面板「出战」@(0.679,0.78)
    LOCK_BOX = (0.855, 0.690, 0.925, 0.775)        # 右缘「阵容」锁徽章（Challenge_Lock 双态复用：
    # 锁定态 0.982/未锁态 0.988，负样本 ≤0.45；复用 Lock_team 既有名单零新模板）
    # 弹窗页一律点右上红叉关闭（通用模板 Daily_New_Cancel 复用，零新模板）：左上返回箭头是
    # 外层地图页的组件（弹窗背景透明才透出来），点它关不掉弹窗页
    MONSTER_CLOSE_BOX = (0.74, 0.10, 0.85, 0.22)  # 怪物页红叉 @(0.796,0.158)（五帧 0.988-0.991）
    REPORT_CLOSE_BOX = (0.86, 0.10, 0.97, 0.22)   # 战报页红叉 @(0.914,0.158)（四帧 0.890-0.896）

    # ---- 战斗内/结算（实测）----
    SCORE_LABEL_BOX = (0.04, 0.11, 0.20, 0.16)     # 「当前成绩」标签 @(0.086,0.141)（战斗锚）
    SCORE_BOX = (0.04, 0.155, 0.30, 0.225)         # 成绩数字 @(0.162,0.186)
    # 顶栏主怪血条「59532328/67200000」@(0.5,0.044)：比 SCENE_TITLE_BOX 宽——真实三帧本框
    # 3/3 原样读出带斜杠的「当前/上限」（紧框 2/3 帧把斜杠读成 7 粘成长串，另帧也认）
    BOSS_HP_BOX = (0.25, 0.0, 0.75, 0.10)
    HP_VOTES = 3        # 血条连续同值读数达到此数才认（防单帧误读定错档位线）
    HP_POLLS = 4        # 最多等几拍：读不出即放弃校准，按配置推算的目标执行
    SETTLE_BOX = (0.25, 0.50, 0.55, 0.62)          # 结算「本次伤害」@(0.361,0.557)
    DAMAGE_BOX = (0.35, 0.60, 0.70, 0.72)          # 伤害数字 64363257 @(0.508,0.657)
    # 狭间胜利横幅为异版式（Battle_Success 模板实测 MISS 0.343），结算识别走上面 OCR 锚

    # ---- 弹窗（「确定」用基类通用 POPUP_OK_BOX @(0.588,0.608)；狭间无取消路径）----
    POPUP_TEXT_BOX = (0.30, 0.36, 0.72, 0.52)      # 弹窗正文（跨域前往/零奖励/开启确认）
    # 「本次活动不再提醒」勾选框：286 帧实测 59x60px 方块中心 (0.4355,0.5036)——
    # 旧点 (0.451,0.505) 恰压框右缘（框宽仅 0.031），点击抖动下命中率不足半，
    # 复审计几何复测更正
    NO_REMEMBER_POINT = (0.436, 0.504)
    # 「获得奖励」弹窗（点到红蛋条目/一键领取触发）判据与关闭走基类 dismiss_reward_scroll
    # 单源；动作区沿用本场景的底部空白（面板下方压暗区）——基类缺省的
    # 左上空白正压着底下战报左列的暗域条目，不往那儿点
    GAIN_TAP_RECT = (0.45, 0.88, 0.75, 0.97)

    # 个人奖励配额（官方口径：按「只」计；怪物页「奖励剩余 6/6、4/4、2/2」实测印证）
    QUOTA = {'elite': 6, 'general': 4, 'boss': 2}
    # 奖励档位表（攻略图逐格转写；伤害单位万）。口径=「难」难度，依据三处互证：实机「极」
    # 难度精英打出 6436 万、奖励页记 4 档（金币 8000）——按本表 5 档线 6116 万该是 5 档，
    # 「极」取本表 2 倍时 4 档线正是 6116 万；「极」基础主怪血量（精英 6720 万）=「难」
    # （3360 万）×2；顺位寮攻略给出的「极」参考线（精英 2 档 874 万、副将 3 档 1682 万、
    # 首领 3 档 2922 万）全是本表的 2 倍。其余难度按「档位线随主怪血量等比」推算（有实测
    # 的只有「极」=「难」×2 这一组，普/易是同法外推）——战斗内按实测血量校准见
    # _bar_max_hp / _hp_scale_watcher
    TIER_DAMAGE = {          # 各档伤害下界（升序）；1 档下界 1 万=有伤害即算
        'elite': (1, 437, 1748, 3058, 6116),
        'general': (1, 169, 841, 3361, 5880, 10921),
        'boss': (1, 290, 1461, 4381, 7301, 17521),
    }
    TIER_REWARDS = {         # 各档奖励：(金币, 御魂, 奖励随机次数)；随机次数列是合并格，按格线量测定准
        'elite': ((2000, 2, 1), (4000, 4, 2), (6000, 6, 2), (8000, 8, 2), (10000, 10, 3)),
        'general': ((2000, 2, 1), (3000, 2, 1), (6000, 4, 2), (9000, 6, 2), (12000, 8, 3),
                    (15000, 10, 3)),
        'boss': ((2000, 2, 2), (5000, 2, 2), (10000, 4, 2), (15000, 6, 3), (20000, 8, 3),
                 (25000, 10, 3)),
    }
    # 各难度档位线相对上表（=难）的倍率：极=2×血量倍率（这里按倍率 1）、普/易按血量比推算
    TIER_SCALE = {'极': 2.0, '难': 1.0, '普': 0.66, '易': 0.33}
    TYPE_ZH = {'elite': '精英', 'general': '副将', 'boss': '首领'}
    TIER_KEYS = {'elite': 'Elite Tier', 'general': 'General Tier', 'boss': 'Boss Tier'}
    SCORE_KEYS = {'elite': 'Elite Score', 'general': 'General Score', 'boss': 'Boss Score'}
    # 默认目标档位=各怪拿到 2 次随机奖励的档位，即顺位寮攻略给的「极」参考线（精英 874 万/副将
    # 1682 万/首领 2922 万）。三条线都只有主怪血量的一成上下，一般几十秒内到线，一轮先把
    # 12 个名额全部拿到手；精英/副将取的是有 2 次随机奖励的最低一档，首领每档都有 2 次、取
    # 3 档是因为线同样很低而金币是 1 档的 5 倍。3 次随机奖励的档里精英 5 档/副将 5 档的线是
    # 主怪血量的 0.9-1.8 倍，一场接近打满 3 分钟，光这两类 10 场就超过 30 分钟挑战期——排在
    # 后面的名额直接丢，不作默认（档位线是「难」口径、极要 2 倍成绩，按图上数字估会低判一倍）
    DEFAULT_TIERS = {'elite': '2档', 'general': '3档', 'boss': '3档'}
    # 「流程」页签的奖励档位表（与上面的档位数据、默认档位同源，见 _tier_tables）
    FLOW_TABLES = _tier_tables(TIER_DAMAGE, TIER_REWARDS, TYPE_ZH, TIER_SCALE['极'], DEFAULT_TIERS)
    # 「挑战顺序」可选项（类型优先级，同类型内按卡位先后）；首项为默认 首领→副将→精英——
    # 大寮抢伤害口径：首领名额少、单档价值高、血量厚；一场上限 3 分钟，30 分钟约 8-9 场
    # 打不满 12 个名额，高价值的先打。连协只削小怪血且「不影响最终奖励结算」，不是
    # 先打精英的理由；小寮/求快速清场可选精英→副将→首领
    TYPE_ORDERS = ['首领→副将→精英', '首领→精英→副将', '副将→首领→精英',
                   '副将→精英→首领', '精英→副将→首领', '精英→首领→副将']
    COOP_ORDER = ('elite', 'general', 'boss')         # 帮打固定连协顺序（先低级后高级）
    AFTER_ROUND_OPTIONS = ['退出', '回打达标', '帮打', '回打达标后帮打']
    LOW_HP_TACTICS = ['延后补打', '摸一下']            # 低血量怪最终怎么打（摸一下=出成绩即退）
    # 设置页行序（决策顺序）：开不开活动 → 每场怎么打（模式及其参数）→ 残血怪 → 先打哪种怪 →
    # 打满一轮后 → 阵容；子配置项紧跟各自的父项，其余键（通用调参项）按原序排最后
    CONFIG_ORDER = ("Open Enable", "Score Mode", "Low HP Skip", "Challenge Order", "After Round",
                    "Preset Enable")
    ASSEMBLY_WAIT = 240                             # 集结期兜底上限（官方 3 分钟 + 余量）
    STALL_GIVEUP = 3                                # 回打连续 N 场无有效伤害即放弃该怪
    # 官方挑战期 30 分钟。挑战期在战斗中结束也进同一结算页（成绩照算），所以不必给一场
    # 留整场的时间，只求来得及走完进场导航并打出伤害：剩余不足 FIGHT_RESERVE 不再开新场
    CHALLENGE_SECS = 30 * 60
    FIGHT_RESERVE = 45                              # 开新场所需剩余秒数（进场导航 10-30s + 首轮出手）
    ENDING_SLACK = 60                               # 收尾窗口=截止前 FIGHT_RESERVE+本值，其内进场失败按收工

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-狭间暗域"
        # 游戏侧「奖励剩余」读出 0 的类型本轮整类跳过（游戏权威，防空打无奖励怪）
        self._type_exhausted = set()
        # 个人账本（_hunt_loop 入口按需从磁盘载入当日的那一份）
        self._ledger = _AbyssLedger()
        self._ledger_fresh = False     # 本任务刚开启活动：账本从空起步
        self._reopen = False           # 名额被按游戏侧重建：回头补一轮
        self._finish = False           # 顶栏「挑战结束」
        self._deadline = None          # 挑战期截止时刻（亲历集结结束时设定；None=不设）
        self._tier_scale_live = None     # 战斗内按主怪血量校准出的档位线倍率（None=未校准）
        self._regions = list(self.BOOK_POINTS)
        self._fought_run = set()       # 本次运行已打过的怪（账本身份作废时仍可防止同一只重复占名额）
        self._skip_keys = set()        # 两连判死拉黑的卡
        self._dead_strikes = {}
        self._ghost_g = {}             # 名额重建时游戏侧已用数（识别「重建后空打」）
        self._ghost_miss = {}
        self.description = ("寮内狭间暗域（周五~周日）：按奖励档位/自定义成绩/限时/打死四种模式打满"
                            "个人奖励名额；各项怎么选见「流程」页签")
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
            "After Round": "回打达标后帮打",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_type.update({
            # 难度只在「由本任务开启」时有意义：随代开开关显隐（配置值保留，切换不丢）
            "Open Enable": {"sub_configs": {True: ["Difficulty"]}},
            "Difficulty": {"type": "drop_down", "options": ["易", "普", "难", "极"]},
            # 成绩模式按所选值显隐参数行：奖励挡位→三档位+连打上限+档位表难度+低血量打法、
            # 自定义成绩→三成绩+连打上限+低血量打法、打死为止→连打上限、限时打满→连打上限
            # （帮打轮换也受它约束）；低血量打法只在「达标即退」的两种模式下有意义。
            # 框架 sub_configs 原生机制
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
            "After Round": {"type": "drop_down", "options": list(self.AFTER_ROUND_OPTIONS)},
            "Challenge Order": {"type": "drop_down", "options": list(self.TYPE_ORDERS)},
            "Low HP Skip": {"min": 0, "max": 100},
            "Low HP Tactic": {"type": "drop_down", "options": list(self.LOW_HP_TACTICS)},
            # 档位下拉的档数跟随档位表数据（精英 5 档、副将/首领 6 档），不另抄一份
            **{key: {"type": "drop_down", "options": self._tier_options(t)}
               for t, key in self.TIER_KEYS.items()},
            # 队伍参数只随预设换队开关显示（空名=不换队的口径不变）
            "Preset Enable": {"sub_configs": {True: ["Team Name", "Group Name"]}},
        })
        # 行描述是设置页里常显的说明（标题下灰字）：每条讲清「作用 + 怎么选/适合谁」，控制在一到
        # 三行；完整背景、各档奖励与档位表的可信度见任务 README（「流程」页签）
        # 档位行给「极」的线（默认难度；极主怪血量带倍率，这里按 1 计，开打后自动校准）
        ext = self.TIER_SCALE['极']
        self.config_description.update({
            "Open Enable": "活动没开时由本任务代开：需要会长/副会长权限、消耗寮勋章，当天不能再打道馆。"
                           "没权限的成员保持关闭——检测到未开启就按完成结束",
            "Difficulty": "代开时选哪档难度（易/普/难/极，消耗 300/600/900/900 寮勋章）。只在由本任务开启时"
                          "生效；难度越高怪越硬、奖励档位线越高",
            "Score Mode": "每场打多久。奖励挡位：打到目标档位就退，大中寮抢伤害用；自定义成绩：目标改为自己"
                          "填伤害；限时打满：每场打满 3 分钟，小寮没人抢怪最省心；打死为止：反复打到怪死，"
                          "帮寮清场",
            "Elite Tier": f"精英打到第几档就换下一只。伤害线（万；极难度、血量倍率 1 时）："
                          f"{_tier_lines(self.TIER_DAMAGE['elite'], ext)}，「难」减半。"
                          "「不打」=不碰精英；奖励见「流程」页签",
            "General Tier": f"副将打到第几档。伤害线（万；极难度、血量倍率 1 时）："
                            f"{_tier_lines(self.TIER_DAMAGE['general'], ext)}，「难」减半。"
                            "「不打」=不碰副将",
            "Boss Tier": f"首领打到第几档。伤害线（万；极难度、血量倍率 1 时）："
                         f"{_tier_lines(self.TIER_DAMAGE['boss'], ext)}，「难」减半。"
                         "「不打」=不碰首领",
            "Elite Score": "自定义成绩：每只精英打到多少万伤害就换下一只；0=不碰精英",
            "General Score": "自定义成绩：每只副将的目标伤害（万）；0=不碰副将",
            "Boss Score": "自定义成绩：每只首领的目标伤害（万）；0=不碰首领",
            "Refight Cap": "同一只怪整个活动最多打几场，0=不限。防止一只怪总打不死、把时间全耗在它"
                           "身上（连打、回打与帮打轮换都受限）",
            "Tier Difficulty": "开打前按哪个难度推算档位线（档位表是「难」口径：极=2 倍、普约 2/3、"
                               "易约 1/3）。活动由别人开启或代开难度不符时在这里改；开打后任务按实战"
                               "主怪血量自动校准",
            "Low HP Tactic": "轮到残血怪时怎么打。延后补打：照常打到目标或时间到；摸一下：一出成绩就退、"
                             "之后不再回打，用档位换时间，适合输出低、时间不够的号（「低血量延后」为 0 "
                             "时本项无效）",
            "Low HP Skip": "怪物页血量低于这个百分比就先跳过，把名额留给血多的怪（残血怪能打出的伤害少），"
                           "所有区都没得打再回头补；0=不启用。人多的寮宜调低：残血怪常在你回头前就被打死",
            "Challenge Order": "同一区域里先打哪种怪。默认首领→副将→精英：首领名额最少、单档价值最高，"
                               "大寮要抢先打；小寮或想快速清场可改精英→副将→首领（先击败低级怪，高级"
                               "战斗里的同名小怪血量减半）",
            "After Round": "一轮打完后干什么。退出：直接收工；回打达标：没到目标的怪补到达标（要档位选它）；"
                           "帮打：不管目标、轮流打到活动结束（帮寮清场）；回打达标后帮打：先补再帮。"
                           "限时/打死模式下回打达标等同帮打",
            "Preset Enable": "打之前在怪物页用「队伍预设」换队并锁定阵容，换队失败即结束任务。当前阵容"
                             "够用就不用开",
            "Team Name": "要用的队伍预设名（游戏内「队伍预设」里的名字）；留空=不换队，按当前阵容打",
            "Group Name": "队伍预设所在的分组名；留空=不切分组，直接在当前分组里找",
        })
        # 单场战斗游戏侧限时 3 分钟，超时留证按失败记账；多人玩法永不伪装人类。
        # 下限 210：战斗看护 deadline=BattleTime+30，低于单场 180s 会提前判超时误报失败
        self.default_config["BattleTime"] = 240
        self.config_type["BattleTime"] = {"min": 210, "max": 300}
        self.config_description["BattleTime"] = (
            "单场战斗等待上限（秒）；游戏单场倒计时 3 分钟，正常无需调整")
        self._drop_config_keys("AttackNumber", "Time Limit",
                               "Humanize Enable", "Humanize Min", "Humanize Max")
        # 设置页行序跟随 default_config 键序（新旧配置文件加载时都按它重排）：本任务的决策项
        # 按决策顺序排在前，继承来的通用调参项（战斗耗时/绿标/翻页/留证）原序排在最后
        rank = {key: i for i, key in enumerate(self.CONFIG_ORDER)}
        ordered = sorted(self.default_config.items(), key=lambda kv: rank.get(kv[0], len(rank)))
        self.default_config.clear()
        self.default_config.update(ordered)

    # ---- 成绩目标解析 ----
    @classmethod
    def _tier_options(cls, card_type):
        """档位下拉选项：不打 + 各档（档数跟随档位表数据，不另抄一份）。"""
        return ['不打'] + [f'{i}档' for i in range(1, len(cls.TIER_DAMAGE[card_type]) + 1)]

    def _tier_scale(self):
        """奖励档位下界相对档位表（「难」难度口径）的倍率：战斗内读到主怪血量后用实测
        （见 _hp_scale_watcher——极难度的线随血量倍率浮动、活动由他人开启时难度未知，
        配置只是开打前的估计）；此前按「档位表难度」配置推算（跟随=用「挑战难度」），
        未知难度按极保守处理（线偏高=最多少退，不会提前退）。"""
        if self._tier_scale_live is not None:
            return self._tier_scale_live
        diff = str(self.config.get("Tier Difficulty") or "跟随挑战难度")
        if diff == "跟随挑战难度":
            diff = str(self.config.get("Difficulty") or "极")
        return self.TIER_SCALE.get(diff, self.TIER_SCALE['极'])

    def _scale_label(self, scale):
        """档位线倍率 → 口径名：易/普/难，或「极·血量倍率 A」。"""
        for name in ('易', '普', '难'):
            if abs(scale - self.TIER_SCALE[name]) < 0.01:
                return name
        return f'极·血量倍率 {scale / 2:g}'

    def _note_tier_scale(self, scale, why):
        """记下实测档位线倍率（本次运行沿用）并留日志；与配置推算不一致时点明改按实测。"""
        guess = self._tier_scale()
        self._tier_scale_live = scale
        label = self._scale_label(scale)
        if abs(scale - guess) > 0.01:
            self.log_info(f"{why}：档位线按「{label}」换算（倍率 {scale:g}；配置推算为 "
                          f"{guess:g}，改按实测）")
        else:
            self.log_info(f"{why}：档位线倍率 {scale:g}（{label}），与配置推算一致")

    def _hp_scale_watcher(self, card_type, tier):
        """战斗内档位线校准（仅奖励挡位模式、且本场有目标档位时）：每拍读一次顶栏主怪
        血条，连续 HP_VOTES 拍同值才认，对出倍率后本次运行全程沿用；HP_POLLS 拍内读不出
        就放弃，目标维持配置推算。返回每拍调用的 (目标) → (目标, 是否放行)：校准完成/
        放弃前不放行「成绩达标退出」——默认目标可能偏低，极难度线上浮时照它退会差一档。
        已校准、或本场没有目标档位（摸一下/帮打/崩溃恢复接管场——怪物类型未必可知）返回 None。"""
        if not tier or self._tier_scale_live is not None:
            return None
        votes = {}
        polls = 0

        def watch(target):
            nonlocal polls
            if self._tier_scale_live is not None or polls >= self.HP_POLLS:
                return target, True
            polls += 1
            hp = _bar_max_hp([b.name for b in (
                self.ocr(box=self.box_of_screen(*self.BOSS_HP_BOX)) or [])], card_type)
            if hp is None:
                return target, polls >= self.HP_POLLS
            votes[hp] = votes.get(hp, 0) + 1
            if votes[hp] < self.HP_VOTES:
                return target, polls >= self.HP_POLLS
            self._note_tier_scale(hp / _hp_base(card_type), f"主怪血量 {hp / 10000:g} 万")
            return self._tier_bounds(card_type)[tier - 1], True
        return watch

    def _tier_bounds(self, card_type):
        """该类型各档伤害下界（万，升序，已按档位表难度缩放；1 档下界恒为 1 万=有伤害即算，
        不随倍率放大）。"""
        scale = self._tier_scale()
        return [1] + [max(1, round(v * scale)) for v in self.TIER_DAMAGE[card_type][1:]]

    def _tier_target(self, card_type):
        """该类型单怪目标伤害（万）：挡位模式查档位下界，自定义模式读成绩配置；
        不打返回 0（限时/打死模式返回 None=不限）。"""
        mode = self.config.get("Score Mode")
        if mode == "限时打满" or mode == "打死为止":
            return None
        if mode == "自定义成绩":
            return self._int_config(self.SCORE_KEYS[card_type])
        n = self._tier_index(card_type)
        if not n:
            tier = str(self.config.get(self.TIER_KEYS[card_type]) or '不打')
            if tier != '不打':
                self.log_warning(f"档位配置 {self.TIER_KEYS[card_type]}={tier!r} 无法识别，按不打处理")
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
        """这一场的成绩目标 (目标, 目标档序)：不做提前退出的场 (None, None)；摸一下=最低一档
        1 万 (1, None)；奖励挡位 (目标档下界, 档序——战斗内按实测血量校准时按档序重算)；
        自定义成绩 (配置值, None)。"""
        if not early_exit:
            return None, None
        if tap:
            return 1, None
        n = self._tier_index(card_type) if self.config.get("Score Mode") == "奖励挡位" else 0
        target = self._tier_bounds(card_type)[n - 1] if n else self._tier_target(card_type)
        return target, (n or None)

    # ---- 入口导航 ----
    def abyss_select_page(self):
        """进阴阳寮 → 神社排期卡「狭间暗域」→ 选择页。入口编排走 HomeNavMixin
        enter_lodge_schedule_card 单源（与阴界之门共用）；排期卡排在板底部，首屏未露出时
        上滑一屏再找；目标页由 _to_select_page 复核标题（click_entry_confirm：点击被吞
        补点一次）。"""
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
    def enter_region(self, region, first=False):
        """进指定暗域场景并复核标题；first=True 时从选择页点书册进入。
        场景切换/进入走 click_entry_confirm 单源（转场含自动跑图，确认窗 6s）。
        返回 'done'=切区点到的其实是红蛋/「封」条目（状态漏判）：该区已打完，调用方跳过。"""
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
        """战报左列暗域条目切区（场景自动跳转）。走 click_entry_confirm 单源（跨区跑图
        数秒，确认窗 8s）。正常调度不会点到红蛋/「封」条目（_pass_regions 先读状态跳过）；
        万一漏判点到——红蛋只会弹「获得奖励」并把人挪去别的区域、并不进入该区——没到且
        复查条目已是红蛋/「封」即按「该区已打完」返回 'done'，不把漏判升级成任务失败。"""
        self.log_info(f"战报切区 → {region}")
        if not self._open_report():
            return False
        point = self.SIDE_POINTS.get(region)
        ok = self.click_entry_confirm(
            click=lambda: self.click_relative(*point, after_sleep=0.6),
            entered=lambda: bool(self.ocr(match=re.compile(f'^{region}$'),
                                          box=self.box_of_screen(*self.SCENE_TITLE_BOX))),
            window=8.0)
        if ok:
            return True
        self._dismiss_gain_popup()
        if self._open_report() and self.region_state(region):
            self.log_warning(f"{region} 的红蛋/「封」漏判，切区没进入：该区已全部打完，跳过",
                             screenshot=True)
            return 'done'
        self.log_warning(f"切区没到 {region}", screenshot=True)
        return False

    def _dismiss_gain_popup(self):
        """「获得奖励」弹窗（点到红蛋条目触发的暗域奖励等）在场则点掉——判据与「点到标题
        消失为止」走基类 dismiss_reward_scroll 单源，动作区用本场景的底部空白。单帧探测，
        返回弹窗是否在场。"""
        shown = self.dismiss_reward_scroll(tap_rect=self.GAIN_TAP_RECT, what="暗域获得奖励弹窗")
        if shown:
            self.log_info("「获得奖励」弹窗（暗域奖励），点掉")
        return shown

    def wait_assembly(self):
        """集结期等待：「集结中 mm:ss」在顶栏即等待；「挑战结束」出现返回 'finish'
        （活动已结束）；连续两拍不见「集结中」才返回 'ready'（单帧漏读不致提前开打、
        把活动截止算早）；超时按 'ready' 放行（fail-open）。"""
        deadline = time.time() + self.ASSEMBLY_WAIT
        texts = ''
        clear = 0
        while time.time() < deadline and self.enabled:
            status = self.ocr(box=self.box_of_screen(*self.STATUS_BOX))
            texts = ' '.join(b.name for b in (status or []))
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
        """点右缘「战报」→ 战报页（「怪物分布」锚复核）。已在战报页则一次 OCR 直通；入口
        点击走 click_entry_confirm 单源：确认窗内轮询锚点，点击被吞自动补点一次。"""
        if self.click_entry_confirm(
                click=lambda: self.wait_click_ocr(match=_REPORT_BTN_RE,
                                                  box=self.box_of_screen(*self.BTN_REPORT_BOX),
                                                  raise_if_not_found=False, time_out=3, after_sleep=1),
                entered=lambda: bool(self.ocr(match=_REPORT_ANCHOR_RE,
                                              box=self.box_of_screen(*self.REPORT_ANCHOR_BOX))),
                window=4.0):
            return True
        self.log_warning("战报页打不开（点「战报」后没看到怪物分布）", screenshot=True)
        return False

    def region_state(self, region):
        """战报左列条目的区域状态（须在战报页调用）：'egg'=红蛋（全区击败、奖励未领）、
        'sealed'=「封」（已领）——两者都表示该区已全部打完；None=未打完或识别不出
        （fail-open：照常进区排卡，六卡全是已击败章即空手而归）。"""
        box = self.REGION_ICON_BOXES.get(region)
        if not box:
            return None
        hit = self.find_one(self.REGION_DONE_TEMPLATES, box=self.box_of_screen(*box),
                            use_gray_scale=True, threshold=self.REGION_DONE_THRESHOLD)
        if not hit:
            return None
        return 'sealed' if hit.name == 'Abyss_Region_Sealed' else 'egg'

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
        """关怪物页：点右上红叉。左上返回箭头是外层地图页的组件（弹窗背景透明才看得见），
        点它关不掉怪物页。以类型签消失为关闭判据；返回是否已关（本来就没开着也算）。"""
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

    def fight_card(self, card, key, defer_hp=False, early_exit=True):
        """对一张活卡执行完整战斗（点卡 → 怪物页 → 换队/锁 → 挑战 → 战斗 → 结算）。

        key=账本键 '区名#卡位'（也是日志标签）。返回 (status, value)：status ∈
        {'ok', 'dead', 'failed', 'deferred'}；ok 时 value=本场伤害（万，读不到 None）；
        deferred（defer_hp=True 且怪物页血量低于「低血量延后阈值」，已关页未打）时
        value=血量百分比。点卡未开页先点掉可能压场的「获得奖励」弹窗再补点一次，
        仍开不了才判死（防点击被吞/被弹窗遮蔽误判）。early_exit=False 战斗内不做
        成绩达标提前退出（帮打）。点卡前先确保战报开着：怪物页叠在哪一层看来源——从战报
        点卡弹出时叠在战报上（关闭回战报），点过「前往」后游戏切到对应地图并自动走过去、
        此时叠在地图上（关闭回地图）；再加上战斗结算回地图，任务不断言上一步停在哪一层，
        点卡位前一律先打开战报（已在则一次 OCR 直通），否则直接点卡位会点空、把活卡误判死。"""
        if not self._open_report():
            return 'failed', None
        opened = False
        for attempt in range(2):
            self.click_relative(*card['click'], after_sleep=1.2)
            if self.wait_ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX),
                             raise_if_not_found=False, time_out=3):
                opened = True
                break
            if attempt == 0:
                self.log_info(f"卡片 {key} 点击未开怪物页，清弹窗后补点一次")
                self._dismiss_gain_popup()
        if not opened:
            self.log_warning(f"卡片 {key} 两次点击未开出怪物页（类型签未读到）→ 视为已击败跳过",
                             screenshot=True)
            self.snapshot(f"判死-{key}")
            self._close_monster_page()
            return 'dead', None
        tag = self.ocr(match=_TYPE_TAG_RE, box=self.box_of_screen(*self.TYPE_TAG_BOX))
        reward = self._read_reward_left()
        hp = self._read_hp()
        rec = self._ledger.rec(key, card['type'])
        if hp is not None:
            rec['hp'] = hp
        if reward:
            self._note_reward_left(card['type'], reward)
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
        """怪物页血量百分比（0-100）：条上文字「100.00%」OCR 为主；读不到再量血条红色填充
        占比兜底（文字被特效遮挡时不致让「低血量延后」静默失效）。都没有返回 None（按不低处理）。"""
        for b in self.ocr(box=self.box_of_screen(*self.HP_BOX)):
            m = _HP_PCT_RE.search(b.name)
            if m:
                try:
                    return float(m.group(1))
                except ValueError:
                    continue
        try:
            return _hp_fill_ratio(self.frame)
        except Exception:
            return None

    def _note_reward_left(self, card_type, reward):
        """用怪物页「奖励剩余 N/M」校验账本名额：N=0 该类型名额用完；与账本对不上
        （同实例换了号/当天第二场/账本损坏）→ 该类型单怪记录作废、名额按游戏侧已用数
        重建并回头补一轮；重建后游戏侧已用数没动说明刚才那场是空打，连续两次即停打
        该类型（防名额对不上号时无奖励空转）。"""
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
        """游戏侧该类型奖励名额已用完：本轮不再为奖励打该类型（账本 used 置满）。"""
        self._type_exhausted.add(card_type)
        self._ledger.close_type(card_type, self.QUOTA[card_type])
        self.log_info(f"{self.TYPE_ZH[card_type]}名额已用完（{why}），本轮不再为奖励打{self.TYPE_ZH[card_type]}")

    def _fight_from_page(self, card, region_key, early_exit=True, tap=False):
        """怪物页点「前往/挑战」→ 战斗 → 结算。返回 (status, damage)。tap=摸一下：
        战斗内一出成绩（≥1 万，即最低一档）就提前退出。"""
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
            self._confirm_no_reward(card['type'], 3)
        # 解锁阵容时点挑战会先落准备页：出现「准备」即点（锁定阵容直进战斗无此页）
        if self.wait_ocr(match=re.compile('^准备$'), box=self.box_of_screen(*self.PREP_READY_BOX),
                         raise_if_not_found=False, time_out=4):
            self.log_info("停在准备页（阵容未锁），点准备开战")
            if not self.prep_enter_battle():
                self.log_warning("准备页点准备未进战斗", screenshot=True)
                return 'failed', None
        self.change_auto()
        # 这一场的成绩目标与档序（见 _fight_target）：战斗内按主怪血量校准档位线时按档序重算
        target, tier = self._fight_target(card['type'], early_exit=early_exit, tap=tap)
        settled, damage = self._battle_watch(card, region_key, target=target, tier=tier)
        return ('ok', damage) if settled else ('failed', None)

    def _confirm_no_reward(self, card_type, time_out):
        """零奖励配额弹窗（「无法获得奖励，是否继续挑战？」）：出现则该类型名额记为已用完，
        勾「本次活动不再提醒」后确定继续。返回弹窗是否出现。"""
        if not self.wait_ocr(match=_NO_REWARD_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                             raise_if_not_found=False, time_out=time_out):
            return False
        self.log_info("奖励次数已用尽的确认弹窗：勾选不再提醒后确定")
        self._close_type(card_type, "零奖励确认弹窗")
        self.click_relative(*self.NO_REMEMBER_POINT, after_sleep=0.6)
        self.wait_click_ocr(match=_OK_RE, box=self.box_of_screen(*self.POPUP_OK_BOX),
                            raise_if_not_found=False, time_out=4, after_sleep=1)
        return True

    def _await_challenge(self, card, region_key):
        """点「前往」后等走图完成（按钮变「挑战」即点）：零奖励弹窗勾选后确定、
        跨暗域确认确定后继续等（自动跳场景→按钮变「挑战」）。约 25s 内没等到 False
        （同区走图数秒/跨区跳转+走图十余秒，25s 含慢机余量）。"""
        deadline = time.time() + 25
        while time.time() < deadline and self.enabled:
            if self._confirm_no_reward(card['type'], 1):
                continue
            if self.wait_ocr(match=_GOTO_RE, box=self.box_of_screen(*self.POPUP_TEXT_BOX),
                             raise_if_not_found=False, time_out=1):
                self.log_warning("出现跨暗域前往确认（照常确定）", screenshot=True)
                self.wait_click_ocr(match=_OK_RE, box=self.box_of_screen(*self.POPUP_OK_BOX),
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

    def _battle_watch(self, card, region_key, target=_TARGET_UNSET, tier=None):
        """战斗内看护：挡位/自定义模式「当前成绩」（游戏侧按怪累计，同怪重复打累加）
        达标即左上退出+确认；限时/打死模式等到结算自然出现。见到结算即读「本次伤害」、
        点屏幕继续。返回 (是否结算, 结算伤害万)：伤害读不到为 None 但仍算结算（这场照常
        打完了，记账按 0 处理，不能当失败）；False=等到上限、超时后再补等一轮仍没见到
        结算，调用方按本场失败收。target 显式传 None=不做成绩提前退出（崩溃恢复接管场：
        怪物类型未知）。有目标档位（tier）的场先校准档位线（_hp_scale_watcher），校准
        完成或放弃前不做达标退出。「挑战结束」在战斗中不会出现（顶栏属场景 HUD），退出后
        由主循环复核。成绩读数即游戏侧累计值，无需任务侧再叠历史账本（本怪历史账本仅
        用于回页后的补打判定，见 _pick_refight）。"""
        if target is self._TARGET_UNSET:
            target, tier = self._fight_target(card['type'])
        deadline = time.time() + max(60, self.BattleTime) + 30
        watch = self._hp_scale_watcher(card['type'], tier)
        exited = False
        while time.time() < deadline and self.enabled:
            if self.wait_ocr(match=_SETTLE_RE, box=self.box_of_screen(*self.SETTLE_BOX),
                             raise_if_not_found=False, time_out=0.5):
                break
            ready = True
            if watch:
                target, ready = watch(target)
            if ready and target is not None and not exited:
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
        return True, self._settle_click_through()

    def _read_score(self):
        """读战斗内「当前成绩」数字（万，向下取整）；读不到返回 0。"""
        for b in self.ocr(match=_SCORE_NUM_RE, box=self.box_of_screen(*self.SCORE_BOX)):
            try:
                return int(b.name) // 10000
            except ValueError:
                continue
        for b in self.ocr(box=self.box_of_screen(*self.SCORE_BOX)):
            # 兜底读法：任意文本块里取首个整数（千分位逗号由 _first_int 统一剥——
            # '3,083,419' 不剥只抓到 '3' → 误判 0 万）
            n = self._first_int(b.name)
            if n is not None:
                return n // 10000
        return 0

    def _settle_click_through(self):
        """结算页读「本次伤害」数字 → 点屏幕继续点掉。返回伤害（万）或 None。"""
        damage = self._read_settle_damage()
        self.log_info(f"结算本次伤害 {damage if damage is not None else '?'} 万，点屏幕继续")
        self._dismiss_continue_screens(max_rounds=3, probe_time_out=4, what="狭间结算")
        return damage

    def _read_settle_damage(self):
        """结算页「本次伤害」数字（万）；读不到 None。至少三位数才算伤害数字（滤掉零星
        误读的单个数字）。"""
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
        """崩溃恢复探测：返回 ('battle', 所在区名/None)——已在狭间战斗内（接管本场，
        本场不做成绩提前退出）；('scene', 所在区名)——已在暗域场景；None=不在狭间，
        走正常入口。战斗判据=「当前成绩」标签；再补战斗 HUD 血条锚（战斗中 SCENE 框
        显示 boss 血条「59532328/67200000」实测 conf 0.997；选择页/场景/怪物页该框
        均为标题或空，无误开门面）——覆盖崩溃发生在首段伤害打出前、「当前成绩」标签
        尚未出现的窗口。该血条只是 boss 自身血量（成绩另含小怪伤害），仅用作识别锚，
        不参与任何血量/调度判断（怪物血量只读怪物页的血条）。"""
        if self.ocr(match=re.compile('当前成绩'), box=self.box_of_screen(*self.SCORE_LABEL_BOX)):
            region = self._current_region_name()
            self.log_info(f"已在狭间战斗内（崩溃恢复），接管本场（{region or '区名未知'}）")
            return ('battle', region)
        region = self._current_region_name()
        if region:
            self.log_info(f"已在狭间暗域场景 {region}，直接续打（崩溃恢复）")
            return ('scene', region)
        if self.ocr(match=_BATTLE_BAR_RE, box=self.box_of_screen(*self.SCENE_TITLE_BOX)):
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
        """主流程：阶段一（每只奖励怪先打一轮）→ 阶段二（「打满一轮后」：回打达标/帮打/退出）。

        区域从所在区起环形推进；resume=('battle'|'scene', 区名) 时先收完接管中的战斗。
        进度落账本（奖励名额、逐怪场次/伤害/血量），崩溃/停止重启后续算。返回任务成败
        （收工恒 PASS：名额打满/挑战结束/全部打完均 True；导航类硬失败才 False）。"""
        self._ledger_load()
        self._skip_keys = set()
        self._dead_strikes = {}
        self._fought_run = set()
        self._ghost_g = {}
        self._ghost_miss = {}
        self._reopen = False
        self._finish = False
        self._deadline = None        # 仅本次运行亲历集结结束才设（恢复路径不知道何时开的场）
        self._tier_scale_live = None  # 每次运行重新按实战主怪血量校准（倍率逐场活动会变）
        start = None
        collect = False
        if resume:
            start = resume[1] or next(iter(self.BOOK_POINTS))
            collect = resume[0] == 'battle'
        try:
            if collect:
                # 接管崩溃残留战斗：怪物类型未知，不做成绩提前退出
                self.log_info("收完接管中的战斗")
                settled, _ = self._battle_watch({'type': 'elite'}, '恢复场', target=None)
                if not settled:
                    self.log_warning("恢复场战斗收尾失败，交 Back_Home 兜底",
                                     screenshot=True, notify=True)
                    return False
                region = self._current_region_name()
                if region:
                    start = region
                else:
                    # 罕见：战斗前后两次都读不出场景标题。按回退区起环形推进不会漏打，
                    # 但接管场所在区的卡会先记到错的区名下——「奖励剩余」校验会在开打时
                    # 当场发现并按游戏侧余量重建（类型级名额自愈），这里告警+截图留证
                    self.log_warning(f"接管场收尾后读不出所在区，按「{start}」起环形推进",
                                     screenshot=True)
                # 接管场收尾若落怪物页先关页（与 _fight_once 同口径），再在干净场景查横幅
                self._close_monster_page()
                self._check_finish()
            else:
                if resume is None:
                    # 正常入口：选择页点书册进场
                    start = next(iter(self.BOOK_POINTS))
                    if not self.enter_region(start, first=True):
                        return False
                # 已在场内不重复进；集结照常等（顶栏「挑战结束」=活动已结束直接收工）
                state = self.wait_assembly()
                if state == 'finish':
                    self._finish = True
                elif resume is None:
                    # 亲历集结结束=挑战期刚开场：据此设活动截止，作为「挑战结束」横幅
                    # OCR 漏读时的硬兜底（恢复路径不知道活动何时开的，不设截止）
                    self._deadline = time.time() + self.CHALLENGE_SECS
            regions = list(self.BOOK_POINTS)
            i = regions.index(start) if start in regions else 0
            self._regions = regions[i:] + regions[:i]
            first_entered = True
            for _ in range(3):
                if not self._finish and not self._ledger.data.get('p1_done'):
                    if not self._first_round(first_entered):
                        return False
                    first_entered = False
                self._reopen = False
                if not self._finish and not self._after_round():
                    return False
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
            self._close_report_if_open()
            self._back_home_after_task()

    # ---- 账本 ----
    def _ledger_load(self):
        """载入账本：只认同日的那一份（按日状态文件单源，隔日/损坏/结构版本不符都从
        空账本起步）；本任务刚开启活动=新一场，同样从空账本起步。"""
        self._ledger_day = self._game_day()
        data = None
        if not self._ledger_fresh:
            data = self.load_day_state(self.day_state_path('abyss_ledger.json'), self._ledger_day,
                                       version=_AbyssLedger.VERSION)
        self._ledger_fresh = False
        if not (data and isinstance(data.get('monsters'), dict)):
            self._ledger = _AbyssLedger()
            return
        data.setdefault('slots', {})
        data.setdefault('p1_done', False)
        self._ledger = _AbyssLedger(data)
        used = sum(self._ledger.used(t) for t in self.QUOTA)
        self.log_info(f"载入今日狭间账本：奖励名额已用 {used}，"
                      f"{'直接进入回打/帮打' if data.get('p1_done') else '继续打一轮'}")

    def _ledger_save(self):
        """账本落盘（按日状态文件单源：原子写，盖同日戳）；失败只告警（本次运行
        继续按内存账本执行）。"""
        try:
            self.save_day_state(self.day_state_path('abyss_ledger.json'), self._ledger.data,
                                self._ledger_day)
        except Exception as e:
            self.log_warning(f"写入狭间账本失败，本次运行继续按内存账本执行: {e}")

    # ---- 两阶段主循环 ----
    def _first_round(self, first_entered):
        """阶段一：每只奖励怪先打一轮（先把 12 个奖励名额拿到手，再谈回打/帮打）。
        先扫一遍把血量低于「低血量延后阈值」的怪跳过，确有延后的再回头补扫一遍；
        途中名额被按游戏侧重建时再扫一轮补空出的名额。"""
        for attempt in range(3):
            self._reopen = False
            state = {'deferred': 0}
            if not self._pass_regions(first_entered,
                                      lambda region: self._round_visit(region, True, state)):
                return False
            if state['deferred'] and not self._finish:
                self.log_info("回头补打此前因低血量延后的奖励怪")
                if not self._pass_regions(False,
                                          lambda region: self._round_visit(region, False, state)):
                    return False
            first_entered = False
            if self._finish or not self._reopen:
                break
            self.log_info("奖励名额已按游戏侧重建，再扫一轮补空出的名额")
        self._ledger.data['p1_done'] = True
        self._ledger_save()
        return True

    def _round_visit(self, region, defer_hp, state):
        """阶段一单区处理：按调度挑奖励怪逐只打，打到本区没有候选为止。"""
        while self.enabled and not self._finish:
            cands = self._pick_first_round(self._alive_cards(region), region, defer_hp)
            if not cands:
                return
            card = cands[0]
            res = self._fight_once(region, card, defer_hp=defer_hp)
            if res is False:
                return False
            if res == 'deferred':
                state['deferred'] += 1
            elif res is None and self._kill_mode() and self._focus(region, card) is False:
                return False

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
        """回打达标：每区按「距下一档最近」优先逐只补到目标；环形一圈（后区的战斗不会
        让前区重新出现候选），全区无候选即止。"""
        self.log_info("开始回打：奖励怪成绩未到目标的继续打，优先离下一档最近的")
        state = {'fought': 0}

        def visit(region):
            while self.enabled and not self._finish:
                cands = self._pick_refight(self._alive_cards(region), region)
                if not cands:
                    return
                card = cands[0]
                key = self._key(region, card)
                before = _AbyssLedger.total(self._ledger.rec(key, card['type']))
                res = self._fight_once(region, card, can_claim=False)
                if res is False:
                    return False
                if res is None:
                    state['fought'] += 1
                    rec = self._ledger.rec(key, card['type'])
                    rec['stall'] = 0 if _AbyssLedger.total(rec) > before else rec['stall'] + 1
                    if rec['stall'] >= self.STALL_GIVEUP:
                        self.log_warning(f"{key} 回打连续 {self.STALL_GIVEUP} 场没有有效伤害，放弃该怪")
                    self._ledger_save()

        ok = self._pass_regions(False, visit)
        if state['fought']:
            self.log_info(f"回打结束：补打 {state['fought']} 场，奖励怪均已达标/击败/放弃")
        return ok

    def _help_stage(self):
        """帮打：不看目标，把还活着的怪按挑战顺序轮流打，环形一圈一圈直到没有能打的
        怪或活动结束；打死为止模式下每只连打到已击败/连打上限。"""
        self.log_info("开始帮打：还活着的怪轮流打到活动结束")
        while self.enabled and not self._finish:
            state = {'fought': 0}

            def visit(region):
                for card in self._pick_help(self._alive_cards(region), region):
                    if self._finish or not self.enabled:
                        return
                    res = self._fight_once(region, card, early_exit=False)
                    if res is False:
                        return False
                    if res is None:
                        state['fought'] += 1
                        if self._kill_mode() and self._focus(region, card) is False:
                            return False

            if not self._pass_regions(False, visit):
                return False
            if not state['fought']:
                self.log_info("没有还能打的怪了")
                break
        return True

    def _focus(self, region, card):
        """打死为止：同怪连打到已击败或「同怪连打上限」（0=不限）。"""
        key = self._key(region, card)
        while self.enabled and not self._finish:
            if card not in self._alive_cards(region):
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

    def _pass_regions(self, first_entered, visit):
        """环形访问各区，返回是否走完。每区先在当前场景开战报读左列条目：红蛋/「封」=
        该区已全部打完，跳过不切区（点红蛋只是领奖并把人挪去别的区域，并不进入该区）；
        其余进区（首区 first_entered=True 时已在场内不再切）→ 开战报 → visit(region)
        处理本区（返回 False=任务失败）。"""
        for i, region in enumerate(self._regions):
            if self._finish or not self.enabled:
                return True
            if not self._open_report():
                return False
            state = self.region_state(region)
            if state:
                self.log_info(f"{region} 已全部击败（{_REGION_DONE_ZH[state]}），跳过")
                continue
            if i > 0 or not first_entered:
                entered = self.enter_region(region)
                if entered == 'done':
                    continue
                if not entered:
                    return False
                # 刚落地是无面板的干净场景：「挑战结束」签在这里最易读（战报/总览面板
                # 开着时顶栏签被压暗、跑马灯上移压住，实测 OCR 读不出）
                self._check_finish()
                if self._finish:
                    return True
                if not self._open_report():
                    return False
            self.info_set("步骤", f"{region}（区 {i + 1}/{len(self._regions)}）")
            self._check_finish()     # 面板后复查：截止已到即不再进本区排卡
            if self._finish:
                return True
            if visit(region) is False:
                return False
        return True

    def _fight_once(self, region, card, early_exit=True, defer_hp=False, can_claim=True):
        """打一场并记账、回战报页。返回 None=本场完成；'deferred'=低血量延后；
        'dead'=判死跳过；False=任务失败。can_claim=这场能否占一个奖励名额。"""
        key = self._key(region, card)
        t = card['type']
        status, damage = self.fight_card(card, key, defer_hp=defer_hp, early_exit=early_exit)
        if status == 'failed':
            if self._ending():
                # 多为跑图途中挑战期结束、点挑战无效：活动已到收尾，按结束收工而非任务失败
                self.log_info(f"{key} 进场失败时挑战期已到收尾，按活动结束收工")
                self._finish = True
                return None
            return False
        if status == 'deferred':
            return 'deferred'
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
        self._close_monster_page()   # 结算后回地图页；万一怪物页还开着先关掉，防页上叠开战报
        self._ledger_save()          # 先落账再导航：战报打不开也不丢这一场
        self._check_finish()         # 关页后同为干净场景：活动已结束就不必再开战报
        if self._finish:
            return None
        if not self._open_report():
            return False
        self._check_finish()
        return None

    def _check_finish(self):
        """活动是否结束：顶栏「挑战结束」横幅（战斗内不会出现，战后/切区后查），或按
        亲历的挑战期开场时刻推算剩余时间已不够再打一场（横幅 OCR 漏读时的硬兜底）。
        横幅在无面板的干净场景（切区落地、战后关页）最易读；面板开着时仅作复查。"""
        if self._finish:
            return
        if self.ocr(match=_FINISH_RE, box=self.box_of_screen(*self.STATUS_BOX)):
            self._finish = True
            self.log_info("顶栏出现「挑战结束」，活动已结束")
            return
        if self._deadline and time.time() > self._deadline - self.FIGHT_RESERVE:
            self._finish = True
            self.log_info(f"挑战期剩余不足 {self.FIGHT_RESERVE} 秒，不再开新场，收工")

    def _ending(self):
        """挑战期收尾窗口（截止前 FIGHT_RESERVE+ENDING_SLACK 之内）：此时的进场失败按活动
        结束收工。未设截止（崩溃恢复路径，只靠横幅判结束）恒 False，进场失败照旧判任务失败。"""
        return bool(self._deadline and
                    time.time() > self._deadline - self.FIGHT_RESERVE - self.ENDING_SLACK)

    def _progress(self, region):
        used = {t: self._ledger.used(t) for t in self.QUOTA}
        self.info_set("步骤", f"{region}｜奖励名额 精英 {used['elite']}/6 · "
                              f"副将 {used['general']}/4 · 首领 {used['boss']}/2")

    # ---- 调度（纯逻辑：账本 + 配置 → 候选顺序）----
    @staticmethod
    def _key(region, card):
        """账本键 '区名#卡位'（卡位从 1 计，同日志标签）。"""
        return f"{region}#{card['idx'] + 1}"

    def _alive_cards(self, region):
        """战报页活卡（未盖已击败章），剔除本次运行拉黑的。"""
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

    def _is_low_hp(self, hp):
        """血量是否低于「低血量延后」阈值；阈值 0（未启用）或读不出（None）恒 False。"""
        threshold = self._low_hp_threshold()
        return threshold > 0 and hp is not None and hp < threshold

    def _tap_low_hp(self):
        """「低血量打法」=摸一下，且只在有成绩目标的模式（奖励挡位/自定义成绩）下：
        限时打满本来就要打满一场、打死为止要清场，都不适用。"""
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

    def _ordered(self, cards, coop=False):
        """排候选顺序：默认按「挑战顺序」配置的类型优先级；coop=True 固定连协顺序
        （精英→副将→首领，帮打清场用：先击败低级怪使高级战里同名怪血量减半）。"""
        if coop:
            rank = {t: i for i, t in enumerate(self.COOP_ORDER)}
        else:
            names = str(self.config.get("Challenge Order") or self.TYPE_ORDERS[0]).split('→')
            rank = {t: (names.index(zh) if zh in names else len(names))
                    for t, zh in self.TYPE_ZH.items()}
        return sorted(cards, key=lambda c: (rank[c['type']], c['idx']))

    def _pick_first_round(self, alive, region, defer_hp):
        """阶段一候选：该类型还有奖励名额、本怪本次运行未打过也未计入过名额；
        defer_hp=True（首扫）时已知低血量的怪不选，留给补扫。"""
        out = []
        # 打死为止目的是清场：固定连协顺序（先低级后高级）
        for card in self._ordered(alive, coop=self._kill_mode()):
            t = card['type']
            key = self._key(region, card)
            rec = self._ledger.rec(key, t)
            if not self._type_open(t) or key in self._fought_run or rec['rw']:
                continue
            if defer_hp and self._is_low_hp(rec['hp']):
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
        """回打候选：计入过奖励、仍活、成绩未到目标、未达连打上限、未因读不到伤害
        放弃；按「距下一档（或目标）还差多少伤害」升序——先补最接近达标的怪，有限的
        活动时间里拿到的档位数最多（档位是阶梯，活动结束时的半截进度不算数）。"""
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
            total = _AbyssLedger.total(rec)
            gap = next((b - total for b in bounds if b > total), None)
            if gap is not None:
                out.append((gap, order, card))
        return [c for _, _, c in sorted(out, key=lambda x: (x[0], x[1]))]

    def _pick_help(self, alive, region):
        """帮打候选：还活着的怪，固定连协顺序（「不打」的类型照旧不打；达连打上限的跳过）。"""
        return [c for c in self._ordered(alive, coop=True)
                if self._tier_target(c['type']) != 0 and not self._capped(self._key(region, c))]

    def _close_report_if_open(self):
        """收尾关战报页（右上红叉；左上返回是外层地图的退出钮，不用它），失败不阻塞 Back_Home。"""
        if self.ocr(match=_REPORT_ANCHOR_RE, box=self.box_of_screen(*self.REPORT_ANCHOR_BOX)):
            self.wait_click_feature('Daily_New_Cancel', threshold=0.8,
                                    box=self.box_of_screen(*self.REPORT_CLOSE_BOX),
                                    raise_if_not_found=False, time_out=2, after_sleep=1)
