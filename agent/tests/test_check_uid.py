"""CheckUID 识别：主界面战斗节点确认 → OCR 主界面 ID → 写 UID信息。"""

from __future__ import annotations

from types import SimpleNamespace

import action.basics.CheckUID as check_uid_mod
import pytest
from action.basics.CheckUID import CheckUID
from action.basics.uid_module import CACHE_PREFIX_FIELD, UID_DATA_NODE, UID_FIELD
from test_support.fakes import (
    FakeBestResult,
    FakeContext,
    FakeRecognitionResult,
)


@pytest.fixture
def stubbed_identity(monkeypatch):
    monkeypatch.setattr(check_uid_mod, "load_or_create_salt", lambda: b"\x00" * 32)
    monkeypatch.setattr(check_uid_mod, "hardware_id", lambda controller: "adb:test")
    monkeypatch.setattr(
        check_uid_mod,
        "derive_prefix",
        lambda uid, salt, hardware: f"u_{uid}",
    )


def _arg():
    return SimpleNamespace(image=b"fake")


def _ctx(
    main_screen: bool = True,
    ocr_text: str | None = "ID: 26732591",
) -> FakeContext:
    ctx = FakeContext(uid_prefix="")
    ctx.recognition_map["主界面_战斗节点"] = FakeRecognitionResult(hit=main_screen)
    if ocr_text is None:
        ctx.recognition_map["主界面_读UID"] = FakeRecognitionResult(hit=False)
    else:
        best = FakeBestResult(box=(0, 0, 0, 0), text=ocr_text)
        ctx.recognition_map["主界面_读UID"] = FakeRecognitionResult(
            hit=True,
            best_result=best,
            all_results=[best],
        )
    return ctx


class TestCheckUid:
    def test_on_main_screen_writes_uid_and_cache_prefix(self, stubbed_identity):
        ctx = _ctx()

        result = CheckUID().analyze(ctx, _arg())

        assert result is not None
        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach[UID_FIELD] == "26732591"
        assert attach[CACHE_PREFIX_FIELD] == "u_26732591"
        assert ctx.tasker.stopped is False

    def test_off_main_screen_does_not_read_id_or_write(self, stubbed_identity):
        ctx = _ctx(main_screen=False)

        result = CheckUID().analyze(ctx, _arg())

        assert result is None
        assert not any(c["entry"] == "主界面_读UID" for c in ctx.recognition_calls)
        assert ctx.node_data.get(UID_DATA_NODE, {}).get("attach", {}) == {}
        assert ctx.tasker.stopped is False

    @pytest.mark.parametrize("text", [None, "", "ID:", "ID: 2675", "ID: 1234567 890123"])
    def test_on_main_screen_without_valid_uid_stops(self, stubbed_identity, text):
        ctx = _ctx(ocr_text=text)

        result = CheckUID().analyze(ctx, _arg())

        assert result is None
        assert ctx.tasker.stopped is True

    def test_preserves_level_fields(self, stubbed_identity):
        ctx = _ctx()
        ctx.node_data[UID_DATA_NODE] = {
            "attach": {"level": 95, "rank": "GRAYRAVEN"}
        }

        result = CheckUID().analyze(ctx, _arg())

        assert result is not None
        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach["level"] == 95
        assert attach["rank"] == "GRAYRAVEN"
