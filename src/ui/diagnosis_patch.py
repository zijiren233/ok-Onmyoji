"""诊断页「复制路径」按钮补丁（由 src/bootstrap 安装）。

框架诊断页（ok.ui.qt.debug.diagnosis_page.DiagnosisPage）的截图查看器只有
「打开」「在文件夹中显示」两个操作；反馈问题时经常需要把截图的完整路径
粘贴给别人，这里在查看器工具栏「在文件夹中显示」旁补一个「复制路径」按钮：
- 点击把当前查看的截图文件完整路径写入系统剪贴板，toast 确认；
- 没有选中截图时置灰，启用状态跟随框架自身的按钮刷新逻辑。

以猴子补丁接入（ok/ 目录会被应用更新整体覆盖），重复安装幂等。
"""

import logging

logger = logging.getLogger('ok')

_patched = False
_TOAST_MAX = 160


def install_diagnosis_patch():
    """给 DiagnosisPage 的截图查看器加「复制路径」按钮。重复安装幂等。"""
    global _patched
    if _patched:
        return
    from PySide6.QtWidgets import QApplication

    from ok.ui.qt.debug import diagnosis_page as mod
    from ok.ui.qt.kit.buttons import Button
    from ok.ui.qt.kit.feedback import show_toast

    page_cls = mod.DiagnosisPage
    orig_init = page_cls.__init__
    orig_show_selection = page_cls._show_selection

    def _copy_path(self):
        """把当前查看的截图完整路径复制到剪贴板。"""
        path = getattr(self.view, 'path', None)
        if not path:
            return
        QApplication.clipboard().setText(path)
        text = path if len(path) <= _TOAST_MAX else path[:_TOAST_MAX] + '…'
        show_toast(self, f'已复制：{text}', '复制路径', tone='success')

    def _init_with_copy_button(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        try:
            self.copy_path_button = Button('复制路径', variant='subtle')
            self.copy_path_button.setToolTip('复制当前截图文件的完整路径，便于粘贴分享')
            self.copy_path_button.setEnabled(False)
            self.copy_path_button.clicked.connect(lambda: _copy_path(self))
            # 定位包含「在文件夹中显示」按钮的那一行工具栏，紧随其后插入
            bar = None
            parent = self.reveal_button.parentWidget()
            if parent is not None and parent.layout() is not None:
                for i in range(parent.layout().count()):
                    item = parent.layout().itemAt(i)
                    sub = item.layout() if item is not None else None
                    if sub is not None and sub.indexOf(self.reveal_button) >= 0:
                        bar = sub
                        break
            if bar is not None:
                bar.insertWidget(bar.indexOf(self.reveal_button) + 1, self.copy_path_button)
            else:
                logger.warning('诊断页工具栏定位失败，「复制路径」按钮未添加')
        except Exception as e:
            logger.warning(f'诊断页「复制路径」按钮添加失败: {e}')

    def _show_selection_with_copy_state(self):
        orig_show_selection(self)
        try:
            self.copy_path_button.setEnabled(getattr(self.view, 'path', None) is not None)
        except Exception as e:
            logger.debug(f'诊断页「复制路径」状态刷新失败: {e}')

    page_cls.__init__ = _init_with_copy_button
    page_cls._show_selection = _show_selection_with_copy_state
    _patched = True
    logger.info('诊断页「复制路径」按钮已启用')
