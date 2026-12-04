# -*- coding: utf-8 -*-
"""真实 OCR 审计工具（运行时同款引擎 ONNXPaddleOcr）。

对素材图按归一化框跑真实识别，验证任务代码里的 OCR 触点（框/正则/阈值）。

用法：
    python tools/ocr_audit.py --spec spec.json [--out report.json] [--site-packages DIR]

spec 格式：
{
  "checks": [
    {"name": "副本页入口", "image": "C:\\...\\83_xxx_orig.png",
     "box": [0.60, 0.92, 0.88, 1.0], "expect": "队伍预设", "threshold": 0.2},
    {"name": "发现模式", "image": "...", "box": [0,0,1,1], "mode": "full"}
  ]
}

mode（默认 search）：
  search  — 在框内按 expect 正则搜（等价任务里的 wait_ocr 默认阈值行为）
  full    — 列出框内全部识别结果（发现模式，不判定）
输出：每项 check 的判定 + 框内全部识别项（文本/置信度/整图归一化中心）。

引擎依赖 onnxocr（运行时 python 自带）。仓库 python 环境没有时用
--site-packages 指到运行时的 site-packages，或设环境变量 OK_RUNTIME_SITE_PACKAGES。
"""
import argparse
import io
import json
import os
import pathlib
import re
import sys

_DEFAULT_SITE = (r'C:\Users\ZiJiR\AppData\Local\ok-Onmyoji\data\apps\ok-Onmyoji'
                 r'\python\Lib\site-packages')


def _bootstrap(site_packages):
    """把运行时 site-packages 加入导入路径（重复导入无害）并完成重依赖导入。"""
    global cv2, np
    for p in filter(None, {site_packages, os.environ.get('OK_RUNTIME_SITE_PACKAGES'), _DEFAULT_SITE}):
        if p and os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import cv2
        import numpy as np
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr  # noqa: F401
    except ImportError as e:
        raise SystemExit(f'onnxocr/cv2 不可导入（{e}）；用 --site-packages 指向运行时 python 的 site-packages') from e
    globals()['cv2'] = cv2
    globals()['np'] = np


_engine = None


def engine():
    global _engine
    if _engine is None:
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr
        _engine = ONNXPaddleOcr(use_openvino=True, use_npu=True, use_angle_cls=False)
    return _engine


_img_cache = {}


def load(path):
    if path not in _img_cache:
        _img_cache[path] = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    return _img_cache[path]


def run_check(check):
    img = load(check['image'])
    H, W = img.shape[:2]
    x0, y0, x1, y1 = check.get('box', [0, 0, 1, 1])
    crop = img[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    items = engine().ocr(rgb)[0] or []
    threshold = check.get('threshold', 0.2)
    found = []
    for pos, (text, conf) in items:
        xs = [p[0] for p in pos]
        ys = [p[1] for p in pos]
        cx = (min(xs) + max(xs)) / 2 / crop.shape[1] * (x1 - x0) + x0
        cy = (min(ys) + max(ys)) / 2 / crop.shape[0] * (y1 - y0) + y0
        found.append({'text': text, 'conf': round(float(conf), 3),
                      'center': [round(cx, 3), round(cy, 3)]})
    out = {'name': check.get('name', ''), 'box': [x0, y0, x1, y1], 'found': found}
    mode = check.get('mode', 'search')
    if mode == 'full':
        out['verdict'] = 'INFO'
        return out
    rx = re.compile(check['expect'])
    hits = [f for f in found if f['conf'] >= threshold and rx.search(f['text'])]
    out['verdict'] = 'PASS' if hits else 'FAIL'
    out['expect'] = check['expect']
    out['threshold'] = threshold
    out['hit'] = hits[0] if hits else None
    # 阈值过滤后才命中的也算 FAIL（运行时默认阈值会滤掉低置信度）
    below = [f for f in found if f['conf'] < threshold and rx.search(f['text'])]
    if not hits and below:
        out['note'] = f"正则命中但置信度低于 {threshold} 被运行时过滤: {below}"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--spec', required=True)
    ap.add_argument('--out', default='')
    ap.add_argument('--site-packages', default='')
    args = ap.parse_args()
    _bootstrap(args.site_packages)
    with io.open(args.spec, encoding='utf-8') as f:
        spec = json.loads(f.read())
    results = []
    for c in spec['checks']:
        r = run_check(c)
        results.append(r)
        flag = r['verdict']
        hit = r.get('hit')
        line = f"[{flag}] {r['name']} box={tuple(r['box'])}"
        if hit:
            line += f" → '{hit['text']}' conf={hit['conf']} center={tuple(hit['center'])}"
        print(line)
        for f in r['found']:
            print(f"      · '{f['text']}' conf={f['conf']} center={tuple(f['center'])}")
        if r.get('note'):
            print('      !', r['note'])
    if args.out:
        pathlib.Path(args.out).write_text(
            json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
        print('report ->', args.out)


if __name__ == '__main__':
    main()
