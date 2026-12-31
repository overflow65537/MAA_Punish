"""霁梦的同帧决策、资源门槛和连段衔接。"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.roles import limpidity
from test_support.fakes import FakeActionDetail, FakeContext, make_hit, make_miss

_RED = ["red"] * 6
_BLUE = ["blue"] * 7
_READY = "识别大招就绪"
_WHITE = "检查核心球_霁梦"
_P2_ICON = "检查普攻2_霁梦"


def _white(count):
    if not count:
        return make_miss()
    result = make_hit()
    result.filtered_results = [
        make_hit((862 + i * 107, 416, 62, 53)).best_result for i in range(count)
    ]
    return result


@pytest.fixture
def role(monkeypatch):
    combat = CombatTask(FakeContext(), CombatCheck())
    combat.frame = b"tick"
    role = limpidity.Limpidity(combat, "R", "Limpidity")
    combat.field.role = role
    monkeypatch.setattr(role.action, "_observations", Mock(return_value=_BLUE))
    monkeypatch.setattr(
        limpidity,
        "time",
        SimpleNamespace(monotonic=Mock(return_value=10.0), sleep=Mock()),
    )
    return role


def _tick(role, balls=_BLUE, elapsed=0.5):
    limpidity.time.monotonic.return_value += elapsed
    role.combat.frame = b"tick"
    role.action._observations.return_value = balls
    role.combat._refresh_snapshot()
    role.perform()


def test_full_rotation_reuses_frame_and_links_attacks(role):
    ctx = role.combat.context
    ctx.recognition_map[_READY] = make_hit()

    _tick(role, _RED)
    _tick(role, _RED)
    assert ctx.actions == ["锁定视角", "消球1", "攻击"] * 2
    assert role.phase == "p1_dodge"
    ctx.tasker.controller.image_seq = [b"after-dodge"]
    _tick(role, _RED)
    assert ctx.actions[-2:] == ["长按闪避", "技能"]
    assert role.phase == "p1_settle"
    _tick(role, [])
    assert role.phase == "p1_settle"
    assert ctx.actions[-1] == "技能"

    ctx.actions.clear()
    ctx.recognition_map[_P2_ICON] = make_hit()
    role.action._observations.reset_mock()
    ctx.tasker.controller.image_seq = [
        b"3",
        b"2",
        b"1",
        b"0",
        b"after-hold",
        b"confirm",
    ]
    ctx.result_seq[_WHITE] = [_white(n) for n in (4, 3, 2, 1, 0)]
    _tick(role, [])
    assert ctx.actions == ["消球1"] * 4 + ["长按1号球", "技能"]
    assert role.phase == "p2_settle"
    role.action._observations.assert_not_called()
    assert [c["image"] for c in ctx.recognition_calls if c["entry"] == _WHITE] == [
        b"tick",
        b"3",
        b"2",
        b"1",
        b"0",
    ]
    assert [c["image"] for c in ctx.recognition_calls if c["entry"] == _READY] == [
        b"after-dodge",
        b"after-hold",
        b"confirm",
    ]
    assert not {"统计信号球数量", "技能_能量条", "必杀能量条_数值"} & {
        c["entry"] for c in ctx.recognition_calls
    }
    limpidity.time.sleep.assert_called_once_with(0.15)
    ctx.recognition_map[_P2_ICON] = make_miss()
    _tick(role, [])
    _tick(role)
    assert role.phase == "p2_settle"
    assert ctx.actions.count("技能") == 1
    _tick(role, _RED)
    assert role.phase == "idle"


def test_dodge_waits_for_button_and_preserves_energy_shortcut(role):
    ctx = role.combat.context
    role.phase = "p1_dodge"
    _tick(role, _RED)
    assert ctx.actions == ["长按闪避"]
    ctx.recognition_map[_READY] = make_hit()
    ctx.recognition_map["必杀能量条_数值"] = make_hit((15, 62, 180, 5))
    _tick(role, _RED)
    assert ctx.actions == ["长按闪避", "技能"]
    _tick(role, [], elapsed=5)
    assert role.phase == "idle"


def test_probe_does_not_long_dodge_twice(role):
    role._probe_ticks = 2
    ctx = role.combat.context
    ctx.result_seq["必杀能量条_数值"] = [
        make_hit((15, 62, 60, 5)),
        make_hit((15, 62, 160, 5)),
    ]
    _tick(role, _RED)
    assert role._p1_dodge_count == 1
    assert role.phase == "idle"
    assert ctx.actions.count("长按闪避") == 1


def test_farm_alternates_attack_then_slot_two_until_full(role):
    ctx = role.combat.context
    ctx.recognition_map[_P2_ICON] = make_hit()
    ctx.recognition_map[_READY] = make_hit()
    ctx.result_seq[_WHITE] = [_white(n) for n in (0, 1, 2, 3, 3, 4, 2, 0)]
    for _ in range(5):
        _tick(role, [])
        assert role.phase == "p2_white"
    assert ctx.actions == ["攻击", "消球2"] * 5
    assert ctx.tasker.controller.screencap_count == 0
    _tick(role, [])
    assert ctx.actions[10:] == ["消球1", "消球1", "长按1号球", "技能"]


def test_mirror_continues_across_ticks_until_clear(role):
    ctx = role.combat.context
    ctx.result_seq[_WHITE] = [_white(4)]
    ctx.recognition_map[_WHITE] = _white(1)
    for _ in range(3):
        _tick(role)
    assert role.phase == "p2_mirror"
    assert len(ctx.actions) > 8
    assert set(ctx.actions) == {"消球1"}
    ctx.recognition_map[_WHITE] = make_miss()
    _tick(role)
    assert ctx.actions[-1] == "长按1号球"
    assert role.phase == "p2_energy"


def test_missing_frame_or_hidden_hud_does_not_count_as_clear(role):
    ctx = role.combat.context
    ctx.result_seq[_WHITE] = [
        None,
        _white(4),
        None,
        make_miss(),
        _white(1),
        make_miss(),
    ]
    _tick(role)
    assert not ctx.actions
    _tick(role)
    assert ctx.actions == ["消球1"]
    _tick(role, [])
    assert role.phase == "p2_mirror"
    assert ctx.actions == ["消球1"]
    _tick(role)
    assert ctx.actions == ["消球1", "消球1", "长按1号球"]


def test_return_to_normal_form_prevents_hold(role):
    ctx = role.combat.context
    role.phase = "p2_mirror"
    _tick(role, _RED)
    assert role.phase == "idle"
    assert not ctx.actions


def test_recharge_after_failed_recheck_without_repeating_hold(role):
    ctx = role.combat.context
    ctx.result_seq[_WHITE] = [_white(4), make_miss()]
    ctx.result_seq[_READY] = [make_hit(), make_miss()]
    _tick(role)
    assert ctx.actions == ["消球1", "长按1号球"]
    assert role.phase == "p2_energy"
    _tick(role)
    assert ctx.actions[-2:] == ["攻击", "消球2"]
    ctx.recognition_map[_READY] = make_hit()
    _tick(role)
    assert ctx.actions[-1] == "技能"
    assert ctx.actions.count("长按1号球") == 1
    assert role.phase == "p2_settle"


@pytest.mark.parametrize("first", [True, False])
def test_unconsumed_ultimate_retries_only_once_in_original_form(role, first):
    ctx = role.combat.context
    ctx.recognition_map[_READY] = make_hit()
    role.phase = "p1_dodge" if first else "p2_mirror"
    for _ in range(4):
        _tick(role, _RED if first else _BLUE)
    assert ctx.actions == ["长按闪避" if first else "长按1号球", "技能", "技能"]


def test_no_ultimate_credit_for_failed_hold(role, monkeypatch):
    role.phase = "p2_mirror"
    ctx = role.combat.context
    ctx.recognition_map[_READY] = make_hit()
    failed = Mock(return_value=FakeActionDetail(success=False))
    monkeypatch.setattr(ctx, "run_action", failed)
    _tick(role)
    assert failed.call_count == 1
    assert failed.call_args.args == ("长按1号球",)
    assert role.phase == "p2_mirror"


def test_stop_during_second_ultimate_recheck(role):
    ctx = role.combat.context
    role.phase = "p2_energy"
    ctx.recognition_map[_READY] = make_hit()
    limpidity.time.sleep.side_effect = lambda _: setattr(ctx.tasker, "stopping", True)
    _tick(role)
    assert not ctx.actions
    assert ctx.tasker.controller.screencap_count == 0


@pytest.mark.parametrize("stopped_after", ["攻击", "消球1", "长按闪避", "长按1号球"])
def test_stop_breaks_chain(role, monkeypatch, stopped_after):
    ctx = role.combat.context
    ctx.recognition_map[_READY] = make_hit()
    if stopped_after == "长按闪避":
        role.phase = "p1_dodge"
    elif stopped_after == "长按1号球":
        role.phase = "p2_mirror"
    elif stopped_after == "消球1":
        ctx.recognition_map[_WHITE] = _white(4)

    def stop(entry, **kwargs):
        ctx.actions.append(entry)
        ctx.tasker.stopping = True
        return FakeActionDetail()

    monkeypatch.setattr(ctx, "run_action", stop)
    _tick(role)
    assert ctx.actions == [stopped_after]
    assert ctx.tasker.controller.screencap_count == 0
