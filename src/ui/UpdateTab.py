import os
import subprocess
import sys

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    ComboBox,
    FluentIcon,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    SubtitleLabel,
    TitleLabel,
)

from ok.gui.widget.CustomTab import CustomTab

try:
    import deploy as _deploy
except Exception:
    _deploy = None


class _Worker(QThread):
    finished_msg = Signal(bool, str, object)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self):
        try:
            res = self._fn(*self._args, **self._kwargs)
            self.finished_msg.emit(True, "完成", res)
        except Exception as e:
            self.finished_msg.emit(False, str(e), None)


class UpdateTab(CustomTab):
    """GUI 内置仓库/分支/Tag/Commit 切换与一键自动更新页签。"""

    def __init__(self):
        super().__init__()
        self.icon = FluentIcon.UPDATE
        self._worker = None
        self._root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        state = _deploy._load_state(self._root) if _deploy else {
            "repo": "zijiren233/ok-Onmyoji", "ref_type": "branch", "ref": "full-fixed", "commit": "", "updated_at": ""
        }

        self.add_widget(TitleLabel("版本与更新"))
        desc = BodyLabel(
            "支持直接切换 GitHub 仓库、分支最新 commit、Tag 或指定提交；"
            "更新时自动保留 configs / logs / screenshots 等用户数据。"
        )
        desc.setWordWrap(True)
        self.add_widget(desc)

        self.status_label = BodyLabel("")
        self.status_label.setWordWrap(True)
        self.add_widget(self.status_label)
        self._refresh_status_label(state)

        form = QWidget()
        layout = QVBoxLayout(form)
        layout.setContentsMargins(0, 12, 0, 0)

        # 仓库地址
        r1 = QHBoxLayout()
        r1.addWidget(BodyLabel("GitHub 仓库："))
        self.repo_edit = LineEdit()
        self.repo_edit.setText(state.get("repo", "zijiren233/ok-Onmyoji"))
        self.repo_edit.setPlaceholderText("owner/repo 或 https://github.com/owner/repo")
        r1.addWidget(self.repo_edit, 1)
        layout.addLayout(r1)

        # 类型 + 目标分支/Tag/Commit
        r2 = QHBoxLayout()
        r2.addWidget(BodyLabel("目标类型："))
        self.type_combo = ComboBox()
        self.type_combo.addItems(["branch", "tag", "commit"])
        cur_type = state.get("ref_type", "branch")
        if cur_type in ("branch", "tag", "commit"):
            self.type_combo.setCurrentText(cur_type)
        r2.addWidget(self.type_combo)

        r2.addWidget(BodyLabel("分支 / Tag / Commit："))
        self.ref_edit = LineEdit()
        self.ref_edit.setText(state.get("ref", "full-fixed"))
        self.ref_edit.setPlaceholderText("如 full-fixed / v1.5.0 / commit SHA")
        r2.addWidget(self.ref_edit, 1)

        self.fetch_btn = PushButton(FluentIcon.SYNC, "拉取远程列表")
        self.fetch_btn.clicked.connect(self._on_fetch_refs)
        r2.addWidget(self.fetch_btn)
        layout.addLayout(r2)

        # 远程列表快速选择
        r2b = QHBoxLayout()
        r2b.addWidget(BodyLabel("远程可选："))
        self.ref_combo = ComboBox()
        self.ref_combo.setPlaceholderText("点击「拉取远程列表」后可在此快速选择")
        self.ref_combo.currentTextChanged.connect(self._on_pick_ref)
        r2b.addWidget(self.ref_combo, 1)
        layout.addLayout(r2b)

        # 代理与镜像
        r3 = QHBoxLayout()
        r3.addWidget(BodyLabel("代理（可选）："))
        self.proxy_edit = LineEdit()
        self.proxy_edit.setText(os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or "")
        self.proxy_edit.setPlaceholderText("如 http://127.0.0.1:7897（留空直连）")
        r3.addWidget(self.proxy_edit, 1)

        r3.addWidget(BodyLabel("加速镜像（可选）："))
        self.mirror_edit = LineEdit()
        self.mirror_edit.setPlaceholderText("如 https://gh-proxy.com/（留空直连）")
        r3.addWidget(self.mirror_edit, 1)
        layout.addLayout(r3)

        # 操作按钮
        r4 = QHBoxLayout()
        self.check_btn = PrimaryPushButton(FluentIcon.UPDATE, "检查并更新")
        self.check_btn.clicked.connect(lambda: self._on_update(force=False))
        r4.addWidget(self.check_btn)

        self.force_btn = PushButton(FluentIcon.DOWNLOAD, "强制重新部署")
        self.force_btn.clicked.connect(lambda: self._on_update(force=True))
        r4.addWidget(self.force_btn)

        self.restart_btn = PushButton(FluentIcon.POWER_BUTTON, "重启生效")
        self.restart_btn.clicked.connect(self._on_restart)
        r4.addWidget(self.restart_btn)
        r4.addStretch()
        layout.addLayout(r4)

        self.add_widget(form)

        self.add_widget(SubtitleLabel("操作日志"))
        self.log_label = BodyLabel("就绪。")
        self.log_label.setWordWrap(True)
        self.add_widget(self.log_label)

    @property
    def name(self):
        return "版本与更新"

    def _refresh_status_label(self, state):
        sha = (state.get("commit") or "")[:12]
        sha_txt = f" [{sha}]" if sha else ""
        upd = state.get("updated_at") or "未记录"
        self.status_label.setText(
            f"当前版本：{state.get('repo', '')} @ {state.get('ref_type', 'branch')}:{state.get('ref', '')}{sha_txt}  |  更新时间：{upd}"
        )

    def _set_busy(self, busy, msg=""):
        for btn in (self.fetch_btn, self.check_btn, self.force_btn):
            btn.setEnabled(not busy)
        if msg:
            self.log_label.setText(msg)

    def _on_pick_ref(self, text):
        if text and ":" in text:
            t, r = text.split(":", 1)
            if t in ("branch", "tag"):
                self.type_combo.setCurrentText(t)
                self.ref_edit.setText(r)

    def _on_fetch_refs(self):
        if not _deploy:
            self.log_label.setText("未找到 deploy.py 模块。")
            return
        repo = self.repo_edit.text().strip()
        proxy = self.proxy_edit.text().strip() or None
        self._set_busy(True, f"正在拉取 {repo} 的分支与 Tag 列表...")
        self._worker = _Worker(_deploy.list_remote_refs, repo, proxy=proxy)
        self._worker.finished_msg.connect(self._after_fetch_refs)
        self._worker.start()

    def _after_fetch_refs(self, ok, msg, res):
        self._set_busy(False)
        if not ok or not res:
            self.log_label.setText(f"拉取失败：{msg}")
            return
        branches, tags = res
        items = [f"branch:{b}" for b in branches] + [f"tag:{t}" for t in tags]
        self.ref_combo.clear()
        self.ref_combo.addItems(items)
        self.log_label.setText(f"拉取成功：共 {len(branches)} 个分支、{len(tags)} 个 Tag，可在上方下拉框快速选择。")

    def _on_update(self, force=False):
        if not _deploy:
            self.log_label.setText("未找到 deploy.py 模块。")
            return
        repo = self.repo_edit.text().strip()
        ref_type = self.type_combo.currentText()
        ref = self.ref_edit.text().strip()
        proxy = self.proxy_edit.text().strip() or None
        mirror = self.mirror_edit.text().strip()
        if not repo or not ref:
            self.log_label.setText("请先填写仓库与目标分支/Tag/Commit。")
            return
        action = "强制部署" if force else "检查并更新"
        self._set_busy(True, f"正在{action} {repo} @ {ref_type}:{ref} ...")
        self._worker = _Worker(
            _deploy.deploy_ref, self._root, repo, ref_type, ref,
            proxy=proxy, mirror=mirror, force=force
        )
        self._worker.finished_msg.connect(self._after_update)
        self._worker.start()

    def _after_update(self, ok, msg, updated):
        self._set_busy(False)
        if not ok:
            self.log_label.setText(f"更新失败：{msg}")
            return
        state = _deploy._load_state(self._root)
        self._refresh_status_label(state)
        if updated:
            self.log_label.setText("更新完成！请点击「重启生效」以加载最新代码。")
        else:
            self.log_label.setText("当前已是最新版本，无需更新。")

    def _on_restart(self):
        main_py = os.path.join(self._root, "main.py")
        if not os.path.exists(main_py):
            self.log_label.setText("未找到 main.py，请手动重启程序。")
            return
        subprocess.Popen([sys.executable, main_py], cwd=self._root)
        os._exit(0)
