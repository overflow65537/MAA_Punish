"""ResPPOverride：PPOverride 的 resource 版。

区别只有一个：本动作改的是 Resource（跨任务可见），``PPOverride`` 走 context
（只在本任务内有效）。UID 模块"一次运行只读一次"靠的就是这一点。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from action.basics.ResPPOverride import ResPPOverride
from test_support.fakes import FakeContext


@dataclass
class _Arg:
    node_name: str = "检查UID"
    custom_action_param: str = ""


def _run(ctx: FakeContext, param) -> object:
    raw = param if isinstance(param, str) else json.dumps(param)
    return ResPPOverride().run(ctx, _Arg(custom_action_param=raw))


class TestResourceOverride:
    def test_patch_goes_to_resource_not_context(self):
        ctx = FakeContext()

        result = _run(ctx, {"检查UID": {"enabled": False}})

        assert result.success is True
        assert ctx.tasker.resource.overrides[-1] == {"检查UID": {"enabled": False}}
        assert ctx.pipeline_overrides == []

    def test_empty_param_is_noop(self):
        ctx = FakeContext()

        assert _run(ctx, {}).success is True
        assert ctx.tasker.resource.overrides == []

    def test_bad_json_fails(self):
        ctx = FakeContext()

        assert _run(ctx, "not json").success is False
        assert ctx.tasker.resource.overrides == []
