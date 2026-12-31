"""大招按键就绪的跨帧判断与战斗布局校准。"""

import json
from types import SimpleNamespace

import pytest
from action.basics.InterfaceZone import LoadRoiZone as layout
from action.combat.roles.inverse_crown import InverseCrown
from action.combat.roles.limpidity import Limpidity
from test_support.fakes import FakeContext, make_hit, make_miss


def test_ultimate_ready_follows_skill_offset_without_resizing(tmp_path, monkeypatch):
    ctx = FakeContext()
    ctx.node_data["识别大招就绪"] = {
        "recognition": {"type": "ColorMatch", "param": {"roi": [885, 604, 60, 60]}}
    }
    ctx.tasker.resource.node_list = list(ctx.node_data)
    path = tmp_path / "layout.json"
    path.write_text(
        json.dumps({"skill_zone": {"hit": True, "offset": [-45, 8, -5, 3]}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(layout, "offset_path", lambda _: path)
    layout.LoadRoiZone().apply_offsets(ctx, "test")
    patch = ctx.pipeline_overrides[-1]["识别大招就绪"]
    assert patch["recognition"]["param"]["roi_offset"] == [-45, 8, 0, 0]


@pytest.mark.parametrize("cage", [False, True])
def test_inverse_crown_confirms_consumption_on_two_consecutive_misses(cage):
    ctx = FakeContext()
    ctx.node_data["选人_R"] = {"attach": {"cage": cage}}
    ctx.result_seq["识别大招就绪"] = [
        make_hit(),
        make_miss(),
        make_hit(),
        make_miss(),
        None,
        make_miss(),
        make_miss(),
    ]
    combat = SimpleNamespace(context=ctx, frame=None)
    role = InverseCrown(combat, "R", "InverseCrown")
    role.phase = "special_attack"
    for i in range(6):
        combat.frame = bytes([i])
        role.perform()
        assert role.phase == "skill"
        assert "辅助机" not in ctx.actions
    combat.frame = b"last"
    role.perform()
    assert role.phase == "switch"
    assert ctx.actions == (["长按技能"] if cage else ["技能", "技能"]) + ["辅助机"]


def test_inverse_crown_timeout_does_not_cast_or_claim_success():
    ctx = FakeContext()
    role = InverseCrown(SimpleNamespace(context=ctx, frame=b"frame"), "R", "InverseCrown")
    role.phase = "special_attack"
    role._special_atk_deadline = 0.0
    role.perform()
    assert role.phase == "idle"
    assert not ctx.actions

    ctx.recognition_map["识别大招就绪"] = make_hit()
    role.phase = "farm"
    role.perform()
    role._skill_cast_deadline = 0.0
    role.perform()
    assert role.phase == "idle"
    assert ctx.actions == ["技能"]


def test_limpidity_rechecks_on_a_new_frame(monkeypatch):
    ctx = FakeContext()
    role = Limpidity(SimpleNamespace(context=ctx, frame=b"old"), "R", "Limpidity")
    ctx.tasker.controller.image_seq = [b"first", b"second"]
    ctx.result_seq["识别大招就绪"] = [make_hit(), make_miss()]
    monkeypatch.setattr("action.combat.roles.limpidity.time.sleep", lambda _: None)
    assert not role._ult2_ready()
    assert [call["image"] for call in ctx.recognition_calls] == [b"first", b"second"]
