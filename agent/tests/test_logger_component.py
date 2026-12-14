"""LoggerComponent：handler 挂在全局共享的 logger 上，不能随某个实例回收而被摘掉。

复现的问题：每场战斗新建 CombatTask / CombatActions 等对象，各自持有
``LoggerComponent(__name__)``；上一场的旧实例在新一场打到一半时被 GC，
旧版 ``__del__`` 会关闭并摘掉同名 logger 上的全部 handler，新战斗的日志随之全部丢失
（程序照常运行，``debug/custom_*.log`` 却一条不写）。

另一类问题：宿主（CFA/MFW）会在同一 logger 上挂自己的日志桥接，重建 handler 和
``close()`` 都只能动本组件自己挂的那些，否则宿主的日志出口会被一起摘掉。
"""

from __future__ import annotations

import gc
import io
import logging
import sys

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


def _owned(logger: logging.Logger) -> list[logging.Handler]:
    return [h for h in logger.handlers if logger_component._is_owned(h)]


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


def test_same_day_construction_reuses_handlers(log_dir):
    """同一天、同一输出流下再建实例要复用已有 handler（不重建、不重开文件）。"""
    _, names = log_dir
    names.append("test.reuse")
    first = LoggerComponent("test.reuse")
    handlers = list(first.logger.handlers)
    second = LoggerComponent("test.reuse")

    assert [id(h) for h in second.logger.handlers] == [id(h) for h in handlers]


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
    _, names = log_dir
    names.append("test.stdout")
    LoggerComponent("test.stdout")
    new_out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", new_out)
    component = LoggerComponent("test.stdout")
    component.logger.info("写到新的 stdout")

    assert "写到新的 stdout" in new_out.getvalue()
    assert len(component.logger.handlers) == 2


def test_reuses_when_stdout_is_none(log_dir, monkeypatch):
    """无控制台进程（sys.stdout is None）里复用判定同样要命中，不能每次重建。"""
    _, names = log_dir
    names.append("test.no_stdout")
    monkeypatch.setattr(sys, "stdout", None)

    first = LoggerComponent("test.no_stdout")
    handlers = list(first.logger.handlers)
    second = LoggerComponent("test.no_stdout")

    assert [id(h) for h in second.logger.handlers] == [id(h) for h in handlers]


def test_foreign_stream_handler_survives_and_does_not_block_reuse(log_dir):
    """宿主挂的 StreamHandler：既不能被摘掉，也不能把复用判定挤成每次重建。"""
    _, names = log_dir
    names.append("test.foreign")
    logger = logging.getLogger("agent.test.foreign")
    sink = io.StringIO()
    foreign = logging.StreamHandler(stream=sink)
    foreign.setLevel(logging.DEBUG)
    logger.addHandler(foreign)

    first = LoggerComponent("test.foreign")
    handlers = list(first.logger.handlers)
    second = LoggerComponent("test.foreign")

    assert foreign in logger.handlers, "宿主的 handler 被摘掉了"
    assert [id(h) for h in second.logger.handlers] == [id(h) for h in handlers]

    second.logger.info("宿主也要收到")
    assert "宿主也要收到" in sink.getvalue()


def test_foreign_handler_survives_day_rollover_rebuild(log_dir, monkeypatch):
    """跨天走重建分支时，宿主的 handler 同样不能被摘掉。"""
    _, names = log_dir
    names.append("test.foreign_rebuild")
    logger = logging.getLogger("agent.test.foreign_rebuild")
    sink = io.StringIO()
    foreign = logging.StreamHandler(stream=sink)
    foreign.setLevel(logging.DEBUG)
    logger.addHandler(foreign)

    monkeypatch.setattr(logger_component, "_today", lambda: "20261208")
    LoggerComponent("test.foreign_rebuild")
    monkeypatch.setattr(logger_component, "_today", lambda: "20261209")
    component = LoggerComponent("test.foreign_rebuild")

    assert foreign in logger.handlers, "重建时把宿主的 handler 摘掉了"
    component.logger.info("重建后宿主仍要收到")
    assert "重建后宿主仍要收到" in sink.getvalue()


def test_close_keeps_foreign_handlers_and_recovers(log_dir):
    """close() 只释放本组件的 handler；之后重建实例还能重新挂上。"""
    _, names = log_dir
    names.append("test.close.foreign")
    logger = logging.getLogger("agent.test.close.foreign")
    sink = io.StringIO()
    foreign = logging.StreamHandler(stream=sink)
    foreign.setLevel(logging.DEBUG)
    logger.addHandler(foreign)

    component = LoggerComponent("test.close.foreign")
    component.close()

    assert foreign in logger.handlers, "close() 摘掉了宿主的 handler"
    assert _owned(logger) == []

    again = LoggerComponent("test.close.foreign")
    assert len(_owned(logger)) == 2
    assert foreign in logger.handlers
    again.logger.info("重建后仍要写文件")
    for handler in logger.handlers:
        handler.flush()
    assert "重建后仍要写文件" in _read_log(log_dir[0])


def test_old_logs_cleaned_once_per_day(log_dir, monkeypatch):
    """过期清理每个目录每天只跑一次，避免每场战斗都 os.walk 一遍 debug/。"""
    path, names = log_dir
    names.append("test.clean")
    path.mkdir(parents=True, exist_ok=True)
    stale = path / "custom_20200101.log"
    stale.write_text("stale\n", encoding="utf-8")

    calls: list[str] = []
    real_walk = logger_component.os.walk

    def counting_walk(*args, **kwargs):
        calls.append(str(args[0]))
        return real_walk(*args, **kwargs)

    monkeypatch.setattr(logger_component.os, "walk", counting_walk)
    monkeypatch.setattr(logger_component, "_cleaned_days", {})

    LoggerComponent("test.clean")
    assert len(calls) == 1
    assert not stale.exists()

    LoggerComponent("test.clean")
    assert len(calls) == 1, "同一天第二次构造不应再扫目录"
