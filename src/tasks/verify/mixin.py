"""验证任务基础混入类、循环验证基类与公共常量。"""
import os
import re
import sys
from datetime import datetime

import cv2
from ok import TaskDisabledException

from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask

VERIFY_GROUP = "验证"
SHOT_FOLDER = "verify_shots"


class VerifyMixin:
    """验证任务混入：通过 MRO 叠在正式任务类之上（VerifyX(VerifyMixin, OwnerTask)）。

    设计说明：
    - 直接混入正式任务类以复用完整方法链与配置项，保证验证执行与生产任务一致的代码路径。
    - 已知取舍：继承完整生产类（尤其是 VerifyTask 继承 ExploreRaidLoopTask）会把生产任务
      的全部配置项带到验证项配置页，造成配置页噪音；为避免重复维护一套任务逻辑，保留该继承结构。
    - __init__ 在 super().__init__() 完成正式任务初始化后覆写 name/group_name/description，
      run() 包装 verify() 负责结果统计与汇总通知，并提供截图、OCR 与到达判定辅助方法。
    """
    ICON, SECTION, TITLE, DESC = "🧪", "其它", "验证", ""
    SAFE = True      # 不消耗体力/突破券/勾玉/卡片。False → 必须有 ALERT（首次运行确认提示）
    IN_ALL = True    # 是否进「全量自检」。SAFE 之外的独立维度：纯等待类（采集器/停止响应）不进；
                     # 会改变账号状态但不动资源的步骤（如重新挂结界卡）也不进，只在你点名时跑
    ALERT = ""       # 非空 → 首次运行确认提示
    # False = 配置级/不截图的诊断项：不注入「到达后截图」配置（从不调用 snapshot() 的项
    # 带这个开关只会造成死配置噪音；直调 save_frame() 的采集器仍按需显式声明 True）
    SNAPSHOT_CONFIG = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = f"{self.ICON} {VERIFY_GROUP}-{self.SECTION}-{self.TITLE}"
        self.group_name = VERIFY_GROUP
        self.description = self.DESC
        if self.SNAPSHOT_CONFIG:
            self.default_config.update({"到达后截图": True})
            self.config_description.update({
                "到达后截图": "把验证时刻的画面存到 verify_shots/ 目录（重启不清空），方便发给维护者分析"})
        if self.ALERT:
            self.add_first_run_alert(self.ALERT)
        self._results = []

    # ---------- 结果记录 ----------
    def check(self, item, cond, detail=""):
        cond = bool(cond)
        self._results.append((item, cond))
        self.log_info(f"{'✓' if cond else '✗'} {item}" + (f"：{detail}" if detail else ""))
        return cond

    @property
    def passed(self):
        return bool(self._results) and all(ok for _, ok in self._results)

    def run(self):
        self._humanize_reset()
        self._results = []
        # 实例标记会被上一轮 close_buff_after_task 记成 False（任务实例跨轮复用），类属性的
        # True 只对首次运行生效——验证项每次运行都恢复「可以照常跑全套关加成」的起点
        if hasattr(self, '_buffs_may_be_on'):
            self._buffs_may_be_on = True
        ok = False
        try:
            ok = bool(self.verify())
        except TaskDisabledException:
            self.log_info("验证被手动停止")
            raise
        except Exception as e:
            self.log_error(f"验证异常: {type(e).__name__}: {e}")
        failed = [item for item, ok_ in self._results if not ok_]
        summary = f"【{'通过' if ok else '失败'}】{self.TITLE}：{len(self._results) - len(failed)}/{len(self._results)} 项通过"
        if failed:
            summary += "；未通过: " + "、".join(failed)
        self.log_info(summary, notify=not getattr(self, "_quiet", False))
        return ok

    def verify(self):
        raise NotImplementedError

    def _run_owner(self):
        """原样跑一遍正式任务的 run()（本次运行 AttackNumber=1、单人），不写回配置文件。
        这里的 super() 是 MRO 中排在混入类后面的那个正式任务。"""
        for k, v in (("AttackNumber", 1), ("UserStatus", "单人")):
            if k in self.config:
                dict.__setitem__(self.config, k, v)
        ret = super().run()
        self.check("正式任务 run() 正常返回", ret is not False, f"返回 {ret!r}")
        return ret

    # ---------- 截图 / 识别辅助 ----------
    @staticmethod
    def shot_folder():
        """<应用目录>/verify_shots（与框架同基准：sys.argv[0] 即 main.py 所在目录 = working）。
        不用 get_path_relative_to_exe：它在路径不存在时回退到当前工作目录，首次创建前落点不确定。"""
        base = os.path.dirname(os.path.abspath(sys.argv[0])) or os.getcwd()
        folder = os.path.join(base, SHOT_FOLDER)
        os.makedirs(folder, exist_ok=True)
        return folder

    def snapshot(self, label=""):
        """把当前画面存到 verify_shots/（配置「到达后截图」可关）。返回路径或 None。"""
        if not self.config.get("到达后截图", True):
            return None
        frame = self.next_frame()
        if frame is None:
            self.log_warning("截图失败：取不到画面")
            return None
        return self.save_frame(frame, label or self.TITLE)

    def save_frame(self, frame, label):
        stem = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{label}")
        folder = self.shot_folder()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{datetime.now():%m%d_%H%M%S}_{stem}.png")
        cv2.imencode(".png", frame)[1].tofile(path)
        self.log_info(f"📸 已保存截图: {path}")
        return path

    def report_ocr(self, limit=30):
        boxes = self.ocr(threshold=0.6) or []
        self.log_info(f"  当前画面 OCR({len(boxes)} 框): {[b.name for b in boxes][:limit]}")
        return boxes

    def arrived(self, features=(), ocr=None, box=(0, 0, 1, 0.35)):
        """判断目标页是否到达，并将命中情况写入日志。

        提供 ocr 正则时仅以文字命中为准（探索大地图底部的入口页签特征在未进入子页时也可见，
        不作为到达证据）；未提供 ocr 时退回特征模板匹配。返回是否到达（bool）。
        """
        hits = [f for f in features if self.find_one(f, threshold=0.7)]
        text = None
        if ocr:
            text = self.wait_ocr(match=re.compile(ocr), box=self.box_of_screen(*box), time_out=3,
                                 raise_if_not_found=False)
        self.log_info(f"  到达判据: 特征命中 {hits or '无'}；文字「{ocr or '-'}」→ "
                     f"{[b.name for b in text] if text else '无'}")
        return bool(text) if ocr else bool(hits)

    def back_home_checked(self, why="收尾"):
        if not self._home_visible():
            self.Back_Home()
        return self.check(f"{why}回到主页", self._home_visible())


class VerifyTask(VerifyMixin, ExploreRaidLoopTask):
    """循环任务相关验证基类：混入 ExploreRaidLoopTask，复用探索与突破两侧的全部方法及配置。"""
    ICON, SECTION, TITLE = "🔁", "循环片段", "循环任务"
    # 覆盖父类类属性：验证项每次运行均需完整执行关加成流程，不受「已确认关过」守卫跳过
    _buffs_may_be_on = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Loop Minutes": 10})   # 验证默认 10 分钟（循环任务默认 60）

    # ---------- 加成读态（验证专用，不改任何开关）----------
    def _read_buffs(self):
        """在探索大地图上打开加成面板读各加成开关状态后关面板。
        返回 {加成名: True/False/None/('row_not_found')}；面板打不开 → None。"""
        selected = self.config.get("Buff Enable", [])
        rows = self._open_buff_panel(selected)
        if rows is None:
            return None
        states = {}
        for name in selected:
            match = next((r for r in rows if name in r.name), None)
            states[name] = self._buff_state(match)[0] if match is not None else "row_not_found"
        if rows:
            self.snapshot("加成面板")
            self.click_relative(0.32, 0.07)  # 只关面板，不动任何开关
            self.sleep(1)
        return states

    def _check_buffs(self, label, expected):
        """从主页进探索大地图核对所有已配置加成是否处于 expected 状态，然后回主页。"""
        if not self.click_explore_entrance(time_out=6):
            return self.check(f"{label}：进入探索大地图", False)
        states = self._read_buffs()
        ok = states is not None and bool(states) and all(v is expected for v in states.values())
        self.check(f"{label}：全部加成{'已开启' if expected else '已关闭'}", ok, str(states))
        self.Back_Home()
        return ok

    def _need_buffs(self):
        selected = self.config.get("Buff Enable", [])
        self.check("已配置至少一个加成", bool(selected),
                   "" if selected else "请先在本任务配置里勾选要验证的加成")
        return bool(selected)
