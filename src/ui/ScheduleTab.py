"""「计划任务」面板：cron 可视化编排。

只负责编辑与展示，不执行任何任务——执行由后台触发任务「计划任务引擎」
（src/tasks/ScheduledTasksRunner.py）完成，双方只通过 src/scheduler_model.py
读写 configs/schedule.json（改行即时生效，面板每 3 秒刷新引擎写回的状态）。

行模型见 scheduler_model.default_row：任务 / 启用 / 行备注 / cron 计划 / 优先级 /
配置档案（可选，运行前写回任务配置）/ 下次与上次运行 / 上次结果。
"""
from datetime import date, datetime, timedelta

from PySide6.QtCore import QTime, QTimer
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QSizePolicy,
                               QVBoxLayout, QWidget)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CardWidget, CheckBox, ComboBox, FluentIcon, InfoBar,
    InfoBarPosition, LineEdit, MessageBox, MessageBoxBase, PrimaryPushButton,
    SpinBox, SubtitleLabel, SwitchButton, TimeEdit, TitleLabel,
    TransparentPushButton, TransparentToolButton, isDarkTheme, themeColor,
)

from ok.gui.widget.CustomTab import CustomTab
from src import config_backup
from src import scheduler_model as sm
from src.globals import ALL_TASK_NAMES, TASK_MAP
from src.task_profiles import profile_store, valid_profile_name
from src.ui.common import (DELETED_SUFFIX, list_profile_names as _profile_names,
                           parse_profile_combo as _parse_profile, parse_task_combo,
                           populate_profile_combo, preserve_missing_task,
                           prompt_name as _prompt_name, sanitize_profile_default)

# cron 可视化模式 → 生成函数（参数widgets值 → cron 文本）
_MODE_EVERY_MIN = "每 N 分钟"
_MODE_EVERY_HOUR = "每 N 小时"
_MODE_DAILY = "每天"
_MODE_WEEKLY = "每周"
_MODE_MONTHLY = "每月"
_MODE_CUSTOM = "自定义"
_MODES = (_MODE_EVERY_MIN, _MODE_EVERY_HOUR, _MODE_DAILY, _MODE_WEEKLY, _MODE_MONTHLY, _MODE_CUSTOM)

_STATUS_TEXT = {"": "—", "running": "… 运行中", "ok": "✓ 成功", "failed": "✗ 失败"}


def _cron_from_mode(mode, widgets):
    """按可视化模式的参数生成 cron 文本（自定义模式返回 None，交给用户手写）。"""
    if mode == _MODE_EVERY_MIN:
        return f"*/{widgets['step_min'].value()} * * * *"
    if mode == _MODE_EVERY_HOUR:
        return f"{widgets['hour_minute'].value()} */{widgets['step_hour'].value()} * * *"
    t = widgets["daily_time"].time()
    minute, hour = t.minute(), t.hour()
    if mode == _MODE_DAILY:
        return f"{minute} {hour} * * *"
    if mode == _MODE_WEEKLY:
        days = ",".join(str(i + 1) for i, cb in enumerate(widgets["weekdays"]) if cb.isChecked())
        return f"{minute} {hour} * * {days or '1'}"
    if mode == _MODE_MONTHLY:
        return f"{minute} {hour} {widgets['dom'].value()} * *"
    return None


class _RowEditor(MessageBoxBase):
    """调度行编辑对话框：任务/档案选择 + cron 可视化构造 + 预览 + 优先级。"""

    def __init__(self, parent=None, row=None):
        super().__init__(parent)
        self.setWindowTitle("编辑计划" if row else "新增计划")
        self.yesButton.setText("保存")
        self.cancelButton.setText("取消")
        self._row = row
        self._widgets = {}

        form = QVBoxLayout()
        form.setSpacing(8)
        self._parent_tab = parent

        # ── 任务 ──
        form.addWidget(CaptionLabel("任务（可重复添加同一任务，用不同档案与计划做多时段排班）"))
        task_combo = ComboBox()
        task_combo.addItems(ALL_TASK_NAMES)
        if row:
            # 原任务已不在可选清单（失效/已移除）：占位保留，绝不静默落到第一项
            preserve_missing_task(task_combo, row.get("task", ""))
        form.addWidget(task_combo)
        self._widgets["task"] = task_combo

        # ── 行备注 ──
        form.addWidget(CaptionLabel("备注（可选，用于区分同一任务的多行计划）"))
        remark = LineEdit()
        remark.setMaxLength(20)
        remark.setPlaceholderText("如：上午刷 1 小时 / 下午刷 100 次")
        if row:
            remark.setText(str(row.get("remark", "")))
        form.addWidget(remark)
        self._widgets["remark"] = remark

        # ── 配置档案 ──
        profile_caption = CaptionLabel(
            "配置档案（运行前写回任务配置；留空=用任务当前配置。"
            "同一任务多行时，给每行配不同档案即可实现不同参数，如 1 小时 / 100 次）")
        profile_caption.setWordWrap(True)       # 说明较长，避免被对话框宽度截断
        form.addWidget(profile_caption)
        profile_combo = ComboBox()
        form.addWidget(profile_combo)
        self._widgets["profile"] = profile_combo
        self._reload_profiles()
        task_combo.currentTextChanged.connect(lambda _: self._reload_profiles())

        profile_btns = QHBoxLayout()
        save_profile = TransparentPushButton("当前配置存为档案")
        save_profile.setIcon(FluentIcon.SAVE)   # ToolButton 带 text 会图标文字重叠，用 PushButton
        save_profile.clicked.connect(self._save_current_profile)
        profile_btns.addWidget(save_profile)
        copy_profile = TransparentPushButton("复制所选档案")
        copy_profile.setIcon(FluentIcon.COPY)
        copy_profile.clicked.connect(self._duplicate_profile)
        profile_btns.addWidget(copy_profile)
        profile_btns.addStretch()
        form.addLayout(profile_btns)

        # ── 计划模式与参数 ──
        form.addWidget(CaptionLabel("计划模式（选择后自动生成 cron，也可在下方直接手写）"))
        mode_combo = ComboBox()
        mode_combo.addItems(list(_MODES))
        form.addWidget(mode_combo)
        self._widgets["mode"] = mode_combo

        params = QHBoxLayout()
        params.setSpacing(14)
        self._param_pairs = {}
        step_min = SpinBox()
        step_min.setRange(1, 59)                # 5 段 cron 分钟域 0-59：≥60 会被解析成每小时
        step_min.setValue(30)
        step_min.setFixedWidth(120)             # qfluentwidgets 右侧两枚按钮+边距占 71px+5px=76px，需给数字留足宽度
        self._param_pairs["step_min"] = self._pair("N 分钟", step_min)
        params.addWidget(self._param_pairs["step_min"])
        self._widgets["step_min"] = step_min

        step_hour = SpinBox()
        step_hour.setRange(1, 23)               # 5 段 cron 小时域 0-23：≥24 会被解析成每天 0 点
        step_hour.setValue(1)
        step_hour.setFixedWidth(120)
        self._param_pairs["step_hour"] = self._pair("N 小时", step_hour)
        params.addWidget(self._param_pairs["step_hour"])
        self._widgets["step_hour"] = step_hour

        minute_of_hour = SpinBox()
        minute_of_hour.setRange(0, 59)
        minute_of_hour.setValue(0)
        minute_of_hour.setFixedWidth(120)
        self._param_pairs["hour_minute"] = self._pair("第几分", minute_of_hour)
        params.addWidget(self._param_pairs["hour_minute"])
        self._widgets["hour_minute"] = minute_of_hour

        daily_time = TimeEdit()
        daily_time.setDisplayFormat("HH:mm")
        daily_time.setTime(QTime(8, 0))
        daily_time.setFixedWidth(140)           # HH:mm 文本比两位数字更宽
        self._param_pairs["daily_time"] = self._pair("时刻", daily_time)
        params.addWidget(self._param_pairs["daily_time"])
        self._widgets["daily_time"] = daily_time

        dom = SpinBox()
        dom.setRange(1, 31)
        dom.setValue(1)
        dom.setFixedWidth(120)
        self._param_pairs["dom"] = self._pair("每月几号", dom)
        params.addWidget(self._param_pairs["dom"])
        self._widgets["dom"] = dom
        params.addStretch()
        form.addLayout(params)

        week_row = QHBoxLayout()
        week_row.setSpacing(4)
        weekdays = []
        for i, name in enumerate(sm.WEEKDAY_NAMES[1:], start=1):
            cb = CheckBox(name)
            cb.setChecked(i in (1, 5))
            weekdays.append(cb)
            week_row.addWidget(cb)
        week_row.addStretch()
        self._widgets["weekdays"] = weekdays
        form.addLayout(week_row)

        # 参数变化 → 重新生成 cron（自定义模式不生成）
        mode_combo.currentIndexChanged.connect(lambda _: self._sync_mode_widgets())
        for w in (step_min, step_hour, minute_of_hour, dom):
            w.valueChanged.connect(self._sync_cron)
        daily_time.timeChanged.connect(self._sync_cron)
        for cb in weekdays:
            cb.stateChanged.connect(self._sync_cron)

        # ── cron 原文 ──
        form.addWidget(CaptionLabel("cron（分 时 日 月 周；周 1-7=周一~周日）"))
        cron_edit = LineEdit()
        form.addWidget(cron_edit)
        self._widgets["cron"] = cron_edit
        cron_edit.textEdited.connect(self._refresh_preview)

        self._desc_label = CaptionLabel("")
        form.addWidget(self._desc_label)
        self._preview_label = CaptionLabel("")
        form.addWidget(self._preview_label)

        # ── 优先级与启用 ──
        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        priority = SpinBox()
        priority.setRange(1, 99)
        priority.setValue((row or {}).get("priority", 20))
        priority.setFixedWidth(120)
        bottom.addWidget(self._pair("优先级（数字小者先跑）", priority))
        self._widgets["priority"] = priority
        enabled = CheckBox("保存后立即启用")
        enabled.setChecked(bool((row or {}).get("enabled", True)))
        bottom.addWidget(enabled)
        bottom.addStretch()
        self._widgets["enabled"] = enabled
        form.addLayout(bottom)

        self.viewLayout.addLayout(form)

        # 已有行 → 反推最接近的可视化模式
        self._mode = None
        if row:
            cron_edit.setText(row.get("cron", "0 8 * * *"))
            self._detect_mode(row.get("cron", ""))
        else:
            mode_combo.setCurrentIndex(2)       # 默认「每天」，生成 08:00
        self._refresh_preview()

    @staticmethod
    def _pair(label, widget):
        """横向「标签 + 控件」对：参数行的紧凑对齐单元。"""
        box = QWidget()
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(CaptionLabel(label))
        layout.addWidget(widget)
        return box

    def _reload_profiles(self, select=None):
        combo = self._widgets["profile"]
        row = self._row or {}
        if select:
            carry = select
        elif row.get("task") == self._widgets["task"].currentText():
            carry = row.get("profile", "")   # 仍是原任务：回填原档案
        else:
            carry = ""                        # 切换了任务：旧档案对新任务无意义，不带
        populate_profile_combo(combo, self._widgets["task"].currentText(), carry)

    def _profiles(self):
        from ok.util.config import Config
        return profile_store(self._widgets["task"].currentText(),
                             Config.config_folder or "configs")

    def _confirm_profile_name(self, name):
        """校验档案名；重名时确认覆盖。返回是否可以继续保存。"""
        if not valid_profile_name(name):
            InfoBar.warning("名称不合法", "允许中文/字母/数字/空格/_-()，长度 ≤40",
                            duration=2500, position=InfoBarPosition.TOP, parent=self)
            return False
        if name in self._profiles().list():
            box = MessageBox("覆盖档案？", f"档案「{name}」已存在，用新内容覆盖它？", parent=self)
            box.yesButton.setText("覆盖保存")
            box.cancelButton.setText("取消")
            if box.exec() != QDialog.Accepted:
                return False
        return True

    def _save_current_profile(self):
        """把该任务「当前配置」快照为新档案（与任务页「配置档案」保存同语义）。"""
        task_name = self._widgets["task"].currentText()
        config = self._live_task_config(task_name)
        if not config:
            InfoBar.warning("读不到任务当前配置", "请先到任务页配置并保存一次该任务，再来存档案",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
            return
        name = _prompt_name(self, f"把「{task_name}」当前配置存为档案",
                            sanitize_profile_default(f"{task_name} 档案 1"))
        if not name:
            return
        if not self._confirm_profile_name(name):
            return
        user_keys = [k for k in config if not str(k).startswith("_")]
        try:
            self._profiles().save(name, config, user_keys=user_keys or None)
        except (ValueError, OSError, RuntimeError) as e:
            # 批次后端在未选批次/数据损坏时抛错（任务页档案条同口径），对话框内提示不外抛
            InfoBar.warning("保存失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self._reload_profiles(select=name)

    def _duplicate_profile(self):
        """以所选档案为底复制一份新档案（先复制，再回任务页应用后改参数）。"""
        source = self._widgets["profile"].currentText()
        if source.startswith("不使用档案"):
            InfoBar.warning("请先选择一个档案", "复制前需在下拉框里选中要复制的档案",
                            duration=2500, position=InfoBarPosition.TOP, parent=self)
            return
        if source.endswith(DELETED_SUFFIX):
            InfoBar.warning("所选档案已被删除", "占位项不能作为复制底稿，请重新选择有效档案",
                            duration=2500, position=InfoBarPosition.TOP, parent=self)
            return
        name = _prompt_name(self, f"复制档案「{source}」为", f"{source} 副本")
        if not name:
            return
        if not self._confirm_profile_name(name):
            return
        data = self._profiles().load(source)
        if not data:
            InfoBar.warning("复制失败", f"档案「{source}」读取失败", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        try:
            self._profiles().save(name, data)
        except (ValueError, OSError, RuntimeError) as e:
            InfoBar.warning("复制失败", str(e), duration=4000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        self._reload_profiles(select=name)

    def _live_task_config(self, task_name):
        """任务页该任务的实时配置；实例不存在时退回已保存的配置文件快照。"""
        cls = TASK_MAP.get(task_name)
        if cls is None:
            return None
        parent = self._parent_tab
        executor = getattr(parent, "executor", None) if parent else None
        task = executor.get_task_by_class(cls) if executor else None
        if task is not None and getattr(task, "config", None):
            return dict(task.config)
        # 实例不存在 → 读盘快照（复用配置备份数据层的同一套读取口径）
        return config_backup.read_task_user_config(cls.__name__)

    def _detect_mode(self, cron):
        """按 cron 形态挑可视化模式；识别不了落在「自定义」。

        步进模式必须严格等于完整步进序列（如 */30 → [0,30]），区间/局部步进
        （如 0 8-12 * * *）一律落「自定义」，否则点开编辑会被 _sync_cron 静默改写。
        """
        fields = sm.parse_cron(cron)
        if fields is None:
            self._widgets["mode"].setCurrentText(_MODE_CUSTOM)
            return
        minutes, hours, doms, months, dows = fields
        star = lambda i: sm._is_star(fields[i], i)  # noqa: E731
        step_min = _single_step(minutes)
        if star(1) and star(2) and star(3) and star(4) and step_min \
                and minutes == list(range(0, 60, step_min)):
            # */N 分钟
            self._widgets["mode"].setCurrentText(_MODE_EVERY_MIN)
            self._widgets["step_min"].setValue(step_min)
        elif star(2) and star(3) and star(4) and len(minutes) == 1 and hours == \
                list(range(0, 24, _single_step(hours) or 1)) and _single_step(hours):
            self._widgets["mode"].setCurrentText(_MODE_EVERY_HOUR)
            self._widgets["hour_minute"].setValue(minutes[0])
            self._widgets["step_hour"].setValue(_single_step(hours))
        elif star(2) and star(3) and len(hours) == 1 and len(minutes) == 1:
            if star(4):
                self._widgets["mode"].setCurrentText(_MODE_DAILY)
            else:
                self._widgets["mode"].setCurrentText(_MODE_WEEKLY)
                for i, cb in enumerate(self._widgets["weekdays"], start=1):
                    cb.setChecked(i in dows)
            self._widgets["daily_time"].setTime(QTime(hours[0], minutes[0]))
        elif star(3) and star(4) and len(doms) == 1 and len(hours) == 1 and len(minutes) == 1:
            self._widgets["mode"].setCurrentText(_MODE_MONTHLY)
            self._widgets["dom"].setValue(doms[0])
            self._widgets["daily_time"].setTime(QTime(hours[0], minutes[0]))
        else:
            self._widgets["mode"].setCurrentText(_MODE_CUSTOM)
        self._sync_mode_widgets()
        self._sync_cron()

    def _sync_mode_widgets(self):
        """只显示当前模式相关的参数组（隐藏整个「标签+控件」外壳，避免标签残留占位）。"""
        mode = self._widgets["mode"].currentText()
        self._mode = mode
        visible = {
            "step_min": mode == _MODE_EVERY_MIN,
            "step_hour": mode == _MODE_EVERY_HOUR,
            "hour_minute": mode == _MODE_EVERY_HOUR,
            "daily_time": mode in (_MODE_DAILY, _MODE_WEEKLY, _MODE_MONTHLY),
            "dom": mode == _MODE_MONTHLY,
        }
        for key, on in visible.items():
            self._param_pairs[key].setVisible(on)
        for cb in self._widgets["weekdays"]:
            cb.setVisible(mode == _MODE_WEEKLY)
        self._sync_cron()

    def _sync_cron(self):
        if self._mode != _MODE_CUSTOM:
            cron = _cron_from_mode(self._mode, self._widgets)
            if cron:
                self._widgets["cron"].setText(cron)
        self._refresh_preview()

    def _refresh_preview(self):
        cron = self._widgets["cron"].text()
        error = sm.validate_cron(cron)
        if error:
            self._desc_label.setText(f"✗ {error}")
            self._preview_label.setText("")
            return
        self._desc_label.setText(f"✓ {sm.cron_describe(cron)}")
        times = sm.cron_preview(cron, 5)
        self._preview_label.setText(
            "接下来：" + "；".join(sm.fmt_time(t) for t in times) if times else "")

    def validate(self):
        """保存前拦截：cron 必须合法且未来确实会触发（否则引擎会把它停摆）。"""
        cron = " ".join(self._widgets["cron"].text().split())
        error = sm.validate_cron(cron)
        if error:
            InfoBar.warning("计划不合法", error, duration=3000,
                            position=InfoBarPosition.TOP, parent=self)
            return False
        if sm.cron_next(cron) is None:
            InfoBar.warning("计划永不触发", "该 cron 在未来 5 年内没有任何触发时刻（如 2 月 31 日），请修改",
                            duration=3500, position=InfoBarPosition.TOP, parent=self)
            return False
        return True

    def result_row(self):
        cron = " ".join(self._widgets["cron"].text().split())
        # 占位还原：「（已删除）」档案保留原引用（行卡片/引擎会继续标缺失）、
        # 「（已移除）」任务还原原名（依赖校验/引擎按缺失任务跳过）
        profile = _parse_profile(self._widgets["profile"].currentText())
        enabled = self._widgets["enabled"].isChecked()
        nxt = sm.compute_next_run({"cron": cron})
        row = {
            "task": parse_task_combo(self._widgets["task"].currentText()),
            "remark": self._widgets["remark"].text().strip(),
            "cron": cron,
            "priority": self._widgets["priority"].value(),
            "enabled": enabled,
            "profile": profile,
            # 永不触发的 cron 不预写排期（引擎触发时会停摆并提示）
            "next_run": sm.fmt_time(nxt) if enabled and nxt else "",
        }
        if self._row:
            row["id"] = self._row.get("id")
        return row


def _single_step(values):
    """[a, a+n, a+2n, ...] 形态返回步长 n，否则 0。"""
    if len(values) < 2:
        return 0
    step = values[1] - values[0]
    if step <= 0:
        return 0
    return step if all(values[i + 1] - values[i] == step for i in range(len(values) - 1)) else 0


def _when_words(dt, now=None):
    """人性化时刻：今天/明天/周X + HH:MM，更远退回日期。"""
    now = now or datetime.now()
    days = (dt.date() - now.date()).days
    hm = f"{dt.hour:02d}:{dt.minute:02d}"
    if days == 0:
        return f"今天 {hm}"
    if days == 1:
        return f"明天 {hm}"
    if 1 < days < 7:
        return f"{sm.WEEKDAY_NAMES[dt.isoweekday()]} {hm}"
    return sm.fmt_time(dt)


def _in_words(dt, now=None):
    """人性化倒计时：即将运行 / N 分钟后 / N 小时 M 分后 / N 天后。"""
    now = now or datetime.now()
    seconds = (dt - now).total_seconds()
    if seconds <= 45:
        return "即将运行"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} 分钟后"
    hours, rest = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} 小时 {rest} 分后" if rest else f"{hours} 小时后"
    return f"{hours // 24} 天后"


class ScheduleTab(CustomTab):

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.CALENDAR
        self._row_cards = {}
        self._row_ids = []
        self._plan_ids = []
        self._plan_sig = None
        self._rebuilding = False
        self._setup_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(3000)

    def _setup_ui(self):
        # 标题/说明/两行工具栏打包成一个 header 块：框架 Tab 在每个顶层 widget 之间
        # 统一加 24px 间距（Tab.PAGE_SPACING），逐行平铺会把工具栏各行也隔开 24px，
        # 视觉上稀疏散架；块内自控 8px 间距，块间走框架统一节奏，与其他页面一致
        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        header_layout.addWidget(TitleLabel("计划任务"))
        intro = BodyLabel(
            "每行一个计划 = 任务 + cron + 优先级（数字小者先跑）+ 可选配置档案；"
            "顶部下拉可切换多套方案，切换后启用行从当前时间重新排期，后台「计划任务引擎」到点自动执行。")
        intro.setWordWrap(True)                 # 长说明必须换行，否则把整页撑出视口
        header_layout.addWidget(intro)

        controls = QWidget()
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(CaptionLabel("方案"))
        self._plan_combo = ComboBox()
        self._plan_combo.setMinimumWidth(150)
        self._plan_combo.currentIndexChanged.connect(self._switch_plan)
        layout.addWidget(self._plan_combo)
        plan_add = TransparentToolButton(FluentIcon.ADD)
        plan_add.setToolTip("新建空方案")
        plan_add.clicked.connect(self._add_plan)
        plan_copy = TransparentToolButton(FluentIcon.COPY)
        plan_copy.setToolTip("复制当前方案（含全部计划行）")
        plan_copy.clicked.connect(self._copy_plan)
        plan_rename = TransparentToolButton(FluentIcon.EDIT)
        plan_rename.setToolTip("重命名当前方案")
        plan_rename.clicked.connect(self._rename_plan)
        plan_del = TransparentToolButton(FluentIcon.DELETE)
        plan_del.setToolTip("删除当前方案")
        plan_del.clicked.connect(self._delete_plan)
        for w in (plan_add, plan_copy, plan_rename, plan_del):
            layout.addWidget(w)
        layout.addStretch()
        self._engine_label = CaptionLabel("引擎状态：读取中…")
        layout.addWidget(self._engine_label)
        add_btn = PrimaryPushButton("新增计划")
        add_btn.clicked.connect(self._add_row)
        layout.addWidget(add_btn)
        header_layout.addWidget(controls)

        # 视图切换 + 日期导航 + 批量运行
        view_bar = QWidget()
        layout2 = QHBoxLayout(view_bar)
        layout2.setContentsMargins(0, 0, 0, 0)
        layout2.setSpacing(6)
        self._view_combo = ComboBox()
        self._view_combo.addItems(["计划行", "今日时间线", "本周总览"])
        self._view_combo.setCurrentIndex(0)
        self._view_combo.setFixedWidth(140)
        self._view_combo.currentIndexChanged.connect(self._switch_view)
        layout2.addWidget(self._view_combo)
        self._nav_prev = TransparentToolButton(FluentIcon.CARE_LEFT_SOLID)
        self._nav_prev.setToolTip("前一天 / 上一周")
        self._nav_prev.clicked.connect(lambda: self._shift_timeline(-1))
        self._nav_today = TransparentPushButton("今天")
        self._nav_today.clicked.connect(self._reset_timeline)
        self._nav_next = TransparentToolButton(FluentIcon.CARE_RIGHT_SOLID)
        self._nav_next.setToolTip("后一天 / 下一周")
        self._nav_next.clicked.connect(lambda: self._shift_timeline(1))
        for w in (self._nav_prev, self._nav_today, self._nav_next):
            layout2.addWidget(w)
            w.setVisible(False)
        layout2.addStretch()
        run_all = TransparentPushButton("运行全部启用行")
        run_all.setIcon(FluentIcon.PLAY)
        run_all.clicked.connect(self._run_all_enabled)
        layout2.addWidget(run_all)
        header_layout.addWidget(view_bar)
        self.add_widget(header)

        # 「接下来」条：下一个要跑什么、什么时候、还有多久（_refresh 每轮刷新倒计时）
        self._next_card = CardWidget()
        # CardWidget 纵向默认可拉伸，会被页面布局撑高一倍多；锁定为跟随内容
        self._next_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        next_layout = QHBoxLayout(self._next_card)
        next_layout.setContentsMargins(14, 8, 14, 8)
        next_layout.setSpacing(10)
        next_tag = CaptionLabel("接下来")
        next_tag.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
        next_layout.addWidget(next_tag)
        self._next_main = BodyLabel("")
        next_layout.addWidget(self._next_main)
        next_layout.addStretch()
        self._next_more = CaptionLabel("")
        self._next_more.setStyleSheet("color:" + themeColor().name())
        next_layout.addWidget(self._next_more)
        self.add_widget(self._next_card)

        # 行列表直接铺在页面上：Tab 基类本身就是滚动区，再套一层定高内嵌滚动
        # 只会让空状态撑出一个大空框、行数多时出现双滚动条
        self._rows_host = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 4, 0, 4)
        self._rows_layout.setSpacing(6)
        self.add_widget(self._rows_host)

        # ── 时间线视图容器（今日轴 / 本周列） ──
        self._timeline_host = QWidget()
        self._timeline_layout = QVBoxLayout(self._timeline_host)
        self._timeline_layout.setContentsMargins(0, 4, 0, 4)
        self.add_widget(self._timeline_host)
        self._timeline_host.setVisible(False)
        self._tl_date = date.today()
        self._tl_week = self._monday_of(date.today())
        self._tl_sig = None

        self._reload_plans()
        self._rebuild()
        self._refresh()

    @staticmethod
    def _monday_of(day):
        return day - timedelta(days=day.isoweekday() - 1)

    # ==================== 时间线视图 ====================

    _TL_GUTTER = 46          # 左侧小时刻度宽度
    _TL_CHIP_H = 34          # 任务片高度
    _TL_BAND_MIN = 6         # 高频色带最小触发次数

    def _render_timeline(self):
        if self._view_combo.currentIndex() == 0 or not self._timeline_host.isVisible():
            return
        while self._timeline_layout.count():
            item = self._timeline_layout.takeAt(0)
            w = item.widget() if item else None
            if w:
                # deleteLater 依赖事件循环时机，可能残留旧画布；先摘出显示树立即消失
                w.hide()
                w.setParent(None)
                w.deleteLater()
        rows = [r for r in sm.plan_rows() if r.get("enabled")]
        if self._view_combo.currentIndex() == 1:
            self._timeline_layout.addWidget(self._build_day_axis(rows, self._tl_date))
        else:
            self._timeline_layout.addWidget(self._build_week_columns(rows, self._tl_week))

    def _build_day_axis(self, rows, day):
        """今日视图：00-24 垂直时间轴，任务片按真实时刻定位；高频行画成细色带。"""
        canvas = QWidget()
        canvas.setFixedSize(860, 700)
        canvas.setStyleSheet("background: transparent")

        def _grid():
            """小时刻度线与标签（每 2 小时一道）。"""
            line_color = "rgba(255,255,255,26)" if isDarkTheme() else "rgba(0,0,0,16)"
            for hour in range(0, 24, 2):
                y = 10 + hour * 28
                bar = QLabel(canvas)
                bar.setGeometry(self._TL_GUTTER, y, 800, 1)
                bar.setStyleSheet(f"background:{line_color};border:none;")
                bar.lower()
                tick = CaptionLabel(f"{hour:02d}:00", canvas)
                tick.setGeometry(0, y - 8, 42, 16)

        def _y(dt):
            return 10 + (dt.hour * 60 + dt.minute) / 1440 * 672

        _grid()
        fires = sm.expand_day(rows, day)
        # 高频行 → 细色带；普通行 → 任务片
        counts = {}
        for _dt, row in fires:
            counts[row.get("id")] = counts.get(row.get("id"), 0) + 1
        bands, chips = {}, []
        for dt, row in fires:
            rid = row.get("id")
            if counts.get(rid, 0) >= self._TL_BAND_MIN:
                first, last = bands.get(rid, (dt, dt))
                bands[rid] = (min(first, dt), max(last, dt))
                continue
            chips.append((dt, row))
        accent = themeColor()
        for rid, (first, last) in bands.items():
            row = next(r for _dt, r in fires if r.get("id") == rid)
            y1, y2 = int(_y(first)), int(_y(last))
            rail = QWidget(canvas)
            rail.setGeometry(self._TL_GUTTER + 2, y1, 5, max(8, y2 - y1))
            rail.setStyleSheet(
                f"background:rgba({accent.red()},{accent.green()},{accent.blue()},110);"
                "border-radius:2px;")
            cap = self._chip(canvas, first, row, height=30)
            cap.move(self._TL_GUTTER + 14, max(4, y1 - 15))
            cap.resize(300, 30)
            note = CaptionLabel(f"{sm.cron_describe(row.get('cron', ''))} · 当天 {counts[rid]} 次", canvas)
            note.setGeometry(self._TL_GUTTER + 320, max(10, y1 - 9), 430, 20)
        # 普通任务片：时间贴近时横向错位成两车道
        last_y = {-1: -999}
        for dt, row in chips:
            y = int(_y(dt))
            lane = 0
            if abs(y - last_y.get(0, -999)) < self._TL_CHIP_H + 2:
                lane = 1
                if abs(y - last_y.get(1, -999)) < self._TL_CHIP_H + 2:
                    continue
            last_y[lane] = y
            chip = self._chip(canvas, dt, row, height=self._TL_CHIP_H)
            chip.setGeometry(self._TL_GUTTER + 14 + lane * 390,
                             max(6, y - self._TL_CHIP_H // 2), 380, self._TL_CHIP_H)
        if not fires:
            empty = CaptionLabel("这一天没有排中的计划（◀ ▶ 换一天看看）", canvas)
            empty.setGeometry(self._TL_GUTTER + 6, 300, 420, 24)
        return canvas

    def _chip(self, parent, dt, row, height=34):
        """时间线任务片：时刻 + 备注/任务名 + 档案徽标；点击进编辑。"""
        chip = CardWidget(parent)
        layout = QHBoxLayout(chip)
        layout.setContentsMargins(10, 2, 10, 2)
        time_label = CaptionLabel(f"{dt.hour:02d}:{dt.minute:02d}")
        time_label.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
        layout.addWidget(time_label)
        remark = str(row.get("remark") or "").strip()
        name = remark or row.get("task", "")
        title = BodyLabel(name if len(name) <= 18 else name[:17] + "…")
        layout.addWidget(title)
        if remark:
            layout.addWidget(CaptionLabel(row.get("task", "")))
        profile = str(row.get("profile") or "").strip()
        if profile:
            layout.addWidget(CaptionLabel(f"档案:{profile}"))
        layout.addStretch()
        chip.setFixedHeight(height)
        rid = row.get("id")
        chip.clicked.connect(lambda _checked=False, row_id=rid: (
            self._view_combo.setCurrentIndex(0), self._edit_row(row_id)))
        return chip

    def _build_week_columns(self, rows, monday):
        """本周视图：「每天固定」通道 + 周一~周日七列议程。

        已进「每天固定」通道的行不再在七列重复铺开；列内某行当天触发 ≥6 次
        时折叠为一条「任务名 计划描述 ×N」摘要（如「签到 每 15 分钟 ×96」）。
        """
        container = QWidget()
        container.setFixedSize(860, 470)
        container.setStyleSheet("background: transparent")
        days = [monday + timedelta(days=i) for i in range(7)]

        daily = sm.daily_rows(rows, days)
        daily_ids = {r.get("id") for r in daily}
        today = date.today()
        y = 0
        if daily:
            daily_card = CardWidget(container)
            daily_card.setGeometry(0, 0, 860, 40)
            layout = QHBoxLayout(daily_card)
            layout.setContentsMargins(12, 4, 12, 4)
            layout.setSpacing(10)
            tag = CaptionLabel("每天固定")
            tag.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
            layout.addWidget(tag)
            shown = 0
            for row in daily:
                remark = str(row.get("remark") or "").strip()
                name = remark or row.get("task", "")
                if len(name) > 10:
                    name = name[:9] + "…"
                layout.addWidget(CaptionLabel(name))
                shown += 1
                if shown >= 5:
                    rest = len(daily) - shown
                    if rest > 0:
                        layout.addWidget(CaptionLabel(f"…等 {len(daily)} 行"))
                    break
            layout.addStretch()
            y = 48
        column_w = 118
        for i, day in enumerate(days):
            column = CardWidget(container)
            column.setGeometry(i * (column_w + 6), y, column_w, 460 - y)
            layout = QVBoxLayout(column)
            layout.setContentsMargins(8, 6, 8, 6)
            layout.setSpacing(3)
            header = CaptionLabel(f"{sm.WEEKDAY_NAMES[day.isoweekday()][0]} {day.month}.{day.day}")
            if day == today:
                header.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
            layout.addWidget(header)
            # 列内触发统计：排除每天固定行；高频行折叠为摘要
            day_fires = sm.expand_day([r for r in rows if r.get("id") not in daily_ids], day)
            counts = {}
            for _dt, row in day_fires:
                counts[row.get("id")] = counts.get(row.get("id"), 0) + 1
            summarized = set()
            items = 0
            for dt, row in day_fires:
                rid = row.get("id")
                if counts[rid] >= self._TL_BAND_MIN:
                    if rid in summarized:
                        continue
                    summarized.add(rid)
                    name = str(row.get("remark") or "").strip() or row.get("task", "")
                    if len(name) > 8:
                        name = name[:7] + "…"
                    item = CaptionLabel(f"{name} {sm.cron_describe(row.get('cron', ''))} ×{counts[rid]}")
                    item.setWordWrap(False)
                    layout.addWidget(item)
                    items += 1
                    continue
                remark = str(row.get("remark") or "").strip()
                name = remark or row.get("task", "")
                if len(name) > 9:
                    name = name[:8] + "…"
                item = CaptionLabel(f"{dt.hour:02d}:{dt.minute:02d} {name}")
                item.setWordWrap(False)
                layout.addWidget(item)
                items += 1
                if items >= 14:
                    layout.addWidget(CaptionLabel(f"…共 {len(day_fires)} 项"))
                    break
            layout.addStretch()
        if not any(sm.expand_day(rows, day) for day in days):
            empty = CaptionLabel("本周没有排中的计划", container)
            empty.setGeometry(self._TL_GUTTER + 6, y + 20, 400, 24)
        return container

    def _switch_view(self, index):
        timeline = index != 0
        self._rows_host.setVisible(not timeline)
        self._timeline_host.setVisible(timeline)
        for w in (self._nav_prev, self._nav_today, self._nav_next):
            w.setVisible(timeline)
        if timeline:
            self._render_timeline()

    def _shift_timeline(self, direction):
        if self._view_combo.currentIndex() == 1:
            self._tl_date += timedelta(days=direction)
        else:
            self._tl_week += timedelta(days=7 * direction)
        self._render_timeline()

    def _reset_timeline(self):
        self._tl_date = date.today()
        self._tl_week = self._monday_of(date.today())
        self._render_timeline()

    # ---------- 行渲染 ----------

    def _rebuild(self):
        self._rebuilding = True
        try:
            self._row_cards = {}
            self._row_ids = []
            while self._rows_layout.count():
                item = self._rows_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            rows = sm.plan_rows()
            if not rows:
                # 空状态只给一行轻提示，不套卡片不撑高度
                hint = CaptionLabel("这个方案还没有计划——点右上角「新增计划」创建第一行；"
                                    "再到「任务」页开启「计划任务引擎」后才会自动执行。")
                hint.setWordWrap(True)
                self._rows_layout.addWidget(hint)
            for row in rows:
                self._row_ids.append(row.get("id"))
                self._rows_layout.addWidget(self._row_card(row))
            # 行结构变化（增删改）后，时间线视图下次显示/刷新时重绘
            self._tl_sig = None
        finally:
            self._rebuilding = False
        if self._view_combo.currentIndex() != 0 and self._timeline_host.isVisible():
            self._render_timeline()
        # 立即同步「接下来」条与行状态，不等 3 秒定时器
        self._refresh()

    def _row_card(self, row):
        """构建一张行卡片；动态字段状态登记到 self._row_cards 供 _refresh 刷新。"""
        card = CardWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(10)
        switch = SwitchButton()
        switch.setOnText("启")
        switch.setOffText("停")
        switch.setChecked(bool(row.get("enabled")))
        switch.checkedChanged.connect(lambda on, rid=row.get("id"): self._toggle_row(rid, bool(on)))
        top.addWidget(switch)
        remark = str(row.get("remark") or "").strip()
        title = SubtitleLabel(remark or row.get("task", ""))
        title.setWordWrap(False)
        title.setMaximumWidth(340)
        title.setToolTip(row.get("task", ""))
        top.addWidget(title)
        if remark:
            task_label = CaptionLabel(row.get("task", ""))
            task_label.setMaximumWidth(200)
            top.addWidget(task_label)
        profile = str(row.get("profile") or "").strip()
        if profile:
            profile_label = CaptionLabel(f"档案：{profile}")
            profile_label.setMaximumWidth(220)
            profile_label.setToolTip(profile)
            top.addWidget(profile_label)
        top.addWidget(CaptionLabel(f"优先级 {row.get('priority', 20)}"))
        top.addStretch()
        run_btn = TransparentToolButton(FluentIcon.PLAY)
        run_btn.setToolTip("立即运行这一行")
        run_btn.clicked.connect(lambda _, rid=row.get("id"): self._run_row(rid))
        top.addWidget(run_btn)
        edit_btn = TransparentToolButton(FluentIcon.EDIT)
        edit_btn.setToolTip("编辑")
        edit_btn.clicked.connect(lambda _, rid=row.get("id"): self._edit_row(rid))
        top.addWidget(edit_btn)
        del_btn = TransparentToolButton(FluentIcon.DELETE)
        del_btn.setToolTip("删除")
        del_btn.clicked.connect(lambda _, rid=row.get("id"): self._delete_row(rid))
        top.addWidget(del_btn)
        layout.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        desc = CaptionLabel(sm.cron_describe(row.get("cron", "")))
        desc.setStyleSheet("color:" + themeColor().name())
        desc.setMaximumWidth(300)
        bottom.addWidget(desc)
        bottom.addStretch()
        schedule_info = CaptionLabel("")
        schedule_info.setMaximumWidth(360)
        bottom.addWidget(schedule_info)
        result_info = CaptionLabel("")
        bottom.addWidget(result_info)
        layout.addLayout(bottom)

        self._row_cards[row.get("id")] = {
            "switch": switch, "desc": desc, "schedule": schedule_info,
            "result": result_info, "row": row,
        }
        return card

    # ---------- 方案操作 ----------

    def _reload_plans(self):
        """方案下拉框同步磁盘数据（信号阻塞期间刷新，不触发切换）。"""
        data = sm.load_schedule()
        self._plan_ids = [p["id"] for p in data["plans"]]
        combo = self._plan_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItems([p["name"] for p in data["plans"]])
        active = data["active_id"]
        if active in self._plan_ids:
            combo.setCurrentIndex(self._plan_ids.index(active))
        combo.blockSignals(False)

    def _switch_plan(self, index):
        """切到所选方案：启用行 next_run 从现在重算（set_active_plan 内置）。"""
        if index < 0 or index >= len(self._plan_ids):
            return
        plan_id = self._plan_ids[index]
        data = sm.load_schedule()
        if plan_id == data.get("active_id"):
            return
        name = next((p["name"] for p in data["plans"] if p["id"] == plan_id), "")
        sm.set_active_plan(plan_id)
        self._rebuild()
        InfoBar.success(f"已切换到「{name}」", "该方案启用行的下次触发已从当前时间重新计算",
                        duration=2500, position=InfoBarPosition.TOP, parent=self)

    def _add_plan(self):
        default = f"方案 {len(self._plan_ids) + 1}"
        name = _prompt_name(self, "新建方案（一套独立的计划行）", default)
        if not name:
            return
        plan = sm.add_plan(name)
        sm.set_active_plan(plan["id"])
        self._reload_plans()
        self._rebuild()

    def _copy_plan(self):
        source = sm.active_plan()
        name = _prompt_name(self, f"复制方案「{source['name']}」为", f"{source['name']} 副本")
        if not name:
            return
        plan = sm.copy_plan(source["id"], name)
        if plan is None:
            InfoBar.warning("复制失败", "方案数据读取失败，请重试", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        sm.set_active_plan(plan["id"])
        self._reload_plans()
        self._rebuild()
        InfoBar.success("已复制", f"新方案「{plan['name']}」已创建并设为生效", duration=2500,
                        position=InfoBarPosition.TOP, parent=self)

    def _rename_plan(self):
        plan = sm.active_plan()
        name = _prompt_name(self, "重命名方案", plan["name"])
        if not name or name == plan["name"]:
            return
        sm.rename_plan(plan["id"], name)
        self._reload_plans()

    def _delete_plan(self):
        plan = sm.active_plan()
        box = MessageBox("删除方案？", f"将删除方案「{plan['name']}」及其 {len(plan['rows'])} 行计划。",
                         parent=self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec() != QDialog.Accepted:
            return
        sm.delete_plan(plan["id"])
        self._reload_plans()
        self._rebuild()
        InfoBar.success("已删除", "计划与运行状态一并清除", duration=2000,
                        position=InfoBarPosition.TOP, parent=self)

    # ---------- 行操作 ----------

    def _toggle_row(self, row_id, on):
        row = self._row_by_id(row_id)
        if row is None:
            # 行已被外部改变（备份导入/切方案）：放弃本次开关，等 3 秒刷新重建
            return
        patch = {"enabled": bool(on)}
        if on:
            nxt = sm.compute_next_run(row)
            patch["next_run"] = sm.fmt_time(nxt) if nxt else ""   # 永不触发的 cron 保持停摆
        sm.update_row(row_id, patch)
        self._refresh()

    def _run_row(self, row_id):
        row = self._row_by_id(row_id)
        if row is None:
            return                    # 行已被外部改变（备份导入/切方案）：无事可做
        if not row.get("enabled"):
            InfoBar.warning("该行未启用", "先打开行开关再立即运行", duration=2000,
                            position=InfoBarPosition.TOP, parent=self)
            return
        sm.run_now(row_id)
        if not self._engine_on():
            InfoBar.warning("计划任务引擎未开启", "请到「任务」页开启后台触发任务「计划任务引擎」",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.success("已触发", "引擎将在一秒内运行该行", duration=1500,
                            position=InfoBarPosition.TOP, parent=self)

    def _run_all_enabled(self):
        if not any(r.get("enabled") for r in sm.plan_rows()):
            InfoBar.warning("没有启用中的计划", "先打开至少一行的开关再立即运行", duration=2500,
                            position=InfoBarPosition.TOP, parent=self)
            return
        sm.run_now()
        if not self._engine_on():
            InfoBar.warning("计划任务引擎未开启", "请到「任务」页开启后台触发任务「计划任务引擎」",
                            duration=3000, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.success("已触发", "全部启用行将按优先级依次运行", duration=1500,
                            position=InfoBarPosition.TOP, parent=self)

    def _add_row(self):
        dlg = _RowEditor(parent=self)
        if dlg.exec() == QDialog.Accepted:
            sm.add_row(dlg.result_row())
            self._rebuild()

    def _edit_row(self, row_id):
        row = self._row_by_id(row_id)
        if not row:
            return
        dlg = _RowEditor(parent=self, row=row)
        if dlg.exec() == QDialog.Accepted:
            sm.update_row(row_id, dlg.result_row())
            self._rebuild()

    def _delete_row(self, row_id):
        row = self._row_by_id(row_id)
        task = (row or {}).get("task", "")
        box = MessageBox("删除计划？", f"将删除「{task}」这一行调度计划。", parent=self)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if box.exec() == QDialog.Accepted:
            sm.delete_row(row_id)
            self._rebuild()

    # ---------- 刷新 ----------

    def _upcoming_fires(self, count=3):
        """生效方案启用行接下来的运行，排序对齐引擎真实执行顺序。

        已到期（引擎开启即跑）排最前，内部按 (优先级, 行序)；未到期按
        (时刻, 优先级, 行序)。停摆行（next_run 为空 = cron 永不触发）不展示，
        以免伪造倒计时误导。
        """
        now = datetime.now()
        expired, upcoming = [], []
        for index, row in enumerate(sm.plan_rows()):
            if not row.get("enabled") or not row.get("task"):
                continue
            nxt = sm.parse_time(row.get("next_run", ""))
            if nxt is None:
                continue                        # 未排期/停摆：不伪造「接下来」
            priority = self._as_priority(row)
            entry = (priority, index)
            (expired if nxt <= now else upcoming).append((nxt, entry, row))
        expired.sort(key=lambda pair: pair[1])                # (优先级, 行序)
        upcoming.sort(key=lambda pair: (pair[0], pair[1]))    # (时刻, (优先级, 行序))
        ordered = [(nxt, row) for nxt, _entry, row in expired + upcoming]
        return ordered[:count]

    @staticmethod
    def _as_priority(row):
        try:
            return int(row.get("priority", 20))
        except (TypeError, ValueError):
            return 20

    def _update_next_strip(self, now):
        """「接下来」条：下一个任务/时刻/倒计时 + 之后的队列。"""
        fires = self._upcoming_fires(3)
        if not fires:
            self._next_main.setText("没有启用中的计划")
            self._next_more.setText("")
            return
        nxt, row = fires[0]
        name = (row.get("remark") or "").strip() or row.get("task", "")
        if nxt <= now:
            head = f"{name} —— 已到期，引擎开启后立即执行"
        else:
            head = f"{name} · {_when_words(nxt, now)}（{_in_words(nxt, now)}）"
        self._next_main.setText(head)
        self._next_main.setToolTip(row.get("task", ""))
        rest = " · ".join(
            f"{_when_words(t, now)} {(r.get('remark') or '').strip() or r.get('task', '')}"
            for t, r in fires[1:])
        self._next_more.setText(("之后 " + rest) if rest else "")
        self._next_more.setToolTip(rest)

    def _row_by_id(self, row_id):
        for row in sm.plan_rows():
            if row.get("id") == row_id:
                return row
        return None

    def _engine_on(self):
        task = self.executor.get_task_by_class(self._engine_cls()) if self.executor else None
        return bool(task is not None and getattr(task, "_enabled", False))

    @staticmethod
    def _engine_cls():
        from src.tasks.ScheduledTasksRunner import ScheduledTasksRunner
        return ScheduledTasksRunner

    def _refresh(self):
        if not self.isVisible():
            return
        self._profile_cache = {}   # 本轮档案名缓存（跨轮重读，避免备份导入后陈旧）
        now = datetime.now()
        # 引擎状态
        on = self._engine_on()
        self._engine_label.setText(
            "引擎状态：运行中（按计划自动执行）" if on
            else "引擎状态：已停止（到「任务」页开启「计划任务引擎」才会执行）")
        self._update_next_strip(now)
        # 方案列表/生效方案变化（备份导入等）→ 同步顶部下拉框（签名含方案名：重命名也要刷新下拉）
        data = sm.load_schedule()
        plan_sig = (tuple((p["id"], p.get("name")) for p in data["plans"]), data["active_id"])
        if plan_sig != self._plan_sig:
            self._plan_sig = plan_sig
            self._reload_plans()
        # 行状态：结构变化则整表重建，否则只刷新引擎写回的动态字段
        rows = {r.get("id"): r for r in sm.plan_rows()}
        if list(rows.keys()) != self._row_ids:
            if not self._rebuilding:            # _rebuild 尾部的 _refresh 不许反向再重建
                self._rebuild()
            return
        for row_id, card in self._row_cards.items():
            row = rows.get(row_id) or {}
            if row.get("enabled"):
                nxt = sm.parse_time(row.get("next_run", ""))
                if nxt is None:
                    schedule_text = "下次 未排期"
                elif nxt <= now:
                    schedule_text = "下次 已到期（引擎开启后立即执行）"
                else:
                    schedule_text = f"下次 {_when_words(nxt, now)}（{_in_words(nxt, now)}）"
            else:
                schedule_text = "停用中"
            parts = [schedule_text]
            if row.get("last_run"):
                parts.append(f"上次 {row['last_run']}")
            # 档案被删时在行上即时标出，让用户在触发前就能发现（档案名列表同轮按任务缓存）
            profile = str(row.get("profile") or "").strip()
            task_name = row.get("task", "")
            cache = self._profile_cache
            if task_name not in cache:
                cache[task_name] = _profile_names(task_name)
            if profile and profile not in cache[task_name]:
                parts.append("档案不存在，触发时将跳过")
            card["schedule"].setText(" · ".join(parts))
            if row.get("last_run") or row.get("last_status"):
                status = _STATUS_TEXT.get(row.get("last_status", ""), "—")
                message = row.get("last_message") or ""
                card["result"].setText(f"上次结果：{status}" + (f"（{message}）" if message else ""))
            else:
                card["result"].setText("从未运行")
        # 时间线视图跟随引擎写回的数据变化重绘
        if self._view_combo.currentIndex() != 0 and self._timeline_host.isVisible():
            sig = tuple((rid, r.get("last_run"), r.get("next_run"), r.get("last_status"))
                        for rid, r in rows.items())
            if sig != self._tl_sig:
                self._tl_sig = sig
                self._render_timeline()

    @property
    def name(self):
        return "计划任务"
