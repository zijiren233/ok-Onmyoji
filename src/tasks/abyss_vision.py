"""狭间暗域的血条与战报印章识别。"""

import re

import cv2
import numpy as np

_BAR_SPLIT_RE = re.compile(r'(\d{1,9})\s*[/|lI]\s*(\d{7,9})')    # 战斗顶栏主怪血条「当前/上限」
_BAR_FUSED_RE = re.compile(r'\d{13,}')              # 斜杠被 OCR 读成 7 后粘成的长数字串


# 主怪血量（万）：精英 易 1108.8 / 普 2217.6 / 难 3360（攻略口径），副将 ×2、首领 ×4
# （极基础 13440/26880 同比）；极 = 难 ×2 × 倍率（倍率随通关用时每次约 ±0.2、不低于 1）
_HP_WAN = (1108.8, 2217.6, 3360.0)                  # 精英：易 / 普 / 难
_HP_RATIO = {'elite': 1.0, 'general': 2.0, 'boss': 4.0}


def hp_base(card_type):
    """该类型主怪在「难」（档位表口径难度）下的血量。"""
    return int(round(_HP_WAN[2] * _HP_RATIO[card_type] * 10000))


def bar_max_hp(texts, card_type):
    """战斗顶栏主怪血条读数 → 主怪最大血量；不是血条、或对不上该类型任何已知血量时
    返回 None。带斜杠的「当前/上限」直接取上限；裁剪 OCR 会把斜杠读成 7 粘成一长串
    数字（真实帧形态），这时按已知血量的数字串做后缀匹配（上限恒定、位于串尾）。
    已知血量 = 易/普/难三档，外加不低于难 2 倍的任意值（极 = 难 ×2 × 倍率，不封顶）。"""
    base = hp_base(card_type)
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


def seal_binary(mat):
    """「已击败」红章搜索区预处理（Abyss_Sealed 模板同款烘焙口径）：红主导像素二值化
    + GaussianBlur(5,5)。模板与搜索区同为模糊二值图后 TM_CCOEFF_NORMED 跨卡面稳定
    （真图矩阵 24/24 定版：章卡 0.821-0.949 / 活卡 ≤0.352，阈值 0.7 双侧余量真实；
    半透明红章下画透色，原色模板+mask 的 CCOEFF 不可用）。"""
    b, g, r = mat[..., 0].astype(int), mat[..., 1].astype(int), mat[..., 2].astype(int)
    m = ((r > 110) & (r - g > 40) & (r - b > 40)).astype(np.uint8) * 255
    return cv2.cvtColor(cv2.GaussianBlur(m, (5, 5), 0), cv2.COLOR_GRAY2BGR)


def hp_fill_ratio(mat, roi=(0.26, 0.71, 0.74, 0.79)):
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
