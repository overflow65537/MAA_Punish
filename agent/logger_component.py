import logging
import os
import sys
from datetime import datetime, timedelta

LOG_DIR = "debug"
RETENTION_DAYS = 3
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"

# 本组件挂上的 handler 带这个标记：重建与 close 只动带标记的，
# 宿主（CFA/MFW 的日志桥接）或别的模块挂在同一 logger 上的 handler 一律不碰。
_OWNED_ATTR = "_logger_component_owned"

# 过期日志清理每个进程每个目录每天只做一次：LoggerComponent 会在每场战斗里新建，
# 每来一个实例都 os.walk 一遍 debug/ 没有意义。
_cleaned_days: dict[str, str] = {}


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


def _stream_target():
    """日志要写的输出流。

    ``sys.stdout`` 为 None（无控制台的打包进程）时 ``logging.StreamHandler`` 会退到
    ``sys.stderr``；这里显式对齐同一个目标，复用判定才不会永远不命中。
    """
    return sys.stdout if sys.stdout is not None else sys.stderr


def _is_owned(handler: logging.Handler) -> bool:
    return getattr(handler, _OWNED_ATTR, False)


def _drop_owned_handlers(logger: logging.Logger) -> None:
    """摘掉本组件自己挂的 handler，保留同名 logger 上其它使用者的 handler。"""
    for handler in logger.handlers[:]:
        if not _is_owned(handler):
            continue
        try:
            handler.close()
        except Exception:
            pass
        logger.removeHandler(handler)


class LoggerComponent:
    """提供统一的自定义日志记录器配置与过期日志清理功能。

    handler 挂在 ``logging.getLogger(f"agent.{name}")`` 这个**全局共享**的 logger 上，
    同名模块的所有实例共用。因此：

    - 已为当天配置好就直接复用，不再每次新建实例都摘掉重挂；跨天时换成当天的文件；
    - 不在 ``__del__`` 里摘 handler：每场战斗都会新建 CombatTask / CombatActions 等
      对象，旧实例在新一场打到一半时被 GC，若在这里摘掉 handler，新战斗的日志会全部丢失。
    - **只摘自己挂的 handler**：宿主（CFA/MFW）会在同一 logger 上挂自己的日志桥接，
      重建与 :meth:`close` 都不得动它们。需要释放文件时显式调用 :meth:`close`，
      它也只释放本组件的。

    日志的去处（本项目约定）：

    - ``debug/custom_YYYYMMDD.log``：本组件的 FileHandler 全量收，DEBUG 也收；
    - stdout：本组件的 StreamHandler，控制台，以及 subprocess 模式下宿主的 agent 管道
      （宿主只转发带 ``| INFO |`` 这类标记的行，Python 日志形如
      ``2026-12-08 22:22:07,815 - INFO - ...``，因此不会进 UI）；
    - CFA/MFW 的 UI 日志面板：只有嵌入式模式会桥接，且只认**模块级** ``logger`` / ``log``
      上 INFO 及以上的记录，挂在实例上（``self.logger``）的不在桥接范围。

    所以「只留本地、不上 UI」的细节写 ``logger.debug(...)``，要给人看的写
    ``logger.info(...)``。
    """

    def __init__(self, name: str):
        self.logger = self._setup_logger(name)
        self._clear_old_logs()

    def _setup_logger(self, name: str) -> logging.Logger:
        logger = logging.getLogger(f"agent.{name}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False

        stream_target = _stream_target()
        log_file_path = os.path.abspath(
            os.path.join(LOG_DIR, f"custom_{_today()}.log")
        )
        owned = [h for h in logger.handlers if _is_owned(h)]
        file_handlers = [h for h in owned if isinstance(h, logging.FileHandler)]
        stream_handlers = [
            h
            for h in owned
            if isinstance(h, logging.StreamHandler)
            and not isinstance(h, logging.FileHandler)
        ]
        if (
            len(stream_handlers) == 1
            and stream_handlers[0].stream is stream_target
            and len(file_handlers) == 1
            and file_handlers[0].baseFilename == log_file_path
        ):
            # 已为当天、当前输出流配置好：复用，不重复挂 / 摘
            # （输出流被宿主换过、或跨天了，就走下面重建）
            return logger

        _drop_owned_handlers(logger)

        stream_handler = logging.StreamHandler(stream=stream_target)
        stream_handler.setLevel(logging.DEBUG)
        stream_handler.setFormatter(logging.Formatter(LOG_FORMAT))
        setattr(stream_handler, _OWNED_ATTR, True)
        logger.addHandler(stream_handler)

        # 日志文件只是附加产物：目录不可建、文件被其它进程占用（Windows 上很常见）、
        # 只读挂载等情况下退化成 console-only，不能让日志初始化把任务或单测打挂。
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            file_handler = logging.FileHandler(
                log_file_path, mode="a", encoding="utf-8"
            )
        except OSError as exc:
            logger.warning("无法写入日志文件，退化为仅控制台输出: %s", exc)
            return logger

        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
        setattr(file_handler, _OWNED_ATTR, True)
        logger.addHandler(file_handler)
        return logger

    def _clear_old_logs(self):
        log_dir_key = os.path.abspath(LOG_DIR)
        today = _today()
        if _cleaned_days.get(log_dir_key) == today:
            return
        _cleaned_days[log_dir_key] = today

        if not os.path.isdir(LOG_DIR):
            return

        threshold = datetime.now() - timedelta(days=RETENTION_DAYS)
        for root, _, files in os.walk(LOG_DIR):
            for file_name in files:
                if not (file_name.startswith("custom_") and file_name.endswith(".log")):
                    continue
                try:
                    timestamp_str = file_name.split("_")[1].split(".")[0]
                    file_date = datetime.strptime(timestamp_str, "%Y%m%d")
                except Exception as exc:
                    self.logger.error(f"处理文件 {file_name} 时出错: {exc}")
                    continue
                if file_date < threshold:
                    file_path = os.path.join(root, file_name)
                    try:
                        os.remove(file_path)
                    except Exception as exc:
                        self.logger.error(
                            f"删除过期日志文件失败: {file_path} - {exc}"
                        )
                    else:
                        self.logger.info(f"已删除过期日志文件: {file_path}")

    def close(self):
        """释放本组件挂的 handler，不影响同名 logger 上其它使用者的 handler。"""
        if not getattr(self, "logger", None):
            return
        _drop_owned_handlers(self.logger)
