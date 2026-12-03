"""任务注册表一致性契约单测（前后一致防线）。

不启动窗口、不截图、不连接游戏：用桩 executor 构造全部 TASK_MAP 任务实例，锁定：
- 名实一致：TASK_MAP 键 == 实例 self.name（调度面板/计划引擎按名查表，键名漂移即
  静默落空；迁移别名键按 globals._TASK_NAME_RENAMES 白名单排除）；
- 配置三方齐备：default_config 声明的每个键（含继承）都有 config_description 与
  config_type 条目（或经 _drop_config_keys 裁掉）——界面不出「无描述的死参数」，
  也不留孤儿描述；描述/类型不得引用已裁掉的键；
- i18n 覆盖：英文形配置键（Task Mode 这类框架会查 .po 的键）必须在 ok.po 有译名。

需 ok-script 框架环境（缺失时整模块跳过，与 test_smoke 同口径）。
"""
import os
import re
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

OK_AVAILABLE = False
try:
    import ok  # noqa: F401
    OK_AVAILABLE = True
except ImportError:
    fallback = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                            "ok-Onmyoji", "data", "apps", "ok-Onmyoji", "working")
    if os.path.isdir(os.path.join(fallback, "ok")):
        sys.path.append(fallback)
    try:
        import ok  # noqa: F401
        OK_AVAILABLE = True
    except ImportError:
        pass

_requires_ok = unittest.skipUnless(OK_AVAILABLE, "需要 ok-script 框架（Windows 运行目录环境）")

if OK_AVAILABLE:
    try:
        import polib
        POLIB_AVAILABLE = True
    except ImportError:  # ok 可用但 polib 缺失：整模块降级跳过而非收集期崩溃
        POLIB_AVAILABLE = False

    from src import globals as app_globals
    from src.config import config as app_config
    from src.globals import TASK_MAP, _TASK_NAME_RENAMES

    _STUB = type("StubExecutor", (), {"scene": None})()
    _ENG_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9 ]+$")
    _PO_PATH = os.path.join(REPO_ROOT, "i18n", "zh_CN", "LC_MESSAGES", "ok.po")

    def _load_po_keys():
        po = polib.pofile(_PO_PATH)
        return po, {e.msgid for e in po}

    if POLIB_AVAILABLE:
        _PO, _PO_KEYS = _load_po_keys()
else:
    POLIB_AVAILABLE = False

_registry_skip = unittest.skipUnless(OK_AVAILABLE and POLIB_AVAILABLE,
                                     "需要 ok-script 框架与 polib（Windows 运行目录环境）")


@_requires_ok
class TaskRegistryNameTest(unittest.TestCase):
    """TASK_MAP 键名 == 实例 self.name（迁移别名键白名单排除）。"""

    def test_every_map_key_matches_task_name(self):
        mismatch = []
        for key, cls in TASK_MAP.items():
            if key in _TASK_NAME_RENAMES:
                continue  # 旧名别名按设计解析到新任务，不要求同名
            t = cls(_STUB, None)
            try:
                self.assertEqual(t.name, key, f"{cls.__name__}.name={t.name!r} != TASK_MAP 键 {key!r}")
            finally:
                del t

    def test_alias_keys_resolve_to_canonical(self):
        for old, new in _TASK_NAME_RENAMES.items():
            self.assertIs(TASK_MAP[old], TASK_MAP[new], f"别名 {old!r} 未解析到 {new!r}")
            self.assertIn(new, TASK_MAP)

    def test_all_registered_tasks_in_onetime_tasks(self):
        """TASK_MAP 里每个可实例化任务都必须登记在 config.onetime_tasks——漏登的任务
        不会出现在任务页（无法配置/存档案/被调度引用，典型翻车：石距首日不可见）。"""
        registered = set()
        for mod_name, cls_name in app_config["onetime_tasks"]:
            mod = __import__(mod_name, fromlist=[cls_name])
            registered.add(getattr(mod, cls_name))
        missing = [key for key, cls in TASK_MAP.items()
                   if cls not in registered and key not in _TASK_NAME_RENAMES]
        self.assertEqual(missing, [])

    def test_all_task_names_unique_and_listed(self):
        names = list(TASK_MAP)
        self.assertEqual(len(names), len(set(names)), "TASK_MAP 存在重复键")
        # ALL_TASK_NAMES（调度下拉数据源）= 全部规范键；差集恰为旧名别名（别名不进下拉）
        self.assertEqual(set(TASK_MAP) - set(app_globals.ALL_TASK_NAMES), set(_TASK_NAME_RENAMES))


@_requires_ok
class TaskConfigIntegrityTest(unittest.TestCase):
    """每个任务的配置键：声明必须有描述（config_type 仅特殊控件键需要，可选）；
    描述/类型不得引用已裁掉或从未声明的键（孤儿条目会在 UI 留死参数）。"""

    def test_declared_keys_have_description_and_no_orphans(self):
        problems = []
        for key, cls in TASK_MAP.items():
            t = cls(_STUB, None)
            try:
                declared = {k for k in t.default_config if not k.startswith("_")}
                described = {k for k in t.config_description if not k.startswith("_")}
                typed = {k for k in t.config_type if not k.startswith("_")}
                for k in sorted(declared - described):
                    problems.append(f"{key}: 声明未描述 {k}")
                for k in sorted(described - declared):
                    problems.append(f"{key}: 描述孤儿 {k}")
                for k in sorted(typed - declared):
                    problems.append(f"{key}: 类型孤儿 {k}")
            finally:
                del t
        self.maxDiff = None
        self.assertEqual(problems, [])


@_registry_skip
class TaskI18nCoverageTest(unittest.TestCase):
    """英文形配置键必须有 zh_CN 译名（框架按 .po 查这些键）。

    覆盖 TASK_MAP 可编排任务之外，还包括 onetime_tasks 里的仅手动任务
    （斗技/悬赏/觉醒/英杰等不入调度表但同样有配置页）与 verify 验证项。
    """

    @staticmethod
    def _iter_registry():
        seen = set()
        for cls in TASK_MAP.values():
            if cls not in seen:
                seen.add(cls)
                yield cls.__name__, cls
        for mod_name, cls_name in app_config["onetime_tasks"]:
            mod = __import__(mod_name, fromlist=[cls_name])
            cls = getattr(mod, cls_name)
            if cls not in seen:
                seen.add(cls)
                yield cls_name, cls

    def test_english_config_keys_translated(self):
        missing = []
        for label, cls in self._iter_registry():
            try:
                t = cls(_STUB, None)
            except Exception:
                continue  # 个别类桩环境构造不了（如纯触发器），跳过不阻断
            try:
                for k in t.default_config:
                    if _ENG_KEY.match(k) and k not in _PO_KEYS:
                        missing.append(f"{label}: {k}")
            finally:
                del t
        self.assertEqual(missing, [])

    def test_po_mo_msgids_in_sync(self):
        """ok.mo 必须与 ok.po 同批编译：mo 的 msgid 集 == po 中非空翻译条目集
        （polib 丢弃空 msgstr 条目属预期；漏重编译会让新键在运行期回落英文）。"""
        mo = polib.mofile(_PO_PATH.replace(".po", ".mo"))
        translated = {e.msgid for e in _PO if (e.msgstr or "").strip()}
        self.assertEqual({e.msgid for e in mo}, translated)


if __name__ == "__main__":
    unittest.main()
