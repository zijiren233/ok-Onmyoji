"""qfluentwidgets 数字框行编辑区修复补丁。

qfluentwidgets 1.11.3 的 ``InlineSpinBoxBase``（SpinBox / TimeEdit / DateEdit /
DateTimeEdit / DoubleSpinBox 共用）内部行编辑区（lineEdit）不被任何布局/样式
分配宽度，恒为 1px——数字与时刻完全不可见（对照：原生 QSpinBox 同宽下数字区
正常）。布局插入、清除对齐等常规手段均被框架内部几何覆盖（实测无效），唯一
稳定有效的做法是按控件宽手动定宽：右侧按钮+右距占 71px、与行编辑区间留白
5px，共 76px，其余全部给行编辑区。

修复：类级包装 ``resizeEvent``（先调原实现——框架在此时落位行编辑区，再按
控件宽重设几何，避免事件过滤器先于框架执行的覆写竞态）；fixer 以 self 为
Qt 父对象绑定生命周期。一处补丁全局生效（计划行编辑器的时刻/优先级/步进、
一键多任务的批间间隔、多开助手的账号编号等）。见 src/bootstrap.py。
"""

import logging

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QAbstractSpinBox

logger = logging.getLogger('ok')

# 行编辑区不可用宽度：右距 4 + 两枚 SpinButton 31×2 + 按钮间间距 5 = 71px，
# 另有行编辑区与按钮之间的留白 5px，合计 76px
_LINE_EDIT_RESERVE = 76


class _LineEditGeometryFix(QObject):
    """行编辑区几何修复：宽度吃掉按钮左侧全部剩余宽度，垂直按边距居中。"""

    def __init__(self, parent):
        super().__init__(parent)      # 绑定到数字框，随其销毁，防悬挂

    @staticmethod
    def apply(w):
        le = w.lineEdit()
        if le is None:
            return
        le.setFixedSize(max(24, w.width() - _LINE_EDIT_RESERVE), max(20, w.height() - 8))
        le.move(0, 4)
        le.setTextMargins(6, 0, 0, 0)   # 数字不贴左框


def install_spinbox_patch():
    try:
        from qfluentwidgets.components.widgets.spin_box import InlineSpinBoxBase
    except Exception as e:      # 无 GUI 环境无法导入 qfluentwidgets，跳过
        logger.warning(f'数字框补丁未安装：{e}')
        return

    if getattr(InlineSpinBoxBase, '_line_edit_patched', False):
        return
    original_init = InlineSpinBoxBase.__init__
    # resizeEvent 定义在 C++ 基类：从 QAbstractSpinBox 取原实现，包装后挂到 mixin
    original_resize_event = QAbstractSpinBox.resizeEvent

    def init_with_line_edit(self, parent=None):
        original_init(self, parent)
        self._line_edit_fixer = _LineEditGeometryFix(self)
        _LineEditGeometryFix.apply(self)

    def resize_event_with_line_edit_fix(self, event):
        result = original_resize_event(self, event)   # 框架先落位，随后纠正
        _LineEditGeometryFix.apply(self)
        return result

    InlineSpinBoxBase.__init__ = init_with_line_edit
    InlineSpinBoxBase.resizeEvent = resize_event_with_line_edit_fix
    InlineSpinBoxBase._line_edit_patched = True
    logger.info('数字框行编辑区补丁已安装（SpinBox/TimeEdit 数字可见）')
