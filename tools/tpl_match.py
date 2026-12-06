"""在原始截图上计算 OpenCV 模板匹配分数（不应用运行时掩膜）。

用法：python tools/tpl_match.py [--assets 目录] 模板名 素材编号或名称 [x0 y0 x1 y1] [阈值]
"""
import argparse
import os
import pathlib
import re
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

REPO = pathlib.Path(__file__).resolve().parent.parent
TPL = REPO / "assets" / "templates"
_DEFAULT_LIB = pathlib.Path.home() / ".zcode" / "assets" / "ok-Onmyoji"


def unique_image(paths, query):
    if len(paths) == 1:
        return paths[0]
    if not paths:
        raise SystemExit(f"没有找到图片：{query}")
    raise SystemExit(f"名称匹配到多张图片，请指定编号或完整名称：{', '.join(p.name for p in paths)}")


@lru_cache(maxsize=4)
def _original_assets(assets, modified):
    # 有 _orig 的素材以该版本为准；新素材直接提供未标注的 PNG。
    originals = {}
    for path in sorted(pathlib.Path(assets).glob("*.png")):
        if path.stem.endswith(("_boxed", "_marked", "_标注框态")):
            continue
        key = path.stem.removesuffix("_orig")
        if key not in originals or path.stem.endswith("_orig"):
            originals[key] = path
    return originals


def find_asset(assets, name):
    assets = pathlib.Path(assets).resolve()
    try:
        modified = assets.stat().st_mtime_ns
    except FileNotFoundError:
        raise SystemExit(f"找不到素材目录：{assets}") from None
    originals = _original_assets(assets, modified)
    query = name.removesuffix(".png").removesuffix("_orig")
    if query in originals:
        return originals[query]
    number = re.fullmatch(r"(补?)(\d+)([a-z]?)_?", query, re.I)
    if number:
        prefix, digits, suffix = number.groups()
        exact = f"{prefix}{digits}{suffix}_".casefold()
        hits = [path for key, path in originals.items() if key.casefold().startswith(exact)]
        if hits:
            return unique_image(hits, name)
        token = re.compile(rf"{prefix}0*{int(digits)}{suffix}_", re.I)
        hits = [path for key, path in originals.items() if token.match(key)]
    else:
        hits = [path for key, path in originals.items() if query in key]
    return unique_image(hits, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=pathlib.Path, default=os.environ.get("OK_ASSET_LIB") or _DEFAULT_LIB)
    parser.add_argument("template")
    parser.add_argument("asset")
    parser.add_argument("numbers", type=float, nargs="*")
    args = parser.parse_args()
    rest = args.numbers
    search = None
    thr = 0.7
    if len(rest) not in (0, 1, 4, 5):
        parser.error("请输入阈值、四个裁框坐标或裁框坐标和阈值")
    if len(rest) >= 4:
        search = tuple(rest[:4])
        if not (0 <= search[0] < search[2] <= 1 and 0 <= search[1] < search[3] <= 1):
            parser.error("裁框坐标必须在 0 到 1 之间，右下角须在左上角之后")
        thr = rest[4] if len(rest) > 4 else 0.7
    elif rest:
        thr = rest[0]

    name = args.template.removesuffix(".png")
    candidates = sorted(p for p in TPL.glob("*.png") if p.stem.startswith(name))
    exact = [p for p in candidates if name in (p.stem, re.split(r"_\d+x\d+_", p.stem)[0])]
    tplp = unique_image(exact or candidates, name)
    src = find_asset(args.assets, args.asset)
    im = cv2.cvtColor(np.array(Image.open(src).convert("RGB")), cv2.COLOR_RGB2BGR)
    # parse source resolution from template name, e.g. _2560x1440_
    m = re.search(r"_(\d+)x(\d+)_", tplp.name)
    _, src_h = (int(m.group(1)), int(m.group(2))) if m else (2560, 1440)
    scale = src_h / im.shape[0]
    if abs(scale - 1.0) > 0.01:
        im = cv2.resize(im, (int(im.shape[1] * scale), int(im.shape[0] * scale)), interpolation=cv2.INTER_CUBIC)
    Hf, Wf = im.shape[:2]
    crop_tag = ""
    left = top = 0
    if search:
        x0, y0, x1, y1 = search
        left, top = int(x0 * Wf), int(y0 * Hf)
        im = im[top:int(y1 * Hf), left:int(x1 * Wf)]
        crop_tag = f" in box ({x0},{y0},{x1},{y1})"
    tpl = cv2.cvtColor(np.array(Image.open(tplp).convert("RGB")), cv2.COLOR_RGB2BGR)
    th, tw = tpl.shape[:2]
    if im.shape[0] < th or im.shape[1] < tw:
        print(f"{tplp.name} vs {src.name}{crop_tag}: search box smaller than template -> MISS")
        return
    res = cv2.matchTemplate(im, tpl, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    x0, y0 = (left + maxloc[0]) / Wf, (top + maxloc[1]) / Hf
    x1, y1 = x0 + tw / Wf, y0 + th / Hf
    print(f"{tplp.name} ({tw}x{th}px) vs {src.name} [frame scaled x{scale:.3f}]{crop_tag}")
    print(f"  best match score={maxv:.3f} at box=({x0:.4f},{y0:.4f},{x1:.4f},{y1:.4f})  thr={thr} -> {'HIT' if maxv >= thr else 'MISS'}")


if __name__ == "__main__":
    main()
