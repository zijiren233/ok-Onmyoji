"""狭间暗域的血条与战报印章识别。"""

import re

import cv2
import numpy as np

_BAR_SPLIT_RE = re.compile(r'(?<!\d)(\d{1,10})\s*[/|lI]\s*(\d{7,10})(?!\d)')
_BAR_FUSED_RE = re.compile(r'\d{13,}')              # 斜杠被 OCR 读成 7 后粘成的长数字串


# 血条 OCR 用各类型的常见血量上限校验读数。
_HP_WAN = (1108.8, 2217.6, 3360.0)                  # 精英：易 / 普 / 难
_HP_RATIO = {'elite': 1.0, 'general': 2.0, 'boss': 4.0}


def hp_base(card_type):
    """该类型主怪在「难」的参考血量上限。"""
    return int(round(_HP_WAN[2] * _HP_RATIO[card_type] * 10000))


def bar_max_hp(texts, card_type, *, known_only=False):
    """读取主怪血量上限。跨玩法恢复只接受已知血量，场内也接受极难度的动态血量。"""
    base = hp_base(card_type)
    fixed = [int(round(base * s)) for s in (0.33, 0.66, 1.0)]
    known = fixed + [int(round(base * 2 * k / 5)) for k in range(5, 26)]
    texts = [str(t).replace(',', '') for t in texts]
    for t in texts:
        m = _BAR_SPLIT_RE.search(t)
        if m:
            hp = int(m.group(2))
            if int(m.group(1)) > hp:
                continue
            if hp in known or (not known_only and
                               (hp >= base * 1.95 or any(abs(hp - k) <= k * 0.015 for k in fixed))):
                return hp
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
    """提取印章的鲜红笔画，排除头像服饰中的暗红和棕色。"""
    b, g, r = cv2.split(mat[..., :3].astype(np.int16))
    m = ((r > 110) & (r - g > 75) & (r - b > 65)).astype(np.uint8) * 255
    return cv2.cvtColor(cv2.GaussianBlur(m, (5, 5), 0), cv2.COLOR_GRAY2BGR)


def region_label_selected(frame, center_y):
    """战报左列的选中区名有金色描边，其他区名的描边呈白色。"""
    height, width = frame.shape[:2]
    label = frame[int(height * (center_y - .01)):int(height * (center_y + .01)),
                  int(width * .082):int(width * .17)]
    if not label.size:
        return False
    hsv = cv2.cvtColor(label, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (17, 50, 215), (37, 220, 255))
    return cv2.countNonZero(gold) > gold.size * .09


# 战报原始布局为 1920×1080。各卡位记录血条左端和中心行，首领金框的两角盖在血条下沿。
_REPORT_BARS = ((663, 736), (1024, 736), (1389, 736), (798, 552), (1267, 552), (1019, 337))
_REPORT_FRAMES_BGR = {'elite': (211, 153, 86), 'general': (224, 70, 181), 'boss': (127, 232, 252)}


def report_card_hp(frame, card):
    """按战报血条的连续红色长度估算血量百分比。边框缺失或被弹窗遮住时返回 None。"""
    h, w = frame.shape[:2]
    left, y = _REPORT_BARS[card['idx']]
    sx, sy = w / 1920, h / 1080
    x0, x1 = round(left * sx), round((left + 115) * sx)
    card_type = card['type']
    border_y = round((y + (9 if card_type == 'boss' else 7)) * sy)
    border = frame[border_y, x0:x1, :3].astype(np.int16)
    close_color = np.max(abs(border - _REPORT_FRAMES_BGR[card_type]), axis=1) <= 30
    if not len(border) or close_color.mean() < 0.65:
        return None
    strip = frame[round((y - 1) * sy):round((y + 2) * sy), x0:x1, :3]
    if not strip.size:
        return None
    b, g, r = cv2.split(strip.astype(np.int16))
    red = ((r > 160) & (r - g > 54) & (r - b > 55)).mean(axis=0) >= .5
    # 只量从左端连续填充的血条，忽略右侧透出的头像或红章。
    gaps = np.flatnonzero(~red)
    length = int(gaps[0]) if gaps.size else len(red)
    return 100 * length / len(red)


def hp_fill_ratio(mat, roi=(0.26, 0.71, 0.74, 0.79)):
    """文字被遮挡时，用金色边框之间的红色填充估算剩余血量（0–100）。"""
    ih, iw = mat.shape[:2]
    x0, y0 = int(roi[0] * iw), int(roi[1] * ih)
    crop = mat[y0:int(roi[3] * ih), x0:int(roi[2] * iw)]
    if not crop.size:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    reddish = (h <= 5) | (h >= 172)                       # 红色跨 0/180
    red = reddish & (s >= 170) & (v >= 120)               # 填充：S188-205 V152-200
    empty = reddish & (s >= 100) & (s <= 165) & (v <= 70)  # 空轨：S141 V38
    gold = (h >= 12) & (h <= 26) & (s >= 100) & (v >= 150)  # 金芯：H19 S131 V196
    track = red | empty
    # 中心行 = 金色横向跨度最大的那些行（容差内）的中位；最大跨度不足即没有血条
    ch, cw = crop.shape[:2]
    spans = cw - 1 - gold[:, ::-1].argmax(axis=1) - gold.argmax(axis=1)
    spans[~gold.any(axis=1)] = -1
    mx = int(spans.max())
    if mx < 40 * iw / 1920.0:
        return None
    yc = int(np.median(np.nonzero(spans >= mx - max(2, mx * 0.005))[0]))
    # 中心 ±band 行逐行量内轨占比，取中位（band 按分辨率缩放）
    band = max(1, int(round(3 * ih / 1080.0)))
    run = max(20, int(20 * iw / 1920.0))
    ratios = []
    for y in range(max(0, yc - band), min(ch, yc + band + 1)):
        # 仅需左侧第一段内轨，跳过装饰尖角的孤立像素。
        start = next((x for x in np.flatnonzero(track[y]) if track[y, x:x + run].sum() >= 15), None)
        if start is None:
            continue
        left = np.flatnonzero(gold[y, :start])
        right = np.flatnonzero(gold[y, start + 1:])
        if not left.size or not right.size:
            continue
        xl, xr = left[-1], start + 1 + right[0]
        if xr - xl < max(7, 0.5 * mx):
            continue
        # 结构校验：内轨端点须为轨道色且其外 1px 为暗线；否则内缩一位再试
        ln = xl + 3 if track[y, xl + 3] and v[y, xl + 2] < 80 else xl + 2
        en = xr - 3 if track[y, xr - 3] and v[y, xr - 2] < 80 else xr - 2
        if not track[y, ln] or not track[y, en] or en <= ln:
            continue
        r = np.nonzero(red[y, ln:en + 1])[0]
        ratios.append((int(r.max()) + 1) / (en - ln + 1) if len(r) else 0.0)
    return float(np.median(ratios)) * 100 if ratios else None
