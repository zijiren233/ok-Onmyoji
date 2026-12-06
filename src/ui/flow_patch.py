"""在任务详情中按需加载流程页。"""

import logging

logger = logging.getLogger('ok')


def install_flow_patch():
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel,
                                       QPushButton, QScrollArea, QVBoxLayout,
                                       QWidget)
        from src.ui.flowchart import FlowCanvas
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'流程图补丁未安装：{e}')
        return

    if getattr(TaskDetail, '_flow_patched', False):
        return
    TaskDetail._flow_patched = True

    original_show_task = TaskDetail.show_task
    original_show_tab = TaskDetail._show_tab

    def _doc_of(task):
        d = vars(type(task)) if task is not None else {}
        return d.get('FLOW_CHART'), d.get('README'), d.get('FLOW_TABLES')

    def _build_page(self, task, items, readme, tables):
        canvas = FlowCanvas(items, readme, tables)
        scroll = QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(canvas)
        scroll.setStyleSheet('QScrollArea { background: transparent; }')

        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        zoom_label = QLabel('100%')
        zoom_label.setStyleSheet('color: #64798C; min-width: 40px;')
        canvas.zoomChanged.connect(
            lambda z: zoom_label.setText(f'{int(round(z * 100))}%'))

        def fit_width():
            canvas.set_zoom((scroll.viewport().width() - 4) / canvas.canvas_w)

        def mk_btn(text, tip, cb, width=30):
            b = QPushButton(text)
            b.setFixedWidth(width)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(cb)
            return b

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(mk_btn('－', '缩小（Ctrl+滚轮也可）',
                             lambda: canvas.set_zoom(canvas.zoom - 0.1)))
        bar.addWidget(zoom_label)
        bar.addWidget(mk_btn('＋', '放大（Ctrl+滚轮也可）',
                             lambda: canvas.set_zoom(canvas.zoom + 0.1)))
        bar.addWidget(mk_btn('适应宽度', '缩放到页签宽度', fit_width, width=76))
        bar.addStretch(1)
        bar.addWidget(mk_btn('导出 PNG', '把流程图导出为图片',
                             lambda: _export(task, canvas, page), width=76))
        lay.addLayout(bar)
        lay.addWidget(scroll, 1)
        return page

    def _export(task, canvas, parent):
        name = str(getattr(task, 'name', 'task') or 'task')
        for ch in '\\/:*?"<>|':
            name = name.replace(ch, '_')
        path, _ = QFileDialog.getSaveFileName(parent, '导出流程图',
                                              f'{name}-流程图.png', 'PNG 图片 (*.png)')
        if path:
            if canvas.export_png(path, 2.0):
                logger.info(f'流程图已导出：{path}')
            else:
                logger.warning(f'流程图导出失败（路径不可写或画布异常）：{path}')

    def show_task_with_flow(self, task, is_trigger):
        original_show_task(self, task, is_trigger)
        items, readme, _ = _doc_of(task)
        has_doc = bool(items or readme)
        tab_added = getattr(self, '_flow_tab_added', False)
        if has_doc and not tab_added:
            self.tabs.add_tab('flow', '流程')
            self._flow_tab_added = True
            tab_added = True
        if tab_added:
            self.tabs.item('flow').setVisible(has_doc)
            if not has_doc and self.tabs.current_key() == 'flow':
                self._open_tab('settings')
        old = getattr(self, 'flow_page', None)
        if old is not None:
            self.pages.removeWidget(old)
            old.deleteLater()
            self.flow_page = None

    def _flow_page(self):
        page = getattr(self, 'flow_page', None)
        if page is not None:
            return page
        items, readme, tables = _doc_of(self.task)
        if not (items or readme):
            return None
        try:
            page = _build_page(self, self.task, items or [], readme or '', tables)
        except Exception as e:
            logger.warning('无法渲染任务流程', exc_info=e)
            page = QLabel('无法显示任务流程，请查看日志。')
            page.setWordWrap(True)
            page.setContentsMargins(12, 12, 12, 12)
        self.flow_page = page
        self.pages.addWidget(page)
        return page

    def show_tab_with_flow(self, key):
        if key == 'flow':
            page = _flow_page(self)
            if page is not None:
                self.pages.setCurrentWidget(page)
                self.reset_button.hide()
                bar = getattr(self, 'profile_bar', None)
                if bar is not None:
                    bar.hide()
            return
        original_show_tab(self, key)

    TaskDetail.show_task = show_task_with_flow
    TaskDetail._show_tab = show_tab_with_flow
    logger.info('流程图补丁已接入任务详情页')
