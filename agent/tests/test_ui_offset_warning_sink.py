"""UI 偏移警告 sink：按任务流检查主界面、同图二次识别、命中提示与本次任务流锁。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from maa.event_sink import NotificationType
from sink import ui_offset_warning as mod
from sink.ui_offset_warning import (
    FOCUS_MESSAGE,
    FOCUS_NODE,
    MAIN_BATTLE_NODE,
    OFFSET_WARNING_NODE,
    UiOffsetWarningContextSink,
    UiOffsetWarningState,
    UiOffsetWarningTaskerSink,
)
from test_support.fakes import FakeContext, FakeTasker, make_hit, make_miss


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(mod.time, "monotonic", lambda: now[0])
    return now


def _tasker_sink(state: UiOffsetWarningState) -> UiOffsetWarningTaskerSink:
    return UiOffsetWarningTaskerSink(state)


def _context_sink(state: UiOffsetWarningState) -> UiOffsetWarningContextSink:
    return UiOffsetWarningContextSink(state)


def _started(
    sink: UiOffsetWarningTaskerSink,
    task_id: int,
    entry: str = "进入游戏",
) -> None:
    sink.on_tasker_task(
        FakeTasker(),
        NotificationType.Starting,
        SimpleNamespace(task_id=task_id, entry=entry),
    )


def _ended(
    sink: UiOffsetWarningTaskerSink,
    noti_type: NotificationType = NotificationType.Succeeded,
) -> None:
    sink.on_tasker_task(
        FakeTasker(),
        noti_type,
        SimpleNamespace(task_id=0, entry=""),
    )


def _node_started(
    sink: UiOffsetWarningContextSink,
    context: FakeContext,
    task_id: int,
) -> None:
    sink.on_node_pipeline_node(
        context,
        NotificationType.Starting,
        SimpleNamespace(task_id=task_id, name="入口"),
    )


def _run_check(
    state: UiOffsetWarningState,
    context: FakeContext,
    task_id: int,
) -> None:
    _started(_tasker_sink(state), task_id)
    _node_started(_context_sink(state), context, task_id)


def _entries(context: FakeContext) -> list[str]:
    return [call["entry"] for call in context.recognition_calls]


def test_main_miss_retries_on_next_task_in_same_flow(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_miss(),
            OFFSET_WARNING_NODE: make_hit(),
        }
    )

    tasker_sink = _tasker_sink(state)
    context_sink = _context_sink(state)
    _started(tasker_sink, 1)
    _node_started(context_sink, context, 1)
    assert _entries(context) == [MAIN_BATTLE_NODE]

    _ended(tasker_sink)
    _started(tasker_sink, 2)
    _node_started(context_sink, context, 2)
    assert _entries(context) == [MAIN_BATTLE_NODE, MAIN_BATTLE_NODE]


def test_warning_hit_focuses_with_same_image_and_locks_flow(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_hit(),
            OFFSET_WARNING_NODE: make_hit(),
        }
    )

    tasker_sink = _tasker_sink(state)
    context_sink = _context_sink(state)
    _started(tasker_sink, 1)
    _node_started(context_sink, context, 1)

    assert _entries(context) == [MAIN_BATTLE_NODE, OFFSET_WARNING_NODE, FOCUS_NODE]
    images = [call["image"] for call in context.recognition_calls]
    assert images[0] is images[1] is images[2]
    assert any(
        patch.get(FOCUS_NODE, {}).get("focus", {}).get("Node.Recognition.Succeeded")
        == FOCUS_MESSAGE
        for patch in context.pipeline_overrides
    )

    _ended(tasker_sink)
    _started(tasker_sink, 2)
    _node_started(context_sink, context, 2)
    assert _entries(context) == [MAIN_BATTLE_NODE, OFFSET_WARNING_NODE, FOCUS_NODE]


def test_warning_miss_does_nothing_but_locks_flow(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_hit(),
            OFFSET_WARNING_NODE: make_miss(),
        }
    )

    tasker_sink = _tasker_sink(state)
    context_sink = _context_sink(state)
    _started(tasker_sink, 1)
    _node_started(context_sink, context, 1)

    assert _entries(context) == [MAIN_BATTLE_NODE, OFFSET_WARNING_NODE]
    assert context.pipeline_overrides == []
    assert (
        context.recognition_calls[0]["image"] is context.recognition_calls[1]["image"]
    )

    _ended(tasker_sink)
    _started(tasker_sink, 2)
    _node_started(context_sink, context, 2)
    assert _entries(context) == [MAIN_BATTLE_NODE, OFFSET_WARNING_NODE]


def test_new_flow_after_idle_resets_lock(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_hit(),
            OFFSET_WARNING_NODE: make_miss(),
        }
    )
    tasker_sink = _tasker_sink(state)
    context_sink = _context_sink(state)
    _started(tasker_sink, 1)
    _node_started(context_sink, context, 1)
    _ended(tasker_sink)

    clock[0] += mod.IDLE_RESET_SECONDS + 0.1
    _started(tasker_sink, 2)
    _node_started(context_sink, context, 2)

    assert _entries(context) == [
        MAIN_BATTLE_NODE,
        OFFSET_WARNING_NODE,
        MAIN_BATTLE_NODE,
        OFFSET_WARNING_NODE,
    ]


def test_post_stop_resets_lock(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_hit(),
            OFFSET_WARNING_NODE: make_miss(),
        }
    )
    tasker_sink = _tasker_sink(state)
    context_sink = _context_sink(state)
    _started(tasker_sink, 1)
    _node_started(context_sink, context, 1)
    _ended(tasker_sink)

    _started(tasker_sink, 0, entry=mod.POST_STOP_ENTRY)
    clock[0] += 0.01
    _started(tasker_sink, 2)
    _node_started(context_sink, context, 2)

    assert _entries(context)[-2:] == [MAIN_BATTLE_NODE, OFFSET_WARNING_NODE]


def test_disabled_for_other_client(clock):
    state = UiOffsetWarningState(client_name="MXU")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_hit(),
            OFFSET_WARNING_NODE: make_hit(),
        }
    )
    _run_check(state, context, 1)

    assert context.recognition_calls == []


def test_context_event_must_match_pending_task(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    context = FakeContext(
        recognition_map={
            MAIN_BATTLE_NODE: make_hit(),
            OFFSET_WARNING_NODE: make_hit(),
        }
    )
    tasker_sink = _tasker_sink(state)
    context_sink = _context_sink(state)
    _started(tasker_sink, 1)

    _node_started(context_sink, context, 2)
    assert context.recognition_calls == []

    _node_started(context_sink, context, 1)
    assert _entries(context) == [MAIN_BATTLE_NODE, OFFSET_WARNING_NODE, FOCUS_NODE]


def test_context_filter_skips_unrelated_events(clock):
    state = UiOffsetWarningState(client_name="MaaFwApp")
    tasker_sink = _tasker_sink(state)
    _started(tasker_sink, 1)

    assert state.needs_context_check("Node.PipelineNode.Starting", 1)
    assert not state.needs_context_check("Node.PipelineNode.Starting", 2)
    assert not state.needs_context_check("Node.Recognition.Starting", 1)
