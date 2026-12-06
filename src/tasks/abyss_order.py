"""狭间暗域的编号顺序与旧配置转换。"""

import re


TASK_NAME = "日常-寮内-狭间暗域"
ORDER_VERSION = "_abyss_order_version"
DEFAULT_REGION_ORDER = "1,2,3,4"
DEFAULT_TYPE_ORDER = "3,2,1"
REGIONS = ("神龙暗域", "孔雀暗域", "白藏主暗域", "黑豹暗域")
TYPE_ZH = {"elite": "精英", "general": "副将", "boss": "首领"}


def repair_order_types(data, warn):
    """顺序输入框只能接收字符串。读取外部配置时先修正错误类型。"""
    changed = False
    for key, default in (("Region Order", DEFAULT_REGION_ORDER), ("Challenge Order", DEFAULT_TYPE_ORDER)):
        if key in data and not isinstance(data[key], str):
            warn(f"狭间暗域 {key} 需要逗号分隔的编号，已使用默认顺序 {default}")
            data[key] = default
            changed = True
    return changed


def migrate_orders(data):
    """只转换旧版文件中的名称。新版文件中的错误输入交给任务校验。"""
    if ORDER_VERSION in data:
        return False
    region_order = data.get("Region Order")
    if isinstance(region_order, str):
        aliases = {name.removesuffix("暗域"): str(i) for i, name in enumerate(REGIONS, 1)}
        words = [word.removesuffix("暗域") for word in re.split(r'[\s,，、;；→>\-/|]+', region_order) if word]
        if all(word in aliases for word in words) and (words or not region_order.strip()):
            # 旧版允许只写首选区域，剩余区域按书册顺序补入。
            chosen = [aliases[word] for word in words]
            data["Region Order"] = ",".join(dict.fromkeys([*chosen, *aliases.values()]))
    type_order = data.get("Challenge Order")
    if isinstance(type_order, str):
        digits = {name: str(i) for i, name in enumerate(TYPE_ZH.values(), 1)}
        names = type_order.split("→")
        if len(names) == len(digits) and set(names) == digits.keys():
            data["Challenge Order"] = ",".join(digits[name] for name in names)
    data[ORDER_VERSION] = 1
    return True
