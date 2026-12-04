"""流程图文本层：CJK 判定、按宽换行（普通/粗体 run 混排）、README 轻量排版。

纯度量函数：fm/fmb 只要求 horizontalAdvance 接口（可用假度量做单元测试），
不含 Qt 控件依赖；由 flowchart.py 的 Layout/FlowCanvas 调用。
"""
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
    """→ [(kind, lines, space_after)]，kind∈head/para/item；lines 见 _wrap_runs。"""
    blocks = []
    for raw in str(text).split('\n'):
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith('## '):
            blocks.append(('head', _wrap(line[3:], fmb, width), 10))
        elif line.lstrip().startswith('- '):
            blocks.append(('item', _wrap_runs('• ' + line.lstrip()[2:], fm, fmb, width), 3))
        else:
            blocks.append(('para', _wrap_runs(line, fm, fmb, width), 3))
    return blocks
