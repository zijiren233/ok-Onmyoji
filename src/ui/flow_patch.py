# -*- coding: utf-8 -*-
"""任务流程图/说明的框架接入补丁（由 src/bootstrap 安装）。

任务类在自己的类体中声明以下属性（只认本类定义，不继承，避免组合类或
验证任务误显示父任务的文档）：
    FLOW_CHART = [("start", "..."), ...]   # 流程 DSL，语法见 src/ui/flow_dsl.py
    README = "## 任务说明\\n- ..."          # 轻量 Markdown（段落/列表/## 小节）
    FLOW_TABLES = [{"title": ..., "columns": [...], "rows": [[...], ...],
                    "note": ...}, ...]     # 可选：参考数据表（单格行=分组带）

TaskDetail 默认有 settings/info 两页签；本补丁包裹 show_task / _show_tab，
按需添加第三个页签「流程」：README 在上、参考数据表居中、流程图在下，工具条
提供缩放、适应宽度、导出 PNG。

渲染用 src/ui/flowchart.py 的 FlowCanvas（QPainter 矢量自绘，无外部依赖），
画布是轻量控件，每次 show_task 直接重建，无跨任务状态。
"""

import logging

logger = logging.getLogger('ok')


def install_flow_patch():
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel,
                                       QPushButton, QScrollArea, QVBoxLayout,
                                       QWidget)
        from src.ui.flowchart import DOC_W, FlowCanvas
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
            vw = self.pages.width() or DOC_W
            canvas.set_zoom(max(0.5, min(2.2, (vw - 36) / float(DOC_W))))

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
        return page, fit_width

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
        items, readme, tables = _doc_of(task)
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
        old = getattr(self, 'flow_page', None)
        was_current = old is not None and self.pages.currentWidget() is old
        if old is not None:
            self.pages.removeWidget(old)
            old.deleteLater()
            self.flow_page = None
        if not has:
            return
        try:
            page, _ = _build_page(self, task, items or [], readme or '', tables)
        except Exception as e:
            # 坏 DSL 或渲染异常不能中断 show_task（主窗口启动路径直接调用它）
            logger.warning(f'流程页构建失败：{e}')
            page = QLabel(f'流程文档解析失败：{e}')
            page.setWordWrap(True)
            page.setContentsMargins(12, 12, 12, 12)
        self.flow_page = page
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
    logger.info('流程图补丁已接入任务详情页')
