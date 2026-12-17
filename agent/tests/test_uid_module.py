"""UID 模块契约：一个数据节点，谁需要谁自己读。

模块是基础能力：结果只写 ``UID信息``，不往任何业务节点推；数据写 resource 级，
跨任务可见；队列结束由 sink 复位。
"""

from __future__ import annotations

import pytest
from action.basics.uid_cache import CachePrefixMissing, get_cache_prefix
from action.basics.uid_module import UID_DATA_NODE, UID_GATE_NODE, reset
from test_support.fakes import FakeContext


class TestDataNode:
    def test_reads_prefix_from_data_node(self):
        ctx = FakeContext(uid_prefix="u_abc")

        assert get_cache_prefix(ctx) == "u_abc"
        assert ctx.node_data[UID_DATA_NODE]["attach"]["cache_prefix"] == "u_abc"

    def test_missing_prefix_raises(self):
        with pytest.raises(CachePrefixMissing):
            get_cache_prefix(FakeContext(uid_prefix=""))

    def test_business_node_prefix_is_ignored(self):
        """别的节点上写着 cache_prefix 不认：那不是 UID 模块写的。"""
        ctx = FakeContext(
            uid_prefix="",
            node_data={"选人_R": {"attach": {"cache_prefix": "x"}}},
        )

        with pytest.raises(CachePrefixMissing):
            get_cache_prefix(ctx)

    def test_reset_clears_data_and_reenables_gate(self):
        ctx = FakeContext(uid_prefix="u_abc")

        reset(ctx.tasker.resource)

        with pytest.raises(CachePrefixMissing):
            get_cache_prefix(ctx)
        assert ctx.tasker.resource.overrides[-1] == {UID_GATE_NODE: {"enabled": True}}
