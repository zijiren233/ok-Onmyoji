"""调度面板：配置间隔与上次运行时间，实时显示下次运行时间。"""
import json
import os
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel, CheckBox, FluentIcon, LineEdit,
    SubtitleLabel, TitleLabel, InfoBar, InfoBarPosition,
)

from ok.gui.widget.CustomTab import CustomTab
from src.globals import ALL_TASK_NAMES, migrate_legacy_task_names
from src.schedule_common import (DEFAULT_INTERVAL, DEFAULT_TIME, calc_next,
                                 fmt_time, parse_time, schedule_config_file)

CONFIG_FILE = schedule_config_file()


def _default_schedule():
    return {
        "enabled": False,
        "last_run": DEFAULT_TIME,
        "interval": DEFAULT_INTERVAL,
        "next_run": DEFAULT_TIME,
    }


def _default_schedules():
    return {n: _default_schedule() for n in ALL_TASK_NAMES}


def _load_cfg():
    try:
        with open(schedule_config_file(), "r", encoding="utf-8") as f:
            return migrate_legacy_task_names(json.load(f))
    except (OSError, json.JSONDecodeError):
        return {"schedules": _default_schedules()}


def _save_cfg(data):
    path = schedule_config_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


class ScheduleTab(CustomTab):

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.SYNC
        self._rows = {}
        self._setup_ui()
        # 定时刷新：任务运行后 last_run/next_run 实时更新
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(3000)

    def _setup_ui(self):
        self.add_widget(TitleLabel("调度面板"))
        self.add_widget(BodyLabel("格式：上次运行 YYYY.M.D HH:MM  间隔 H:MM  例：2026.7.14 14:00  24:00"))

        # 表头
        hdr = QWidget()
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(0, 4, 0, 4)
        hl.addSpacing(78)
        hl.addWidget(SubtitleLabel("启用"))
        hl.addSpacing(27)
        hl.addWidget(SubtitleLabel("上次运行时间"), 0)
        hl.addSpacing(30)
        hl.addWidget(SubtitleLabel("间 隔"), 0)
        hl.addSpacing(40)
        hl.addWidget(SubtitleLabel("下次运行"), 0)
        hl.addStretch()
        self.add_widget(hdr)

        # 任务行
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(2)

        cfg = _load_cfg()
        schedules = cfg.get("schedules", _default_schedules())
        for name in ALL_TASK_NAMES:
            s = schedules.get(name) or _default_schedule()
            layout.addWidget(self._row(name, s))
        layout.addStretch()
        self.add_widget(content)

    def _row(self, name, cfg):
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 3, 0, 3)
        l.setSpacing(0)

        nl = BodyLabel(name)
        nl.setFixedWidth(140)
        l.addWidget(nl)
        l.addSpacing(6)

        cb = CheckBox()
        cb.setChecked(cfg.get("enabled", False))
        l.addWidget(cb)
        l.addSpacing(20)

        lr = LineEdit()
        lr.setText(str(cfg.get("last_run", DEFAULT_TIME)))
        lr.setPlaceholderText("YYYY.M.D HH:MM")
        lr.setFixedWidth(155)
        l.addWidget(lr)
        l.addSpacing(8)

        iv = LineEdit()
        iv.setText(str(cfg.get("interval", DEFAULT_INTERVAL)))
        iv.setPlaceholderText("H:MM")
        iv.setFixedWidth(60)
        l.addWidget(iv)
        l.addSpacing(12)

        nx = BodyLabel(cfg.get("next_run", DEFAULT_TIME) if cfg.get("enabled") else "—")
        nx.setFixedWidth(170)
        l.addWidget(nx)
        l.addStretch()

        self._rows[name] = {"enabled": cb, "last_run": lr, "interval": iv, "next": nx}

        # 用户编辑时实时刷新下次运行时间并自动保存
        def update_next():
            if cb.isChecked():
                nr = calc_next(lr.text().strip(), iv.text().strip())
                nx.setText(fmt_time(nr) if nr else "—")
            else:
                nx.setText("—")
            self._save(show_toast=False)

        cb.stateChanged.connect(lambda _: update_next())
        lr.editingFinished.connect(update_next)
        iv.editingFinished.connect(update_next)

        return w

    def _save(self, show_toast=True):
        schedules = {}
        for name, r in self._rows.items():
            lr_text = r["last_run"].text().strip()
            iv_text = r["interval"].text().strip()
            enabled = r["enabled"].isChecked()

            nr = calc_next(lr_text, iv_text) if enabled else None
            schedules[name] = {
                "enabled": enabled,
                "last_run": lr_text,
                "interval": iv_text,
                "next_run": fmt_time(nr) if nr else DEFAULT_TIME,
            }

        _save_cfg({"schedules": schedules})
        if show_toast:
            InfoBar.success("已保存", "调度配置已更新", duration=1500,
                            position=InfoBarPosition.TOP, parent=self)

    def _refresh(self):
        """定时重新加载配置文件，刷新 last_run/next_run 显示（不触发编辑回调）。"""
        if not self.isVisible():
            return
        cfg = _load_cfg()
        schedules = cfg.get("schedules", _default_schedules())
        for name, r in self._rows.items():
            s = schedules.get(name) or _default_schedule()
            enabled = s.get("enabled", False)
            for w in (r["enabled"], r["last_run"], r["interval"]):
                w.blockSignals(True)
            r["enabled"].setChecked(enabled)
            if not r["last_run"].hasFocus():
                r["last_run"].setText(str(s.get("last_run", DEFAULT_TIME)))
            if not r["interval"].hasFocus():
                r["interval"].setText(str(s.get("interval", DEFAULT_INTERVAL)))
            r["next"].setText(s.get("next_run", DEFAULT_TIME) if enabled else "—")
            for w in (r["enabled"], r["last_run"], r["interval"]):
                w.blockSignals(False)

    @property
    def name(self):
        return "调度面板"
