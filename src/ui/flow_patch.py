# -*- coding: utf-8 -*-
"""任务流程图/说明的框架接入补丁（由 src/bootstrap 安装）。

任务类在自己的类体中声明以下属性（只认本类定义，不继承，避免组合类或
验证任务误显示父任务的文档）：
    FLOW_CHART = [("start", "..."), ...]   # 流程 DSL，语法见 src/ui/flow_dsl.py
    README = "## 任务说明\\n- ..."          # 轻量 Markdown（段落/列表/## 小节）

TaskDetail 默认有 settings/info 两页签；本补丁包裹 show_task / _show_tab，
按需添加第三个页签「流程」：README 在上、流程图在下，工具条提供缩放、
适应宽度、导出 PNG。

渲染双路径：
- 首选 Mermaid（src/ui/flow_mermaid.py + QtWebEngine），由 bootstrap 在
  ok.OK() 创建 QApplication 前探测；
- 回退自绘（src/ui/flowchart.py 的 FlowCanvas），QtWebEngine 不可用时启用。
"""

import logging

logger = logging.getLogger('ok')


def install_flow_patch():
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel,
                                       QPushButton, QScrollArea, QFrame,
                                       QVBoxLayout, QWidget)
        from src.ui.flowchart import DOC_W, FlowCanvas
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'流程图补丁未安装：{e}')
        return

    from src.ui.flow_mermaid import create_flow_page, webengine_available
    use_mermaid = webengine_available()
    if not use_mermaid:
        logger.info('QtWebEngine 不可用，流程图回退自绘渲染')

    if getattr(TaskDetail, '_flow_patched', False):
        return
    TaskDetail._flow_patched = True

    original_show_task = TaskDetail.show_task
    original_show_tab = TaskDetail._show_tab

    def _doc_of(task):
        d = vars(type(task)) if task is not None else {}
        return d.get('FLOW_CHART'), d.get('README')

    def _build_page(self, task, items, readme):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        mermaid_page = None
        if use_mermaid:
            # QWebEngineView 按 TaskDetail 持久复用：首次创建会触发原生窗口重建
            # （窗口闪烁、自定义边框样式丢失），之后切任务只刷新页面内容
            mermaid_page = getattr(self, 'flow_web_page', None)
            try:
                doc_key = (task.__class__.__module__, task.__class__.__qualname__)
                if mermaid_page is None:
                    mermaid_page = create_flow_page(items, readme)
                    self.flow_web_page = mermaid_page
                if mermaid_page is not None and getattr(mermaid_page, '_flow_doc_key', None) != doc_key:
                    mermaid_page.set_content(items, readme)
                    mermaid_page._flow_doc_key = doc_key
            except Exception as e:
                logger.warning(f'WebEngine 流程页不可用，回退自绘渲染：{e}')
                mermaid_page = None
        if mermaid_page is not None:
            body = mermaid_page                      # QWebEngineView 自带滚动
        else:
            canvas = FlowCanvas(items, readme)
            scroll = QScrollArea()
            scroll.setWidgetResizable(False)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(canvas)
            scroll.setStyleSheet('QScrollArea { background: transparent; }')
            body = scroll

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        zoom_label = QLabel('100%')
        zoom_label.setStyleSheet('color: #64798C; min-width: 40px;')

        def set_zoom(z):
            if mermaid_page is not None:
                mermaid_page.set_zoom(z)
                zoom_label.setText(f'{int(round(mermaid_page.zoom() * 100))}%')
            else:
                body.widget().set_zoom(z)
                zoom_label.setText(f'{int(round(body.widget().zoom * 100))}%')

        def mk_btn(text, tip, cb, width=30):
            b = QPushButton(text)
            b.setFixedWidth(width)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(cb)
            return b

        def fit_width():
            vw = self.pages.width() or DOC_W
            if mermaid_page is not None:
                mermaid_page.fit_width(vw)
                zoom_label.setText(f'{int(round(mermaid_page.zoom() * 100))}%')
            else:
                set_zoom(max(0.5, min(2.2, (vw - 36) / float(DOC_W))))

        if mermaid_page is not None:
            mermaid_page.zoomChanged.connect(
                lambda z: zoom_label.setText(f'{int(round(z * 100))}%'))

        bar.addWidget(mk_btn('－', '缩小（Ctrl+滚轮也可）', lambda: set_zoom(
            (mermaid_page.zoom() if mermaid_page is not None else body.widget().zoom) - 0.1)))
        bar.addWidget(zoom_label)
        bar.addWidget(mk_btn('＋', '放大（Ctrl+滚轮也可）', lambda: set_zoom(
            (mermaid_page.zoom() if mermaid_page is not None else body.widget().zoom) + 0.1)))
        bar.addWidget(mk_btn('适应宽度', '缩放到页签宽度', fit_width, width=76))
        bar.addStretch(1)
        bar.addWidget(mk_btn('导出 PNG', '把流程图导出为图片', lambda: _export(task, mermaid_page, body),
                             width=76))
        lay.addLayout(bar)
        lay.addWidget(body, 1)
        return page, fit_width

    def _export(task, mermaid_page, body):
        name = str(getattr(task, 'name', 'task') or 'task')
        for ch in '\\/:*?"<>|':
            name = name.replace(ch, '_')
        path, _ = QFileDialog.getSaveFileName(body, '导出流程图', f'{name}-流程图.png',
                                              'PNG 图片 (*.png)')
        if not path:
            return
        if mermaid_page is not None:
            mermaid_page.export_png(path, 2.0)
        else:
            body.widget().export_png(path, 2.0)

    def _dispose_flow_page(self):
        """把当前流程页从详情页移除。

        QWebEngineView 是跨任务持久复用的，先从即将销毁的容器里摘出
        （setParent(None)），只销毁一次性部分（canvas 容器/错误提示页）。
        """
        old = getattr(self, 'flow_page', None)
        if old is None:
            return
        self.pages.removeWidget(old)
        web = getattr(self, 'flow_web_page', None)
        if web is not None:
            host = web.parentWidget()
            if host is not None and host.layout() is not None:
                host.layout().removeWidget(web)
            web.setParent(None)
        if old is not web:
            old.deleteLater()
        self.flow_page = None

    def show_task_with_flow(self, task, is_trigger):
        original_show_task(self, task, is_trigger)
        items, readme = _doc_of(task)
        has = bool(items or readme)
        # TabStrip.item(key) 对不存在的 key 直接抛 KeyError 而非返回 None，
        # 用实例标记判断是否已添加过页签
        if not getattr(self, '_flow_tab_added', False):
            self.tabs.add_tab('flow', '流程')
            self._flow_tab_added = True
        self.tabs.item('flow').setVisible(has)
        if not has:
            if self.tabs.current_key() == 'flow':
                self._open_tab('settings')
            self._dispose_flow_page()
            return
        old = getattr(self, 'flow_page', None)
        was_current = old is not None and self.pages.currentWidget() is old
        self._dispose_flow_page()
        try:
            page, fit = _build_page(self, task, items or [], readme or '')
        except Exception as e:
            # 坏 DSL 或渲染异常不能中断 show_task（主窗口启动路径直接调用它）
            logger.warning(f'流程页构建失败：{e}')
            page = QLabel(f'流程文档解析失败：{e}')
            page.setWordWrap(True)
            page.setContentsMargins(12, 12, 12, 12)
            fit = None
        self.flow_page = page
        self.flow_fit = fit
        self.pages.addWidget(page)
        if was_current:
            self.pages.setCurrentWidget(page)
            self.reset_button.setVisible(False)

    def show_tab_with_flow(self, key):
        if key == 'flow' and getattr(self, 'flow_page', None) is not None:
            self.pages.setCurrentWidget(self.flow_page)
            self.reset_button.setVisible(False)
            pb = getattr(self, 'profile_bar', None)
            if pb is not None:  # 此分支短路了 profile_patch 的 _show_tab 钩子，需手动隐藏
                pb.setVisible(False)
            return
        original_show_tab(self, key)

    TaskDetail.show_task = show_task_with_flow
    TaskDetail._show_tab = show_tab_with_flow
    logger.info('流程图补丁已接入任务详情页（渲染=%s）',
                'mermaid/QtWebEngine' if use_mermaid else '自绘 FlowCanvas（回退）')
