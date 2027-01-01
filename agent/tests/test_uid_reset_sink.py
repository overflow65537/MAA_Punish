"""UID 模块复位 sink：按任务流边界复位，正常跑完队列不依赖 PostStop。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from action.basics.Notice import BLACK_CARD_GATE
from action.basics.uid_module import UID_DATA_NODE, UID_GATE_NODE
from maa.event_sink import NotificationType
from sink import uid_module_reset
from sink.uid_module_reset import IDLE_RESET_SECONDS, UidModuleReset
from test_support.fakes import FakeTasker


def _detail(entry: str):
    return SimpleNamespace(entry=entry)


def _started(sink: UidModuleReset, tasker: FakeTasker, entry: str) -> None:
    sink.on_tasker_task(tasker, NotificationType.Starting, _detail(entry))


def _ended(
    sink: UidModuleReset,
    tasker: FakeTasker,
    noti_type: NotificationType = NotificationType.Succeeded,
) -> None:
    sink.on_tasker_task(tasker, noti_type, _detail(""))


def _reset_overrides(tasker: FakeTasker) -> int:
    """两种跨任务数据遵循同一轮次边界。"""
    overrides = tasker.resource.overrides
    count = sum(UID_GATE_NODE in patch for patch in overrides)
    assert sum(BLACK_CARD_GATE in patch for patch in overrides) == count
    return count


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(uid_module_reset.time, "monotonic", lambda: now[0])
    return now


def test_first_task_resets_stale_gate(clock):
    tasker = FakeTasker()
    tasker.resource.node_data[BLACK_CARD_GATE] = {
        "enabled": False,
        "attach": {"start_black_card": 1200},
    }
    tasker.resource.node_data[UID_GATE_NODE] = {"enabled": False}
    tasker.resource.node_data[UID_DATA_NODE] = {
        "attach": {"cache_prefix": "u_old", "level": 95, "rank": "GRAYRAVEN"}
    }
    sink = UidModuleReset()

    _started(sink, tasker, "纷争战区")

    gate = tasker.resource.node_data[BLACK_CARD_GATE]
    assert gate["enabled"] is True
    assert gate["attach"]["start_black_card"] is None
    assert tasker.resource.node_data[UID_GATE_NODE]["enabled"] is True
    assert tasker.resource.node_data[UID_DATA_NODE]["attach"]["cache_prefix"] == ""


def test_tasks_in_same_flow_do_not_reset(clock):
    tasker = FakeTasker()
    sink = UidModuleReset()
    _started(sink, tasker, "纷争战区")
    first = _reset_overrides(tasker)
    assert first == 1

    _ended(sink, tasker)
    clock[0] += 0.05
    _started(sink, tasker, "历战映射")

    assert _reset_overrides(tasker) == first


def test_idle_gap_starts_new_flow(clock):
    tasker = FakeTasker()
    sink = UidModuleReset()
    _started(sink, tasker, "纷争战区")
    _ended(sink, tasker)

    clock[0] += IDLE_RESET_SECONDS + 0.1
    _started(sink, tasker, "幻痛囚笼")

    assert _reset_overrides(tasker) == 2


def test_gap_resets_regardless_of_next_entry(clock):
    tasker = FakeTasker()
    sink = UidModuleReset()
    _started(sink, tasker, "纷争战区")
    _ended(sink, tasker)

    clock[0] += IDLE_RESET_SECONDS + 0.1
    _started(sink, tasker, "启动")

    assert _reset_overrides(tasker) == 2


def test_启动_entry_is_not_a_flow_boundary_by_itself(clock):
    tasker = FakeTasker()
    sink = UidModuleReset()
    _started(sink, tasker, "纷争战区")
    _ended(sink, tasker)

    clock[0] += 0.02
    _started(sink, tasker, "启动")

    assert _reset_overrides(tasker) == 1


def test_post_stop_resets_even_without_gap(clock):
    tasker = FakeTasker()
    sink = UidModuleReset()
    _started(sink, tasker, "纷争战区")
    _ended(sink, tasker)

    clock[0] += 0.01
    _started(sink, tasker, "MaaTaskerPostStop")

    assert _reset_overrides(tasker) == 2


def test_failed_task_also_counts_as_task_end(clock):
    tasker = FakeTasker()
    sink = UidModuleReset()
    _started(sink, tasker, "纷争战区")
    _ended(sink, tasker, NotificationType.Failed)

    clock[0] += IDLE_RESET_SECONDS + 0.1
    _started(sink, tasker, "纷争战区")

    assert _reset_overrides(tasker) == 2
