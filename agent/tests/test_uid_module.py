"""UID / 等级模块契约：一个数据节点，各写各的字段，谁需要谁自己读。"""

from __future__ import annotations

import pytest
from action.basics.uid_cache import CachePrefixMissing, get_cache_prefix
from action.basics.uid_module import (
    CACHE_PREFIX_FIELD,
    LEVEL_FIELD,
    RANK_FIELD,
    UID_DATA_NODE,
    UID_FIELD,
    publish_level,
    publish_uid,
    reset,
)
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

    def test_reset_clears_both_modules(self):
        ctx = FakeContext(
            uid_prefix="u_abc",
            node_data={
                UID_DATA_NODE: {
                    "attach": {
                        UID_FIELD: "12345678",
                        CACHE_PREFIX_FIELD: "u_abc",
                        LEVEL_FIELD: 95,
                        RANK_FIELD: "GRAYRAVEN",
                    }
                }
            },
        )

        reset(ctx.tasker.resource)

        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach[UID_FIELD] == ""
        assert attach[CACHE_PREFIX_FIELD] == ""
        assert attach[LEVEL_FIELD] is None
        assert attach[RANK_FIELD] is None
        with pytest.raises(CachePrefixMissing):
            get_cache_prefix(ctx)

    def test_publish_uid_keeps_level_fields(self):
        ctx = FakeContext(
            uid_prefix="",
            node_data={
                UID_DATA_NODE: {
                    "attach": {LEVEL_FIELD: 95, RANK_FIELD: "GRAYRAVEN"}
                }
            },
        )

        assert publish_uid(ctx.tasker.resource, uid="26732591", cache_prefix="u_abc")

        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach[UID_FIELD] == "26732591"
        assert attach[CACHE_PREFIX_FIELD] == "u_abc"
        assert attach[LEVEL_FIELD] == 95
        assert attach[RANK_FIELD] == "GRAYRAVEN"

    def test_publish_level_keeps_uid_fields(self):
        ctx = FakeContext(
            uid_prefix="",
            node_data={
                UID_DATA_NODE: {
                    "attach": {UID_FIELD: "26732591", CACHE_PREFIX_FIELD: "u_abc"}
                }
            },
        )

        assert publish_level(ctx.tasker.resource, level=95, rank="GRAYRAVEN")

        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach[UID_FIELD] == "26732591"
        assert attach[CACHE_PREFIX_FIELD] == "u_abc"
        assert attach[LEVEL_FIELD] == 95
        assert attach[RANK_FIELD] == "GRAYRAVEN"
