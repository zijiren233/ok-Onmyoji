#!/usr/bin/env python3
"""ok-Onmyoji 独立部署与版本切换工具（支持切换仓库 / 分支 / Tag，零外部依赖）。

用法示例：
  python deploy.py                                         # 进入交互式菜单
  python deploy.py --status                                # 查看当前部署状态
  python deploy.py --list-refs                             # 列出远程可用分支与 Tag
  python deploy.py --branch full-fixed                     # 更新到默认仓库的 full-fixed 分支
  python deploy.py --tag v1.5.0                            # 切换到指定 Tag
  python deploy.py --repo owner/ok-Onmyoji --branch main   # 切换到其他仓库与分支
  python deploy.py --branch full-fixed --install-deps --china  # 更新代码并用国内镜像装依赖
"""
import argparse
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

DEFAULT_REPO = "zijiren233/ok-Onmyoji"
DEFAULT_BRANCH = "full-fixed"
STATE_FILE = ".deploy_state.json"
CHINA_PIP_INDEX = "https://mirrors.aliyun.com/pypi/simple"

# 更新/切换版本时严格保留的用户数据与运行时目录（永不覆盖删除）
PRESERVE_TOP_LEVEL = {
    "configs",
    "logs",
    "screenshots",
    "verify_shots",
    "cache",
    "ok",
    "pyappify",
    ".git",
    ".venv",
    "venv",
    STATE_FILE,
}


def _configure_stdio():
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "buffer"):
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def _app_root():
    return os.path.dirname(os.path.abspath(__file__))


def load_state(root):
    """读取当前部署状态（仓库、ref、commit、更新时间），不存在或损坏时返回默认配置。"""
    p = os.path.join(root, STATE_FILE)
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"repo": DEFAULT_REPO, "ref_type": "branch", "ref": DEFAULT_BRANCH, "updated_at": ""}


_load_state = load_state  # 保留旧内部名兼容外部调用


def _save_state(root, state):
    p = os.path.join(root, STATE_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _normalize_repo(repo):
    repo = (repo or "").strip().rstrip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        if repo.lower().startswith(prefix):
            repo = repo[len(prefix):]
    if repo.count("/") != 1:
        raise ValueError(f"仓库格式无效（应为 owner/repo 或 GitHub URL）：{repo}")
    return repo


def _build_opener(proxy=None):
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [("User-Agent", "ok-Onmyoji-Deploy/1.0")]
    return opener


def _fetch_json(url, proxy=None, timeout=20):
    opener = _build_opener(proxy)
    with opener.open(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def list_remote_refs(repo, proxy=None):
    repo = _normalize_repo(repo)
    branches, tags = [], []
    try:
        data = _fetch_json(f"https://api.github.com/repos/{repo}/branches?per_page=50", proxy=proxy)
        branches = [b["name"] for b in data if isinstance(b, dict) and "name" in b]
    except Exception as e:
        print(f"[WARN] 获取分支列表失败：{e}")
    try:
        data = _fetch_json(f"https://api.github.com/repos/{repo}/tags?per_page=50", proxy=proxy)
        tags = [t["name"] for t in data if isinstance(t, dict) and "name" in t]
    except Exception as e:
        print(f"[WARN] 获取 Tag 列表失败：{e}")
    return branches, tags


def _archive_url(repo, ref_type, ref, mirror=None):
    if ref_type == "tag":
        raw = f"https://github.com/{repo}/archive/refs/tags/{ref}.zip"
    elif ref_type == "commit":
        raw = f"https://github.com/{repo}/archive/{ref}.zip"
    else:
        raw = f"https://github.com/{repo}/archive/refs/heads/{ref}.zip"
    if mirror:
        m = mirror.strip()
        if not m.endswith("/"):
            m += "/"
        return m + raw
    return raw


def get_remote_commit(repo, ref, proxy=None):
    """查询指定分支/Tag/Commit 对应的远程最新 commit SHA（失败返回空串，不阻断下载）。"""
    try:
        data = _fetch_json(f"https://api.github.com/repos/{repo}/commits/{ref}", proxy=proxy)
        return (data.get("sha") or "") if isinstance(data, dict) else ""
    except Exception:
        return ""


def _overlay_directory(src_dir, dst_dir):
    """将解压后的代码目录覆盖到目标目录，跳过 PRESERVE_TOP_LEVEL。"""
    copied = 0
    for entry in os.listdir(src_dir):
        if entry in PRESERVE_TOP_LEVEL:
            continue
        s = os.path.join(src_dir, entry)
        d = os.path.join(dst_dir, entry)
        if os.path.isdir(s):
            for dirpath, _, filenames in os.walk(s):
                rel = os.path.relpath(dirpath, s)
                target_dir = d if rel == "." else os.path.join(d, rel)
                os.makedirs(target_dir, exist_ok=True)
                for fn in filenames:
                    shutil.copy2(os.path.join(dirpath, fn), os.path.join(target_dir, fn))
                    copied += 1
        else:
            shutil.copy2(s, d)
            copied += 1
    return copied


def _mirror_delete_stale(src_dir, dst_dir, rel):
    """删除 dst 指定子目录里 src 已不存在的文件，返回删除数。
    只用于受控目录（assets/templates）：覆盖式部署不清理旧文件，换模板后旧 PNG 残留
    会让框架 FeatureSet 因「同前缀两枚模板」直接抛 TemplateFormatError、应用无法启动。"""
    s_root = os.path.join(src_dir, rel)
    d_root = os.path.join(dst_dir, rel)
    if not os.path.isdir(d_root):
        return 0
    if not os.path.isdir(s_root):
        shutil.rmtree(d_root, ignore_errors=True)
        return 1
    removed = 0
    for entry in os.listdir(d_root):
        s = os.path.join(s_root, entry)
        d = os.path.join(d_root, entry)
        if os.path.isdir(d):
            removed += _mirror_delete_stale(src_dir, dst_dir, os.path.join(rel, entry))
        elif not os.path.exists(s):
            try:
                os.remove(d)
                removed += 1
            except OSError:
                pass
    return removed


def _stamp_version(root, ref_type, ref):
    """将 src/config.py 中的 version 标记为当前部署的 tag 或 branch，便于窗口标题识别。"""
    cfg_path = os.path.join(root, "src", "config.py")
    if not os.path.exists(cfg_path):
        return
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            txt = f.read()
        ver_label = ref if ref_type == "tag" else f"dev-{ref}"
        ver_label = str(ver_label).replace('"', "")   # ref 来自命令行，防引号破坏 config.py 语法
        lines = txt.splitlines(keepends=True)
        changed = False
        for i, line in enumerate(lines):
            if line.startswith("version = "):
                lines[i] = f'version = "{ver_label}"\n'
                changed = True
                break
        if changed:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.writelines(lines)
    except Exception as e:
        print(f"[WARN] 更新版本号标记失败：{e}")


def deploy_ref(root, repo, ref_type, ref, proxy=None, mirror=None, force=True):
    repo = _normalize_repo(repo)
    state = _load_state(root)
    remote_sha = get_remote_commit(repo, ref, proxy=proxy)
    if (not force and remote_sha
            and state.get("repo") == repo
            and state.get("ref_type") == ref_type
            and state.get("ref") == ref
            and state.get("commit") == remote_sha):
        print(f"已是最新版本（{repo} @ {ref_type}:{ref} [{remote_sha[:12]}]），无需下载")
        return False

    url = _archive_url(repo, ref_type, ref, mirror=mirror)
    print(f"正在下载：{url}")
    opener = _build_opener(proxy)
    with tempfile.TemporaryDirectory(prefix="ok_omj_deploy_") as tmp:
        zip_path = os.path.join(tmp, "archive.zip")
        try:
            with opener.open(url, timeout=60) as resp, open(zip_path, "wb") as out:
                shutil.copyfileobj(resp, out)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"下载失败 (HTTP {e.code})：请检查仓库 {repo} 与 {ref_type} '{ref}' 是否存在") from e
        except Exception as e:
            raise RuntimeError(f"下载失败：{e}") from e

        extract_dir = os.path.join(tmp, "extracted")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)
        entries = [os.path.join(extract_dir, n) for n in os.listdir(extract_dir)]
        top_dirs = [p for p in entries if os.path.isdir(p)]
        if len(top_dirs) != 1:
            raise RuntimeError("压缩包结构异常，无法定位代码根目录")
        src_root = top_dirs[0]

        copied = _overlay_directory(src_root, root)
        stale = _mirror_delete_stale(src_root, root, os.path.join("assets", "templates"))
        _stamp_version(root, ref_type, ref)
        new_state = {
            "repo": repo,
            "ref_type": ref_type,
            "ref": ref,
            # 远端 SHA 拿不到（匿名限流/只配镜像）时保留旧值——写成空串会让 --auto 的
            # 「无新版本就跳过」永远失效，每次都强制全量重下
            "commit": remote_sha or state.get("commit") or "",
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _save_state(root, new_state)
        sha_txt = f" [{remote_sha[:12]}]" if remote_sha else ""
        print(f"部署完成：共更新 {copied} 个文件（用户配置/日志/截图已保留）")
        if stale:
            print(f"已清理 {stale} 个新版已删除的残留旧模板")
        print(f"当前版本：{repo} @ {ref_type}:{ref}{sha_txt}")
        return True


def install_deps(root, china=False):
    req = os.path.join(root, "requirements.txt")
    if not os.path.exists(req):
        print("[WARN] 未找到 requirements.txt，跳过依赖安装")
        return
    cmd = [sys.executable, "-m", "pip", "install", "-r", req]
    if china:
        cmd += ["-i", CHINA_PIP_INDEX]
    print("正在安装/更新 Python 依赖：", " ".join(cmd))
    subprocess.check_call(cmd)
    print("依赖安装完成")


def _interactive_menu(root, proxy=None, mirror=None):
    while True:
        state = _load_state(root)
        print("\n================ ok-Onmyoji 部署与版本切换 ================")
        print(f"当前仓库：{state['repo']}")
        print(f"当前版本：{state['ref_type']}:{state['ref']}  (更新于: {state.get('updated_at') or '未记录'})")
        print("-----------------------------------------------------------")
        print("1. 更新当前分支/Tag 到最新")
        print("2. 切换分支 (Branch)")
        print("3. 切换版本标签 (Tag)")
        print("4. 切换 GitHub 仓库 (owner/repo)")
        print("5. 查看远程可用分支与 Tag")
        print("6. 安装/更新依赖 (官方 PyPI)")
        print("7. 安装/更新依赖 (阿里云国内镜像)")
        print("0. 退出")
        choice = input("请选择操作 [0-7]: ").strip()
        if choice == "0":
            return
        try:
            if choice == "1":
                deploy_ref(root, state["repo"], state["ref_type"], state["ref"], proxy=proxy, mirror=mirror)
            elif choice == "2":
                br = input(f"输入目标分支名 [默认 {DEFAULT_BRANCH}]: ").strip() or DEFAULT_BRANCH
                deploy_ref(root, state["repo"], "branch", br, proxy=proxy, mirror=mirror)
            elif choice == "3":
                tg = input("输入目标 Tag 名（如 v1.5.0）: ").strip()
                if tg:
                    deploy_ref(root, state["repo"], "tag", tg, proxy=proxy, mirror=mirror)
            elif choice == "4":
                rp = input(f"输入目标仓库（owner/repo 或 URL）[当前 {state['repo']}]: ").strip()
                if rp:
                    rp = _normalize_repo(rp)
                    br = input(f"输入该仓库的分支名 [默认 {DEFAULT_BRANCH}]: ").strip() or DEFAULT_BRANCH
                    deploy_ref(root, rp, "branch", br, proxy=proxy, mirror=mirror)
            elif choice == "5":
                branches, tags = list_remote_refs(state["repo"], proxy=proxy)
                print("可用分支:", ", ".join(branches) if branches else "(无)")
                print("可用 Tag:", ", ".join(tags) if tags else "(无)")
            elif choice == "6":
                install_deps(root, china=False)
            elif choice == "7":
                install_deps(root, china=True)
            else:
                print("无效选项，请重试")
        except Exception as e:
            print(f"[ERROR] {e}")


def main():
    _configure_stdio()
    parser = argparse.ArgumentParser(description="ok-Onmyoji 部署与仓库/分支/Tag 切换工具")
    parser.add_argument("--repo", help=f"GitHub 仓库（owner/repo 或 URL，默认沿用当前配置或 {DEFAULT_REPO}）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--branch", help=f"切换到指定分支最新 commit（如 {DEFAULT_BRANCH} / master）")
    group.add_argument("--tag", help="切换到指定 Tag（如 v1.5.0）")
    group.add_argument("--commit", help="切换到指定 commit SHA")
    parser.add_argument("--auto", action="store_true", help="自动检查更新：仅在远程有新 commit 时下载覆盖")
    parser.add_argument("--launch", action="store_true", help="更新检查完成后自动启动 main.py")
    parser.add_argument("--status", action="store_true", help="查看当前部署状态")
    parser.add_argument("--list-refs", action="store_true", help="列出远程分支与 Tag")
    parser.add_argument("--install-deps", action="store_true", help="部署后安装/更新 requirements.txt 依赖")
    parser.add_argument("--china", action="store_true", help="安装依赖时使用阿里云国内 PyPI 镜像")
    parser.add_argument("--proxy", default=os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY"),
                        help="HTTP(S) 代理地址（默认读取环境变量 HTTPS_PROXY）")
    parser.add_argument("--mirror", default="", help="GitHub 下载加速前缀（如 https://gh-proxy.com/）")
    args = parser.parse_args()

    root = _app_root()
    state = _load_state(root)
    repo = _normalize_repo(args.repo) if args.repo else state["repo"]

    if args.status:
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return

    if args.list_refs:
        branches, tags = list_remote_refs(repo, proxy=args.proxy)
        print(f"仓库：{repo}")
        print("Branches:", ", ".join(branches) if branches else "(无)")
        print("Tags:", ", ".join(tags) if tags else "(无)")
        return

    if (not args.repo and not args.branch and not args.tag and not args.commit
            and not args.auto and not args.launch and not args.install_deps):
        _interactive_menu(root, proxy=args.proxy, mirror=args.mirror)
        return

    force = not args.auto
    try:
        if args.branch:
            deploy_ref(root, repo, "branch", args.branch, proxy=args.proxy, mirror=args.mirror, force=force)
        elif args.tag:
            deploy_ref(root, repo, "tag", args.tag, proxy=args.proxy, mirror=args.mirror, force=force)
        elif args.commit:
            deploy_ref(root, repo, "commit", args.commit, proxy=args.proxy, mirror=args.mirror, force=force)
        elif args.auto or args.repo:
            deploy_ref(root, repo, state.get("ref_type", "branch"), state.get("ref", DEFAULT_BRANCH),
                       proxy=args.proxy, mirror=args.mirror, force=force)
    except Exception as e:
        if args.auto and args.launch:
            print(f"[WARN] 自动更新检查失败（继续启动本地版本）：{e}")
        else:
            raise

    if args.install_deps:
        install_deps(root, china=args.china)

    if args.launch:
        main_py = os.path.join(root, "main.py")
        if os.path.exists(main_py):
            print("正在启动 ok-Onmyoji ...")
            subprocess.Popen([sys.executable, main_py], cwd=root)
        else:
            print("[WARN] 未找到 main.py，无法启动")


if __name__ == "__main__":
    main()
