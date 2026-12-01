# ok-Onmyoji

## 安装方式

### 方式一：安装包（推荐）

前往 [Releases](https://github.com/zijiren233/ok-Onmyoji/releases) 下载 Windows 安装包并运行：

- `ok-Onmyoji-win32-china-setup.exe`：国内完整安装包（内置阿里云 PyPI 镜像）
- `ok-Onmyoji-win32-global-setup.exe`：国际源完整安装包
- `ok-Onmyoji-win32-online-setup.exe`：在线安装包

> 请勿将 GitHub 自动生成的 `Source code` 当作安装包使用。

### 方式二：源码部署

环境要求：Windows 10/11、Python 3.12。

```bash
git clone -b full-fixed https://github.com/zijiren233/ok-Onmyoji.git
cd ok-Onmyoji
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple
python main.py
```

---

## 切换仓库 / 分支 / Tag

仓库根目录提供 `deploy.bat` 与 `deploy.py`（无需安装 Git，更新时自动保留 `configs/`、`logs/`、`screenshots/` 等用户数据）：

- **一键自动更新并启动**：直接双击 `start_auto_update.bat`（自动检查当前分支最新 commit，有更新先拉取、断网则直接启动本地版本）。
- **交互式菜单**：直接双击运行 `deploy.bat`。
- **命令行示例**：

```bash
# 查看当前部署仓库与版本
python deploy.py --status

# 查看远程可用分支与 Tag
python deploy.py --list-refs

# 更新到默认仓库的 full-fixed 分支最新 commit
python deploy.py --branch full-fixed

# 自动检查更新并启动（仅远程有新 commit 时下载，否则直接启动）
python deploy.py --auto --launch

# 切换到指定 Tag 或指定 Commit SHA
python deploy.py --tag v1.5.0
python deploy.py --commit 692b32cd3063

# 切换到自定义仓库与分支，并使用国内镜像更新依赖
python deploy.py --repo owner/ok-Onmyoji --branch main --install-deps --china

# 使用代理或 GitHub 镜像加速
python deploy.py --branch full-fixed --proxy http://127.0.0.1:7897
python deploy.py --branch full-fixed --mirror https://gh-proxy.com/
```

---

## 基础使用

1. 启动游戏客户端（支持 PC 端 `onmyoji.exe` 或 MuMu 模拟器），窗口比例保持 **16:9** 且分辨率不低于 **1280×720**（推荐 1920×1080）。
2. 启动 `ok-Onmyoji`，在界面中选择目标游戏窗口（支持后台截图与后台点击，可多开）。
3. 在对应任务页配置参数后点击启动即可。

---

## 构建与发布安装包

推送 `v*` 格式标签（如 `v1.5.0`）或在 GitHub Actions 页面手动触发 `Build` 工作流，将自动打包并发布到本仓库的 Releases。
