"""任务收藏功能（由 src/bootstrap 安装）。

- 持久化：configs/task_favorites.json（按实例配置目录分放，多开互不串扰）；
- 详情页：标题行加一颗心形按钮（实心=已收藏），点击切换并刷新列表；
- 列表：刷新后把已收藏的行稳定置顶（各分区内部其余相对顺序不变），
  「收藏」独立 tab 紧跟 All 之后（有收藏才显示），首次出现收藏时自动选中；
- 验证任务（group_name=验证）只在「验证」分组 tab 出现，不进 All/按需/触发/收藏；
- 与配置档案一样以猴子补丁接入框架（ok/ 目录会被应用更新整体覆盖）。
"""

import os

from PySide6.QtCore import Qt

from ok import Logger
from ok.util.file import read_json_file, write_json_file

logger = Logger.get_logger(__name__)

FAVORITE_KEY = 'favorite'
try:
    from src.tasks.VerifyTasks import VERIFY_GROUP   # 验证分组名与后端同源
except Exception:                                     # 框架环境未就绪时兜底
    VERIFY_GROUP = '验证'
KIND_ALL = 'all'
KIND_ONETIME = 'onetime'
KIND_TRIGGER = 'trigger'

_fav_cache = {'mtime': None, 'set': frozenset(), 'path': None}


def _favorites_path():
    """收藏文件按实例配置目录分放（多开 configs/instance_N 不串）。"""
    try:
        from ok.util.config import Config
        folder = Config.config_folder or 'configs'
    except Exception:
        folder = 'configs'
    return os.path.join(folder, 'task_favorites.json')


def load_favorites():
    """读取收藏集合（按文件 mtime 缓存——过滤每行都会调用，避免反复读磁盘）。"""
    path = _favorites_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    if (mtime, path) == (_fav_cache['mtime'], _fav_cache['path']):
        return _fav_cache['set']
    data = read_json_file(path) if mtime is not None else None
    _fav_cache['mtime'] = mtime
    _fav_cache['path'] = path
    _fav_cache['set'] = frozenset(data.get('favorites', [])) if isinstance(data, dict) else frozenset()
    return _fav_cache['set']


def save_favorites(favorites):
    path = _favorites_path()
    write_json_file(path, {'favorites': sorted(favorites)})
    try:
        _fav_cache['mtime'] = os.path.getmtime(path)   # 记录真实 mtime，后续读可命中缓存
    except OSError:
        _fav_cache['mtime'] = None
    _fav_cache['path'] = path
    _fav_cache['set'] = frozenset(favorites)


def is_favorite(task):
    return bool(task is not None and getattr(task, 'name', None) in load_favorites())


def toggle_favorite(task):
    if task is None:
        return False
    name = getattr(task, 'name', None)
    if not name:
        return False
    favorites = set(load_favorites())
    if name in favorites:
        favorites.discard(name)
        added = False
    else:
        favorites.add(name)
        added = True
    save_favorites(favorites)
    logger.info(f'任务收藏已{"添加" if added else "移除"}：{name}（共 {len(favorites)} 个）')
    return added


def _countable(task, favorites=None):
    """该任务是否参与收藏 tab / 置顶排序（验证任务只在「验证」tab，永不进收藏）。"""
    if getattr(task, 'group_name', None) == VERIFY_GROUP:
        return False
    if favorites is None:
        favorites = load_favorites()
    return getattr(task, 'name', None) in favorites


def _reorder_rows(section, favorites):
    """分区行稳定置顶：收藏行挪到最前，其余相对顺序不变。

    原地重排已有 widget（layout remove+insert），不走 section.set_rows——
    那会把所有行 deleteLater 再重建（同一批对象有 deferred delete 风险，
    且会丢掉当前过滤状态下的可见性）。布局末尾是 stretch，行要插在它前面。
    """
    rows = list(section.rows)
    if not rows:
        return
    fav = [r for r in rows if _countable(r.task, favorites)]
    if not fav:
        return
    ordered = fav + [r for r in rows if r not in fav]
    section.rows = ordered
    layout = section.rows_layout
    for r in ordered:
        layout.removeWidget(r)
    for i, r in enumerate(ordered):
        layout.insertWidget(i, r)


def install_favorite_patch():
    """把收藏心标接进 TaskDetail 标题行，并让列表把收藏任务置顶。"""
    try:
        import ok.ui.qt.tasks.tasks_page as TP
        from ok.ui.qt.kit.buttons import Button
        from ok.ui.qt.tasks.tasks_page import TaskDetail, TasksPage
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'收藏补丁未安装：{e}')
        return

    if getattr(TaskDetail, '_favorite_patched', False):
        return
    TaskDetail._favorite_patched = True

    original_show_task = TaskDetail.show_task

    def show_task_with_favorite(self, task, is_trigger):
        original_show_task(self, task, is_trigger)
        star = getattr(self, 'favorite_button', None)
        if star is None:
            from ok.ui.qt.kit.theme import set_style_property as _ssp
            star = Button('', 'heart', 'subtle', 'small')
            star._ssp = _ssp
            self.favorite_button = star
            star.clicked.connect(lambda: self._toggle_favorite())
            header = self.card.layout().itemAt(0)
            if header is not None:  # header 是 QHBoxLayout
                header.addWidget(star, 0, Qt.AlignmentFlag.AlignVCenter)
        if task is not None and getattr(task, 'group_name', None) != VERIFY_GROUP:
            # 验证任务不显示收藏心标：收藏体系（计数/置顶/列表徽标）都排除验证任务，
            # 显示一个点了没任何效果的心标只会误导
            star.setVisible(True)
            self._sync_favorite_icon()
        else:
            star.setVisible(False)

    def _toggle_favorite(self):
        toggle_favorite(self.task)
        self._sync_favorite_icon()
        # 刷新左侧列表排序（向上找宿主 TasksPage）
        parent = self.parent()
        while parent is not None and not isinstance(parent, TasksPage):
            parent = parent.parent()
        if parent is not None:
            parent.refresh_tasks()

    def _sync_favorite_icon(self):
        star = self.favorite_button
        fav = is_favorite(self.task)
        star.set_variant('primary' if fav else 'subtle')
        star.set_icon('heart')
        star.setToolTip('取消收藏' if fav else '收藏任务（置顶显示）')
        star._ssp(star, 'favorite', fav)

    TaskDetail.show_task = show_task_with_favorite
    TaskDetail._toggle_favorite = _toggle_favorite
    TaskDetail._sync_favorite_icon = _sync_favorite_icon

    if getattr(TasksPage, '_favorite_patched', False):
        return
    TasksPage._favorite_patched = True

    # 行内收藏标记：TaskRow 构建时放一颗小爱心 Pill（♥，accent 色），
    # 放在末尾的 run 按钮 / 开关之前；显隐由 refresh() 统一同步
    original_row_init = TP.TaskRow.__init__
    original_task_row_refresh = TP.TaskRow.refresh

    def row_init_with_badge(self, task, is_trigger, parent=None):
        original_row_init(self, task, is_trigger, parent)
        badge = TP.Pill('♥', 'accent')
        badge.setToolTip('已收藏')
        badge.hide()
        self.favorite_badge = badge
        layout = self.layout()
        layout.insertWidget(layout.count() - 1, badge, 0, Qt.AlignmentFlag.AlignVCenter)

    def task_row_refresh_with_badge(self):
        original_task_row_refresh(self)
        badge = getattr(self, 'favorite_badge', None)
        if badge is not None:
            badge.setVisible(_countable(self.task))

    TP.TaskRow.__init__ = row_init_with_badge
    TP.TaskRow.refresh = task_row_refresh_with_badge

    original_refresh_tasks = TasksPage.refresh_tasks
    original_matches_filter = TP.matches_filter
    original_build_filters = TasksPage._build_filters
    original_apply_filter = TasksPage._apply_filter

    def apply_filter_with_reorder(self):
        """每次过滤应用后都重排一次：收藏永远在各分区最上面，
        不依赖 refresh_tasks 是否被再次触发（覆盖重启后只走过滤的场景）。"""
        original_apply_filter(self)
        favorites = load_favorites()
        for section in (self.onetime_section, self.trigger_section):
            _reorder_rows(section, favorites)

    def refresh_tasks_with_favorites(self):
        # 框架 refresh_tasks 在收藏重排「之前」就把默认选中指到原始任务表第一个
        # （=非收藏的第一个）；fresh 标记「本次是框架默认选中」，重排后改指显示顺序
        # 第一行（收藏置顶后的最顶部）。仅全新会话生效，绝不覆盖用户已点的选择。
        fresh = self.selected_task is None
        original_refresh_tasks(self)
        # 收藏任务置顶：各分区内部稳定排序，行 widget 原地重排（不重建、
        # 不动可见性——过滤状态由 _apply_filter 管理）；行内 ♥ 徽标随 refresh() 同步
        favorites = load_favorites()
        for section in (self.onetime_section, self.trigger_section):
            _reorder_rows(section, favorites)
            for row in section.rows:
                row.refresh()
        if fresh:
            first = None
            for section in (self.onetime_section, self.trigger_section):
                first = next((row for row in section.rows if not row.isHidden()), None)
                if first is not None:
                    break
            if first is not None and self.selected_task is not first.task:
                self.select_task(first.task, scroll_to=False)
        # 收藏 tab 角标数（验证任务不计入）；首次出现收藏时自动切到收藏 tab
        tasks = self.onetime_tasks + self.trigger_tasks
        n_fav = len([t for t in tasks if _countable(t, favorites)])
        if n_fav and FAVORITE_KEY in self.filter_tabs.keys():
            self.filter_tabs.set_count(FAVORITE_KEY, n_fav)
            saved = self.state.get('filter')
            if saved == FAVORITE_KEY and self.filter_tabs.current_key() != FAVORITE_KEY:
                self.set_filter(FAVORITE_KEY)
            elif saved in (None, '') and self.filter_tabs.current_key() == KIND_ALL:
                # 会话内首次构建（用户从未点过任何 tab）→ 默认展示收藏
                self.set_filter(FAVORITE_KEY)
        elif not n_fav and FAVORITE_KEY in self.filter_tabs.keys():
            # 收藏清空后隐藏 tab 并清角标（TabStrip 无移除 API，用隐藏实现）；
            # 正停在收藏页则切回 All，避免停留在一个空列表页
            self.filter_tabs.set_count(FAVORITE_KEY, 0)
            item = self.filter_tabs.item(FAVORITE_KEY)
            if item is not None:
                item.setVisible(False)
            if self.filter_tabs.current_key() == FAVORITE_KEY:
                self.set_filter(KIND_ALL)

    def matches_filter_with_fav(task, key, is_trigger):
        if key == FAVORITE_KEY:
            return _countable(task)
        # 验证任务只在「验证」分组 tab 出现，不进 All/按需/触发
        if key in (KIND_ALL, KIND_ONETIME, KIND_TRIGGER) and getattr(task, 'group_name', None) == VERIFY_GROUP:
            return False
        return original_matches_filter(task, key, is_trigger)

    def build_filters_with_fav(self):
        original_build_filters(self)
        # 在「All」之后插入收藏 tab（有收藏才显示；其余分组 tab 保持在后面）
        favorites = load_favorites()
        tasks = self.onetime_tasks + self.trigger_tasks
        n_fav = len([t for t in tasks if _countable(t, favorites)])
        if n_fav and FAVORITE_KEY not in self.filter_tabs.keys():
            self.filter_tabs.add_tab(FAVORITE_KEY, _app_tr_fav(), n_fav, 'heart')
            _move_tab_after_all(self.filter_tabs)
        elif n_fav:
            self.filter_tabs.set_count(FAVORITE_KEY, n_fav)
            # 收藏重新出现时恢复可见（清空后曾被隐藏）
            item = self.filter_tabs.item(FAVORITE_KEY)
            if item is not None:
                item.setVisible(True)
        # 修正 tab 计数：验证任务只进「验证」分组，不进 All/按需/触发
        for key in (KIND_ALL, KIND_ONETIME, KIND_TRIGGER):
            if key not in self.filter_tabs.keys():
                continue
            if key == KIND_ALL:
                count = len(tasks) - len([t for t in tasks if getattr(t, 'group_name', None) == VERIFY_GROUP])
            elif key == KIND_ONETIME:
                count = len([t for t in self.onetime_tasks if getattr(t, 'group_name', None) != VERIFY_GROUP])
            else:
                count = len([t for t in self.trigger_tasks if getattr(t, 'group_name', None) != VERIFY_GROUP])
            self.filter_tabs.set_count(key, count)

    def _app_tr_fav():
        try:
            from ok import og
            return og.app.tr('收藏') if og.app is not None else '收藏'
        except Exception:
            return '收藏'

    def _move_tab_after_all(filter_tabs):
        """把收藏 tab 的 widget 在布局里挪到 All tab 右侧（TabStrip 无 insert API）。"""
        layout = filter_tabs.layout()
        all_item = filter_tabs.item(KIND_ALL)
        fav_item = filter_tabs.item(FAVORITE_KEY)
        if all_item is None or fav_item is None:
            return
        idx_all = layout.indexOf(all_item)
        layout.removeWidget(fav_item)
        layout.insertWidget(idx_all + 1, fav_item)

    TasksPage.refresh_tasks = refresh_tasks_with_favorites
    TP.matches_filter = matches_filter_with_fav
    TasksPage._build_filters = build_filters_with_fav
    TasksPage._apply_filter = apply_filter_with_reorder
