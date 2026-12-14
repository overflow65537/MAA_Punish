"""统一日志出口：走项目的 ``LoggerComponent``，才能写进 ``debug/custom_YYYYMMDD.log``。

背景：项目里只有 ``LoggerComponent`` 会给 logger 挂文件 + stdout 两个 handler，
直接 ``logging.getLogger(__name__)`` 拿到的 logger 没有任何 handler，日志会被丢掉。

两个细节：

1. 按名字缓存 ``LoggerComponent`` 实例，避免每次取 logger 都新建实例、重复清理过期日志。
   （早先 ``__del__`` 会摘掉共享 logger 上的 handler，实例被 GC 后日志就哑了；
   现在 handler 由 ``LoggerComponent`` 按 logger 复用、不随实例回收摘除。）
2. 单测里（pytest 会设置 ``PYTEST_CURRENT_TEST``）直接返回普通 logger，
   避免测试往 ``debug/`` 里写文件、也避免 MAA 正开着时文件被占用。
"""

from __future__ import annotations

import logging
import os
from typing import Any

from logger_component import LoggerComponent

_components: dict[str, Any] = {}


def get_logger(name: str) -> logging.Logger:
    """取一个会写进 ``debug/custom_*.log`` 的 logger。"""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return logging.getLogger(name)
    component = _components.get(name)
    if component is None:
        try:
            component = LoggerComponent(name)
        except OSError as exc:  # 日志文件被占用 / 无写权限
            logging.getLogger(name).warning("初始化文件日志失败: %s", exc)
            return logging.getLogger(name)
        _components[name] = component
    return component.logger
