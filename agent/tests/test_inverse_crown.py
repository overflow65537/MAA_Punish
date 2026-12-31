"""逆冕的普攻节奏和技能衔接。"""

from unittest.mock import Mock

import pytest
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.roles.inverse_crown import InverseCrown
from test_support.fakes import FakeContext, make_hit


@pytest.fixture
def role(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    combat = CombatTask(FakeContext(), CombatCheck())
    combat.frame = b"before"
    combat.field.role = InverseCrown(combat, "R", "InverseCrown")
    return combat.field.role


@pytest.mark.parametrize("phase", ["idle", "farm", "special_attack"])
def test_burst_without_full_snapshot(role, phase):
    combat = role.combat
    ctx = combat.context
    role.phase = phase
    role._special_atk_deadline = float("inf")
    combat._refresh_snapshot()
    assert combat.snapshot is None
    assert not ctx.recognition_calls
    role.perform()
    assert ctx.actions == (["锁定视角"] if phase == "idle" else []) + ["攻击"] * 3
    checks = [call["entry"] for call in ctx.recognition_calls]
    assert checks.count("自动闪避") == (2 if phase == "idle" else 1)
    assert checks.count("识别大招就绪") == 1


def test_dodge_first_then_yield_to_special_or_ultimate(role):
    ctx = role.combat.context
    role.phase = "farm"
    role._farm_ticks = 1
    ctx.tasker.controller.image = b"after"
    ctx.recognition_map["自动闪避"] = make_hit()
    ctx.recognition_map["检查逆冕特殊球"] = make_hit()
    role.action.count_signal_balls = Mock(return_value=12)
    role.perform()
    assert ctx.actions == ["闪避", "攻击", "攻击", "攻击"]
    assert ctx.recognition_calls[-1]["image"] == b"after"
    assert role.phase == "special_press"
    ctx.recognition_map["识别大招就绪"] = make_hit()
    role.perform()
    assert ctx.actions[-1] == "技能"
    assert role.phase == "skill"


def test_stop_interrupts_burst(role, monkeypatch):
    ctx = role.combat.context
    role.phase = "farm"

    def stop_after_press(_):
        ctx.tasker.stopping = True

    monkeypatch.setattr("time.sleep", stop_after_press)
    role.perform()
    assert ctx.actions == ["攻击"]
    assert role.combat.frame is None
    assert ctx.tasker.controller.screencap_count == 0
