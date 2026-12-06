"""ScheduleTab / BatchTab 共享的小工具：配置档案下拉、名称弹窗、默认名清洗。

两面板曾各自粘贴同一套「配置档案下拉 + 已删除占位项」逻辑，并复制了同一个
切任务错带旧档案的缺陷（旧档案被占位成「{旧档案}（已删除）」且默认选中，
保存即把 A 任务的档案绑到 B 任务上）——此处收口为单一实现。

- populate_profile_combo(combo, task_name, carry="")：填充「不使用档案+档案列表」；
  carry 仅在语义成立时传入（编辑原任务=回填原档案；切换任务=置空），引用已删除时
  保留「{名}（已删除）」占位并保持选中，绝不静默洗白成「当前配置」；
- parse_profile_combo(text)：下拉文本还原为档案引用（占位→原引用，运行前校验拦截）；
- preserve_missing_task(combo, task) / parse_task_combo(text)：编辑行引用了已移除任务时
  以「{任务}（已移除）」占位保留，绝不静默落到第一项（改其他字段保存会静默篡改任务）；
- sanitize_profile_default(name)：默认档案名清洗（任务名可含「、」等非法字符）；
- prompt_name(parent, title, default, validator)：名称输入弹窗，取消/空白返回 None；
  validator(文本) 返回 None 表示合法、否则返回原因——点「确定」时不合法不关框，原因
  直接显示在输入框下面。
"""
import re

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog
from qfluentwidgets import CaptionLabel, LineEdit, MessageBoxBase, SubtitleLabel

from src.task_profiles import profile_store

DELETED_SUFFIX = "（已删除）"   # 配置档案占位后缀
REMOVED_SUFFIX = "（已移除）"   # 任务占位后缀
# 与 task_profiles.valid_profile_name 同口径的合法字符（中文/字母/数字/空格/_-()）
_NAME_KEEP_RE = re.compile(r"[^0-9A-Za-z \u4e00-\u9fff_\-()]")


class _NamePrompt(MessageBoxBase):
    """单行名称输入对话框。

    标题要自己画：MessageBoxBase 是盖住父窗口的无边框弹窗，setWindowTitle 设的窗口
    标题用户看不到——不画出来，弹出的就只有一个没有说明的输入框。
    """

    def __init__(self, parent=None, title="", default="", validator=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.validator = validator
        self.yesButton.setText("确定")
        self.cancelButton.setText("取消")
        if title:
            self.viewLayout.addWidget(SubtitleLabel(title))
        self.edit = LineEdit()
        self.edit.setText(default)
        self.viewLayout.addWidget(self.edit)
        self.error_label = CaptionLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setTextColor(QColor('#c42b1c'), QColor('#ff99a4'))
        self.error_label.hide()
        self.viewLayout.addWidget(self.error_label)

    def validate(self):
        """点「确定」时校验：不合法留在框里，把原因显示出来（validator 出异常按不合法处理，
        原因显示出来——静默 accept 会把坏名字存下去）。"""
        try:
            reason = self.validator(self.edit.text().strip()) if self.validator else None
        except Exception as e:
            reason = f'校验出错（{e}），请换一个名字'
        self.error_label.setText(reason or "")
        self.error_label.setVisible(bool(reason))
        return not reason


def prompt_name(parent, title, default="", validator=None):
    """弹出名称输入；取消或空白返回 None。validator(文本) 返回 None 表示合法、否则返回
    不合法的原因（点「确定」时不关框，原因显示在输入框下面）。"""
    dlg = _NamePrompt(parent, title, default, validator)
    if dlg.exec() == QDialog.Accepted:
        return dlg.edit.text().strip() or None
    return None


def list_profile_names(task_name):
    """列出任务可用的配置档案名（批次任务的档案=批次名）；框架目录未就绪时返回空表。"""
    if not task_name:
        return []
    from ok.util.config import Config
    return profile_store(task_name, Config.config_folder or "configs").list()


def sanitize_profile_default(name, fallback="我的档案"):
    """清洗默认档案名：去掉 valid_profile_name 不接受的字符（如任务名里的「、」），
    清洗后为空用 fallback。"""
    cleaned = _NAME_KEEP_RE.sub("", name or "").strip()
    return cleaned[:40] or fallback


def populate_profile_combo(combo, task_name, carry=""):
    """填充「不使用档案 + 档案列表」下拉；carry=需回填的档案引用（可为空）。

    引用已删除时保留「{名}（已删除）」占位并保持选中——绝不静默洗白成「当前配置」，
    parse_profile_combo 会还原原引用，由运行前校验/依赖校验拦截。"""
    combo.blockSignals(True)
    combo.clear()
    combo.addItem("不使用档案（当前配置）")
    names = list_profile_names(task_name)
    combo.addItems(names)
    if carry and carry not in names:
        combo.addItem(f"{carry}{DELETED_SUFFIX}")
        combo.setCurrentIndex(combo.count() - 1)
    elif carry in names:
        combo.setCurrentText(carry)
    combo.blockSignals(False)


def parse_profile_combo(text):
    """下拉当前文本 → 档案引用：「不使用档案」开头 → ""；已删除占位 → 原引用。"""
    if text.startswith("不使用档案"):
        return ""
    if text.endswith(DELETED_SUFFIX):
        return text[: -len(DELETED_SUFFIX)]
    return text


def preserve_missing_task(combo, task):
    """把原任务回填选中；已不在可选清单时以「{任务}（已移除）」占位保留。

    返回原任务是否仍在可选清单（False=占位态，保存前应经 parse_task_combo 还原）。"""
    if not task:
        return False
    items = [combo.itemText(i) for i in range(combo.count())]
    if task in items:
        combo.setCurrentText(task)
        return True
    combo.addItem(f"{task}{REMOVED_SUFFIX}")
    combo.setCurrentIndex(combo.count() - 1)
    return False


def parse_task_combo(text):
    """下拉任务文本还原：已移除占位 → 原任务名。"""
    if text.endswith(REMOVED_SUFFIX):
        return text[: -len(REMOVED_SUFFIX)]
    return text
