"""截图、OCR、通知与停止响应验证。"""
import os
import time

import cv2
from ok import BaseTask

from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.verify.mixin import VerifyMixin


class VerifyCaptureLink(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🖥", "诊断", "截图链路（取帧耗时/尺寸/是否为空）"
    DESC = "连续截取 10 帧，检查画面尺寸、宽高比和平均取帧耗时。"
    SNAPSHOT_CONFIG = False   # 自身就是截图链路测试，不需要「到达后截图」配置

    def verify(self):
        times, none, last = [], 0, None
        for _ in range(10):
            t0 = time.perf_counter()
            last = self.next_frame()
            times.append(time.perf_counter() - t0)
            none += last is None
        shape = tuple(last.shape[:2]) if last is not None else None
        self.log_info(f"  截图链路: 10 帧，平均 {sum(times) / 10 * 1000:.0f}ms/帧，None {none} 次，尺寸(高,宽) {shape}")
        self.check("每一帧都取到了", none == 0, f"{none}/10 帧为 None（窗口被遮挡/最小化？）")
        self.check("画面是 16:9", shape is not None and abs(shape[1] / shape[0] - 16 / 9) < 0.02, str(shape))
        return self.passed


class VerifyOcr(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🔍", "诊断", "OCR 引擎自检（当前画面）"
    DESC = "对同一张截图识别 5 次，报告文字、平均置信度和耗时。建议停在有文字的页面。"
    SNAPSHOT_CONFIG = False   # 纯识别诊断，不落截图

    def verify(self):
        frame = self.next_frame()
        if frame is None:
            return self.check("取得当前游戏画面", False)
        times, boxes = [], []
        for _ in range(5):
            t0 = time.perf_counter()
            boxes = BaseTask.ocr(self, frame=frame, threshold=0.5) or []
            times.append(time.perf_counter() - t0)
        conf = sum(b.confidence for b in boxes) / len(boxes) if boxes else 0.0
        self.log_info(f"  OCR: {len(boxes)} 框，平均置信度 {conf:.3f}，单次耗时 {sum(times) / len(times):.2f}s")
        self.log_info(f"  识别文本: {[b.name for b in boxes][:40]}")
        self.check("OCR 引擎能识别出文字", len(boxes) > 0, "一个字都没识别到（纯场景画面？或引擎异常）")
        return self.passed


class VerifyNotify(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🔔", "诊断", "通知链路（桌面通知）"
    DESC = "发一条带桌面通知的日志。看到弹窗即链路正常；在通知设置里配了 PushPlus/Bark 的话手机也应收到。"
    SNAPSHOT_CONFIG = False   # 纯发通知，不落截图

    def verify(self):
        self.log_info("🔔 通知链路测试：看到这条桌面通知即正常（配置了 PushPlus/Bark 则手机也应收到）", notify=True)
        self.check("已发送通知（请目视确认）", True)
        return self.passed


class VerifyStop(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "🛑", "诊断", "停止响应（运行后请按停止）"
    DESC = "请在 30 秒内点击「停止」，然后在日志中查看「验证被手动停止」。"
    IN_ALL = False    # 没人按停止就必然判失败，不进全量自检
    SNAPSHOT_CONFIG = False   # 纯倒计时，不落截图

    def verify(self):
        self.log_info("请在 30 秒内点击停止按钮", notify=True)
        for left in range(30, 0, -5):
            self.log_info(f"剩余 {left} 秒…")
            self.sleep(5)
        self.check("30 秒内被停止", False, "没有收到停止指令（如果你点了停止却看到这条，说明停止没传达到任务）")
        return False


class VerifyCapture(VerifyMixin, BaseOmjTask):
    ICON, SECTION, TITLE = "📸", "采集", "连续变化采集器（手动操作时自动存图）"
    DESC = "运行后手动操作游戏。画面变化超过设定阈值时，截图保存到 verify_shots/，识别到的文字写入日志。"
    IN_ALL = False    # 纯等待，不进全量自检
    SNAPSHOT_CONFIG = False   # 自身就是采集器（直调 save_frame），不需要「到达后截图」配置

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"采集秒数": 60, "变化灵敏度": 3})
        self.config_type.update({"采集秒数": {"min": 5, "max": 3600},
                                 "变化灵敏度": {"min": 0, "max": 255}})
        self.config_description.update({"采集秒数": "采集多长时间", "变化灵敏度": "画面平均变化超过多少（0~255）算一帧新的，越小越灵敏"})

    def verify(self):
        secs = max(5, int(self.config.get("采集秒数", "60") or 60))
        thr = max(0.5, float(self.config.get("变化灵敏度", "3") or 3))
        folder = self.shot_folder()
        self.log_info(f"开始采集 {secs} 秒：请现在手动切到想截图的画面 → {folder}", notify=True)
        last, saved, end = None, 0, time.monotonic() + secs
        while time.monotonic() < end:
            frame = self.next_frame()
            if frame is None:
                self.sleep(0.5)
                continue
            small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90)).astype("float32")
            if last is not None and float(cv2.absdiff(small, last).mean()) <= thr:
                self.sleep(0.5)
                continue
            path = self.save_frame(frame, f"{saved + 1:02d}")
            last, saved = small, saved + 1
            boxes = BaseTask.ocr(self, frame=frame, threshold=0.6)
            self.log_info(f"第 {saved} 张 {os.path.basename(path)}，文字：{[b.name for b in boxes[:12]]}")
            self.sleep(0.5)
        self.check("至少保存了 1 张", saved >= 1, f"共 {saved} 张 → {folder}")
        return self.passed
