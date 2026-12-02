"""截图目录保留策略补丁（由 src/bootstrap 安装）。

ok-script 默认的 Screenshot._cleanup_folders 在调试模式或目录超限时会把
screenshots/ 整目录清空，导致任务留证（screenshots/evidence/）与校准素材丢失。

替换后的策略：
- 永不整目录清空；单遍扫描先删 7 天前旧文件，余量仍超 300MB 再按最旧优先
  修剪到限额内；
- click_screenshots_folder（UI 点击截图）同策略。

线程安全约束：本函数跑在框架截图工作线程上，框架 _worker 未包裹异常，
这里若抛出异常会导致截图线程退出。因此所有异常仅记录警告、不上抛；
目录不存在时先创建。

补丁在 ok.OK(config) 实例化前安装（替换类方法，之后创建的实例生效）。
"""
import logging
import os
import time

# config_logger 会清空 root logger 的 handlers，__name__ 级 logger 的输出会被
# 静默丢弃，必须挂到框架真正使用的 'ok' logger 上
logger = logging.getLogger('ok')

_SIZE_LIMIT = 300 * 1024 * 1024
_RETENTION_DAYS = 7
_patched = False


def _cleanup_one_folder(folder, limit=_SIZE_LIMIT, retention_days=_RETENTION_DAYS):
    """单目录保留策略：删 retention_days 天前旧文件；余量仍超 limit 则最旧优先修剪。

    返回 (过期删除数, 超限修剪数)。任何异常只告警不上抛（原因见模块 docstring）。
    """
    if not folder:
        return 0, 0
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        logger.warning(f'screenshots 目录创建失败 {folder}: {e}')
        return 0, 0
    expired = removed = 0
    try:
        cutoff = time.time() - retention_days * 86400
        survivors = []
        total = 0
        for dirpath, _, filenames in os.walk(folder):
            for name in filenames:
                fp = os.path.join(dirpath, name)
                if os.path.islink(fp):
                    continue
                try:
                    st = os.stat(fp)
                except OSError:
                    continue  # 并发删除/权限问题：跳过该文件，不清整个目录
                if st.st_mtime < cutoff:
                    try:
                        os.remove(fp)
                        expired += 1
                        continue
                    except OSError:
                        pass
                survivors.append((st.st_mtime, st.st_size, fp))
                total += st.st_size
        if total > limit:
            survivors.sort()
            for _, size, fp in survivors:
                if total <= limit:
                    break
                try:
                    os.remove(fp)
                    total -= size
                    removed += 1
                except OSError:
                    continue
        logger.info(f'截图目录清理完成：{_RETENTION_DAYS} 天前旧文件 {expired} 个'
                    + (f'，超限最旧优先修剪 {removed} 个' if removed else ''))
    except Exception as e:
        logger.warning(f'截图目录清理失败（不影响截图主流程）：{e}')
    return expired, removed


def _cleanup_folders_keep(self):
    """替换框架默认 Screenshot._cleanup_folders：永不整目录清空（原因见模块 docstring）。"""
    _cleanup_one_folder(self.click_screenshot_folder)
    _cleanup_one_folder(self.screenshot_folder)


def install_screenshot_retention_patch():
    """把 Screenshot._cleanup_folders 换成保留策略版。重复安装幂等。"""
    global _patched
    if _patched:
        return
    from ok.core.screenshot import Screenshot
    Screenshot._cleanup_folders = _cleanup_folders_keep
    _patched = True
    logger.info(f'截图目录保留策略已启用：不再启动清空，只删 {_RETENTION_DAYS} 天前旧文件，超限最旧优先修剪')
