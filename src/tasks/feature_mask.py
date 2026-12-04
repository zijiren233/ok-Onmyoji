# -*- coding: utf-8 -*-
"""coco segmentation → 特征蒙版装载器。

框架匹配路径原生消费 ``Feature.mask``（matchTemplate(mask=)、缩放缓存、灰度预处理
均带蒙版），但 coco 装载不解析标准 ``segmentation`` 字段——本模块补齐：按特征名
读标注多边形（标注图坐标），按标注 bbox 光栅化为模板尺寸蒙版写入 FeatureSet。

多边形以外（RLE 等）不支持，静默跳过；蒙版与模板尺寸不一致的标注跳过并告警。
"""
import json
import os
import threading

import cv2
import numpy as np

from ok import Logger

logger = Logger.get_logger(__name__)

_cache = {}
_cache_lock = threading.Lock()


def _load_segmentations(coco_path):
    """{特征名: (bbox, segmentation)}，按路径+mtime 缓存。"""
    key = os.path.abspath(coco_path)
    try:
        sig = (key, os.path.getmtime(key))
    except OSError:
        sig = (key, 0)
    with _cache_lock:
        if _cache.get("sig") == sig:
            return _cache["data"]
        data = {}
        if os.path.exists(key):
            try:
                with open(key, encoding="utf-8") as f:
                    coco = json.load(f)
                cats = {c["id"]: c.get("name") for c in coco.get("categories", [])}
                for a in coco.get("annotations", []):
                    name = cats.get(a.get("category_id"))
                    seg = a.get("segmentation")
                    if not name or not seg:
                        continue
                    data[name] = (a.get("bbox") or [0, 0, 0, 0], seg)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                logger.warning(f"coco segmentation 解析失败（跳过蒙版）: {coco_path}: {e}")
        _cache.clear()
        _cache["sig"] = sig
        _cache["data"] = data
        return data


def _rasterize(bbox, segmentation, shape):
    """标注坐标 → 模板尺寸蒙版：先减 bbox 偏移，再按 (模板尺寸/bbox尺寸) 重投影。

    模板在 FeatureSet 里会按参考分辨率→当前帧分辨率缩放（非 1080p 帧时
    feat.mat 尺寸 ≠ 标注 bbox 尺寸），不重投影会静默错位。"""
    mask = np.zeros((shape[0], shape[1]), np.uint8)
    bx, by = float(bbox[0]), float(bbox[1])
    bw = float(bbox[2]) if len(bbox) > 2 and float(bbox[2]) > 0 else 1.0
    bh = float(bbox[3]) if len(bbox) > 3 and float(bbox[3]) > 0 else 1.0
    sx, sy = shape[1] / bw, shape[0] / bh
    for poly in segmentation:
        if not isinstance(poly, (list, tuple)) or len(poly) < 6:
            continue  # RLE 等非多边形格式不支持
        pts = np.array(poly, np.float32).reshape(-1, 2)
        pts[:, 0] = (pts[:, 0] - bx) * sx
        pts[:, 1] = (pts[:, 1] - by) * sy
        cv2.fillPoly(mask, [np.round(pts).astype(np.int32)], 255)
    return mask


def apply_feature_masks(task, names):
    """确保 names 中各特征的 segmentation 蒙版已写入 FeatureSet（幂等）。

    需要框架支持蒙版匹配（matchTemplate mask 参数），无蒙版标注的特征保持原样；
    FeatureSet 缺失或 coco 不可读时静默跳过，不阻断任务。
    """
    fs = getattr(task.executor, "feature_set", None)
    if fs is None:
        return
    # 先对齐尺寸基线：FeatureSet 在帧尺寸变化时会清空特征字典，若挂蒙版时
    # 尺寸基线还是旧的，随后首次匹配即重建字典、蒙版静默丢失
    frame = getattr(task, "frame", None)
    if frame is not None:
        fs.check_size(frame)
    coco = (task.executor.config.get("template_matching", {}) or {}).get("coco_feature_json")
    if not coco:
        return
    segs = _load_segmentations(coco)
    if not segs:
        return
    for name in names:
        fs.ensure_feature(name)
        feat = fs.feature_dict.get(name)
        if feat is None or getattr(feat, "mask", None) is not None:
            continue
        entry = segs.get(name)
        if not entry:
            continue
        bbox, seg = entry
        mask = _rasterize(bbox, seg, (feat.mat.shape[0], feat.mat.shape[1]))
        if mask.any() and mask.shape == feat.mat.shape[:2]:
            feat.mask = mask
        else:
            logger.warning(f"特征 {name} 的 segmentation 与模板尺寸不一致，蒙版未生效")
