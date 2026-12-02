"""验证任务族兼容导出层。

实现已拆入 `src.tasks.verify` 子包（mixin、tables、items、runner）；
本模块保留全部验证类与注册表符号导出，保证 `src.config` 按
`["src.tasks.VerifyTasks", cls.__name__]` 加载及既有导入路径完全兼容。
"""
from src.tasks import verify as _verify
from src.tasks.verify import (
    BY_TITLE,
    GENERATED,
    HOME_BOTTOM,
    HOME_ITEMS,
    ONCE_ITEMS,
    OWNERS,
    PAGE_ITEMS,
    RUNNABLE,
    SHARED_KEYS,
    SHOT_FOLDER,
    STEP_ITEMS,
    VERIFY_CLASSES,
    VERIFY_GROUP,
    VerifyAll,
    VerifyFavorites,
    VerifyHomeProbe,
    VerifyMixin,
    VerifyRunner,
    VerifyTask,
    build_generated_classes,
)

# 将全部验证类挂到模块全局命名空间，供框架按 [模块路径, 类名] 通过 getattr 加载
for _cls in VERIFY_CLASSES:
    globals()[_cls.__name__] = _cls
del _cls

__all__ = list(_verify.__all__)
