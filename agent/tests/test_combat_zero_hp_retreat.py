"""Tests for the zero-HP retreat watchdog (``CombatCheck.on_combat_check``).

背景：死亡/重启面板常盖不住右上角「战斗中」和底部闪避键，两条 combat_ui_lost
判据都不触发，框架会在已经结束的战斗上一直空打（厄愿潮声单人死亡实测空转
82 秒）。这条守卫用「血量持续归零」把控制权交回低代码。
"""

from __future__ import annotations

import time

from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.core.team import GENERIC_CLS_NAME, TeamSnapshot

from test_support.fakes import FakeContext


class _Field:
    def __init__(self, hp: int | None):
        self.hp_current = hp


class _Combat:
    def __init__(self, hp: int | None):
        self.field = _Field(hp)


def _tick(check: CombatCheck, hp: int | None) -> bool:
    return check.on_combat_check(None, _Combat(hp))  # type: ignore[arg-type]


class TestZeroHpGuard:
    def test_positive_hp_never_retreats(self):
        check = CombatCheck()
        for _ in range(100):
            assert _tick(check, 1234) is True
        assert check._zero_hp_since is None

    def test_zero_hp_starts_timer_and_waits(self):
        check = CombatCheck()
        assert _tick(check, 0) is True
        assert check._zero_hp_since is not None
        assert _tick(check, 0) is True

    def test_retreats_after_threshold(self):
        check = CombatCheck()
        _tick(check, 0)
        check._zero_hp_since = time.monotonic() - (check.ZERO_HP_RETREAT_AFTER_S + 0.1)
        assert _tick(check, 0) is False

    def test_does_not_retreat_before_threshold(self):
        check = CombatCheck()
        _tick(check, 0)
        check._zero_hp_since = time.monotonic() - (check.ZERO_HP_RETREAT_AFTER_S - 1.0)
        assert _tick(check, 0) is True

    def test_positive_hp_clears_timer(self):
        """阵亡 → 游戏自动换人，血量回正后计时必须清零（不能带着上一场的死人计时）。"""
        check = CombatCheck()
        _tick(check, 0)
        check._zero_hp_since = time.monotonic() - (check.ZERO_HP_RETREAT_AFTER_S + 1.0)
        assert _tick(check, 8455) is True
        assert check._zero_hp_since is None

    def test_unreadable_hp_keeps_timer(self):
        """阵亡后面板压住血量区、偶发读失败，不该让倒计时重新开始。"""
        check = CombatCheck()
        _tick(check, 0)
        started = check._zero_hp_since
        assert _tick(check, None) is True
        assert check._zero_hp_since == started

    def test_unreadable_hp_alone_never_retreats(self):
        """从头到尾读不到血量（OCR 坏了/资源不匹配）不据此退战。"""
        check = CombatCheck()
        for _ in range(20):
            assert _tick(check, None) is True
        assert check._zero_hp_since is None

    def test_threshold_is_sane(self):
        """太短会误伤正常阵亡换人，太长等于没有兜底。"""
        assert 3.0 <= CombatCheck.ZERO_HP_RETREAT_AFTER_S <= 10.0


class _ZeroHpCheck(CombatCheck):
    """把血量采样接到固定读数上，验证 CombatTask.field.hp_current 这条链路。"""

    def __init__(self, hp_pair: tuple[int | None, int | None]):
        super().__init__()
        self.hp_pair = hp_pair

    def in_combat(self, context, combat) -> bool:
        return True

    def in_outer_interface(self, context, combat) -> bool:
        return False

    def detect_team(self, context, combat):
        return TeamSnapshot(R=GENERIC_CLS_NAME, B="", Y="", current="R")

    def read_hp_pair(self, context, combat):
        return self.hp_pair


class TestZeroHpGuardThroughCombatTask:
    def test_uses_sampled_hp_current(self):
        check = _ZeroHpCheck((0, 8455))
        combat = CombatTask(FakeContext(), check)
        assert combat.load_team() is True
        combat.field.sample_hp()
        assert combat.field.hp_current == 0
        assert check.on_combat_check(combat.context, combat) is True

        check._zero_hp_since = time.monotonic() - (
            CombatCheck.ZERO_HP_RETREAT_AFTER_S + 0.1
        )
        assert check.on_combat_check(combat.context, combat) is False

    def test_full_hp_does_not_retreat(self):
        check = _ZeroHpCheck((8455, 8455))
        combat = CombatTask(FakeContext(), check)
        assert combat.load_team() is True
        combat.field.sample_hp()
        check._zero_hp_since = time.monotonic() - (
            CombatCheck.ZERO_HP_RETREAT_AFTER_S + 1.0
        )
        assert check.on_combat_check(combat.context, combat) is True
