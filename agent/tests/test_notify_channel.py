"""Tests for action.combat.core.notify：播报只走 focus 通道。"""

from __future__ import annotations

import logging

from action.combat.core.notify import NOTIFY_NODE, notify

from test_support.fakes import FakeContext

MESSAGE = "没有读到战前编队，本场按通用作战运行（专属战斗逻辑不生效）"


def test_notify_pushes_focus_message():
    context = FakeContext()

    notify(context, MESSAGE)

    assert context.tasks == [NOTIFY_NODE]
    patch = context.pipeline_overrides[-1]
    assert patch[NOTIFY_NODE]["focus"]["Node.Recognition.Succeeded"] == MESSAGE


def test_notify_does_not_log_the_message(caplog):
    """宿主会把 agent 的 INFO 日志也画进日志面板，这里再记一遍就是两张一样的卡。"""

    context = FakeContext()

    with caplog.at_level(logging.DEBUG):
        notify(context, MESSAGE)

    assert not [r for r in caplog.records if r.getMessage() == MESSAGE]


def test_notify_failure_only_logs(caplog):
    """播报失败不该打断战斗：吞掉异常，只留一条日志。"""

    class Boom(FakeContext):
        def override_pipeline(self, patch):
            raise RuntimeError("boom")

    with caplog.at_level(logging.DEBUG):
        notify(Boom(), MESSAGE)

    assert any("播报失败" in r.getMessage() for r in caplog.records)
