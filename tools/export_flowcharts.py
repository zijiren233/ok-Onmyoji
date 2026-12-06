"""使用界面「流程」页的渲染器检查任务说明、流程图与参考表，或将它们导出为 PNG。"""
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
    """Windows 离屏渲染时显式加载系统字体，以便导出中文。"""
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
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(REPO / "docs" / "flowcharts"), help="输出目录，默认 docs/flowcharts")
    ap.add_argument("--task", action="append", default=[], help="任务类名，可重复指定")
    ap.add_argument("--scale", type=float, default=2.0, help="图片倍率，默认 2")
    ap.add_argument("--check", action="store_true", help="渲染检查，跳过文件写入")
    args = ap.parse_args()
    _setup_qt_platform()
    _fallback_framework()
    import logging

    logging.disable(logging.CRITICAL)   # 框架导入会接管 stdout：静音避免污染命令行输出
    from src.ui.flow_dsl import normalize
    from src.ui.flowchart import render_flow_png

    requested = set(args.task)
    classes = list(iter_task_classes(requested))
    unavailable = requested - {cls.__name__ for cls in classes if vars(cls).get("FLOW_CHART") is not None}
    if unavailable:
        ap.error(f"找不到任务流程图：{', '.join(sorted(unavailable))}")

    rendered, skipped = [], []
    for cls in classes:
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
