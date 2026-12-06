"""按日状态文件 Mixin（DailyStateMixin）：任务把「今天进行到哪」落盘，崩溃/停止重启后续算。

记录存 <配置目录>/<文件名> 的 JSON，隔日自动失效（0 点换日，游戏日口径同 DailyCapMixin._game_day）。
多开隔离靠配置目录按实例分（configs / configs/instance_N，多开助手一实例一进程）；调用方
自己的戳（如存档结构版本）以 stamp 字段带上，读盘时逐一相符才算有效存档。
"""
import json
import os
import tempfile

from ok.util.file import ensure_dir_for_file, read_json_file


class DailyStateMixin:
    """按日状态文件能力（定位/读/写）。

    纯机制 Mixin（不声明配置）：寮突破当日失败名单、狭间暗域个人账本共用。
    读盘宽容——文件缺失/损坏/隔日/戳不符一律视同没有存档（从空状态起步，不抛）；
    写盘原子——先写临时文件再替换，崩溃/断电不留半截文件。
    """

    @staticmethod
    def day_state_path(name):
        """<配置目录>/name（延迟读取 Config.config_folder：多开子目录在实例启动后才定）。"""
        from ok.util.config import Config
        return os.path.join(Config.config_folder, name)

    @staticmethod
    def load_day_state(path, day, **stamp):
        """读当日状态：存档的 day 等于 day 且 stamp 各字段逐一相符才返回其 dict，否则 None。"""
        try:
            data = read_json_file(path)        # 缺失/JSON 损坏 → None
        except Exception:
            return None                        # 读不了的文件（被占用/非文本）同按缺失处理
        if (isinstance(data, dict) and data.get('day') == day
                and all(data.get(k) == v for k, v in stamp.items())):
            return data
        return None

    @staticmethod
    def save_day_state(path, data, day, **stamp):
        """当日状态原子落盘，盖上 day 与 stamp；异常交调用方记告警。

        与 scheduler_model/batch_model 同一质量线：mkstemp 唯一临时名（并发写不互踩）
        + 失败清掉半截临时文件。"""
        data = dict(data, day=day, **stamp)
        ensure_dir_for_file(path)
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + '.', suffix='.tmp',
                                   dir=os.path.dirname(path) or '.')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, path)              # 原子替换：读方只见旧文件或新文件
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
