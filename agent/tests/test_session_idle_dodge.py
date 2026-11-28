"""Tests for the combat idle dodge-button watchdog."""

from __future__ import annotations

import time

import pytest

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

    def match_exit_overlay(self, context, combat) -> str | None:
        return None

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
    **kwargs,
) -> tuple[CombatTask, dict]:
    calls = {"n": 0}

    def fake_dodge(context, image):
        calls["n"] += 1
        return visible

    monkeypatch.setattr(session_mod, "is_dodge_button_visible", fake_dodge)
    combat = CombatTask(FakeContext(), _FakeCheck(in_combat=in_combat, hp=hp), **kwargs)
    combat.frame = b"img"
    if phase is not None:
        combat.get_current_role = lambda: _Role(phase)  # type: ignore[method-assign]
    return combat, calls


class TestIdleDodgeWatchdog:
    def test_records_time_when_dodge_visible(self, monkeypatch):
        combat, calls = _make(monkeypatch, visible=True)
        assert combat._check_idle_combat_ui() == ""
        assert combat._last_dodge_seen_time is not None
        assert calls["n"] == 1

    def test_never_seen_does_not_exit(self, monkeypatch):
        """整场没见过闪避键（模板不匹配等）时不据此退战。"""
        combat, _ = _make(monkeypatch, visible=False)
        assert combat._check_idle_combat_ui() == ""

    def test_missing_within_window_does_not_exit(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic() - 5.0
        assert combat._check_idle_combat_ui() == ""

    def test_missing_over_window_exits(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic() - 21.0
        assert combat._check_idle_combat_ui() == "combat_ui_lost"

    def test_timeout_is_configurable(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=False, idle_dodge_timeout=3.0)
        combat._last_dodge_seen_time = time.monotonic() - 4.0
        assert combat._check_idle_combat_ui() == "combat_ui_lost"

    def test_non_idle_phase_is_skipped(self, monkeypatch):
        """非 idle（大招/核心等）期间不取样、不判丢失。"""
        combat, calls = _make(monkeypatch, visible=False, phase="ult_loop")
        combat._last_dodge_seen_time = time.monotonic() - 60.0
        assert combat._check_idle_combat_ui() == ""
        assert calls["n"] == 0

    def test_seen_again_resets_timer(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        combat._last_dodge_seen_time = time.monotonic() - 60.0
        assert combat._check_idle_combat_ui() == ""
        assert time.monotonic() - combat._last_dodge_seen_time < 1.0


class TestCombatPresenceWithDodge:
    def test_still_in_combat_when_dodge_visible(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        assert combat._check_combat_presence() == ""

    def test_exits_when_hud_only_and_dodge_gone(self, monkeypatch):
        """只剩右上角「战斗中」模板、闪避键超时不见 → 退战。"""
        combat, _ = _make(monkeypatch, visible=False)
        combat._last_dodge_seen_time = time.monotonic() - 21.0
        assert combat._check_combat_presence() == "combat_ui_lost"

    def test_combat_end_clears_dodge_timer(self, monkeypatch):
        combat, _ = _make(monkeypatch, visible=True)
        combat._check_combat_presence()
        assert combat._last_dodge_seen_time is not None
        combat.combat_end()
        assert combat._last_dodge_seen_time is None
