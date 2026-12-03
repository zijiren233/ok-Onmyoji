"""一键多任务引擎：按批次顺序逐个执行任务（手动点击运行的一次性任务）。

与计划任务引擎（ScheduledTasksRunner）互补：批次没有 cron 与优先级，
顺序 = 批次项顺序（面板拖拽决定）；从「一键多任务」页点「运行此批次」启动，
GUI 把所选批次名写进本任务配置后交给 start_controller，运行状态/停止按钮
与普通任务一致。批次项的参数差异一律走「配置档案」（与计划行同语义）。
"""
from ok import TaskDisabledException

from src import batch_model as bm
from src.task_profiles import is_batch_profile_task, profile_store
from src.tasks.BaseOmjTask import BaseOmjTask
# 注意：TASK_MAP 在函数内延迟导入——src/globals.py 收编本类时本模块正在部分初始化，
# 顶层反向导入会炸出循环导入（见 globals.py 中「一键多任务」注册处注释）


class BatchRunnerTask(BaseOmjTask):
    # 批次即本任务的「配置档案」：档案名=批次名、档案内容=批次项（适配层见
    # task_profiles.BatchProfiles，经 profile_store 工厂接入）。该标记让任务页
    # 档案条、调度行、验证项、配置备份全部按批次解析本任务的档案，复用既有设置系统
    PROFILES_FROM_BATCHES = True
    # 本任务不直接滑动游戏画面（滑动发生在它启动的子任务里），不并入滑动配置
    SWIPE_CONFIG = False

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
一键多任务：把多个任务组成一个批次，点「运行此批次」后**按顺序**逐个执行。
在「一键多任务」页编排批次（拖动调整顺序）；通常不需要直接在本页运行——
本页「配置档案」条下拉选的就是要跑哪套批次（批次=本任务的配置档案，新建/
复制批次即另存档案），与调度行「任务=一键多任务 + 档案=批次名」同一语义；
面板启动会自动带上所选批次。
## 执行语义
- 启动前**整批校验**：任务不在任务表、配置档案已被删除等失效项会让整批拒绝启动并列出明细，
  绝不拿任务当前配置蒙头跑；
- 顺序 = 批次项顺序，没有优先级概念；某一项失败（或游戏内条件不满足）记录结果后
  **继续下一项**，最后一并汇总成功/失败数量；
- 任务间隔（本页设置，秒）：每个任务执行完后等待指定秒数再开始下一个，等待期间可随时停止；
- 项指定「配置档案」时，启动前把档案逐键写回任务配置（运行后保留，与手动应用档案一致）；
  项也可以是「一键多任务」本身（档案=另一套批次），执行链会拦截批次互套死循环；
- 批次内容启动时直读磁盘，「一键多任务」页的修改即时生效；
- 点击停止会在当前项结束后中止后续项（正在跑的一项按其自身停止语义结束）。"""
    FLOW_CHART = [
        ("start", "启动：读取配置里指定的批次"),
        ("dec", "批次存在且非空?", [
            ("否", [("end", "记录失败：未指定批次或批次为空")]),
            ("是", [
                ("dec", "全部项的任务/档案有效?", [
                    ("否", [("end", "整批拒绝启动：列出失效项并推送通知")]),
                    ("是", [
                        ("loop", "按顺序逐项执行", [
                            ("dec", "已被停止?", [
                                ("是", [("note", "中止后续项")]),
                                ("否", [
                                    ("dec", "非首项且配置了任务间隔?", [
                                        ("是", [("step", "倒计时等待（随时可停止）")]),
                                        ("否", []),
                                    ]),
                                    ("dec", "项指定配置档案?", [
                                        ("是", [("step", "校验档案存在后逐键写回任务配置（运行后保留）")]),
                                        ("否", []),
                                    ]),
                                    ("step", "启动子任务执行"),
                                    ("dec", "执行失败?", [
                                        ("是", [("step", "记录该项失败，继续下一项")]),
                                        ("否", [("step", "记录该项成功")]),
                                    ]),
                                ]),
                            ]),
                        ]),
                        ("end", "汇总：成功 X 项 / 失败 Y 项（推送通知）"),
                    ]),
                ]),
            ]),
        ]),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "一键多任务"
        self.description = ("按「一键多任务」页编排的批次顺序逐个执行任务（每项可用不同配置档案）；"
                            "批次的新建/排序/编辑都在左侧「一键多任务」页完成，本页「配置档案」选要跑哪套")
        # 本任务的可调参数只有「任务间隔」；批次选择由档案条承担，
        # "_batch_id"/"_batch" 是运行选择键（框架约定 "_" 键不渲染、不进备份）
        self.default_config = {"_batch_id": "", "_batch": "", "任务间隔": 0}
        self.config_description.update({
            "任务间隔": "任务间隔（秒）：每个任务执行完后等待多久再开始下一个，等待期间可随时停止；0 = 立即连续执行",
        })
        self.config_type.update({
            "任务间隔": {"min": 0, "max": 3600},
        })

    def run(self):
        from src.globals import TASK_MAP
        batch_id = str(self.config.get("_batch_id", "") or "").strip()
        batch_name = str(self.config.get("_batch", "") or "").strip()
        # id 精确匹配优先；批次允许重名，按名匹配可能错跑同名第一个，仅作兜底。
        # 整轮读取基于同一份磁盘快照（与本函数后续校验/取项同 folder 口径）
        data = bm.load_batches(use_cache=False, config_folder=self._config_folder())
        batch = bm.get_batch(batch_id, data) if batch_id else None
        if batch is None and batch_name:
            batch = bm.get_batch_by_name(batch_name, data)
        if batch is None or not batch.get("items"):
            self.log_warning(f"批次「{batch_name or '（未指定）'}」不存在或为空——"
                             "请到「一键多任务」页编排批次后运行")
            return False
        # 嵌套守卫：批次项可以套「一键多任务」（档案=另一套批次），执行链查重拦截
        # A→B→A 式互套死循环；直接自引用在 find_batch_problems 校验期就报错
        chain = getattr(self, '_batch_chain', ()) or ()
        if batch["id"] in chain:
            self.log_error(f"批次「{batch['name']}」已在执行链中（批次互套成环），中止执行")
            return False
        items = batch["items"]
        # 启动前整批校验：任务存在 + 档案存在。存在失效项就整批拒绝（GUI 侧已先校验一次，
        # 这里防的是校验与启动之间批次被改动）；绝不拿任务当前配置蒙头跑
        problems = bm.find_batch_problems(items, self._config_folder(), batch_name=batch["name"])
        if problems:
            self.log_warning(f"批次「{batch['name']}」存在失效项，未启动：" + "；".join(problems),
                             notify=True)
            self.log_warning("请到「一键多任务」页修复或移除这些项后重新运行")
            return False
        self.log_info(f"开始执行批次「{batch['name']}」共 {len(items)} 项")
        interval = self._interval_seconds()
        ok_count = 0
        fail_names = []
        for index, item in enumerate(items, start=1):
            if not self.enabled:
                self.log_warning("收到停止指令，中止后续项")
                break
            name = item.get("task", "")
            label = f"[{index}/{len(items)}] {name}"
            if name not in TASK_MAP:
                self.log_warning(f"{label}: 不是可执行的任务，跳过")
                fail_names.append(name)
                continue
            if index > 1 and interval > 0:
                self._wait_interval(interval, f"[{index}/{len(items)}] {name}")
                if not self.enabled:
                    self.log_warning("等待间隔期间收到停止指令，中止后续项")
                    break
            ok, note = self._run_item(name, item, batch["id"])
            if ok:
                ok_count += 1
                self.log_info(f"{label} 完成")
            else:
                fail_names.append(name + (f"（{note}）" if note else ""))
                self.log_warning(f"{label} 失败，继续下一项")
        self.log_info(f"批次「{batch['name']}」执行完毕：成功 {ok_count} 项，失败 {len(fail_names)} 项"
                      + (f"：{'、'.join(fail_names)}" if fail_names else ""),
                      notify=True)
        return not fail_names

    def _interval_seconds(self):
        """任务间间隔（秒）：读取配置并夹取合法范围，非法值/未绑定配置回退 0（连续执行）。"""
        try:
            cfg = getattr(self, "config", None) or {}
            return max(0, min(3600, int(cfg.get("任务间隔") or 0)))
        except (TypeError, ValueError):
            return 0

    def _wait_interval(self, seconds, next_label):
        """任务间等待：分块 sleep 保证停止指令及时生效，倒计时写进「步骤」状态。"""
        self.log_info(f"任务间隔：等待 {seconds} 秒后开始下一项 {next_label}")
        remaining = seconds
        while remaining > 0 and self.enabled:
            step = min(5, remaining)
            self.info_set("步骤", f"任务间隔：剩余 {remaining} 秒 → {next_label}")
            self.sleep(step)
            remaining -= step

    def _run_item(self, name, item, batch_id):
        """执行单项：实例化 → 校验并应用档案 → run_safe。返回 (成功?, 失败备注)。

        档案一律经 profile_store 解析（批次项引用「一键多任务」时档案=另一套批次，
        同一套校验/应用语义）；批次型子任务带上当前执行链，供其 run() 做嵌套查重。
        """
        from src.globals import TASK_MAP
        task_cls = TASK_MAP.get(name)
        try:
            t = task_cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            profile = str(item.get("profile") or "").strip()
            if profile:
                # 防批次执行中途档案被删/改名：失效即本项失败，绝不拿任务当前配置继续
                profiles = profile_store(name, self._config_folder())
                if profile not in profiles.list():
                    self.log_warning(f"[{name}] 配置档案「{profile}」不存在，本项按失败处理")
                    return False, "档案不存在"
                applied, _skipped = profiles.apply(profile, t.config, t.default_config)
                if not applied:
                    self.log_warning(f"[{name}] 配置档案「{profile}」没有生效的键，按失败处理")
                    return False, "档案没有生效的键"
            if is_batch_profile_task(name):
                t._batch_chain = (getattr(self, '_batch_chain', ()) or ()) + (batch_id,)
            # BaseTask 默认 _enabled=False，显式置 True 以确保子任务内作息等待等循环正常运行
            t._enabled = True
            return bool(t.run_safe()), ""
        except TaskDisabledException:
            # 用户停止 / 应用退出：透传给框架处理，绝不记成「执行异常」污染失败汇总
            raise
        except Exception as e:
            self.log_error(f"[{name}] 执行异常", e)
            return False, "执行异常"

    def _config_folder(self):
        from ok.util.config import Config
        return Config.config_folder or "configs"
