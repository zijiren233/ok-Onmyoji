# -*- coding: utf-8 -*-
"""从任务源码重新生成全部流程图 PNG（说明 + 参考数据表 + 流程图，与 GUI「流程」页签同一渲染路径）。

Usage: python tools/export_flowcharts.py [--out DIR] [--task 类名 ...] [--scale 2.0] [--check]

流程图的唯一事实源是各任务类上的 FLOW_CHART（流程 DSL）、README（说明）与可选的
FLOW_TABLES（参考数据表），都随代码提交；本工具只做「源码 → 图片」的确定性渲染，
改了源码重跑即可再生。
  --out DIR    输出目录（默认 docs/flowcharts）
  --task NAME  只导出指定任务类（可重复给）
  --scale N    导出倍率（默认 2.0）
  --check      只校验：每个流程图都能解析并渲染，不写文件（CI/提交前用）
渲染走 src/ui/flowchart.render_flow_png（与 GUI 页签、单测同一实现，不另写一套）。
默认离屏渲染（offscreen）；Windows 下 offscreen 不带系统字体库，本工具会把 Qt 指到系统
字体目录，否则文字全是方框。想与 GUI 字体度量完全一致可设 QT_QPA_PLATFORM=windows。
"""
import argparse
import os
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
# ok-script 导入后会用日志 handler 接管 sys.stdout：先存下真实终端流用于打印结果
_STDOUT = sys.stdout


def _say(msg=""):
    print(msg, file=_STDOUT, flush=True)


def _setup_qt_platform():
    """离屏渲染也得有字可画。Windows 的 offscreen 插件不挂系统字体库：不指定字体目录时
    全部文字都画成方框（同一份源码实测——offscreen 全方框，指定系统字体目录后正常），所以
    offscreen 下把 Qt 指到系统字体目录。调用方显式设了 QT_QPA_PLATFORM（如 windows，字体
    度量与 GUI 一致）则不干预。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.environ["QT_QPA_PLATFORM"] == "offscreen" and sys.platform == "win32":
        fonts = os.path.join(os.environ.get("WINDIR") or r"C:\Windows", "Fonts")
        if os.path.isdir(fonts):
            os.environ.setdefault("QT_QPA_FONTDIR", fonts)


def _fallback_framework():
    """仓库未内置 ok-script 时，回退到本机运行目录（与本机单测同口径）。"""
    try:
        import ok  # noqa: F401
        return
    except ImportError:
        pass
    fb = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "ok-Onmyoji" / "data" / "apps" / "ok-Onmyoji" / "working"
    if (fb / "ok").is_dir():
        sys.path.append(str(fb))


def iter_task_classes(only):
    """遍历注册表里的全部任务类（onetime + trigger），按 only 过滤。"""
    from src.config import config

    for module_name, class_name in config["onetime_tasks"] + config["trigger_tasks"]:
        if only and class_name not in only:
            continue
        module = __import__(module_name, fromlist=[class_name])
        yield getattr(module, class_name)


def main():
    ap = argparse.ArgumentParser(description="regenerate task flowchart PNGs from source")
    ap.add_argument("--out", default=str(REPO / "docs" / "flowcharts"))
    ap.add_argument("--task", action="append", default=[], help="task class name (repeatable)")
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--check", action="store_true", help="render only, write nothing")
    args = ap.parse_args()
    _setup_qt_platform()
    _fallback_framework()
    import logging

    logging.disable(logging.CRITICAL)   # 框架导入会接管 stdout：静音避免污染命令行输出
    from src.ui.flow_dsl import normalize
    from src.ui.flowchart import render_flow_png

    rendered, skipped = [], []
    for cls in iter_task_classes(set(args.task)):
        chart = vars(cls).get("FLOW_CHART")
        if chart is None:
            skipped.append(cls.__name__)
            continue
        normalize(chart)                # DSL 语法错误在此直接抛出，不会写出半成品
        target = None if args.check else os.path.join(args.out, f"{cls.__name__}.png")
        ok, height = render_flow_png(chart, target, readme=vars(cls).get("README") or "",
                                     scale=args.scale, tables=vars(cls).get("FLOW_TABLES"))
        if not ok or height <= 0:
            raise SystemExit(f"渲染失败：{cls.__name__}")
        rendered.append((cls.__name__, int(height)))
    for name, height in rendered:
        _say(f"{name}: {height}px")
    if not args.check:
        _say(f"已导出 {len(rendered)} 张流程图 → {args.out}")
    if skipped:
        _say(f"无流程图的任务 {len(skipped)} 个：{' '.join(skipped)}")
    return 1 if not rendered else 0


if __name__ == "__main__":
    sys.exit(main())
