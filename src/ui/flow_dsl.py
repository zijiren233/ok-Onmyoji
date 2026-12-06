# -*- coding: utf-8 -*-
"""任务流程图 DSL：定义与归一化。

任务类在代码里声明 ``FLOW_CHART``（一组可读、可 diff 的元组），本模块负责
把元组归一成节点树，供渲染器使用：src/ui/flowchart.py 的 FlowCanvas
（QPainter 自绘，负责布局、绘制与 PNG 导出）。

DSL 语法：
    ("start", "文本")                                开始胶囊
    ("end", "文本")                                  结束胶囊
    ("step", "标题") / ("step", "标题", "补充说明")   步骤矩形
    ("dec", "判断?", [("是", [...]), ("否", [...])])  判断头 + 等宽分支子列
    ("loop", "循环标题", [循环体...])                循环围栏
    ("note", "文本")                                 便签卡（机制说明/注意事项）
    ("title", "文本")                                章节标题条（长流程分节）
    ("sub", "引用名")                                虚线子流程引用
"""


def normalize(items):
    """把元组 DSL 归一成 dict 节点树；形状不对当场抛错（任务代码写错立刻可见），
    空文本/空分支标签同样拒绝（会渲染成空胶囊/空标签，界面出现无字元素）。"""
    nodes = []
    for it in items:
        kind = it[0]
        if kind in ('start', 'end', 'note', 'sub', 'title'):
            nodes.append({'kind': kind, 'text': _text(it, it[1])})
        elif kind == 'step':
            nodes.append({'kind': 'step', 'text': _text(it, it[1]),
                          'desc': it[2] if len(it) > 2 else ''})
        elif kind == 'dec':
            text = _text(it, it[1])
            branches = [{'label': _text(it, label), 'nodes': normalize(body)}
                        for label, body in it[2]]
            if not branches:
                raise ValueError(f'dec 节点缺少分支: {it!r}')
            nodes.append({'kind': 'dec', 'text': text, 'branches': branches})
        elif kind == 'loop':
            nodes.append({'kind': 'loop', 'text': _text(it, it[1]), 'nodes': normalize(it[2])})
        else:
            raise ValueError(f'未知流程节点类型: {kind!r}（{it!r}）')
    return nodes


def _text(it, value):
    """节点/分支文本必须是非空字符串（首尾空白裁掉后仍要有内容）。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'流程节点文本不能为空: {it!r}')
    return value
