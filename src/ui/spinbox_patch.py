"""qfluentwidgets 数字框行编辑区修复补丁。

qfluentwidgets 1.11.3 的 ``InlineSpinBoxBase``（SpinBox / TimeEdit / DateEdit /
DateTimeEdit / DoubleSpinBox 共用）内部行编辑区（lineEdit）不被任何布局/样式
分配宽度，恒为 1px——数字与时刻完全不可见（对照：原生 QSpinBox 同宽下数字区
正常）。布局插入、清除对齐等常规手段均被框架内部几何覆盖（实测无效），唯一
稳定有效的做法是按控件宽手动定宽：右侧按钮区 = 右边距 4 + 间距 5×2 + 两枚
SpinButton 各 31px，共 76px，其余全部给行编辑区。

修复：挂 Resize 事件过滤器跟随控件宽度重设行编辑区几何；一处补丁全局生效
（计划行编辑器的时刻/优先级/步进等、我的页的实例数）。见 src/bootstrap.py。
"""

import logging

from PySide6.QtCore import QEvent, QObject

logger = logging.getLogger('ok')

# 右侧不可用宽度：contentsMargins(0,4,4,4) 的右距 4 + 相邻间距 5×2 + 两枚 SpinButton 各 31px
_LINE_EDIT_RESERVE = 76


class _LineEditGeometryFix(QObject):
    """Resize 跟随：行编辑区吃掉按钮左侧的全部剩余宽度。"""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.apply(obj)
        return False

    @staticmethod
    def apply(w):
        le = w.lineEdit()
        if le is None:
            return
        le.setFixedSize(max(24, w.width() - _LINE_EDIT_RESERVE), max(20, w.height() - 8))
        le.move(0, 4)


def install_spinbox_patch():
    try:
        from qfluentwidgets.components.widgets.spin_box import InlineSpinBoxBase
    except Exception as e:      # 无 GUI 环境无法导入 qfluentwidgets，跳过
        logger.warning(f'数字框补丁未安装：{e}')
        return

    if getattr(InlineSpinBoxBase, '_line_edit_patched', False):
        return
    original_init = InlineSpinBoxBase.__init__

    def init_with_line_edit(self, parent=None):
        original_init(self, parent)
        fixer = self._line_edit_fixer = _LineEditGeometryFix()
        fixer.apply(self)
        self.installEventFilter(fixer)

    InlineSpinBoxBase.__init__ = init_with_line_edit
    InlineSpinBoxBase._line_edit_patched = True
    logger.info('数字框行编辑区补丁已安装（SpinBox/TimeEdit 数字可见）')
