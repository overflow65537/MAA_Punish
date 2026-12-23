"""Tests for ActionUntilHit：动作执行 + 节点轮询 + 超时重试。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import action.basics.ActionUntilHit as action_module
import pytest
from action.basics.ActionUntilHit import (
    ACTION_NAME,
    ActionUntilHit,
    ParamError,
    parse_params,
)
from maa.define import Rect
from maa.pipeline import JActionType, JClick, JLongPress
from test_support.fakes import FakeActionDetail, FakeContext, make_hit, make_miss


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class RecordingContext(FakeContext):
    def __init__(self, action_results: list[FakeActionDetail | None] | None = None) -> None:
        super().__init__()
        self.direct_action_calls: list[dict] = []
        self._action_results = list(action_results or [])

    def run_action_direct(
        self,
        action_type,
        action_param,
        box=(0, 0, 0, 0),
        reco_detail="",
    ):
        self.direct_action_calls.append(
            {
                "action_type": action_type,
                "action_param": action_param,
                "box": box,
                "reco_detail": reco_detail,
            }
        )
        if self._action_results:
            return self._action_results.pop(0)
        return FakeActionDetail(success=True)


def make_argv(param, box=(100, 200, 50, 40)):
    raw = param if isinstance(param, str) else json.dumps(param, ensure_ascii=False)
    return SimpleNamespace(
        node_name="执行动作并验证",
        custom_action_name=ACTION_NAME,
        custom_action_param=raw,
        box=box,
    )


def run_action(context, param, box=(100, 200, 50, 40)):
    return ActionUntilHit().run(context, make_argv(param, box=box))


def base_param(**overrides):
    param = {
        "action": "Click",
        "node": "确认进入采购页面",
        "timeout": 0,
        "max_retries": 2,
        "interval": 0.2,
    }
    param.update(overrides)
    return param


def test_defaults_are_reasonable():
    spec = parse_params({"action": "Click", "node": "验证节点"})

    assert spec.action == "Click"
    assert spec.node == "验证节点"
    assert spec.timeout_ms == 3000
    assert spec.max_retries == 2
    assert spec.interval == 0.2
    assert spec.action_param == {}


def test_click_target_until_node_hits(monkeypatch):
    ctx = RecordingContext()
    ctx.result_seq["确认进入采购页面"] = [make_miss(), make_hit()]
    clock = FakeTime()
    monkeypatch.setattr(action_module.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(action_module.time, "sleep", clock.sleep)

    result = run_action(
        ctx,
        base_param(timeout=1000, interval=0.25),
        box=Rect(100, 200, 50, 40),
    )

    assert result.success is True
    assert len(ctx.direct_action_calls) == 1
    call = ctx.direct_action_calls[0]
    assert call["action_type"] == JActionType.Click
    assert call["action_param"] == JClick()
    assert call["box"] == Rect(100, 200, 50, 40)
    assert [c["entry"] for c in ctx.recognition_calls] == [
        "确认进入采购页面",
        "确认进入采购页面",
    ]
    assert clock.sleeps == [0.25]


def test_timeout_then_retry_same_action_on_same_target(monkeypatch):
    ctx = RecordingContext()
    ctx.result_seq["确认进入采购页面"] = [make_miss() for _ in range(5)] + [make_hit()]
    clock = FakeTime()
    monkeypatch.setattr(action_module.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(action_module.time, "sleep", clock.sleep)

    box = [100, 200, 50, 40]
    result = run_action(
        ctx,
        base_param(timeout=1000, interval=0.25, max_retries=1),
        box=box,
    )

    assert result.success is True
    assert [call["action_type"] for call in ctx.direct_action_calls] == [
        JActionType.Click,
        JActionType.Click,
    ]
    assert [call["box"] for call in ctx.direct_action_calls] == [box, box]
    assert len(ctx.recognition_calls) == 6
    assert clock.sleeps == [0.25, 0.25, 0.25, 0.25]


def test_exhausted_retries_fail():
    ctx = RecordingContext()
    ctx.result_seq["确认进入采购页面"] = [make_miss()] * 3

    result = run_action(ctx, base_param(max_retries=2))

    assert result.success is False
    assert len(ctx.direct_action_calls) == 3
    assert len(ctx.recognition_calls) == 3


def test_zero_retries_runs_once():
    ctx = RecordingContext()
    ctx.result_seq["确认进入采购页面"] = [make_miss()]

    result = run_action(ctx, base_param(max_retries=0))

    assert result.success is False
    assert len(ctx.direct_action_calls) == 1
    assert len(ctx.recognition_calls) == 1


def test_action_failure_stops_immediately():
    ctx = RecordingContext(action_results=[FakeActionDetail(success=False)])
    ctx.result_seq["确认进入采购页面"] = [make_hit()]

    result = run_action(ctx, base_param())

    assert result.success is False
    assert len(ctx.direct_action_calls) == 1
    assert ctx.recognition_calls == []


def test_missing_action_detail_fails():
    ctx = RecordingContext(action_results=[None])

    result = run_action(ctx, base_param())

    assert result.success is False
    assert len(ctx.direct_action_calls) == 1
    assert ctx.recognition_calls == []


def test_stopping_aborts_before_action():
    ctx = RecordingContext()
    ctx.tasker.stopping = True

    result = run_action(ctx, base_param())

    assert result.success is False
    assert ctx.direct_action_calls == []
    assert ctx.recognition_calls == []


def test_action_param_is_forwarded_as_framework_dataclass():
    ctx = RecordingContext()
    ctx.result_seq["确认进入采购页面"] = [make_miss()]

    result = run_action(
        ctx,
        base_param(
            action="LongPress",
            max_retries=0,
            action_param={"duration": 650, "target_offset": [1, 2, 3, 4]},
        ),
    )

    assert result.success is False
    assert len(ctx.direct_action_calls) == 1
    call = ctx.direct_action_calls[0]
    assert call["action_type"] == JActionType.LongPress
    assert call["action_param"] == JLongPress(
        duration=650, target_offset=[1, 2, 3, 4]
    )


def test_parse_params_rejects_bad_json():
    with pytest.raises(ParamError):
        parse_params("not-json")
    with pytest.raises(ParamError):
        parse_params("[]")
    with pytest.raises(ParamError):
        parse_params([])


@pytest.mark.parametrize(
    "param",
    [
        {},
        {"action": "Click"},
        {"node": "N"},
        {"action": "", "node": "N"},
        {"action": "NotAnAction", "node": "N"},
        {"action": "Click", "node": ""},
        {"action": "Click", "node": "N", "timeout": -0.1},
        {"action": "Click", "node": "N", "timeout": True},
        {"action": "Click", "node": "N", "timeout": "3"},
        {"action": "Click", "node": "N", "timeout": float("nan")},
        {"action": "Click", "node": "N", "interval": 0},
        {"action": "Click", "node": "N", "interval": -0.1},
        {"action": "Click", "node": "N", "max_retries": -1},
        {"action": "Click", "node": "N", "max_retries": 1.5},
        {"action": "Click", "node": "N", "max_retries": True},
        {"action": "Click", "node": "N", "max_retries": "2"},
        {"action": "Click", "node": "N", "action_param": []},
        {"action": "Click", "node": "N", "action_param": {"duration": 100}},
        {"action": "Click", "node": "N", "retry": 1},
        {"action": "MultiSwipe", "node": "N", "action_param": {}},
        {"action": "InputText", "node": "N", "action_param": {}},
    ],
)
def test_invalid_params_fail_without_action(param):
    ctx = RecordingContext()

    result = run_action(ctx, param)

    assert result.success is False
    assert ctx.direct_action_calls == []
    assert ctx.recognition_calls == []


def test_missing_or_null_param_fails_without_action():
    for raw in ("", "null", None):
        ctx = RecordingContext()
        result = ActionUntilHit().run(
            ctx,
            SimpleNamespace(
                node_name="执行动作并验证",
                custom_action_name=ACTION_NAME,
                custom_action_param=raw,
                box=Rect(0, 0, 0, 0),
            ),
        )
        assert result.success is False
        assert ctx.direct_action_calls == []
