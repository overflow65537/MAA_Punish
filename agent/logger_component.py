import logging
import os
import sys
from datetime import datetime, timedelta

LOG_DIR = "debug"
RETENTION_DAYS = 3
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


class LoggerComponent:
    """提供统一的自定义日志记录器配置与过期日志清理功能。

    handler 挂在 ``logging.getLogger(f"agent.{name}")`` 这个**全局共享**的 logger 上，
    同名模块的所有实例共用。因此：

    - 已为当天配置好就直接复用，不再每次新建实例都摘掉重挂；跨天时换成当天的文件；
    - 不在 ``__del__`` 里摘 handler：每场战斗都会新建 CombatTask / CombatActions 等
      对象，旧实例在新一场打到一半时被 GC，若在这里摘掉 handler，新战斗的日志会全部丢失。
      需要释放文件时显式调用 :meth:`close`。
    """

    def __init__(self, name: str):
        self.logger = self._setup_logger(name)
        self._clear_old_logs()

    def _setup_logger(self, name: str) -> logging.Logger:
        logger = logging.getLogger(f"agent.{name}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False

        log_file_path = os.path.abspath(
            os.path.join(LOG_DIR, f"custom_{_today()}.log")
        )
        file_handlers = [
            h for h in logger.handlers if isinstance(h, logging.FileHandler)
        ]
        stream_handlers = [
            h
            for h in logger.handlers
            if isinstance(h, logging.StreamHandler)
            and not isinstance(h, logging.FileHandler)
        ]
        if (
            len(stream_handlers) == 1
            and stream_handlers[0].stream is sys.stdout
            and len(file_handlers) == 1
            and file_handlers[0].baseFilename == log_file_path
        ):
            # 已为当天、当前 stdout 配置好：复用，不重复挂 / 摘
            # （stdout 被宿主替换过、或跨天了，就走下面重建）
            return logger

        for handler in logger.handlers[:]:
            try:
                handler.close()
            except Exception:
                pass
            logger.removeHandler(handler)

        stream_handler = logging.StreamHandler(stream=sys.stdout)
        stream_handler.setLevel(logging.DEBUG)
        stream_handler.setFormatter(logging.Formatter(LOG_FORMAT))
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
        logger.addHandler(file_handler)
        return logger

    def _clear_old_logs(self):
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
        if not getattr(self, "logger", None):
            return
        for handler in self.logger.handlers[:]:
            try:
                handler.close()
            except Exception:
                pass
            finally:
                self.logger.removeHandler(handler)
