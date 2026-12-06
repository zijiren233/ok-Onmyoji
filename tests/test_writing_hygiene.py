"""写作卫生守卫：全仓禁止日期、用户来源标注、素材编号引用等无价值信息（静态扫描防复发）。

历史多轮清理沉淀的口径：代码/注释/UI 文案只保留对开发有价值的内容——几何实测值、
机制判据、验收结论保留；截图日期、批次号、素材编号、审计轮次编号、「用户定版/实测/
实拍」类来源标注一律不写。本守卫静态扫描 src、tests、AGENTS.md、README.md，命中即败。

排除（噪声以外的原因）：
- tests/test_scheduler_model.py、tests/test_ui_structure.py：cron/排期用例以真实日期为测试数据；
- 本文件自身：禁则正则字面量必然自命中。
"""
import io
import os
import re
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 禁则：日期形态 / 用户来源标注 / 截图语汇 / 「编号+证据词」素材引用 / 时间戳引用 / 审计轮次编号
FORBIDDEN = [
    (re.compile(r'(?<![\d.])2026-1?[12](?![\d])'), '硬编码日期'),
    (re.compile(r'\d{4}年\d{1,2}月'), '中文日期'),
    (re.compile(r'用户(?:定版|实测|实拍|实机|反馈|口径|纠正|点破)'), '用户来源标注'),
    (re.compile(r'实拍|实锤|截图批次|实拍批次'), '截图语汇'),
    (re.compile(r'(?<![\d.])(?:1[0-9]{2}|2[0-5][0-9])(?:[/、→-](?:1[0-9]{2}|2[0-5][0-9]))*'
                r' (?=实拍|实测|实证|素材|同框|批次|双态|号素材)'), '素材编号引用'),
    (re.compile(r'\d{1,2}-\d{2}-\d{2} (?=实测|实拍|零态|零次态)'), '截图时间戳引用'),
    (re.compile(r'素材名误标|实机口径'), '审计过程语汇'),
    (re.compile(r'素材\s?\d{2,3}'), '素材编号'),
    (re.compile(r'（(?:1[0-9]{2}|2[0-5][0-9])(?:[/、-](?:1[0-9]{2}|2[0-5][0-9]))*）'), '括注纯编号'),
    (re.compile(r'(?<![\d.])\d{2,3} (?=同位|同签名)'), '编号+同系词'),
    (re.compile(r'(?<![A-Za-z0-9])[A-Z]-F\d'), '审计轮次编号'),
]

# 以真实日期为测试数据的用例（禁则针对文档与代码文案，不针对测试夹具）
EXCLUDED = {
    os.path.join('tests', 'test_writing_hygiene.py'),
    os.path.join('tests', 'test_scheduler_model.py'),
    os.path.join('tests', 'test_ui_structure.py'),
}


def _iter_targets():
    for sub in ('src', 'tests'):
        base = os.path.join(REPO_ROOT, sub)
        for root, _dirs, files in os.walk(base):
            for fn in files:
                if fn.endswith('.py'):
                    yield os.path.relpath(os.path.join(root, fn), REPO_ROOT)
    for fn in ('AGENTS.md', 'README.md', 'Introduction.md'):
        yield fn


class WritingHygieneTest(unittest.TestCase):
    """扫描全仓文本，禁止日期/来源标注/素材编号类无价值信息回流。"""

    def test_no_noise_references(self):
        violations = []
        for rel in _iter_targets():
            norm = rel.replace('/', os.sep)
            if norm in EXCLUDED or norm.replace(os.sep, '/') in EXCLUDED:
                continue
            path = os.path.join(REPO_ROOT, rel)
            if not os.path.isfile(path):
                continue
            with io.open(path, encoding='utf-8', errors='replace') as f:
                lines = f.read().splitlines()
            for i, line in enumerate(lines):
                for pat, label in FORBIDDEN:
                    m = pat.search(line)
                    if m:
                        a, b = max(0, m.start() - 25), min(len(line), m.end() + 25)
                        violations.append(f'{rel}:{i + 1} [{label}:{m.group()}] ...{line[a:b]}...')
        self.assertEqual(violations, [], '发现无价值信息回流（日期/来源标注/素材编号），见明细')


if __name__ == '__main__':
    unittest.main()
