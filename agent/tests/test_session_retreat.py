"""Tests for the combat retreat-pulse failsafe."""

from __future__ import annotations

import time

from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask

from test_support.fakes import FakeContext


class _AlwaysInCombat(CombatCheck):
    def in_combat(self, context, combat) -> bool:
        return True

    def read_current_hp(self, context, combat) -> int | None:
        return 100

    def in_outer_interface(self, context, combat) -> bool:
        return False


def _combat() -> CombatTask:
    return CombatTask(FakeContext(), _AlwaysInCombat())


def _started_before(combat: CombatTask, seconds: float) -> None:
    combat._combat_started_at = time.monotonic() - seconds


class TestRetreatPulse:
    def test_no_retreat_before_threshold(self):
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S - 5)
        combat._update_retreat()
        assert combat.context.actions == []

    def test_presses_once_after_threshold(self):
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S + 1)
        combat._update_retreat()
        assert combat.context.actions == [combat.RETREAT_PRESS_NODE]
        assert combat._retreat_pressing is True

    def test_hold_is_bounded(self):
        """按住时长必须远小于整场，避免一直按着后退把近战钉在原地。"""
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S + 1)
        combat._update_retreat()
        hold = combat._retreat_release_at - time.monotonic()
        assert 0 < hold <= combat.RETREAT_HOLD_S + 0.01

    def test_releases_when_hold_elapsed(self):
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S + 1)
        combat._update_retreat()
        combat._retreat_release_at = time.monotonic() - 0.01
        combat._update_retreat()
        assert combat.context.actions[-1] == combat.RETREAT_RELEASE_NODE
        assert combat._retreat_pressing is False

    def test_no_repeat_press_while_holding(self):
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S + 1)
        combat._update_retreat()
        combat._update_retreat()
        assert combat.context.actions == [combat.RETREAT_PRESS_NODE]

    def test_represses_after_interval(self):
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S + 1)
        combat._update_retreat()
        combat._retreat_release_at = time.monotonic() - 0.01
        combat._retreat_next_press_at = time.monotonic() - 0.01
        combat._update_retreat()
        assert combat.context.actions == [
            combat.RETREAT_PRESS_NODE,
            combat.RETREAT_RELEASE_NODE,
            combat.RETREAT_PRESS_NODE,
        ]

    def test_combat_end_releases(self):
        combat = _combat()
        _started_before(combat, combat.RETREAT_AFTER_S + 1)
        combat._update_retreat()
        combat.combat_end()
        assert combat.context.actions[-1] == combat.RETREAT_RELEASE_NODE
        assert combat._retreat_pressing is False
        assert combat._combat_started_at == 0.0

    def test_combat_end_without_press_does_not_send(self):
        combat = _combat()
        combat.combat_end()
        assert combat.context.actions == []

    def test_threshold_waits_for_long_fights(self):
        """正常硬仗本就会打到 97~120s，阈值不能再是 30s。"""
        assert CombatTask.RETREAT_AFTER_S >= 120.0
