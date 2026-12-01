"""任务配置档案的框架接入补丁（v147，main.py 调用）。

框架 `TaskDetail`（ok/ui/qt/tasks/tasks_page.py:493）是每个任务的设置详情面板。
我们在它的「设置」页签顶部注入一行 `ProfileBar`（保存/应用/删除命名档案），
做法是包裹 `show_task`——任务切换时同步换绑 ProfileBar 的任务；
再包裹 `_show_tab`，切到设置页时按任务运行状态刷新按钮可用性。

用猴子补丁而不是 fork 框架文件的原因：`ok/` 目录由更新仓库投放，
应用升级会整体覆盖；main.py 补丁是本项目既有的框架接入惯例（窗口闪烁/
多开窗口/日志分离等都在 main.py）。
"""

import logging

logger = logging.getLogger('ok')


def install_profile_patch():
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from src.ui.ProfileBar import ProfileBar
    except Exception as e:  # GUI 缺失（无头测试）时静默跳过
        logger.warning(f'ProfileBar 补丁未安装：{e}')
        return

    if getattr(TaskDetail, '_profile_patched', False):
        return
    TaskDetail._profile_patched = True

    original_show_task = TaskDetail.show_task
    original_show_tab = TaskDetail._show_tab

    def show_task_with_profiles(self, task, is_trigger):
        original_show_task(self, task, is_trigger)
        # 首次调用时把档案条插到 tabs 下方（layout 顺序：header/tabs/pages）
        bar = getattr(self, 'profile_bar', None)
        if bar is None:
            try:
                bar = ProfileBar()
                self.profile_bar = bar
                # TaskDetail 的布局挂在 self.card 上（框架 tasks_page.py:581），
                # 插到 pages 之前 = 「Settings/Info」页签行的正下方
                self.card.layout().insertWidget(self.card.layout().indexOf(self.pages), bar)
            except Exception as e:
                logger.warning(f'ProfileBar 注入失败：{e}')
                return
        bar.set_task(task)

    def show_tab_with_profiles(self, key):
        original_show_tab(self, key)
        bar = getattr(self, 'profile_bar', None)
        if bar is not None and self.task is not None:
            bar.setVisible(key == 'settings' and bool(getattr(self.task, 'default_config', None)))
            bar.refresh_state(running=bool(getattr(self.task, 'running', False)))

    TaskDetail.show_task = show_task_with_profiles
    TaskDetail._show_tab = show_tab_with_profiles
    logger.info('ProfileBar 已接入任务详情页（配置档案）')
