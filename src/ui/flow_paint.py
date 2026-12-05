"""流程图绘制层：调色板、几何常量与节点绘制原语（QPainter 矢量自绘）。

度量/定位（写 _y/_w/_h 等 _ 前缀字段）在 flowchart.py 的 Layout；本模块按
这些字段把节点画出来——度量与绘制分离，屏幕与导出 PNG 走同一条离屏路径。
除流程节点外还画「参考数据表」（任务声明的 FLOW_TABLES，如奖励档位表）。
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetricsF, QPainterPath, QPen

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
LABEL_W = 92          # 纵向分支布局的标签胶囊最小宽（放不下最长分支标签时按标签加宽）
LABEL_PAD = 28        # 分支标签胶囊的文字两侧留白（横向分列与纵向分支同款）
COMPACT_GUTTER = 20   # 纵向分支布局右侧的汇合落线专用通道（落线穿块是重叠缺陷）
RAIL_DROP = 20        # 分支轨道下落长度
RAIL_BACK = 20        # 循环回边通道宽
LOOP_PAD = 12         # 循环围栏内边距
CAPSULE_MIN_W = 96
TABLE_PAD_X = 10      # 参考数据表：单元格左右内边距
TABLE_PAD_Y = 4       # 参考数据表：单元格上下内边距
TABLE_GAP = 18        # 参考数据表与下一块的间距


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
            prev = (ox + n['_w'] / 2, top + n['_merge_y'])
        elif n['kind'] == 'loop':
            prev = (ox + n['_w'] / 2, top + n['_h'])
        else:
            prev = (ox + n['_w'] / 2, top + n['_h'])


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
    """列宽不足时的纵向分支布局：标签胶囊在左轨，分支体占满剩余宽度纵向排列。
    标签列宽由 Layout 按本节点最长的分支标签定（_label_w）。"""
    label_w = n['_label_w']
    rail_x = x + MARGIN_X + label_w / 2
    body_x = x + MARGIN_X + label_w + 6
    body_w = n['branches'][0]['_body_w']
    cx = body_x + body_w / 2
    last = n['branches'][-1]
    # 左轨：从头底贯穿到最后一个胶囊中心（胶囊随后盖在轨上）
    _vline(p, rail_x, y + head_h, y + last['_blk_y'] + last['_pill_h'] / 2, pal)
    for b in n['branches']:
        pill_y = y + b['_blk_y']
        cy = pill_y + b['_pill_h'] / 2
        # 标签胶囊（左对齐，同节点各分支等宽）
        p.setPen(QPen(pal['branch_b'], 1.2))
        p.setBrush(QBrush(pal['branch_f']))
        p.drawPath(_capsule(x + MARGIN_X, pill_y, label_w, b['_pill_h']))
        p.setPen(QPen(pal['step_t']))
        p.setFont(L.fb)
        p.drawText(QPointF(x + MARGIN_X + (label_w - L.fmb.horizontalAdvance(b['label'])) / 2,
                           cy + L.fmb.ascent() / 2 - 3), b['label'])
        body_top = y + b['_body_top']
        if b['_body_h']:
            # 进体：胶囊右缘水平右向箭头直入分支体左缘（纵向布局体在胶囊右侧）
            _hline(p, x + MARGIN_X + label_w, body_x - 1, cy, pal)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(pal['arrow']))
            tri = QPainterPath()
            tri.moveTo(body_x - 5, cy - 7)
            tri.lineTo(body_x - 5, cy + 7)
            tri.lineTo(body_x, cy)
            tri.closeSubpath()
            p.drawPath(tri)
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
            _hline(p, x + MARGIN_X + label_w, drop_x, bottom, pal)
        _vline(p, drop_x, bottom, merge_y, pal)
    _hline(p, drop_x, mid, merge_y, pal)


def _paint_node(p, n, ox, oy, L, pal):
    k = n['kind']
    x, y, w, h = ox, oy + n['_y'], n['_w'], n['_h']

    if k in ('start', 'end'):
        cw = n.get('_capsule_w') or CAPSULE_MIN_W
        cx = x + (w - cw) / 2
        f, b, t = ((pal['start_f'], pal['start_b'], pal['start_t']) if k == 'start'
                   else (pal['end_f'], pal['end_b'], pal['end_t']))
        p.setPen(QPen(b, 1.5))
        p.setBrush(QBrush(f))
        p.drawPath(_capsule(cx, y, cw, h))
        _text_at(p, n['_lines'], cx + MARGIN_X, y + L.pad, t, L.fb, L.line_hs, L, center_w=cw - MARGIN_X * 2)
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
            lw = min(b['_w'] - 12, fm.horizontalAdvance(b['label']) + LABEL_PAD)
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


def _paint_table(p, t, x, y, L, pal=PAL):
    """参考数据表：标题 → 网格（表头行 / 单格分组带 / 斑马纹数据行）→ 说明框。
    度量字段（_cols/_row_h/_title_h/_grid_h/_note_h/_w/_doc_w）由 Layout.table 写入；
    说明框占满版心宽，网格按内容自然宽靠左。"""
    if t['_title']:
        _text_at(p, t['_title'], x, y, pal['readme_h'], L.fb, L.line_hs, L)
    gy = y + t['_title_h']
    xs = [x]
    for w in t['_cols']:
        xs.append(xs[-1] + w)
    tw, ncol, rh = xs[-1] - x, len(t['_cols']), t['_row_h']
    rows = [(t['columns'], pal['title_f'], pal['title_b'], pal['title_t'], L.fb, False)]
    zebra = False
    for row in t['rows']:
        if len(row) == 1 and ncol > 1:                    # 单格行=跨全宽的分组带
            rows.append(([str(row[0])], pal['branch_f'], pal['branch_b'], pal['readme_h'],
                         L.fb, True))
            continue
        zebra = not zebra
        fill = QColor(247, 250, 253) if zebra else QColor('white')
        rows.append((list(row), fill, pal['branch_b'], pal['readme_t'], L.f, False))
    for i, (cells, fill, pen, color, font, group) in enumerate(rows):
        ry = gy + i * rh
        p.setPen(QPen(pen, 1.0))
        p.setBrush(QBrush(fill))
        p.drawRect(QRectF(x, ry, tw, rh))
        if group:
            _text_at(p, cells[:1], x + MARGIN_X, ry + TABLE_PAD_Y, color, font, L.line_h, L)
            continue
        p.setPen(QPen(pal['branch_b'], 1.0))
        for c in range(1, ncol):
            p.drawLine(QPointF(xs[c], ry + 1), QPointF(xs[c], ry + rh - 1))
        for c, cell in enumerate(cells[:ncol]):
            _text_at(p, [str(cell)], xs[c], ry + TABLE_PAD_Y, color, font, L.line_h, L,
                     center_w=t['_cols'][c])
    if t['_note']:
        ny = gy + t['_grid_h'] + 8
        p.setPen(QPen(pal['note_b'], 1.2))
        p.setBrush(QBrush(pal['note_f']))
        p.drawPath(_rr(x, ny, t['_doc_w'], t['_note_h'], 8))
        p.setPen(QPen(pal['note_b'], 3))
        p.drawLine(QPointF(x + 3, ny + 6), QPointF(x + 3, ny + t['_note_h'] - 6))
        _text_at(p, t['_note'], x + MARGIN_X + 5, ny + L.pad, pal['note_t'], L.f, L.line_hs, L)
