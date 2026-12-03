"""汇总验证运行器：收藏夹与全量自检。"""
from ok import TaskDisabledException, communicate

from src.tasks.verify.mixin import VerifyTask

# 收藏夹/全量自检运行子项时，把这些配置从运行器同步给子项（在运行器里配一次即可）
SHARED_KEYS = ("Buff Enable", "Preset Enable", "Team Name", "Group Name",
               "Swipe Mode", "到达后截图",
               "Humanize Enable", "Humanize Min", "Humanize Max")


class VerifyRunner(VerifyTask):
    """进程内按顺序执行一组验证项并输出汇总（收藏夹与全量自检共用）。

    直接调用子项 run()（不走 run_safe），单项失败不累计 fail_count，由运行器统一汇总；
    手动停止触发的 TaskDisabledException 原样向上抛出以中止后续项。

    依赖的框架内部约定（升级 ok 框架时需重点核对）：
    - `self._app` / `cls(self.executor, self._app)` 与 `t.after_init(executor=..., scene=...)`：
      动态构造子任务并绑定当前执行器与场景。
    - `dict.__setitem__(t.config, k, ...)`：仅在内存中同步 SHARED_KEYS，绕过 Config.__setitem__
      以避免覆写子项持久化配置文件。
    - `t._quiet = True`：由 VerifyMixin.run() 读取，抑制子项单独弹出桌面通知。
    - `t._enabled = True`：不经框架 enable() 生命周期直接标记子项可运行。
    - `self.executor.current_task` 与 `communicate.task.emit(...)`：子项运行期间临时切换执行器
      当前任务并通知 UI，使子项日志与状态路由到各自任务卡片，finally 中恢复原任务。
    - `self._active_task` 与 `disable()` 转发（`t.disable()` / `t.unpause()`）：框架 check_enabled
      检查 `executor.current_task._enabled`，停止运行器时必须把停止信号转发给运行中的子项。
    - `t._results`：读取 VerifyMixin.check() 记录的检查明细用于生成汇总表。
    """
    SECTION = "汇总"

    def disable(self):
        """停止运行器，并把停止/解除暂停信号转发给正在运行的子验证项。"""
        super().disable()
        t = getattr(self, '_active_task', None)
        if t is not None:
            t.disable()
            t.unpause()

    def _run_list(self, classes, stop_on_fail=None):
        if stop_on_fail is None:
            stop_on_fail = not self.config.get("遇失败继续", True)
        results = []
        for cls in classes:
            if not self.enabled:
                self.log_info("任务已停止，不再开始后续验证")
                break
            self.log_info(f"━━━━━ 开始：{cls.TITLE} ━━━━━")
            self.info_set("步骤", f"验证 {cls.TITLE}")
            t = cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            for k in SHARED_KEYS:
                if k in self.config and k in t.config:
                    dict.__setitem__(t.config, k, self.config[k])   # 只影响本次运行，不写回子项配置文件
            t._quiet = True      # 子项不单独弹桌面通知
            t._enabled = True
            ok = False
            prev_task = None
            try:
                # 子项运行期间把执行器当前任务指向子项并通知 UI，使子项日志与状态归属其自身任务卡片；
                # 设置阶段纳入 try，任一步抛异常时 finally 仍恢复执行器状态
                prev_task = self.executor.current_task
                self.executor.current_task = t
                self._active_task = t   # 供 disable() 转发停止信号
                communicate.task.emit(t)
                if not self.enabled:    # 竞态复查：enabled 检查点与赋值之间触发停止时补转发
                    t.disable()
                ok = bool(t.run())
            except TaskDisabledException:
                self.log_info("收到停止指令，中止后续验证")
                raise
            except Exception as e:
                self.log_error(f"{cls.TITLE} 异常: {type(e).__name__}: {e}")
            finally:
                if prev_task is not None:
                    self.executor.current_task = prev_task
                self._active_task = None
                communicate.task.emit(self)
            results.append((cls.TITLE, ok, [item for item, passed in getattr(t, "_results", []) if not passed]))
            if not ok and stop_on_fail:
                self.log_warning(f"{cls.TITLE} 未通过，按配置遇失败即停")
                break
        failed = [r for r in results if not r[1]]
        self.log_info("━━━━━ 验证汇总 ━━━━━")
        for title, ok, items in results:
            self.log_info(f"  {'✓' if ok else '✗'} {title}" + (f"   未通过: {'、'.join(items)}" if items else ""))
        self.check("全部验证项通过", bool(results) and not failed,
                   f"共 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}")
        return bool(results) and not failed


class VerifyFavorites(VerifyRunner):
    ICON, TITLE = "⭐", "收藏夹（按顺序运行勾选的验证项）"
    DESC = ("在「收藏的验证项」里多选常用项后一键按顺序运行并出汇总。"
            "加成/预设等共享配置在本任务里配一次即可同步给子项。")
    SAFE = False
    # 子项的首次确认提示在批量运行时不会弹出，由收藏夹统一提供确认提示
    ALERT = "收藏夹会按顺序实际运行你勾选的验证项——其中可能包含消耗体力/突破券/勾玉/卡片的战斗类项，确认继续？"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 延迟读取注册表，避免与包入口循环导入
        from src.tasks.verify import RUNNABLE
        self.default_config.update({
            "收藏的验证项": ["回主页（从当前位置）", "加成面板状态（只看不改）", "开聊天围观", "开局读票"],
            "遇失败继续": True,
        })
        self.config_description.update({
            "收藏的验证项": "勾选要收藏的验证项（按列表顺序运行）",
            "遇失败继续": "某一项失败时是否继续跑后面的",
        })
        self.config_type.update({
            "收藏的验证项": {"type": "multi_selection", "options": [c.TITLE for c in RUNNABLE]},
        })

    def verify(self):
        from src.tasks.verify import BY_TITLE
        titles = [t for t in self.config.get("收藏的验证项", []) if t in BY_TITLE]
        self.check("收藏夹非空", bool(titles), "请在配置里勾选验证项")
        return self._run_list([BY_TITLE[t] for t in titles]) if titles else False


class VerifyAll(VerifyRunner):
    ICON, TITLE = "📦", "全量自检（所有安全项，不含战斗）"
    DESC = ("按固定顺序运行全部安全项（诊断→主页入口→页面导航→识别→摸鱼→循环片段→签到类步骤）并出汇总。"
            "不含战斗、消耗资源、纯等待、改动账号状态（加成/预设类需点名单跑）及改动寄养状态的项。")
    # SAFE=True：本项自身不消耗任何资源（战斗/消耗类子项已由 SAFE/IN_ALL 双门槛排除）；
    # 不在 RUNNABLE 注册表中，不存在被全量自检递归运行自己的可能
    SAFE = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"遇失败继续": True})
        self.config_description.update({"遇失败继续": "某一项失败时是否继续跑后面的（默认继续，拿完整汇总）"})

    def verify(self):
        from src.tasks.verify import RUNNABLE
        return self._run_list([c for c in RUNNABLE if c.SAFE and c.IN_ALL])
