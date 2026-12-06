# -*- coding: utf-8 -*-
"""流程图导出工具：渲染环境准备。Windows 的 offscreen 平台插件不挂系统字体库——不把 Qt
指到系统字体目录时，导出的流程图里所有文字都是方框（位图层面每个字都一样）。

    python -m unittest discover tests
"""
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

QT_AVAILABLE = find_spec("PySide6") is not None

# 命令行端到端需要任务注册表（src.config 依赖 ok-script 框架）：与其它用例同口径探测
from tests._support import OK_AVAILABLE

from tools.export_flowcharts import _setup_qt_platform


class QtPlatformSetupTest(unittest.TestCase):
    """环境准备是纯函数式的（只动环境变量），各种预设下行为确定。"""

    def test_offscreen_by_default(self):
        """不预设：走 offscreen；Windows 下同时把 Qt 指到系统字体目录。"""
        with mock.patch.dict(os.environ, {}, clear=True):
            _setup_qt_platform()
            self.assertEqual(os.environ["QT_QPA_PLATFORM"], "offscreen")
            fonts = os.path.join(os.environ.get("WINDIR") or r"C:\Windows", "Fonts")
            if sys.platform == "win32" and os.path.isdir(fonts):
                self.assertEqual(os.environ.get("QT_QPA_FONTDIR"), fonts)

    def test_explicit_platform_untouched(self):
        """调用方显式指定平台（如 windows，字体度量与 GUI 一致）：不覆盖、不添字体目录。"""
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "windows"}, clear=True):
            _setup_qt_platform()
            self.assertEqual(os.environ["QT_QPA_PLATFORM"], "windows")
            self.assertNotIn("QT_QPA_FONTDIR", os.environ)

    def test_user_fontdir_respected(self):
        """调用方自带的字体目录优先。"""
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen",
                                           "QT_QPA_FONTDIR": r"D:\myfonts"}, clear=True):
            _setup_qt_platform()
            self.assertEqual(os.environ["QT_QPA_FONTDIR"], r"D:\myfonts")


class RenderedGlyphsTest(unittest.TestCase):
    @unittest.skipUnless(QT_AVAILABLE, "需要 PySide6")
    def test_rendered_cjk_glyphs_are_real(self):
        """端到端：按工具的环境准备新建 QApplication，把两个不同的汉字分别画出来。字体库
        为空时两者都是同一个方框（位图相同）；有真字体时位图必然不同。放子进程跑——
        QApplication 是进程单例，环境变量必须在建它之前设好。"""
        script = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from tools.export_flowcharts import _setup_qt_platform\n"
            "_setup_qt_platform()\n"
            "from PySide6.QtGui import QColor, QFont, QImage, QPainter, Qt\n"
            "from PySide6.QtWidgets import QApplication\n"
            "app = QApplication(sys.argv[:1])\n"
            "def ink(ch):\n"
            "    img = QImage(240, 240, QImage.Format_ARGB32)\n"
            "    img.fill(QColor('white'))\n"
            "    p = QPainter(img)\n"
            "    f = QFont(app.font())\n"
            "    f.setPointSize(64)\n"
            "    p.setFont(f)\n"
            "    p.drawText(img.rect(), int(Qt.AlignmentFlag.AlignCenter), ch)\n"
            "    p.end()\n"
            "    return img\n"
            "a, b = ink('一'), ink('国')\n"
            "print('REAL' if a != b else 'TOFU')\n"
        )
        r = subprocess.run([sys.executable, "-c", script, REPO_ROOT],
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("REAL", r.stdout, "导出环境里没有可用字体：流程图文字会全是方框")


class CliCheckTest(unittest.TestCase):
    @unittest.skipUnless(QT_AVAILABLE and OK_AVAILABLE, "需要 PySide6 与 ok-script 框架")
    def test_missing_task_rejects_export_before_writing(self):
        script = os.path.join(REPO_ROOT, "tools", "export_flowcharts.py")
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, script, "--out", folder, "--task", "DailyTask",
                                     "--task", "UnknownTask"], capture_output=True, timeout=60)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"UnknownTask", result.stderr)
            self.assertEqual(os.listdir(folder), [])

    @unittest.skipUnless(QT_AVAILABLE and OK_AVAILABLE, "需要 PySide6 与 ok-script 框架")
    def test_check_mode_renders_without_writing(self):
        """`--check` 端到端：逐任务只渲染不落盘，退出码 0。此前 None 路径被一路传进
        os.path.dirname 直接抛 TypeError——文档写明的提交前校验入口实际不可用。"""
        script = os.path.join(REPO_ROOT, "tools", "export_flowcharts.py")
        before = set(os.listdir(REPO_ROOT))
        r = subprocess.run([sys.executable, script, "--check", "--task", "AbyssShadowsTask"],
                           cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-2000:])
        self.assertIn("AbyssShadowsTask", r.stdout)
        self.assertEqual(set(os.listdir(REPO_ROOT)), before)      # 不写任何文件


if __name__ == '__main__':
    unittest.main()
