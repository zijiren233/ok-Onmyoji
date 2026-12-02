# -*- coding: utf-8 -*-
"""任务流程图回退渲染器（QPainter 自绘）。

主路径使用 Mermaid（src/ui/flow_mermaid.py）；当 QtWebEngine 不可用（如无头
或缺少 WebEngine 运行时）时由 flow_patch 回退到本模块的 FlowCanvas。

布局采用结构化排版：顺序栈逐行排布、分支用等宽子列或纵向轨道、循环用带
左侧导轨的围栏；导出 PNG 与屏幕绘制走同一条离屏渲染路径。
DSL 定义与归一化见 src/ui/flow_dsl.py（本模块为保持兼容继续导出 normalize）。
"""
import os
import sys

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter,
                           QPainterPath, QPen, QBrush)
from PySide6.QtWidgets import QWidget

from src.ui.flow_dsl import normalize  # noqa: F401（兼容旧导入路径）

# ── 调色板（浅色 UI：节点底色淡、边框实、文字两级灰度） ──────────────────────
PAL = {
    'edge':      QColor('#8FA3B0'),
    'arrow':     QColor('#6B8494'),
    'start_f':   QColor('#E6F4EA'), 'start_b': QColor('#2E7D46'), 'start_t': QColor('#1B5E33'),
    'end_f':     QColor('#FDECEA'), 'end_b':   QColor('#C2452D'), 'end_t':   QColor('#8C2B18'),
    'step_f':    QColor('#EDF3FB'), 'step_b':  QColor('#3B6EA5'), 'step_t':  QColor('#22405E'),
    'step_d':    QColor('#64798C'),
    'dec_f':     QColor('#FFF6DF'), 'dec_b':   QColor('#C0922E'), 'dec_t':   QColor('#7A5B14'),
    'loop_rail': QColor('#2FA39B'), 'loop_f':  QColor('#F4FAF9'), 'loop_b':  QColor('#9BD3CD'),
    'loop_t':    QColor('#14655F'),
    'note_f':    QColor('#FFFBE6'), 'note_b':  QColor('#CBBE58'), 'note_t':  QColor('#6E6626'),
    'title_f':   QColor('#E8EEF4'), 'title_b': QColor('#5B7A96'), 'title_t': QColor('#2C4A66'),
    'sub_b':     QColor('#8E6FD0'), 'sub_t':   QColor('#5B3FA8'),
    'branch_f':  QColor('#F1F5F8'), 'branch_b': QColor('#C9D6E0'),
    'readme_t':  QColor('#33475C'), 'readme_h': QColor('#1F3B57'),
}

GAP_V = 30            # 元素间垂直距离（主干箭头区）
MARGIN_X = 12         # 文本距节点左右边
BRANCH_GAP = 16       # 分支子列间距
MIN_COL_W = 170       # 分支列最小宽度：低于它横向分列会把文字压成一字一行，改走纵向分支布局
LABEL_W = 92          # 纵向分支布局的标签胶囊宽
COMPACT_GUTTER = 20   # 纵向分支布局右侧的汇合落线专用通道（落线穿块是重叠缺陷）
RAIL_DROP = 20        # 分支轨道下落长度
RAIL_BACK = 20        # 循环回边通道宽
LOOP_PAD = 12         # 循环围栏内边距
CAPSULE_MIN_W = 96


# ── 文本换行 ────────────────────────────────────────────────────────────────
def _has_cjk(s):
    return any('\u4e00' <= c <= '\u9fff' or c in '，。：；？！「」（）『』、·—…～《》' for c in s)


def _wrap(text, fm, width):
    """按宽度换行：词优先；含中文的长词在行内逐字填满再换行（不产生孤行/不拆英文单词）。"""
    lines = []
    for para in str(text).split('\n'):
        para = para.strip()
        if not para:
            lines.append('')
            continue
        cur = ''
        for tok in para.split(' '):
            if not tok:
                continue
            cand = tok if not cur else cur + ' ' + tok
            if fm.horizontalAdvance(cand) <= width:
                cur = cand
                continue
            if cur and _has_cjk(tok):
                # 行内剩余空间能塞几个塞几个（至少保证进度）
                took, rest = '', tok
                while rest:
                    probe = (cur + ' ' + took + rest[0]) if cur else (took + rest[0])
                    if fm.horizontalAdvance(probe) <= width:
                        took += rest[0]
                        rest = rest[1:]
                    else:
                        break
                cur = (cur + ' ' + took).strip() if (cur or took) else cur
                lines.append(cur)
                cur = rest
            else:
                if cur:
                    lines.append(cur)
                cur = tok
            # 单 token 仍超行宽：逐字下切
            while cur and fm.horizontalAdvance(cur) > width:
                acc = ''
                for ch in cur:
                    if not acc:
                        acc = ch
                    elif fm.horizontalAdvance(acc + ch) <= width:
                        acc += ch
                    else:
                        break
                lines.append(acc)
                cur = cur[len(acc):]
        if cur:
            lines.append(cur)
    return lines or ['']


# ── 布局度量 ────────────────────────────────────────────────────────────────


# ── 测量/布局：写死不变量=每个节点占互斥矩形 ─────────────────────────────────
class Layout:
    def __init__(self, font):
        self.f = QFont(font)
        self.fb = QFont(font)
        self.fb.setBold(True)
        self.fm = QFontMetricsF(self.f)
        self.fmb = QFontMetricsF(self.fb)
        self.line_h = self.fm.height()
        self.line_hs = self.fm.height() * 1.3
        self.pad = 9
        self.descent = self.fm.descent() * 0.55

    def _text_node(self, n, width):
        inner = width - MARGIN_X * 2
        bold = n['kind'] in ('start', 'end', 'title')
        fm = self.fmb if bold else self.fm
        if n['kind'] in ('start', 'end'):
            # 胶囊只画内容宽：换行就按胶囊最大宽来，保证文字不溢出椭圆
            cap_max = max(CAPSULE_MIN_W - MARGIN_X * 2, width * 0.7 - MARGIN_X * 2)
            lines = _wrap(n['text'], fm, cap_max)
            tw = max(fm.horizontalAdvance(ln) for ln in lines)
            n['_capsule_w'] = min(max(tw + MARGIN_X * 4, CAPSULE_MIN_W), width)
        else:
            lines = _wrap(n['text'], fm, inner)
        h = self.pad * 2 + len(lines) * self.line_hs
        if n['kind'] == 'title':
            h = self.pad + 8 + len(lines) * self.line_hs
        if n['kind'] == 'step' and n.get('desc'):
            n['_dlines'] = _wrap(n['desc'], self.fm, inner)
            h += 3 + len(n['_dlines']) * (self.line_h + 1)
        n['_lines'] = lines
        n['_w'] = width
        n['_h'] = h
        return h

    def _stack(self, nodes, width):
        y = 0.0
        for i, n in enumerate(nodes):
            w = max(width, self._minw(n))
            if n['kind'] == 'dec':
                h = self._dec(n, w)
            elif n['kind'] == 'loop':
                h = self._loop(n, w)
            else:
                h = self._text_node(n, w)
            n['_y'] = y
            y += h
            if i < len(nodes) - 1:
                n['_gap'] = GAP_V
                y += GAP_V
        return y

    def _minw(self, n):
        """节点固有最小宽度（保证文字不被压成一字一行的下限），自底向上汇总：
        判断节点取「横向分列需要」与「纵向分支需要」里较小的那种布局的需求宽。"""
        if n['kind'] == 'dec':
            nb = len(n['branches'])
            bmins = [max(self._minw_stack(b['nodes']), MIN_COL_W) for b in n['branches']]
            h_need = sum(bmins) + BRANCH_GAP * (nb - 1) + MARGIN_X * 2 + 30   # 横向分列需要的宽
            c_need = LABEL_W + MARGIN_X * 2 + 6 + max(bmins)                  # 纵向分支需要的宽
            n['_h_need'] = h_need
            return min(h_need, c_need)
        if n['kind'] == 'loop':
            body = max(self._minw_stack(n['nodes']), MIN_COL_W)
            return max(MIN_COL_W, body + RAIL_BACK + LOOP_PAD * 2)
        return MIN_COL_W

    def _minw_stack(self, nodes):
        return max((self._minw(n) for n in nodes), default=0)

    def _dec(self, n, width):
        nb = len(n['branches'])
        bmins = [max(self._minw_stack(b['nodes']), MIN_COL_W) for b in n['branches']]
        h_need = sum(bmins) + BRANCH_GAP * (nb - 1) + MARGIN_X * 2 + 30
        # 横向分列放不下（分支列会低于其固有最小宽）→ 改走纵向分支布局（标签在左、分支体纵排）
        n['_compact'] = width < h_need
        if n['_compact']:
            body_w = width - LABEL_W - MARGIN_X * 2 - 6 - COMPACT_GUTTER
            if body_w < max(bmins):
                body_w = max(bmins)
                n['_w'] = body_w + LABEL_W + MARGIN_X * 2 + 6 + COMPACT_GUTTER
            else:
                n['_w'] = width
            n['_lines'] = _wrap(n['text'], self.fmb, n['_w'] - MARGIN_X * 2 - 30)
            head_h = self.pad * 2 + len(n['_lines']) * self.line_hs
            n['_head_h'] = head_h
            pill_h = self.line_hs + 10
            cur = head_h + 14
            for b in n['branches']:
                b['_pill_h'] = pill_h
                b['_body_w'] = body_w
                b['_blk_y'] = cur
                b['_body_top'] = cur
                b['_body_h'] = self._stack(b['nodes'], body_w)
                b['_blk_h'] = max(pill_h, b['_body_h'])
                cur += b['_blk_h'] + 14
            merge_y = cur - 14 + RAIL_DROP / 2
            n['_merge_y'] = merge_y
            n['_h'] = merge_y + RAIL_DROP / 2
            return n['_h']
        col_w = (width - BRANCH_GAP * (nb - 1)) / nb
        inner = width - MARGIN_X * 2 - 30
        n['_lines'] = _wrap(n['text'], self.fmb, inner)
        n['_w'] = width
        head_h = self.pad * 2 + len(n['_lines']) * self.line_hs
        n['_head_h'] = head_h
        rail_y = head_h + RAIL_DROP            # 相对节点原点
        pill_h = self.line_hs + 10
        max_bottom = rail_y + RAIL_DROP + pill_h   # 空分支列到此为止
        for b in n['branches']:
            b['_w'] = col_w
            b['_pill_h'] = pill_h
            body_top = rail_y + RAIL_DROP + pill_h + 12
            b['_body_top'] = body_top
            b['_body_h'] = self._stack(b['nodes'], col_w)
            b['_bottom'] = body_top + b['_body_h']
            max_bottom = max(max_bottom, b['_bottom'])
        for i, b in enumerate(n['branches']):
            b['_x'] = i * (col_w + BRANCH_GAP)
        merge_y = max_bottom + RAIL_DROP / 2
        n['_merge_y'] = merge_y
        n['_h'] = merge_y + RAIL_DROP / 2
        return n['_h']

    def _loop(self, n, width):
        inner = width - (MARGIN_X + LOOP_PAD) * 2 - 20
        n['_lines'] = _wrap(n['text'], self.fmb, inner)
        n['_w'] = width
        bar_h = max(30, self.pad * 2 + len(n['_lines']) * self.line_hs)
        n['_head_h'] = bar_h
        body_top = bar_h + LOOP_PAD
        n['_body_top'] = body_top
        body_w = width - RAIL_BACK - LOOP_PAD * 2
        n['_body_h'] = self._stack(n['nodes'], body_w)
        n['_h'] = body_top + n['_body_h'] + LOOP_PAD
        return n['_h']

    def doc(self, items, width):
        nodes = normalize(items)
        w = max(width, self._minw_stack(nodes))   # 深嵌套图的固有最小宽可能超过默认画布
        return nodes, max(self._stack(nodes, w), 1.0), w


# ── 绘制原语 ────────────────────────────────────────────────────────────────
def _rr(x, y, w, h, r):
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


def _capsule(x, y, w, h):
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), h / 2, h / 2)
    return p


def _arrow_head(p, x, y, color, size=5):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(color))
    tri = QPainterPath()
    tri.moveTo(x - size, y - size * 1.4)
    tri.lineTo(x + size, y - size * 1.4)
    tri.lineTo(x, y)
    tri.closeSubpath()
    p.drawPath(tri)


def _vline(p, x, y0, y1, pal):
    p.setPen(QPen(pal['edge'], 1.4))
    p.drawLine(QPointF(x, y0), QPointF(x, y1))


def _hline(p, x0, x1, y, pal):
    p.setPen(QPen(pal['edge'], 1.4))
    p.drawLine(QPointF(x0, y), QPointF(x1, y))


def _arrow(p, x, y0, y1, pal):
    _vline(p, x, y0, y1 - 1, pal)
    _arrow_head(p, x, y1, pal['arrow'])


def _text_at(p, lines, x, y, color, font, lh, L, center_w=None):
    p.setFont(font)
    p.setPen(QPen(color))
    fm = QFontMetricsF(font)
    for i, ln in enumerate(lines):
        tx = x
        if center_w is not None:
            tx = x + (center_w - fm.horizontalAdvance(ln)) / 2
        p.drawText(QPointF(tx, y + lh * (i + 1) - L.descent), ln)


# ── 节点绘制 ────────────────────────────────────────────────────────────────
def _paint_stack(p, nodes, ox, oy, L, pal=PAL):
    """画一列节点与它们之间的主干箭头。ox/oy = 列原点绝对坐标。"""
    prev = None            # (x, y) 上一元素的出口点
    for n in nodes:
        top = oy + n['_y']
        if prev is not None:
            _arrow(p, prev[0], prev[1], top, pal)
        _paint_node(p, n, ox, oy, L, pal)
        if n['kind'] == 'dec':
            prev = (ox + n['_w'] / 2, oy + n['_merge_y'])
        elif n['kind'] == 'loop':
            prev = (ox + n['_w'] / 2, oy + n['_h'])
        else:
            prev = (ox + n['_w'] / 2, oy + n['_y'] + n['_h'])


def _paint_dec_head(p, n, x, y, head_h, L, pal):
    """判断头：左侧菱形「?」徽标 + 加粗问题（文字塞进菱形会逼出巨型菱形，徽标表达语义更干净）"""
    p.setPen(QPen(pal['dec_b'], 1.4))
    p.setBrush(QBrush(pal['dec_f']))
    p.drawPath(_rr(x, y, n['_w'], head_h, 8))
    d = 15
    dcx, dcy = x + MARGIN_X + d / 2, y + head_h / 2
    p.setBrush(QBrush(pal['dec_b']))
    dia = QPainterPath()
    dia.moveTo(dcx, dcy - d / 2)
    dia.lineTo(dcx + d / 2, dcy)
    dia.lineTo(dcx, dcy + d / 2)
    dia.lineTo(dcx - d / 2, dcy)
    dia.closeSubpath()
    p.drawPath(dia)
    p.setPen(QPen(QColor('white')))
    p.setFont(L.fb)
    p.drawText(QPointF(dcx - 3.1, dcy + 3.9), '?')
    _text_at(p, n['_lines'], x + MARGIN_X + 30, y + L.pad, pal['dec_t'], L.fb, L.line_hs, L)


def _paint_dec_compact(p, n, x, y, head_h, L, pal):
    """列宽不足时的纵向分支布局：标签胶囊在左轨，分支体占满剩余宽度纵向排列。"""
    rail_x = x + MARGIN_X + LABEL_W / 2
    body_x = x + MARGIN_X + LABEL_W + 6
    body_w = n['branches'][0]['_body_w']
    cx = body_x + body_w / 2
    last = n['branches'][-1]
    # 左轨：从头底贯穿到最后一个胶囊中心（胶囊随后盖在轨上）
    _vline(p, rail_x, y + head_h, y + last['_blk_y'] + last['_pill_h'] / 2, pal)
    for b in n['branches']:
        pill_y = y + b['_blk_y']
        cy = pill_y + b['_pill_h'] / 2
        # 标签胶囊（左对齐固定宽）
        p.setPen(QPen(pal['branch_b'], 1.2))
        p.setBrush(QBrush(pal['branch_f']))
        p.drawPath(_capsule(x + MARGIN_X, pill_y, LABEL_W, b['_pill_h']))
        p.setPen(QPen(pal['step_t']))
        p.setFont(L.fb)
        fm = L.fmb
        p.drawText(QPointF(x + MARGIN_X + (LABEL_W - fm.horizontalAdvance(b['label'])) / 2,
                           cy + L.fmb.ascent() / 2 - 3), b['label'])
        body_top = y + b['_body_top']
        if b['_body_h']:
            # 进体：胶囊右缘 → 体中线 → 体顶（带箭头）
            _hline(p, x + MARGIN_X + LABEL_W, cx, cy, pal)
            _arrow(p, cx, cy, body_top, pal)
            # 分支体底色（视觉分组，极淡）
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(246, 249, 252)))
            p.drawPath(_rr(body_x, body_top - 2, body_w, b['_body_h'] + 8, 8))
            _paint_stack(p, b['nodes'], body_x, body_top, L, pal)
    # 汇合：各分支体出口经右侧专用通道落到汇合线（直落会穿过下方兄弟分支的方块）
    merge_y = y + n['_merge_y']
    drop_x = body_x + body_w + COMPACT_GUTTER / 2
    mid = x + n['_w'] / 2
    for b in n['branches']:
        if b['_body_h']:
            bottom = y + b['_body_top'] + b['_body_h']
            _hline(p, cx, drop_x, bottom, pal)
        else:
            bottom = y + b['_blk_y'] + b['_pill_h'] + 4
            _hline(p, x + MARGIN_X + LABEL_W, drop_x, bottom, pal)
        _vline(p, drop_x, bottom, merge_y, pal)
    _hline(p, drop_x, mid, merge_y, pal)
    n['_exit_y'] = merge_y


def _paint_node(p, n, ox, oy, L, pal):
    k = n['kind']
    x, y, w, h = ox, oy + n['_y'], n['_w'], n['_h']

    if k in ('start', 'end'):
        fm = L.fmb
        cw = n.get('_capsule_w') or CAPSULE_MIN_W
        cx = x + (w - cw) / 2
        f, b, t = ((pal['start_f'], pal['start_b'], pal['start_t']) if k == 'start'
                   else (pal['end_f'], pal['end_b'], pal['end_t']))
        p.setPen(QPen(b, 1.5))
        p.setBrush(QBrush(f))
        p.drawPath(_capsule(cx, y, cw, h))
        _text_at(p, n['_lines'], cx + MARGIN_X, y + L.pad, t, L.fb, L.line_hs, L, center_w=cw - MARGIN_X * 2)
        n['_exit_x'] = x + w / 2
        return

    if k == 'step':
        p.setPen(QPen(pal['step_b'], 1.3))
        p.setBrush(QBrush(pal['step_f']))
        p.drawPath(_rr(x, y, w, h, 8))
        _text_at(p, n['_lines'], x + MARGIN_X, y + L.pad, pal['step_t'], L.fb, L.line_hs, L)
        if n.get('desc'):
            dy = y + L.pad + len(n['_lines']) * L.line_hs + 2
            _text_at(p, n['_dlines'], x + MARGIN_X, dy, pal['step_d'], L.f, L.line_h + 1, L)
        return

    if k == 'note':
        p.setPen(QPen(pal['note_b'], 1.2))
        p.setBrush(QBrush(pal['note_f']))
        p.drawPath(_rr(x, y, w, h, 8))
        p.setPen(QPen(pal['note_b'], 3))
        p.drawLine(QPointF(x + 3, y + 6), QPointF(x + 3, y + h - 6))
        _text_at(p, n['_lines'], x + MARGIN_X + 5, y + L.pad, pal['note_t'], L.f, L.line_hs, L)
        return

    if k == 'title':
        p.setPen(QPen(pal['title_b'], 1.2))
        p.setBrush(QBrush(pal['title_f']))
        p.drawPath(_rr(x, y, w, h, 7))
        p.setPen(QPen(pal['title_b'], 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(x + 1, y + 6), QPointF(x + 1, y + h - 6))
        _text_at(p, n['_lines'], x, y + L.pad + 2, pal['title_t'], L.fb, L.line_hs, L,
                 center_w=w)
        return

    if k == 'sub':
        fm = L.fmb
        tw = max(fm.horizontalAdvance(ln) for ln in n['_lines'])
        cw = min(max(tw + MARGIN_X * 4, 90), w * 0.7)
        cx = x + (w - cw) / 2
        p.setPen(QPen(pal['sub_b'], 1.4, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(_rr(cx, y, cw, h, 8))
        _text_at(p, n['_lines'], cx + MARGIN_X, y + L.pad, pal['sub_t'], L.fb, L.line_hs, L,
                 center_w=cw - MARGIN_X * 2)
        return

    if k == 'dec':
        head_h = n['_head_h']
        _paint_dec_head(p, n, x, y, head_h, L, pal)
        if n.get('_compact'):
            _paint_dec_compact(p, n, x, y, head_h, L, pal)
            return
        # 分支轨道：头底部 → 水平轨 → 每列标签胶囊 → 子列
        rail_y = y + n['_head_h'] + RAIL_DROP
        mid = x + w / 2
        _vline(p, mid, y + head_h, rail_y, pal)
        xs = [x + b['_x'] + b['_w'] / 2 for b in n['branches']]
        _hline(p, min(xs), max(xs), rail_y, pal)
        # 分支列底色（视觉分组，极淡）
        col_bottom = max(y + b['_bottom'] for b in n['branches'])
        for b in n['branches']:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(246, 249, 252)))
            p.drawPath(_rr(x + b['_x'], rail_y - 4, b['_w'],
                           col_bottom - rail_y + 10, 8))
        max_bottom = rail_y + RAIL_DROP
        for b in n['branches']:
            bx = x + b['_x']
            bcx = bx + b['_w'] / 2
            _vline(p, bcx, rail_y, rail_y + RAIL_DROP + b['_pill_h'] / 2, pal)
            pill_y = rail_y + RAIL_DROP
            p.setPen(QPen(pal['branch_b'], 1.2))
            p.setBrush(QBrush(pal['branch_f']))
            fm = L.fmb
            lw = min(b['_w'] - 12, fm.horizontalAdvance(b['label']) + 28)
            p.drawPath(_capsule(bx + (b['_w'] - lw) / 2, pill_y, lw, b['_pill_h']))
            p.setPen(QPen(pal['step_t']))
            p.setFont(L.fb)
            p.drawText(QPointF(bx + (b['_w'] - fm.horizontalAdvance(b['label'])) / 2,
                               pill_y + b['_pill_h'] / 2 + L.fmb.ascent() / 2 - 3), b['label'])
            body_top = y + b['_body_top']
            _vline(p, bcx, pill_y + b['_pill_h'] / 2, body_top, pal)
            if b['_body_h']:
                _paint_stack(p, b['nodes'], bx, body_top, L, pal)
            max_bottom = max(max_bottom, y + b['_bottom'])
        # 汇合轨道
        merge_y = max_bottom + RAIL_DROP / 2
        for b in n['branches']:
            _vline(p, x + b['_x'] + b['_w'] / 2, y + b['_bottom'], merge_y, pal)
        _hline(p, min(xs), max(xs), merge_y, pal)
        n['_exit_y'] = merge_y
        return

    if k == 'loop':
        bar_h = n['_head_h']
        p.setPen(QPen(pal['loop_b'], 1.2))
        p.setBrush(QBrush(pal['loop_f']))
        p.drawPath(_rr(x, y, w, h, 10))
        p.setPen(QPen(pal['loop_rail'], 4))
        p.drawLine(QPointF(x + 7, y + 12), QPointF(x + 7, y + h - 12))
        # 标题条
        bar_w = w - RAIL_BACK - LOOP_PAD
        p.setPen(QPen(pal['loop_rail'], 1.2))
        p.setBrush(QBrush(QColor(255, 255, 255, 175)))
        p.drawPath(_rr(x + LOOP_PAD, y + LOOP_PAD - 4, bar_w, bar_h, 7))
        p.setPen(QPen(pal['loop_t']))
        p.setFont(L.fb)
        # 标题按测量出的行数逐行画（测量多行、绘制单行会在长标题下越出围栏）
        ty = y + LOOP_PAD - 4 + (bar_h - len(n['_lines']) * L.line_hs) / 2
        for li, ln in enumerate(n['_lines']):
            p.drawText(QPointF(x + LOOP_PAD + 12, ty + L.line_hs * (li + 1) - L.descent),
                       ('↻ ' + ln) if li == 0 else ln)
        # 回边：体底部 → 右侧专用通道 → 回标题条（永不与主干交叉）
        body_bottom = y + n['_body_top'] + n['_body_h']
        ch_x = x + w - RAIL_BACK / 2
        p.setPen(QPen(pal['loop_rail'], 1.6, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(x + LOOP_PAD + bar_w / 2, body_bottom + 8), QPointF(ch_x, body_bottom + 8))
        p.drawLine(QPointF(ch_x, body_bottom + 8), QPointF(ch_x, y + LOOP_PAD - 4 + bar_h / 2))
        _hline(p, ch_x, x + LOOP_PAD + bar_w + 6, y + LOOP_PAD - 4 + bar_h / 2, pal)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(pal['loop_rail']))
        ay = y + LOOP_PAD - 4 + bar_h / 2
        tri = QPainterPath()
        tri.moveTo(x + LOOP_PAD + bar_w + 10, ay - 4)
        tri.lineTo(x + LOOP_PAD + bar_w + 10, ay + 4)
        tri.lineTo(x + LOOP_PAD + bar_w + 4, ay)
        tri.closeSubpath()
        p.drawPath(tri)
        # 循环体（入口箭头由标题条到体首元素，画在体栈之前）
        if n['_body_h']:
            _arrow(p, x + LOOP_PAD + bar_w / 2, y + LOOP_PAD - 4 + bar_h,
                   y + n['_body_top'], pal)
            _paint_stack(p, n['nodes'], x + LOOP_PAD, y + n['_body_top'], L, pal)
        return


# ── README（轻量排版：段落 / "- " 列表 / "## " 小节标题 / **粗体** 内联） ────
def _split_runs(text):
    """'a**b**c' → [('a',False),('b',True),('c',False)]。"""
    parts = str(text).split('**')
    runs = [(seg, i % 2 == 1) for i, seg in enumerate(parts)]
    return [r for r in runs if r[0] != ''] or [('', False)]


def _wrap_runs(text, fm, fmb, width):
    """按宽度换行 → [line, ...]，line=[(片段, bold), ...]。
    粗体段用粗体度量；CJK 逐字填行（原文没有空格就不造空格——run 边界/词边界
    都不补假空格），拉丁词整体换行、超长词逐字下切（下切逐行落盘，不丢中间行）。"""
    def adv(s, bold):
        return (fmb if bold else fm).horizontalAdvance(s)

    def is_word_char(ch):
        return ch.isascii() and (ch.isalnum() or ch in '_-./#?=&%+~:@')

    lines, cur, cur_w = [], [], 0.0

    def push_line():
        nonlocal cur, cur_w
        if cur:
            lines.append(cur)
        cur, cur_w = [], 0.0

    for seg, bold in _split_runs(text):
        i, n = 0, len(seg)
        while i < n:
            ch = seg[i]
            if ch == ' ':
                if cur:                      # 行首空格丢弃（换行点后的悬挂空格）
                    w = adv(' ', bold)
                    if cur_w + w > width:
                        push_line()
                    else:
                        cur.append((' ', bold))
                        cur_w += w
                i += 1
                continue
            if is_word_char(ch):
                j = i
                while j < n and is_word_char(seg[j]):
                    j += 1
                tok, nxt = seg[i:j], j
            else:
                tok, nxt = ch, i + 1         # CJK：单字为界，逐字填行
            tw = adv(tok, bold)
            if cur and cur_w + tw > width:
                push_line()
            if tw > width:                   # 单 token 超行宽（超长 URL 等）：逐字下切
                while i < nxt:
                    cw = adv(seg[i], bold)
                    if cur and cur_w + cw > width:
                        push_line()
                    cur.append((seg[i], bold))
                    cur_w += cw
                    i += 1
                continue
            cur.append((tok, bold))
            cur_w += tw
            i = nxt
    push_line()
    return lines or [[('', False)]]


def _readme_layout(text, fm, fmb, width):
    """→ [(kind, lines, font_or_None, space_after)]，kind∈head/para/item；lines 见 _wrap_runs。"""
    blocks = []
    for raw in str(text).split('\n'):
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith('## '):
            blocks.append(('head', _wrap(line[3:], fmb, width), None, 10))
        elif line.lstrip().startswith('- '):
            blocks.append(('item', _wrap_runs('• ' + line.lstrip()[2:], fm, fmb, width), None, 3))
        else:
            blocks.append(('para', _wrap_runs(line, fm, fmb, width), None, 3))
    return blocks


# ── 画布 ────────────────────────────────────────────────────────────────────
DOC_W = 900          # 逻辑宽度
MARGIN_TOP = 16
CANVAS_PAD = 18


class FlowCanvas(QWidget):
    """README + 流程图一体画布：矢量绘制、Ctrl+滚轮/按钮缩放、可导出 PNG。"""

    zoomChanged = Signal(float)   # 缩放变化（含 Ctrl+滚轮路径），宿主可同步百分比标签

    def __init__(self, items, readme='', parent=None):
        super().__init__(parent)
        self.items = items
        self.readme = readme or ''
        self.zoom = 1.0
        self._relayout()

    def _fonts(self):
        f = self.font()
        f.setPointSizeF(9.5)
        return f

    def set_zoom(self, z):
        self.zoom = max(0.5, min(2.2, z))
        self._relayout()
        self.zoomChanged.emit(self.zoom)

    def _relayout(self):
        self.L = Layout(self._fonts())
        fm = self.fm_ = QFontMetricsF(self.L.f)
        self.readme_blocks = _readme_layout(self.readme, fm, self.L.fmb,
                                            DOC_W - CANVAS_PAD * 2 - 8)
        rh = CANVAS_PAD
        for kind, lines, _f, space in self.readme_blocks:
            lh = self.L.line_hs if kind == 'head' else self.L.line_h + 2
            rh += len(lines) * lh + space
        self.readme_h = rh + (16 if self.readme_blocks else 0)
        if self.items:
            self.nodes, self.doc_h, self.doc_w = self.L.doc(self.items, DOC_W - CANVAS_PAD * 2)
        else:
            self.nodes, self.doc_h, self.doc_w = [], 0, DOC_W - CANVAS_PAD * 2
        self.doc_h_total = self.readme_h + self.doc_h + CANVAS_PAD
        # 深嵌套图固有最小宽可能超过默认画布：按需加宽（只向右扩展）
        self.canvas_w = max(DOC_W, self.doc_w + CANVAS_PAD * 2)
        self.setFixedSize(int(self.canvas_w * self.zoom) + 4,
                          max(int(self.doc_h_total * self.zoom) + 4, 40))
        self.update()

    def _draw_readme(self, p, y):
        """公共绘制（屏幕与导出同路径）；返回结束 y。"""
        for kind, lines, _f, space in self.readme_blocks:
            if kind == 'head':
                lh = self.L.line_hs
                p.setFont(self.L.fb)
                p.setPen(QPen(PAL['readme_h']))
                for i, ln in enumerate(lines):
                    p.drawText(QPointF(CANVAS_PAD, y + lh * (i + 1) - self.L.descent), ln)
                y += len(lines) * lh + space
            else:
                lh = self.L.line_h + 2
                for i, line in enumerate(lines):
                    x = CANVAS_PAD
                    base = y + lh * (i + 1) - self.L.descent
                    for seg, bold in line:
                        font = self.L.fb if bold else self.L.f
                        p.setFont(font)
                        p.setPen(QPen(PAL['readme_t'] if kind == 'para' else PAL['readme_h']))
                        fmq = QFontMetricsF(font)
                        p.drawText(QPointF(x, base), seg)
                        x += fmq.horizontalAdvance(seg)
                        p.setFont(self.L.f)
                    p.setFont(self.L.f)
                y += len(lines) * lh + space
        return y

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.scale(self.zoom, self.zoom)
        p.fillRect(QRectF(0, 0, self.canvas_w, self.doc_h_total), self.palette().window())
        y = self._draw_readme(p, CANVAS_PAD)
        if self.nodes:
            _paint_stack(p, self.nodes, CANVAS_PAD, y, self.L)
        p.end()

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = ev.angleDelta().y()
            self.set_zoom(self.zoom + (0.1 if delta > 0 else -0.1))
            ev.accept()
        else:
            super().wheelEvent(ev)

    def export_png(self, path, scale=2.0):
        """离屏渲染整张画布（与屏幕绘制同路径），供保存/测试。"""
        # QImage 高/宽上限 32768：超长文档自动降 scale，避免静默保存失败
        limit = 30000.0
        scale = max(0.5, min(scale, limit / max(self.doc_h_total, 1.0),
                             limit / max(self.canvas_w, 1.0)))
        img = QImage(int(self.canvas_w * scale) + 4, int(self.doc_h_total * scale) + 4,
                     QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor('white'))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.scale(scale, scale)
        y = self._draw_readme(p, CANVAS_PAD)
        if self.nodes:
            _paint_stack(p, self.nodes, CANVAS_PAD, y, self.L)
        p.end()
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        return img.save(path)


def render_flow_png(items, path, readme='', scale=2.0, app=None):
    """离屏渲染一张流程图 PNG（测试/导出用；app=None 时自动建 QApplication）。"""
    from PySide6.QtWidgets import QApplication
    app = app or QApplication.instance() or QApplication(sys.argv[:1])
    c = FlowCanvas(items, readme)
    ok = c.export_png(path, scale)
    return ok, c.doc_h_total
