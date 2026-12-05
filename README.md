# ok-Onmyoji

基于 [ok-script](https://github.com/ok-oldking/ok-script) 开发的《阴阳师》自动化工具，通过图像识别、OCR 与窗口后台消息与游戏交互，不读取内存、不修改游戏文件。

> 详细功能说明与使用建议见 [Introduction.md](Introduction.md)。

## 主要功能

- **多开与独立配置**：内置多开助手页签，一个账号一个窗口：新建时给它起个名字（窗口标题显示为「ok-Onmyoji · 名字」），
  之后按名字打开、切换、改名或删除；各窗口的配置、日志、状态各自隔离，同一个窗口不会起两个进程。
- **计划任务（cron 定时调度）**：可视化 cron 排班，按优先级自动执行，支持每行挂配置档案、立即运行与作息限制。
  可编排范围见 `src/globals.py` 的 `TASK_MAP`；斗技/悬赏/觉醒/英杰等 onetime 专用任务不在调度范围。
- **一键多任务（批次顺序执行）**：把多个任务组成批次按列表顺序自动批跑，批次即配置档案（可保存多套），计划任务也能挂批次定时执行。
- **配置档案与任务收藏**：单个任务可保存多份命名配置一键切换；常用任务支持收藏与置顶。
- **配置备份**：任务级导入/导出（含全部档案），「配置备份」页一键导出/导入全局备份（任务配置、档案、调度方案、批次）。
- **可视化任务流程**：任务详情页内置「流程」页签，展示说明与流程图，支持缩放与导出 PNG。
- **覆盖日常、副本与活动**：签到、委派、寄养、同心之兰、悬赏、地域鬼王、个人/寮突破、金币/经验妖怪、狩猎战、阴界之门、狭间暗域、八岐大蛇（魂土）、困 28（含突破循环）、觉醒、御灵、契灵之境、英杰试炼、秘闻、斗技及活动爬塔/超鬼王。

## 安装方式

### 方式一：Windows 安装包（推荐）

前往 [Releases](https://github.com/zijiren233/ok-Onmyoji/releases) 下载安装程序运行：

- `ok-Onmyoji-win32-china-setup.exe`：国内完整安装包（内置阿里云 PyPI 镜像）
- `ok-Onmyoji-win32-global-setup.exe`：国际源完整安装包
- `ok-Onmyoji-win32-online-setup.exe`：在线安装包

> 请勿将 GitHub 自动生成的 `Source code` 压缩包当作安装包使用。

### 方式二：源码运行

环境要求：Windows 10/11、Python 3.12。

```bash
git clone -b full-fixed https://github.com/zijiren233/ok-Onmyoji.git
cd ok-Onmyoji
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple
python main.py
```

## 切换仓库 / 分支 / Tag

程序内置「版本与更新」页签，也提供无 Git 依赖的命令行工具 `deploy.py` / `deploy.bat`（更新时自动保留 `configs/`、`logs/`、`screenshots/` 等用户数据）：

- **自动检查更新并启动**：双击 `start_auto_update.bat`（远程有新提交则先拉取，断网时直接启动本地版本）。
- **交互式菜单**：双击 `deploy.bat`。
- **常用命令**：

```bash
# 查看当前部署状态 / 列出远程分支与 Tag
python deploy.py --status
python deploy.py --list-refs

# 更新到默认分支 / 切换到指定 Tag 或 Commit
python deploy.py --branch full-fixed
python deploy.py --tag v1.5.0
python deploy.py --commit 692b32cd3063

# 自动检查更新并启动
python deploy.py --auto --launch

# 切换其他仓库并更新依赖 / 使用代理或加速镜像
python deploy.py --repo owner/ok-Onmyoji --branch main --install-deps --china
python deploy.py --branch full-fixed --proxy http://127.0.0.1:7897
python deploy.py --branch full-fixed --mirror https://gh-proxy.com/
```

## 快速上手

1. 启动游戏客户端（支持 PC 端 `onmyoji.exe` 或 MuMu 模拟器），窗口比例保持 **16:9** 且分辨率不低于 **1280×720**（推荐 1920×1080）。
2. 启动 `ok-Onmyoji`，在界面中选择目标游戏窗口（支持后台截图与后台点击）。
3. 在任务页配置参数后点击启动即可；任务详情页的「流程」页签可查看该任务的执行步骤。

## 后台使用（边挂机边用电脑）

本应用默认以后台模式运行，挂机期间鼠标键盘完全自由：

- **交互**：点击/滑动/键盘全部走窗口消息（PostMessage），不占鼠标、不抢焦点。
- **截图**：优先 WGC（Windows Graphics Capture），**游戏窗口被其他窗口盖住不影响识别**；
  系统不支持时自动退回 BitBlt 渲染变体（遮挡下稳定性略差）。
- **唯一红线：不要最小化游戏窗口**。Windows 对最小化窗口停止渲染，任何截图方式都取不到画面，
  应用会自动暂停并在窗口恢复后继续；把窗口摆在屏幕内、被其他窗口盖住即可。
- 截图链路退回 BitBlt（系统不支持 WGC，或连接设置里选了 BitBlt_RenderFull）时，启动连接
  会告警提示遮挡下可能取到旧帧；`require_bg` 校验默认开启，如需跳过须改源码
  `src/config.py` 的 `windows.require_bg = false`（无界面开关）。
- **离开电脑**：默认只有本机托盘通知；在「通知」设置里启用 Bark / PushPlus / 企业微信 / 邮件
  等任一渠道即可手机接收。
- 首次配置建议跑三个预检验证项：「输入」分类的**后台消息滑动**、以及**截图链路**、**通知链路**。

## 目录结构

```text
.
├── main.py / main_debug.py  启动入口（调试模式见 main_debug.py）
├── deploy.py / deploy.bat   独立更新与版本切换工具
├── src/
│   ├── bootstrap.py         启动装配与框架补丁入口
│   ├── config.py            应用与任务注册表
│   ├── globals.py           全局运行态与可编排任务映射
│   ├── task_profiles.py     任务配置档案读写（文件档案与批次档案）
│   ├── scheduler_model.py   计划任务调度方案读写
│   ├── batch_model.py       一键多任务批次读写与整批校验
│   ├── config_backup.py     任务级/全局配置备份导出导入
│   ├── feature_boxes.py     模板与 OCR 搜索区域表
│   ├── tasks/               任务实现（基类 + 日常/战斗/活动/调度）
│   │   ├── mixins/          BaseOmjTask 横切能力（导航/拟人/滑动后端）
│   │   └── verify/          内置诊断与单步验证任务包
│   └── ui/                  自定义页签、流程图渲染与界面补丁
├── assets/                  模板图片与 COCO 标注
├── i18n/                    多语言翻译目录
├── tools/                   开发辅助脚本（坐标拾取、识别复验、流程图导出等）
└── tests/                   单元/契约测试（python -m unittest discover tests）
```

## 任务流程图

任务详情页的「流程」页签（说明 + 参考数据表 + 流程图）不是手工画的图片，而是从任务源码实时渲染的：每个任务
类上声明 `README`（说明，轻量 Markdown）、`FLOW_CHART`（流程 DSL，语法见 `src/ui/flow_dsl.py`）与可选的
`FLOW_TABLES`（参考数据表，表内数据由任务常量生成），都随代码提交，界面与图片都由 `src/ui/flowchart.py`
的同一套渲染器生成。修改流程说明只需改这些类属性。

需要图片文件时（比如贴到文档或 issue），一条命令从源码重新生成全部流程图：

```bash
python tools/export_flowcharts.py                  # 全部任务 → docs/flowcharts/（已 gitignore）
python tools/export_flowcharts.py --task AbyssShadowsTask --scale 3
python tools/export_flowcharts.py --check          # 只校验能否渲染，不写文件
```

同一份源码重复生成的图片逐字节一致。Windows 下默认的离屏渲染会自动指向系统字体目录（否则文字全是
方框）；想与界面字体度量完全一致，可设 `QT_QPA_PLATFORM=windows` 后再导出。流程 DSL 与说明的书写约定
由单测守卫（语法可解析、符号成对、配置引用有效、导出环境的字体真实可用）。

## 构建与发布

推送 `v*` 格式标签（如 `v1.5.0`）或在 GitHub Actions 手动触发 `Build` 工作流，将自动打包并发布到 Releases。

## 免责声明

本项目开源免费，仅供个人学习与技术交流使用。所有风险由使用者自行承担。
