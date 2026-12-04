# -*- coding: utf-8 -*-
"""Template-match repo templates against assets; report best match location/score.

Usage: python tools/tpl_match.py <template-stem> <asset-substr> [x0 y0 x1 y1] [threshold]

素材库默认取环境变量 OK_ASSET_LIB，未设时用 AGENTS.md 约定的本地素材库路径；
也可用 --assets 显式指定。帧按裁片文件名内嵌参考分辨率 INTER_CUBIC 缩放后
做 TM_CCOEFF_NORMED（与运行时 FeatureSet 同口径）。
"""
import os
import pathlib
import re
import sys

import cv2
import numpy as np
from PIL import Image

REPO = pathlib.Path(__file__).resolve().parent.parent
TPL = REPO / "assets" / "templates"
_DEFAULT_LIB = r"C:\Users\ZiJiR\.zcode\assets\ok-Onmyoji"


def find_asset(assets, name):
    hits = [p for p in assets.glob("*_orig.png") if name in p.name]
    if not hits:
        raise SystemExit(f"asset not found in {assets}: {name}")
    return hits[0]


def main():
    args = sys.argv[1:]
    assets = pathlib.Path(os.environ.get('OK_ASSET_LIB') or _DEFAULT_LIB)
    while args and args[0].startswith('--'):
        if args[0] == '--assets':
            assets = pathlib.Path(args[1])
            args = args[2:]
        else:
            raise SystemExit(f"unknown option {args[0]}")
    if len(args) < 2:
        raise SystemExit(__doc__)
    tpl_stem, asset_name = args[0], args[1]
    rest = args[2:]
    search = None
    thr = 0.7
    if len(rest) >= 4:
        search = tuple(map(float, rest[:4]))
        thr = float(rest[4]) if len(rest) > 4 else 0.7
    elif rest:
        thr = float(rest[0])

    tpl_paths = list(TPL.glob(tpl_stem + "*.png"))
    if not tpl_paths:
        print("template not found:", tpl_stem)
        return
    tplp = tpl_paths[0]
    src = find_asset(assets, asset_name)
    im = cv2.cvtColor(np.array(Image.open(src).convert("RGB")), cv2.COLOR_RGB2BGR)
    # parse source resolution from template name, e.g. _2560x1440_
    m = re.search(r"_(\d+)x(\d+)_", tplp.name)
    _, src_h = (int(m.group(1)), int(m.group(2))) if m else (2560, 1440)
    scale = src_h / im.shape[0]
    if abs(scale - 1.0) > 0.01:
        im = cv2.resize(im, (int(im.shape[1] * scale), int(im.shape[0] * scale)), interpolation=cv2.INTER_CUBIC)
    Hf, Wf = im.shape[:2]
    crop_tag = ""
    if search:
        x0, y0, x1, y1 = search
        im = im[int(y0 * Hf):int(y1 * Hf), int(x0 * Wf):int(x1 * Wf)]
        crop_tag = f" in box ({x0},{y0},{x1},{y1})"
    tpl = cv2.imread(str(tplp))
    th, tw = tpl.shape[:2]
    if im.shape[0] < th or im.shape[1] < tw:
        print(f"{tplp.name} vs {src.name}{crop_tag}: search box smaller than template -> MISS")
        return
    res = cv2.matchTemplate(im, tpl, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    fx0 = search[0] if search else 0.0
    fy0 = search[1] if search else 0.0
    # 归一化一律相对全图（缩放后 Wf/Hf）：search 框偏移加命中像素偏移，模板尺寸同基准
    x0, y0 = fx0 + maxloc[0] / Wf, fy0 + maxloc[1] / Hf
    x1, y1 = x0 + tw / Wf, y0 + th / Hf
    print(f"{tplp.name} ({tw}x{th}px) vs {src.name} [frame scaled x{scale:.3f}]{crop_tag}")
    print(f"  best match score={maxv:.3f} at box=({x0:.4f},{y0:.4f},{x1:.4f},{y1:.4f})  thr={thr} -> {'HIT' if maxv >= thr else 'MISS'}")


if __name__ == "__main__":
    main()
