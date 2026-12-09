"""Tests for the combat dodge-button watchdog（combat_ui_lost 的第二判据）。"""

from __future__ import annotations

import time

from action.combat.core import session as session_mod
from action.combat.core.provider import BaseCombatCheck
from action.combat.core.session import CombatTask

from test_support.fakes import FakeContext


class _FakeCheck(BaseCombatCheck):
    def __init__(self, *, in_combat: bool = True, hp: int | None = 100):
        self.combat = in_combat
        self.hp = hp

    def in_combat(self, context, combat) -> bool:
        return self.combat

    def in_outer_interface(self, context, combat) -> bool:
        return False

    def read_current_hp(self, context, combat) -> int | None:
        return self.hp


class _Role:
    def __init__(self, phase: str = "idle"):
        self.phase = phase


def _make(
    monkeypatch,
    *,
    visible: bool = True,
    phase: str | None = "idle",
    in_combat: bool = True,
    hp: int | None = 100,
    frame: object = b"img",
    **kwargs,
) -> tuple[CombatTask, dict]:
    calls = {"n": 0}

    def fake_dodge(context, image):
        calls["n"] += 1
        return visible

    monkeypatch.setattr(session_mod, "is_dodge_button_visible", fake_dodge)
    combat = CombatTask(FakeContext(), _FakeCheck(in_combat=in_combat, hp=hp), **kwargs)
    combat.frame = frame
    if phase is not None:
        combat.get_current_role = lambda: _Role(phase)  # type: ignore[method-assign]
    return combat, calls


def _ticks(combat: CombatTask, n: int) -> list[str]:
    return [combat._check_dodge_watchdog() for _ in range(n)]


class TestIdleDodgeWatchdog:
    def test_records_time_when_dodge_visible(self, monkeypatch):
        combat, calls = _make(monkeypatch, visible=True)
        assert combat._check_dodge_watchdog() == ""
        assert combat._last_dodge_seen_time is not None
        assert combat._dodge_missing_ticks == 0
        assert calls["n"] == 1

    def test_never_seen_does_not_exit(self, monkeypatch):
        """整场没见过闪避键（模板不匹配等）时不据此退战，tick 计数也不推进。"""
        combat, _ = _make(monkeypatch, visible=False)
        assert _ticks(combat, 40) == [""] * 40
        assert combat._last_dodge_seen_time is None
        assert combat._dodge_missing_ticks == 0

    def test_missing_within_window_does_not_exit(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic() - 5.0
        assert combat._check_dodge_watchdog() == ""

    def test_missing_over_window_exits(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic() - 21.0
        assert combat._check_dodge_watchdog() == "combat_ui_lost"

    def test_timeout_is_configurable(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False, idle_dodge_timeout=3.0)
        combat._last_dodge_seen_time = time.monotonic() - 4.0
        assert combat._check_dodge_watchdog() == "combat_ui_lost"

    def test_non_idle_phase_skips_time_criterion(self, monkeypatch):
        """非 idle 不判「按秒」那条，但取样照常（tick 计数要它）。"""
        combat, calls = _make(monkeypatch, visible=False, phase="ult_loop")
        combat._last_dodge_seen_time = time.monotonic() - 60.0
        assert combat._check_dodge_watchdog() == ""
        assert calls["n"] == 1

    def test_seen_again_resets_timer(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        combat._last_dodge_seen_time = time.monotonic() - 60.0
        assert combat._check_dodge_watchdog() == ""
        assert time.monotonic() - combat._last_dodge_seen_time < 1.0


class TestDodgeTickWatchdog:
    def test_counts_consecutive_missing_ticks(self, monkeypatch):
        """连续 30 个 tick 看不到闪避键 → combat_ui_lost。"""
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic()
        assert _ticks(combat, 29) == [""] * 29
        assert combat._dodge_missing_ticks == 29
        assert combat._check_dodge_watchdog() == "combat_ui_lost"
        assert combat._dodge_missing_ticks == 30

    def test_tick_threshold_is_configurable(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False, dodge_lost_ticks=3)
        combat._last_dodge_seen_time = time.monotonic()
        assert _ticks(combat, 2) == [""] * 2
        assert combat._check_dodge_watchdog() == "combat_ui_lost"
    def test_fires_even_when_role_is_not_idle(self, monkeypatch):
        """角色卡在非 idle 阶段时也要能退战：tick 判据不看 phase。"""
        combat, _ = _make(monkeypatch, visible=False, phase="ult_loop")
        combat._last_dodge_seen_time = time.monotonic()
        assert _ticks(combat, 29) == [""] * 29
        assert combat._check_dodge_watchdog() == "combat_ui_lost"

    def test_tick_criterion_is_independent_of_seconds(self, monkeypatch):
        """秒级兜底调到很大时，仍然靠 30 个 tick 退战。"""
        combat, _ = _make(monkeypatch, visible=False, idle_dodge_timeout=9999.0)
        combat._last_dodge_seen_time = time.monotonic()
        assert _ticks(combat, 30)[-1] == "combat_ui_lost"

    def test_seen_again_resets_tick_counter(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        combat._last_dodge_seen_time = time.monotonic()
        combat._dodge_missing_ticks = 19
        assert combat._check_dodge_watchdog() == ""
        assert combat._dodge_missing_ticks == 0

    def test_no_frame_skips_recognition(self, monkeypatch):
        combat, calls = _make(monkeypatch, visible=False, frame=None)
        assert combat._check_dodge_watchdog() == ""
        assert calls["n"] == 0

    def test_combat_end_clears_counter(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic()
        _ticks(combat, 5)
        assert combat._dodge_missing_ticks == 5
        combat.combat_end()
        assert combat._dodge_missing_ticks == 0
        assert combat._last_dodge_seen_time is None


class TestCombatPresenceWithDodge:
    def test_still_in_combat_when_dodge_visible(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        assert combat._check_combat_presence() == ""

    def test_exits_when_hud_only_and_dodge_gone(self, monkeypatch):
        """只剩右上角「战斗中」模板、闪避键超时不见 → 退战。"""
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic() - 21.0
        assert combat._check_combat_presence() == "combat_ui_lost"

    def test_exits_after_30_missing_ticks(self, monkeypatch):
        """按 tick 的那条也从 `_check_combat_presence` 走得通。"""
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic()
        results = [combat._check_combat_presence() for _ in range(30)]
        assert results[:-1] == [""] * 29
        assert results[-1] == "combat_ui_lost"

    def test_not_in_combat_skips_dodge(self, monkeypatch):
        """「战斗中」未命中时走 in_outer_interface / 8s 超时，不看闪避键。"""
        combat, calls = _make(monkeypatch, visible=False, in_combat=False)
        combat._last_in_combat_time = time.monotonic()  # 仍在 8s 容忍窗口内
        assert combat._check_combat_presence() == ""
        assert calls["n"] == 0

    def test_combat_end_clears_dodge_timer(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        combat._check_combat_presence()
        assert combat._last_dodge_seen_time is not None
        combat.combat_end()
        assert combat._last_dodge_seen_time is None
