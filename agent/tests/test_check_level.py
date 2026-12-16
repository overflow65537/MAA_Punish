"""CheckLevel：个人主页 OCR 等级/勋阶 → 写 UID信息。"""

from __future__ import annotations

from types import SimpleNamespace

import action.basics.CheckLevel as check_level_mod
from action.basics.CheckLevel import CheckLevel
from action.basics.uid_module import CACHE_PREFIX_FIELD, UID_DATA_NODE, UID_FIELD
from test_support.fakes import (
    FakeBestResult,
    FakeContext,
    FakeRecognitionResult,
)


def _reco(text: str) -> FakeRecognitionResult:
    best = FakeBestResult(box=(0, 0, 0, 0), text=text)
    return FakeRecognitionResult(hit=True, best_result=best, all_results=[best])


class TestCheckLevel:
    def test_writes_level_and_rank_and_preserves_uid(self):
        ctx = FakeContext(
            uid_prefix="",
            node_data={
                UID_DATA_NODE: {
                    "attach": {
                        UID_FIELD: "26732591",
                        CACHE_PREFIX_FIELD: "u_26732591",
                    }
                }
            },
            recognition_map={
                "个人主页_读等级": _reco("95"),
                "个人主页_读勋阶": _reco("GRAY RAVEN"),
            },
        )

        result = CheckLevel().run(ctx, SimpleNamespace())

        assert result.success is True
        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach["level"] == 95
        assert attach["rank"] == "GRAYRAVEN"
        assert attach[UID_FIELD] == "26732591"
        assert attach[CACHE_PREFIX_FIELD] == "u_26732591"
        assert ctx.tasker.controller.screencap_count == 1

    def test_missing_level_and_rank_writes_nulls(self):
        ctx = FakeContext(uid_prefix="")

        result = CheckLevel().run(ctx, SimpleNamespace())

        assert result.success is True
        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach["level"] is None
        assert attach["rank"] is None

    def test_publish_failure_returns_false(self, monkeypatch):
        monkeypatch.setattr(check_level_mod, "publish_level", lambda *a, **k: False)
        ctx = FakeContext(uid_prefix="")

        result = CheckLevel().run(ctx, SimpleNamespace())

        assert result.success is False
