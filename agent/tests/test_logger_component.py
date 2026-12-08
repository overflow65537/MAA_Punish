"""LoggerComponent：handler 挂在全局共享的 logger 上，不能随某个实例回收而被摘掉。

复现的问题：每场战斗新建 CombatTask / CombatActions 等对象，各自持有
``LoggerComponent(__name__)``；上一场的旧实例在新一场打到一半时被 GC，
旧版 ``__del__`` 会关闭并摘掉同名 logger 上的全部 handler，新战斗的日志随之全部丢失
（程序照常运行，``debug/custom_*.log`` 却一条不写）。
"""

from __future__ import annotations

import gc
import logging

import pytest

import logger_component
from logger_component import LoggerComponent


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    """在临时目录里跑（LOG_DIR 是相对路径 debug），结束时关掉本测试挂上的 handler。"""
    monkeypatch.chdir(tmp_path)
    names: list[str] = []
    yield tmp_path / "debug", names
    for name in names:
        logger = logging.getLogger(f"agent.{name}")
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def _read_log(log_dir) -> str:
    files = sorted(log_dir.glob("custom_*.log"))
    return "".join(f.read_text(encoding="utf-8") for f in files)


def _file_handlers(logger: logging.Logger) -> list[logging.FileHandler]:
    return [h for h in logger.handlers if isinstance(h, logging.FileHandler)]


def test_old_instance_gc_does_not_silence_logger(log_dir):
    path, names = log_dir
    names.append("test.gc")
    old = LoggerComponent("test.gc")
    new = LoggerComponent("test.gc")
    del old
    gc.collect()

    new.logger.info("回收旧实例后仍应写入")
    for handler in new.logger.handlers:
        handler.flush()

    assert _file_handlers(new.logger), "旧实例被回收后 handler 被摘掉了"
    assert "回收旧实例后仍应写入" in _read_log(path)


def test_repeated_construction_does_not_stack_handlers(log_dir):
    _, names = log_dir
    names.append("test.stack")
    components = [LoggerComponent("test.stack") for _ in range(5)]
    logger = components[-1].logger

    assert len(logger.handlers) == 2  # stdout + 文件
    assert len(_file_handlers(logger)) == 1


def test_file_handler_switches_to_new_day(log_dir, monkeypatch):
    path, names = log_dir
    names.append("test.rollover")
    monkeypatch.setattr(logger_component, "_today", lambda: "20261208")
    first = LoggerComponent("test.rollover")
    monkeypatch.setattr(logger_component, "_today", lambda: "20261209")
    second = LoggerComponent("test.rollover")

    handlers = _file_handlers(second.logger)
    assert len(handlers) == 1
    assert handlers[0].baseFilename.endswith("custom_20261209.log")
    assert first.logger is second.logger


def test_explicit_close_removes_handlers(log_dir):
    _, names = log_dir
    names.append("test.close")
    component = LoggerComponent("test.close")
    component.close()

    assert component.logger.handlers == []


def test_rebuilds_when_stdout_replaced(log_dir, monkeypatch):
    """宿主中途替换 sys.stdout（如重定向到界面日志面板）后，新实例应挂到新的 stdout 上。"""
    import io
    import sys

    _, names = log_dir
    names.append("test.stdout")
    LoggerComponent("test.stdout")
    new_out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", new_out)
    component = LoggerComponent("test.stdout")
    component.logger.info("写到新的 stdout")

    assert "写到新的 stdout" in new_out.getvalue()
    assert len(component.logger.handlers) == 2
