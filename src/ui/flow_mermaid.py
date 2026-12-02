# -*- coding: utf-8 -*-
"""Mermaid 流程图渲染器（主路径）：把 FLOW_CHART DSL 转为 mermaid flowchart TD，
由 QtWebEngine 渲染。

内嵌离线 mermaid.min.js（约 2.5MB），不依赖网络；dagre 引擎负责布局与连线。
建议在 QApplication 创建前导入 QtWebEngineWidgets（由 src/bootstrap 在 ok.OK()
前完成探测）；QtWebEngine 不可用时由 flow_patch 回退到 src/ui/flowchart.py。
DSL 规范见 src/ui/flow_dsl.py。
"""

import hashlib
import html as _html
import logging
import os
import re
import tempfile
import time

logger = logging.getLogger('ok')

_ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')
MERMAID_JS = os.path.join(_ASSETS, 'mermaid.min.js')


def webengine_available():
    """探测 QtWebEngine 是否可用（不可用时由调用方回退到自绘 FlowCanvas）。"""
    try:
        from PySide6 import QtWebEngineWidgets  # noqa: F401
        return True
    except Exception:
        return False


# ── DSL → mermaid 源码 ───────────────────────────────────────────────────────

_WORD = re.compile(r'[A-Za-z0-9_\-./#?=&%+~:@]+')


def _label(text, every=22):
    """标签软换行：CJK 按字数折行、拉丁词整词不拆；逐行 HTML 转义后用 <br/> 拼接
    （mermaid htmlLabels 直接渲染这些标签，转义后的实体是安全的）。"""
    text = str(text)
    out, line, width = [], [], 0
    i = 0
    while i < len(text):
        m = _WORD.match(text, i)
        chunk = m.group(0) if m else text[i]
        if line and width + len(chunk) > every:
            out.append(''.join(line))
            line, width = [], 0
        line.append(chunk)
        width += len(chunk)
        i += len(chunk)
    if line:
        out.append(''.join(line))
    return '<br/>'.join(_html.escape(s, quote=True) for s in out)


class _Gen:
    """归一化 DSL 树 → mermaid 语句。

    _emit(nodes, cont, indent) 发射一个顺序栈并把它内部的连线全部接好：
    - cont：本栈结束后流向的节点 id（None=图末尾，栈尾保持未连接并在返回值里给出）；
    - 返回 (entry, tails, has_end)：entry 是栈入口（上游连它），tails 是 cont 为
      None 时仍未连接的出口源，has_end 表示栈内含终止节点；
    - 判断（dec）先递归发射「剩余部分」拿到它的入口作为分支汇合点，分支体各自流向
      那个入口；循环（loop）同样先发射剩余，循环体的尾出两条边：虚线回边到体首 +
      实线出口到剩余入口。
    """

    def __init__(self):
        self.lines = []
        self.n = 0
        self.loops = 0

    def nid(self):
        self.n += 1
        return f'x{self.n}'

    def edge(self, a, b, indent, label=None, dashed=False):
        if not a or not b or a == b:
            return
        arrow = '-.->' if dashed else '-->'
        lab = ''
        if label is not None and str(label) != '':
            lab = f'|{_html.escape(str(label), quote=True)}|'
        self.lines.append(f'{indent}{a} {arrow}{lab} {b}')

    def node(self, kind, n, indent='    '):
        i = self.nid()
        t = _label(n['text'])
        desc = n.get('desc')
        if desc:
            t = t + '<br/><small>' + _label(desc, every=26) + '</small>'
        if kind in ('start', 'end'):
            shape = f'{i}(["{t}"]):::{"st" if kind == "start" else "en"}'
        elif kind == 'dec':
            shape = f'{i}{{"{t}"}}:::dc'
        elif kind == 'title':
            shape = f'{i}[["{t}"]]:::tt'
        elif kind == 'note':
            shape = f'{i}>"{t}"]:::nt'
        elif kind == 'sub':
            shape = f'{i}["{t}"]:::sb'
        else:  # step
            shape = f'{i}["{t}"]:::sp'
        self.lines.append(f'{indent}{shape}')
        return i

    def _emit(self, nodes, cont, indent='    '):
        entry = None
        tails = []          # 上游尚未连接的出口源（栈首前为空=本栈是图入口）
        has_end = False
        i = 0
        while i < len(nodes):
            n = nodes[i]
            k = n['kind']
            if k == 'dec':
                rest = nodes[i + 1:]
                if rest:
                    rest_entry, rest_tails, rest_end = self._emit(rest, cont, indent)
                    target = rest_entry if rest_entry else cont
                else:
                    rest_entry, rest_tails, rest_end = None, [], False
                    target = cont
                did = self.node('dec', n, indent)
                for p in tails:
                    self.edge(p, did, indent)
                if entry is None:
                    entry = did
                for br in n['branches']:
                    label = br['label']
                    body = br['nodes']
                    b_entry, b_tails, b_end = self._emit(body, target, indent)
                    if b_entry is not None:
                        self.edge(did, b_entry, indent, label=label)
                        if not target:
                            tails.extend(b_tails)
                    else:
                        # 空分支：判断节点直接流向汇合点
                        self.edge(did, target, indent, label=label)
                has_end = has_end or rest_end
                tails = rest_tails
                i = len(nodes)
                continue
            if k == 'loop':
                rest = nodes[i + 1:]
                if rest:
                    rest_entry, rest_tails, rest_end = self._emit(rest, cont, indent)
                else:
                    rest_entry, rest_tails, rest_end = cont, [], False
                lid = f'L{self.loops}'
                self.loops += 1
                self.lines.append(f'{indent}subgraph {lid}["↻ {_label(n["text"])}"]')
                b_entry, b_tails, b_end = self._emit(n['nodes'], None, indent + '    ')
                self.lines.append(f'{indent}end')
                self.lines.append(f'{indent}style {lid} '
                                  f'fill:#F4FAF9,stroke:#9BD3CD,color:#14655F;')
                for p in tails:
                    self.edge(p, b_entry, indent)
                if entry is None:
                    entry = b_entry
                for bt in b_tails:
                    self.edge(bt, b_entry, indent, dashed=True)   # 回边：体尾 → 体首
                    if rest_entry:
                        self.edge(bt, rest_entry, indent)          # 出口：体尾 → 后续
                tails = rest_tails
                has_end = has_end or b_end or rest_end
                i = len(nodes)
                continue
            nid = self.node(k, n, indent)
            for p in tails:
                self.edge(p, nid, indent)
            if entry is None:
                entry = nid
            if k == 'end':
                tails = []          # end 吸收流程：终止节点不外连（DSL 中 end 后无同级节点）
                has_end = True
            else:
                tails = [nid]
            i += 1
        if cont:
            for p in tails:
                self.edge(p, cont, indent)
            tails = []
        return entry, tails, has_end


def to_mermaid(items):
    """FLOW_CHART DSL → mermaid 源码；翻译异常返回空串（页面会显示错误提示，不炸）。"""
    g = _Gen()
    try:
        from src.ui.flow_dsl import normalize
        g.lines.append('flowchart TD')
        g._emit(normalize(items), None)
        return '\n'.join(g.lines)
    except Exception as e:
        logger.warning(f'FLOW_CHART 转 mermaid 失败：{e}')
        return ''


# ── README（轻量 Markdown）→ HTML ────────────────────────────────────────────

def readme_to_html(readme):
    if not readme:
        return ''

    def inline(t):
        parts = str(t).split('**')
        out = []
        for i, p in enumerate(parts):
            esc = _html.escape(p)
            out.append(f'<b>{esc}</b>' if i % 2 == 1 else esc)
        return ''.join(out)

    rows, in_list = [], False

    def close_list():
        nonlocal in_list
        if in_list:
            rows.append('</ul>')
            in_list = False

    for raw in str(readme).split('\n'):
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith('## '):
            close_list()
            rows.append(f'<h2>{inline(line[3:])}</h2>')
        elif line.lstrip().startswith('- '):
            if not in_list:
                rows.append('<ul style="list-style:disc;padding-left:18px;margin:4px 0">')
                in_list = True
            rows.append(f'<li>{inline(line.lstrip()[2:])}</li>')
        else:
            close_list()
            rows.append(f'<p>{inline(line)}</p>')
    close_list()
    return ''.join(rows)


# ── 页面 HTML（mermaid.min.js 内嵌，完全离线） ────────────────────────────────

_PAGE_TPL = """<!doctype html>
<html><head><meta charset="utf-8">
<style>
  body { margin:0; padding:10px 14px 26px; background:#fff; color:#33475C;
         font-family:'Microsoft YaHei','PingFang SC',sans-serif; }
  .readme h2 { color:#1F3B57; font-size:15px; margin:10px 0 4px; }
  .readme p  { font-size:13px; line-height:1.55; margin:4px 0; }
  .readme li { font-size:13px; line-height:1.55; margin:2px 0; }
  .readme b  { color:#1F3B57; }
  .readme ul { margin:4px 0; }
  .mwrap     { margin-top:6px; }
  .mermaid   { display:flex; justify-content:flex-start; }
  #hint      { color:#8FA3B0; font-size:12px; padding:20px 4px; }
</style></head>
<body>
<div class="readme">__README__</div>
<div class="mwrap">
<div id="hint">流程图渲染中…</div>
<pre class="mermaid">
__CHART__
</pre>
</div>
<script>window.__errors=[];window.onerror=function(m){window.__errors.push(String(m));return false;};</script>
<script>__MERMAID_JS__</script>
<script>
mermaid.initialize({ startOnLoad:false, theme:'base',
  fontFamily:"Microsoft YaHei, PingFang SC, sans-serif",
  themeVariables:{ primaryColor:'#EDF3FB', primaryBorderColor:'#3B6EA5',
    primaryTextColor:'#22405E', lineColor:'#6B8494', fontSize:'14px' },
  flowchart:{ useMaxWidth:false, htmlLabels:true, curve:'basis',
              nodeSpacing:36, rankSpacing:46, padding:10 } });
mermaid.run({ querySelector:'.mermaid' }).then(function() {
  var h = document.getElementById('hint');
  if (h) h.style.display = 'none';
  window.__ready = true;
}).catch(function(e) {
  var h = document.getElementById('hint');
  if (h) h.textContent = '流程图渲染失败：' + e;
  window.__ready = true;
});
window.__exportPNG = function(scale) {
  var svg = document.querySelector('.mermaid svg');
  if (!svg) return Promise.resolve('ERR');
  return new Promise(function(res) {
    var r = svg.getBoundingClientRect();
    var xml = new XMLSerializer().serializeToString(svg);
    var img = new Image();
    img.onload = function() {
      var c = document.createElement('canvas');
      c.width = Math.round(r.width * scale);
      c.height = Math.round(r.height * scale);
      var ctx = c.getContext('2d');
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      res(c.toDataURL('image/png'));
    };
    img.onerror = function() { res('ERR'); };
    img.src = 'data:image/svg+xml;base64,' + btoa(unescape(encodeURIComponent(xml)));
  });
};
</script>
</body></html>
"""


def build_page_html(readme, chart):
    with open(MERMAID_JS, 'r', encoding='utf-8') as f:
        js = f.read()
    # 内嵌 <script> 的字面量 </script> 会提前闭合标签——标准转义写法
    js = js.replace('</script>', '<\\/script>')
    doc = (_PAGE_TPL
           .replace('__README__', readme_to_html(readme))
           .replace('__CHART__', chart)
           .replace('__MERMAID_JS__', js))
    return doc


def _prune_page_cache(d, max_age_days=7, threshold=20):
    """目录文件数超过阈值时清理过期缓存页（轻量保护，异常只告警不上抛——渲染热路径）。"""
    try:
        names = os.listdir(d)
        if len(names) <= threshold:
            return
        cutoff = time.time() - max_age_days * 86400
        removed = 0
        for name in names:
            p = os.path.join(d, name)
            try:
                if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                    os.remove(p)
                    removed += 1
            except OSError:
                continue
        if removed:
            logger.info(f'流程图缓存清理：移除 {removed} 个过期文件')
    except Exception as e:
        logger.warning(f'流程图缓存清理失败（忽略）：{e}')


def cache_page_html(readme, chart):
    """把整页（含 mermaid.min.js）写到临时缓存文件并返回本地路径。
    QWebEngine 的 setHtml 走 data: URL 有 2MB 上限，mermaid.min.js 超了——落盘加载没有限制。"""
    doc = build_page_html(readme, chart)
    key = hashlib.md5(doc.encode('utf-8')).hexdigest()[:16]
    d = os.path.join(tempfile.gettempdir(), 'ok_onmyoji_flow')
    os.makedirs(d, exist_ok=True)
    _prune_page_cache(d)
    path = os.path.join(d, f'flow_{key}.html')
    if not os.path.exists(path):
        with open(path, 'w', encoding='utf-8') as f:
            f.write(doc)
    return path


# ── 页面控件 ─────────────────────────────────────────────────────────────────

def create_flow_page(items, readme=''):
    """→ (widget, page_api)：WebEngine 可用返回 MermaidFlowPage，否则 None（调用方回退）。"""
    if not webengine_available():
        return None
    from PySide6.QtCore import QByteArray, QTimer, Signal, QUrl, Qt
    from PySide6.QtWidgets import QWidget, QVBoxLayout
    from PySide6.QtGui import QImage

    class MermaidFlowPage(QWidget):
        zoomChanged = Signal(float)

        def __init__(self, items_, readme_, parent=None):
            super().__init__(parent)
            from PySide6.QtWebEngineWidgets import QWebEngineView
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            self.view = QWebEngineView()
            lay.addWidget(self.view)
            self._zoom = 1.0
            path = cache_page_html(readme_, to_mermaid(items_))
            self.view.load(QUrl.fromLocalFile(path))

        def set_content(self, items_, readme_):
            """切换到新任务的文档：重新生成页面并加载。

            复用同一 QWebEngineView 而不是销毁重建——首次创建 WebEngine 会触发
            原生窗口重建（窗口闪烁并丢失自定义边框样式），复用后切任务只是页面
            内重新渲染，不再有这些副作用。
            """
            path = cache_page_html(readme_, to_mermaid(items_))
            self.view.load(QUrl.fromLocalFile(path))

        def set_zoom(self, z):
            z = max(0.5, min(2.2, float(z)))
            self._zoom = z
            self.view.setZoomFactor(z)
            self.zoomChanged.emit(z)

        def zoom(self):
            return self._zoom

        def fit_width(self, viewport_w):
            def got(w):
                if w:
                    self.set_zoom((viewport_w - 16) / float(w))
            self.view.page().runJavaScript(
                "(function(){var s=document.querySelector('.mermaid svg');"
                "return s?Math.ceil(s.getBoundingClientRect().width):0})()", got)

        def export_png(self, path, scale=2.0, done=None):
            """异步导出：页内 canvas 把 mermaid svg 画成 PNG → data URL → QImage 落盘。"""
            self.view.page().runJavaScript(
                "window.__png=null;"
                "(typeof window.__exportPNG==='function'?window.__exportPNG("
                f"{float(scale)}):Promise.resolve('ERR')).then(function(v){{window.__png=v;}}); 1")
            self._poll_png(path, done, 0)

        def _poll_png(self, path, done, n):
            if n > 80:
                logger.warning('流程图导出超时（页面未完成渲染？）')
                if done:
                    done(False)
                return

            def cb(v):
                if isinstance(v, str) and v.startswith('data:image'):
                    img = QImage.fromData(
                        QByteArray.fromBase64(v.split(',', 1)[1].encode('ascii')))
                    ok = bool(img.save(path))
                    if not ok:
                        logger.warning('流程图导出保存失败')
                    if done:
                        done(ok)
                else:
                    QTimer.singleShot(150, lambda: self._poll_png(path, done, n + 1))
            self.view.page().runJavaScript('window.__png', cb)

    try:
        return MermaidFlowPage(items, readme)
    except Exception as e:
        logger.warning(f'mermaid 流程页创建失败，回退自绘：{e}')
        return None
