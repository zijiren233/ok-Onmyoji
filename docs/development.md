# 开发指南

项目使用 Python 3.12 和 PySide6。按项目首页的源码安装步骤创建虚拟环境。
开发环境还需安装测试和检查工具 `python -m pip install ruff==0.17.6 polib`。

## 代码入口

| 目录或文件 | 职责 |
| --- | --- |
| `main.py`、`src/bootstrap.py` | 启动、配置迁移、框架和界面接入 |
| `src/config.py`、`src/globals.py` | 任务注册和可调度任务映射 |
| `src/tasks/` | 游戏任务、导航、战斗与识别 |
| `src/scheduler_model.py`、`src/batch_model.py` | 调度方案与批次的校验和持久化 |
| `src/ui/` | 自定义页面和框架界面适配 |
| `assets/`、`src/feature_boxes.py` | 模板、标注和搜索范围 |
| `i18n/` | 界面翻译目录和编译后的目录文件 |

## 修改任务

从已注册的任务入口验证改动。OCR 的 `box` 参数使用 `box_of_screen()` 返回的框，屏幕归一化坐标用于定义区域和点击。各任务的设置保持与实际生效条件一致，条件设置用 `sub_configs` 限定显示。

改任务名时同时检查任务映射、旧名称迁移、配置档案、调度和批次引用。改显示文案时保留已持久化的配置键和选项值，更新对应的 gettext 翻译并重新编译。

任务类的 `README` 可写小节、普通段落和列表。流程图由 `FLOW_CHART` 定义，参考表可由 `FLOW_TABLES` 提供。界面和 PNG 共用渲染器，流程图语法见 `src/ui/flow_dsl.py`。

## 验证

```powershell
ruff check .
python -m compileall -q main.py main_debug.py deploy.py src tests tools
python -m unittest discover tests
python tools/export_flowcharts.py --check
```

可用 `python tools/export_flowcharts.py --task AbyssShadowsTask` 导出单个任务的流程页，用于检查文本和布局。启动验证应使用同一套框架版本，确认应用和任务能加载。真机验证前确认目标窗口与游戏状态。

识别改动要用运行时引擎验证。记录实际检查的页面、状态和分辨率，覆盖同页及跨页反例。用 `tools/ocr_audit.py` 检查 OCR 裁框和匹配，用 `tools/tpl_match.py` 对照模板表现。真实截图索引和原图位于素材库仓库，设置 `OK_ASSET_LIB` 后运行依赖真实帧的测试。素材库只保存可复验截图，临时探针、个人路径和任务原文留在本地。

提交前检查全量测试的跳过项。未设置 `OK_ASSET_LIB` 时，依赖素材库的测试会明确显示为 skipped，不能把跳过当作通过。单测、真实帧回放和实际游戏操作验证覆盖的风险不同，报告时分别列明。

## 部署

从运行副本执行 `python deploy.py --status` 查看版本，执行 `python deploy.py --branch full-fixed` 更新分支。更新后核对部署提交并重新启动。源码检出用于开发，运行副本用于部署。

GitHub Actions 的 `Build` 工作流通过 `v*` 标签或手动触发生成安装程序。分支更新可以独立部署到运行副本。

## 素材库复验

界面素材与历史结论维护在独立的 [ok-Onmyoji-assest 素材库](https://github.com/zijiren233/ok-Onmyoji-assest)。素材库根目录的 `README.md` 用于按功能查找截图，`archive/README.md` 记录已确认的页面状态、坐标和仍需实机验证的项目，`*_orig.png` 是 OCR 和模板测试的原始帧。

修改识别逻辑时先确认素材对应的页面状态，再用原始帧覆盖正例和反例。素材库中的编号、截图日期和个人路径只用于检索，代码和产品文案应写识别条件与操作结果。涉及转场、点击结果、活动时间或账号状态的结论需要实机复核，离线帧只能验证识别和坐标。

狭间暗域的奖励档位表属于玩家攻略数据。任务会优先使用游戏内读到的血量和奖励剩余信息，流程页表格用于配置参考。更新档位、奖励名额或恢复逻辑时，同时检查 `AbyssShadowsTask`、`abyss_guide.py`、`tests/test_abyss_shadows.py` 与素材库索引。
