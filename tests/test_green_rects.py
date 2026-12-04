"""绿标双表一致性：green 固定点表与 green_rects 矩形表键位对齐、矩形罩住对应点。

green 表自矩形化后仅作量测记录/中心参考（点击一律走 green_rects），本测试用
AST 解析四个覆写双表的任务文件做静态校验，防止后续只改其中一张表造成双真源
漂移。纯源码解析，不需要 ok-script 框架环境：

    python -m unittest discover tests
"""
import ast
import os
import unittest
from pathlib import Path

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 覆写 self.green / self.green_rects 的全部任务（R5 审计全量核过无漏配子类）
TARGETS = [
    ("src/tasks/BaseBattleTask.py", "BaseBattleTask"),
    ("src/tasks/DuelTask.py", "DuelTask"),
    ("src/tasks/HuntTask.py", "HuntTask"),
    ("src/tasks/TrueOrochiTask.py", "TrueOrochiTask"),
]


def _init_tables(path, cls_name):
    """从源码提取 cls_name.__init__ 里 self.green / self.green_rects 的字面量。"""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == "__init__":
                    tables = {"green": None, "green_rects": None}
                    for stmt in ast.walk(fn):
                        if (isinstance(stmt, ast.Assign)
                                and isinstance(stmt.targets[0], ast.Attribute)
                                and isinstance(stmt.targets[0].value, ast.Name)
                                and stmt.targets[0].value.id == "self"
                                and stmt.targets[0].attr in tables
                                and isinstance(stmt.value, ast.Dict)):
                            tables[stmt.targets[0].attr] = {
                                k.value: ast.literal_eval(v)
                                for k, v in zip(stmt.value.keys, stmt.value.values, strict=False)
                            }
                    return tables
    raise AssertionError(f"{path} 里没找到 {cls_name}.__init__ 或双表赋值")


class GreenRectsConsistencyTest(unittest.TestCase):
    """双真源防漂移：每张 green 表都有对应 green_rects，键位一致且矩形罩住点。"""

    def test_tables_pairwise_consistent(self):
        for rel, cls_name in TARGETS:
            with self.subTest(task=cls_name):
                tables = _init_tables(os.path.join(REPO_ROOT, rel), cls_name)
                green, rects = tables["green"], tables["green_rects"]
                self.assertIsNotNone(green, f"{cls_name}: 缺 self.green 表")
                self.assertIsNotNone(rects, f"{cls_name}: 缺 self.green_rects 表")
                self.assertEqual(sorted(green), sorted(rects),
                                 f"{cls_name}: green/green_rects 键位不一致")
                for k, pt in green.items():
                    x1, y1, x2, y2 = rects[k]
                    self.assertTrue(x1 <= pt[0] <= x2 and y1 <= pt[1] <= y2,
                                    f"{cls_name}: {k} 号点 {pt} 不在矩形 {rects[k]} 内")

    def test_rects_sane(self):
        """矩形都在 0-1 内且非退化（有正面积）。"""
        for rel, cls_name in TARGETS:
            with self.subTest(task=cls_name):
                rects = _init_tables(os.path.join(REPO_ROOT, rel), cls_name)["green_rects"]
                for k, (x1, y1, x2, y2) in rects.items():
                    self.assertTrue(0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1,
                                    f"{cls_name}: {k} 号矩形 {rects[k]} 越界或退化")


if __name__ == "__main__":
    unittest.main()
