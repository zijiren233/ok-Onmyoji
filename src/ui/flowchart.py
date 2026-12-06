# -*- coding: utf-8 -*-
"""任务流程图渲染器（QPainter 矢量自绘）。

布局采用结构化排版：顺序栈逐行排布、分支用等宽子列或纵向轨道、循环用带
左侧导轨的围栏；导出 PNG 与屏幕绘制走同一条离屏渲染路径。
画布自上而下：README 说明 → 参考数据表（任务可选声明）→ 流程图。
本模块负责度量与定位（Layout）与画布部件（FlowCanvas）；文本换行见
src/ui/flow_text.py，调色板与节点/表格绘制见 src/ui/flow_paint.py。
DSL 定义与归一化见 src/ui/flow_dsl.py。
"""
import os
import sys

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from src.ui.flow_dsl import normalize
from src.ui.flow_paint import (BRANCH_GAP, CAPSULE_MIN_W, COMPACT_GUTTER, GAP_V,
                               LABEL_PAD, LABEL_W, LOOP_PAD, MARGIN_X, MIN_COL_W, PAL,
                               RAIL_BACK, RAIL_DROP, TABLE_GAP, TABLE_PAD_X, TABLE_PAD_Y,
                               _paint_stack, _paint_table)
from src.ui.flow_text import _readme_layout, _wrap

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
                y += GAP_V
        return y

    def _label_w(self, n):
        """纵向分支布局的标签列宽：放得下本节点最长的分支标签（文字+胶囊留白），
        不短于 LABEL_W——固定宽时长标签会溢出胶囊。"""
        widest = max((self.fmb.horizontalAdvance(str(b['label'])) for b in n['branches']), default=0)
        return max(LABEL_W, widest + LABEL_PAD)

    def _minw(self, n):
        """节点固有最小宽度（保证文字不被压成一字一行的下限），自底向上汇总：
        判断节点取「横向分列需要」与「纵向分支需要」里较小的那种布局的需求宽。"""
        if n['kind'] == 'dec':
            nb = len(n['branches'])
            bmins = [max(self._minw_stack(b['nodes']), MIN_COL_W) for b in n['branches']]
            h_need = sum(bmins) + BRANCH_GAP * (nb - 1) + MARGIN_X * 2 + 30   # 横向分列需要的宽
            # 纵向分支需要的宽（标签列按最长分支标签）
            c_need = self._label_w(n) + MARGIN_X * 2 + 6 + COMPACT_GUTTER + max(bmins)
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
            label_w = n['_label_w'] = self._label_w(n)
            body_w = max(width - label_w - MARGIN_X * 2 - 6 - COMPACT_GUTTER, max(bmins))
            n['_w'] = body_w + label_w + MARGIN_X * 2 + 6 + COMPACT_GUTTER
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
        inner = width - MARGIN_X * 2 - 30
        n['_lines'] = _wrap(n['text'], self.fmb, inner)
        n['_w'] = width
        head_h = self.pad * 2 + len(n['_lines']) * self.line_hs
        n['_head_h'] = head_h
        rail_y = head_h + RAIL_DROP            # 相对节点原点
        pill_h = self.line_hs + 10
        max_bottom = rail_y + RAIL_DROP + pill_h   # 空分支列到此为止
        # 各列先拿足自己的最小宽，余量均分：等宽切分会让嵌套深的列装不下自己的内容、
        # 溢出节点右缘（此处 width ≥ h_need，余量非负）
        spare = max(0.0, width - BRANCH_GAP * (nb - 1) - sum(bmins)) / nb
        left = 0.0
        for b, bmin in zip(n['branches'], bmins, strict=True):
            b['_x'] = left
            b['_w'] = bmin + spare
            b['_pill_h'] = pill_h
            body_top = rail_y + RAIL_DROP + pill_h + 12
            b['_body_top'] = body_top
            b['_body_h'] = self._stack(b['nodes'], b['_w'])
            b['_bottom'] = body_top + b['_body_h']
            max_bottom = max(max_bottom, b['_bottom'])
            left += b['_w'] + BRANCH_GAP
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

    def table(self, t, width):
        """参考数据表度量 → 总高。列宽=本列最宽内容+内边距（自然宽靠左，超版心才等比压扁）；
        单格行=跨全宽的分组带，不参与列宽；说明文字按版心宽换行。写 _cols/_w/_doc_w/
        _title/_title_h/_row_h/_grid_h/_note/_note_h/_h。"""
        cols = t['columns']
        w = [self.fmb.horizontalAdvance(str(c)) for c in cols]
        for row in t['rows']:
            for i, cell in enumerate(row[:len(cols)] if len(row) > 1 else ()):
                w[i] = max(w[i], self.fm.horizontalAdvance(str(cell)))
        natural = sum(w) + TABLE_PAD_X * 2 * len(cols)
        shrink = min(1.0, width / natural) if natural else 1.0
        t['_cols'] = [(v + TABLE_PAD_X * 2) * shrink for v in w]
        t['_w'] = sum(t['_cols'])
        t['_doc_w'] = width
        t['_title'] = _wrap(t['title'], self.fmb, width) if t.get('title') else []
        t['_title_h'] = len(t['_title']) * self.line_hs + (6 if t['_title'] else 0)
        t['_row_h'] = self.line_h + TABLE_PAD_Y * 2
        t['_grid_h'] = (1 + len(t['rows'])) * t['_row_h']     # 表头行 + 数据行/分组带
        t['_note'] = (_wrap(t['note'], self.fm, width - MARGIN_X * 2 - 5)
                      if t.get('note') else [])
        t['_note_h'] = self.pad * 2 + len(t['_note']) * self.line_hs if t['_note'] else 0
        t['_h'] = t['_title_h'] + t['_grid_h'] + (8 + t['_note_h'] if t['_note'] else 0)
        return t['_h']


# ── 画布 ────────────────────────────────────────────────────────────────────
DOC_W = 900          # 逻辑宽度
CANVAS_PAD = 18


class FlowCanvas(QWidget):
    """README + 参考数据表 + 流程图一体画布：矢量绘制、Ctrl+滚轮/按钮缩放、可导出 PNG。"""

    zoomChanged = Signal(float)   # 缩放变化（含 Ctrl+滚轮路径），宿主可同步百分比标签

    # 结构不合规的表直接忽略（坏数据不能让整个「流程」页签打不开）
    @staticmethod
    def _valid_tables(tables):
        return [t for t in (tables or [])
                if isinstance(t, dict) and t.get('columns') and t.get('rows')]

    def __init__(self, items, readme='', tables=None, parent=None):
        super().__init__(parent)
        self.items = items
        self.readme = readme or ''
        self.tables = self._valid_tables(tables)
        self.zoom = 1.0
        self._relayout()

    def _fonts(self):
        f = self.font()
        f.setPointSizeF(9.5)
        return f

    def set_zoom(self, z):
        zoom = max(0.5, min(2.2, z))
        if zoom != self.zoom:
            self.zoom = zoom
            self._resize_canvas()
            self.zoomChanged.emit(zoom)

    def _relayout(self):
        self.L = Layout(self._fonts())
        fm = QFontMetricsF(self.L.f)
        self.readme_blocks = _readme_layout(self.readme, fm, self.L.fmb,
                                            DOC_W - CANVAS_PAD * 2 - 8)
        rh = CANVAS_PAD
        for kind, lines, space in self.readme_blocks:
            lh = self.L.line_hs if kind == 'head' else self.L.line_h + 2
            rh += len(lines) * lh + space
        self.readme_h = rh + (16 if self.readme_blocks else 0)
        self.tables_h = sum(self.L.table(t, DOC_W - CANVAS_PAD * 2) + TABLE_GAP
                            for t in self.tables)
        if self.items:
            self.nodes, self.doc_h, self.doc_w = self.L.doc(self.items, DOC_W - CANVAS_PAD * 2)
        else:
            self.nodes, self.doc_h, self.doc_w = [], 0, DOC_W - CANVAS_PAD * 2
        self.doc_h_total = self.readme_h + self.tables_h + self.doc_h + CANVAS_PAD
        # 深嵌套图固有最小宽可能超过默认画布：按需加宽（只向右扩展）；参考表超宽同理
        self.canvas_w = max(DOC_W, self.doc_w + CANVAS_PAD * 2,
                            *(t['_w'] + CANVAS_PAD * 2 for t in self.tables))
        self._resize_canvas()

    def _resize_canvas(self):
        self.setFixedSize(int(self.canvas_w * self.zoom) + 4,
                          max(int(self.doc_h_total * self.zoom) + 4, 40))
        self.update()

    def _draw_readme(self, p, y):
        """公共绘制（屏幕与导出同路径）；返回结束 y。"""
        for kind, lines, space in self.readme_blocks:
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

    def _draw_doc(self, p):
        """整篇自上而下：README → 参考数据表 → 流程图（屏幕与导出同一条路径）。"""
        y = self._draw_readme(p, CANVAS_PAD)
        for t in self.tables:
            _paint_table(p, t, CANVAS_PAD, y, self.L)
            y += t['_h'] + TABLE_GAP
        if self.nodes:
            _paint_stack(p, self.nodes, CANVAS_PAD, y, self.L)

    def paintEvent(self, ev):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            p.scale(self.zoom, self.zoom)
            p.fillRect(QRectF(0, 0, self.canvas_w, self.doc_h_total), QColor('white'))  # 与 export_png 同底
            self._draw_doc(p)
        finally:
            # 绘制中途抛异常（缺名/缺字体等）也必须 end()：活动 QPainter 连同设备
            # 被 GC 回收时 Qt 直接 abort 整个进程，可恢复异常会变成不可诊断崩溃
            p.end()

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = ev.angleDelta().y()
            self.set_zoom(self.zoom + (0.1 if delta > 0 else -0.1))
            ev.accept()
        else:
            super().wheelEvent(ev)

    def export_png(self, path, scale=2.0):
        """离屏渲染整张画布（与屏幕绘制同路径），供保存/测试；path=None 只渲染不保存。"""
        # QImage 高/宽上限 32768：超长文档自动降 scale，避免静默保存失败
        limit = 30000.0
        scale = max(0.5, min(scale, limit / max(self.doc_h_total, 1.0),
                             limit / max(self.canvas_w, 1.0)))
        img = QImage(int(self.canvas_w * scale) + 4, int(self.doc_h_total * scale) + 4,
                     QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor('white'))
        p = QPainter(img)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            p.scale(scale, scale)
            self._draw_doc(p)
        finally:
            # 同 paintEvent：异常路径必须 end()，否则 GC 回收活动 painter 时进程直接 abort
            p.end()
        if path is None:       # 只校验能否渲染（tools/export_flowcharts.py --check）：不落盘
            return True
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        return img.save(path)


def render_flow_png(items, path, readme='', scale=2.0, app=None, tables=None):
    """离屏渲染一张流程图 PNG（测试/导出用；app=None 时自动建 QApplication）。"""
    from PySide6.QtWidgets import QApplication
    app = app or QApplication.instance() or QApplication(sys.argv[:1])
    c = FlowCanvas(items, readme, tables)
    ok = c.export_png(path, scale)
    return ok, c.doc_h_total
