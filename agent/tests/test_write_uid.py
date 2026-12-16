"""WriteUID：从 检查UID 的 And 识别详情取 UID，校验/派生前缀后写 UID信息。"""

from __future__ import annotations

from types import SimpleNamespace

import action.basics.WriteUID as write_uid_mod
import pytest
from action.basics.uid_module import CACHE_PREFIX_FIELD, UID_DATA_NODE, UID_FIELD
from action.basics.WriteUID import WriteUID
from test_support.fakes import FakeContext


@pytest.fixture
def stubbed_identity(monkeypatch):
    monkeypatch.setattr(write_uid_mod, "load_or_create_salt", lambda: b"\x00" * 32)
    monkeypatch.setattr(write_uid_mod, "hardware_id", lambda controller: "adb:test")
    monkeypatch.setattr(
        write_uid_mod,
        "derive_prefix",
        lambda uid, salt, hardware: f"u_{uid}",
    )


def _ocr_detail(text: str) -> SimpleNamespace:
    best = SimpleNamespace(text=text)
    return SimpleNamespace(best_result=best, all_results=[best])


def _and_detail(*texts: str) -> SimpleNamespace:
    """模拟 检查UID 的 And 识别详情：best_result.sub_results 里是各子识别。"""
    subs = [_ocr_detail(text) for text in texts]
    return SimpleNamespace(
        best_result=SimpleNamespace(sub_results=subs),
        all_results=[],
    )


def _argv(*texts: str) -> SimpleNamespace:
    return SimpleNamespace(reco_detail=_and_detail(*texts))


class TestWriteUid:
    def test_writes_uid_and_cache_prefix_from_and_detail(self, stubbed_identity):
        ctx = FakeContext(uid_prefix="")

        result = WriteUID().run(ctx, _argv("战斗", "ID: 26732591"))

        assert result.success is True
        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach[UID_FIELD] == "26732591"
        assert attach[CACHE_PREFIX_FIELD] == "u_26732591"

    def test_preserves_level_fields(self, stubbed_identity):
        ctx = FakeContext(
            uid_prefix="",
            node_data={UID_DATA_NODE: {"attach": {"level": 95, "rank": "GRAYRAVEN"}}},
        )

        result = WriteUID().run(ctx, _argv("战斗", "ID: 26732591"))

        assert result.success is True
        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach["level"] == 95
        assert attach["rank"] == "GRAYRAVEN"

    @pytest.mark.parametrize(
        "texts",
        [(), ("战斗",), ("战斗", "ID: 2675"), ("战斗", "")],
    )
    def test_without_valid_uid_fails(self, stubbed_identity, texts):
        ctx = FakeContext(uid_prefix="")

        result = WriteUID().run(ctx, _argv(*texts))

        assert result.success is False
        attach = ctx.node_data.get(UID_DATA_NODE, {}).get("attach", {})
        assert attach.get(UID_FIELD, "") == ""

    def test_missing_reco_detail_fails(self, stubbed_identity):
        ctx = FakeContext(uid_prefix="")

        result = WriteUID().run(ctx, SimpleNamespace(reco_detail=None))

        assert result.success is False
