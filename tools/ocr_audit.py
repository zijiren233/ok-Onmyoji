"""用应用同款的 ONNX OCR 检查截图。"""

import argparse
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path


def _create_engine(site_packages):
    path = site_packages or os.environ.get('OK_RUNTIME_SITE_PACKAGES')
    if path:
        if not Path(path).is_dir():
            raise SystemExit(f'site-packages 目录不存在：{path}')
        sys.path.insert(0, path)
    try:
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr
    except ImportError as exc:
        raise SystemExit(f'无法导入 onnxocr：{exc}。请用已安装依赖的 Python 运行。') from exc
    return ONNXPaddleOcr(use_openvino=True, use_npu=True, use_angle_cls=False)


@lru_cache(maxsize=8)
def _decode_image(path, modified, size):
    import cv2
    import numpy as np

    data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if image is None:
        raise ValueError(f'无法读取图片：{path}')
    return image


def _load_image(path):
    path = Path(path).resolve()
    stat = path.stat()
    return _decode_image(path, stat.st_mtime_ns, stat.st_size)


def run_check(check, engine):
    image = _load_image(check['image'])
    height, width = image.shape[:2]
    x0, y0, x1, y1 = check.get('box', [0, 0, 1, 1])
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError(f'无效的归一化裁框：{(x0, y0, x1, y1)}')
    left, top = round(x0 * width), round(y0 * height)
    crop_width, crop_height = round((x1 - x0) * width), round((y1 - y0) * height)
    crop = image[top:top + crop_height, left:left + crop_width]
    if not crop.size:
        raise ValueError(f'裁框内没有像素：{(x0, y0, x1, y1)}')

    found = []
    for corners, (name, confidence) in engine.ocr(crop)[0] or []:
        cx = (left + (corners[0][0] + corners[2][0]) / 2) / width
        cy = (top + (corners[0][1] + corners[2][1]) / 2) / height
        found.append({'text': name.strip(), 'conf': float(confidence),
                      'center': [round(cx, 3), round(cy, 3)]})

    result = {'name': check.get('name', ''), 'box': [x0, y0, x1, y1], 'found': found}
    if check.get('mode') == 'full':
        return {**result, 'verdict': 'INFO'}

    threshold = check.get('threshold', 0.2)
    try:
        threshold = float(threshold)
    except (TypeError, ValueError) as exc:
        raise ValueError('threshold 必须是 0 到 1 之间的数字') from exc
    if not 0 <= threshold <= 1:
        raise ValueError('threshold 必须是 0 到 1 之间的数字')
    expect = check['expect']
    pattern = re.compile(expect)
    matches = [item for item in found if pattern.search(item['text'])]
    hit = next((item for item in matches if item['conf'] >= threshold), None)
    result.update(verdict='PASS' if hit else 'FAIL', threshold=threshold, expect=expect, hit=hit)
    if matches and not hit:
        result['note'] = f'匹配到文字，但置信度低于 {threshold:g}'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', type=Path, required=True,
                        help='JSON 文件。checks 各项支持 image、box、expect、threshold、name。'
                             '仅查看识别结果时设 mode 为 full。')
    parser.add_argument('--out', type=Path, help='保存 JSON 报告')
    parser.add_argument('--site-packages', help='依赖目录，可用 OK_RUNTIME_SITE_PACKAGES 设置')
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        parser.error(f'无法读取检测配置：{exc}')
    if not isinstance(spec, dict) or not isinstance(spec.get('checks'), list):
        parser.error('检测配置应包含 checks 列表')
    engine = _create_engine(args.site_packages)
    results = []
    for check in spec['checks']:
        if not isinstance(check, dict):
            parser.error('checks 中的每一项都应为对象')
        try:
            result = run_check({**check, 'image': Path(check['image'])}, engine)
        except (KeyError, TypeError, OSError, ValueError, re.error) as exc:
            parser.error(f'{check.get("name", check.get("image", ""))}：{exc}')
        results.append(result)
        print(f"[{result['verdict']}] {result['name']} {tuple(result['box'])}")
        for item in result['found']:
            print(f"  {item['text']!r} {item['conf']:.3f} {tuple(item['center'])}")
        if 'note' in result:
            print(f"  {result['note']}")
    if args.out:
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
    return int(any(result['verdict'] == 'FAIL' for result in results))


if __name__ == '__main__':
    raise SystemExit(main())
