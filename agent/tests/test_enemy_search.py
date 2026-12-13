"""进战前的索敌搜索：点索敌 → 前进 → 再索敌（action/combat/search.py）。"""

from __future__ import annotations

import time

from action.combat.core.provider import CombatCheck, EnemyBarReading
from action.combat.core.session import CombatTask
from action.combat.search import EnemySearcher
from test_support.fakes import FakeContext


class _ScriptedCheck(CombatCheck):
    """按脚本吐出"血条可见/不可见"，并可固定战斗 UI 是否可见。"""

    def __init__(self, readings, *, in_combat: bool = True):
        self._readings = list(readings)
        self._in_combat = in_combat

    def in_combat(self, context, combat) -> bool:
        return self._in_combat

    def in_outer_interface(self, context, combat) -> bool:
        return False

    def read_enemy_bar(self, context, combat) -> EnemyBarReading:
        visible = self._readings.pop(0) if self._readings else False
        return EnemyBarReading(white_px=2100 if visible else 0)


def _searcher(readings, *, in_combat: bool = True, **tuning) -> tuple[EnemySearcher, CombatTask]:
    combat = CombatTask(FakeContext(), _ScriptedCheck(readings, in_combat=in_combat))
    searcher = EnemySearcher(combat)
    # 把时间常数压到毫秒级，测试才跑得快
    searcher.WALK_STEP_S = 0.05
    searcher.PROBE_DURING_WALK_S = 10.0  # 走位途中不 probe，便于精确控制脚本
    searcher.PROBE_SETTLE_S = 0.0
    searcher.MAX_TOTAL_S = 0.6
    searcher.TURN_EVERY = 0
    for key, value in tuning.items():
        setattr(searcher, key, value)
    return searcher, combat


class TestEnemySearcher:
    def test_first_probe_hits(self):
        searcher, combat = _searcher([True])
        assert searcher.search() is True
        assert combat.context.actions == [searcher.PROBE_ACT]

    def test_walks_between_probes(self):
        searcher, combat = _searcher([False, False, True])
        assert searcher.search() is True
        actions = combat.context.actions
        assert searcher.WALK_ACT in actions
        # 每次走位都必须松开
        assert actions.count(searcher.WALK_ACT) == actions.count(searcher.STOP_ACT)
        assert actions[-1] == searcher.PROBE_ACT

    def test_timeout_returns_false(self):
        searcher, _ = _searcher([], MAX_TOTAL_S=0.3)
        assert searcher.search() is False

    def test_stop_signal_aborts(self):
        searcher, combat = _searcher([False])
        combat.context.tasker.stopping = True
        assert searcher.search() is False
        assert combat.context.actions == []

    def test_combat_ui_gone_aborts(self):
        """暂停键连续两次未命中 → 已经退出战斗，别再找了。"""
        searcher, _ = _searcher([False, False, False], in_combat=False)
        assert searcher.search() is False

    def test_failure_pushes_notify(self):
        """搜不到敌人要往 UI 播一条；搜到则保持安静。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        searcher = EnemySearcher(combat)
        searcher.MAX_TOTAL_S = 0.0  # 立刻超时
        combat.searcher = searcher

        assert combat._run_enemy_search() is False
        pushed = [p for p in combat.context.pipeline_overrides if "custom通知" in p]
        assert pushed, "失败时应通过 notify 推一条提示"

    def test_success_does_not_notify(self):
        combat = CombatTask(FakeContext(), _ScriptedCheck([True]))
        searcher = EnemySearcher(combat)
        searcher.PROBE_SETTLE_S = 0.0
        combat.searcher = searcher

        assert combat._run_enemy_search() is True
        assert not [p for p in combat.context.pipeline_overrides if "custom通知" in p]

    def test_turn_camera_every_n_rounds(self):
        searcher, combat = _searcher([False, False, False, True], TURN_EVERY=2)
        assert searcher.search() is True
        assert searcher.TURN_ACT in combat.context.actions


class TestSearchGate:
    """索敌门槛：进战先照常打，整场见不到血条、攒满窗口才停手去搜。"""

    def test_gate_not_shorter_than_retreat_confirm(self):
        """窗口不能短于「敌人没了」的确认口径，否则换波空窗就会把索敌叫起来。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        assert combat.SEARCH_GRACE_S == 10.0
        assert combat.SEARCH_GRACE_S >= combat.ENEMY_GONE_CONFIRM_S

    def test_no_search_inside_window(self):
        """窗口没用完：不搜，照常打。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        combat.SEARCH_GRACE_S = 5.0
        combat._combat_started_at = time.monotonic()

        assert combat._should_search_enemy() is False

    def test_search_after_window_without_bar(self):
        """整场没见过血条、窗口用完 → 停手搜。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        combat.SEARCH_GRACE_S = 0.0
        combat._combat_started_at = time.monotonic()

        assert combat._should_search_enemy() is True

    def test_no_search_once_bar_seen(self):
        """见过血条之后（清怪/换波）归 ENEMY_GONE_CONFIRM_S 管，这条不再触发。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        combat.SEARCH_GRACE_S = 0.0
        combat._combat_started_at = time.monotonic()
        combat._enemy_last_seen = time.monotonic()

        assert combat._should_search_enemy() is False

    def test_no_search_without_searcher(self):
        """SEARCH_ENABLED 关掉时退回「只打不搜」。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        combat.SEARCH_GRACE_S = 0.0
        combat._combat_started_at = time.monotonic()
        combat.searcher = None

        assert combat._should_search_enemy() is False

    def test_no_search_when_bar_read_broken(self):
        """血条识别本身在抛异常 → 这条轴不可信，别停手去搜。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([]))
        combat.SEARCH_GRACE_S = 0.0
        combat._combat_started_at = time.monotonic()
        combat._enemy_bar_read_broken = True

        assert combat._should_search_enemy() is False

    def test_search_success_refreshes_ui_clock(self):
        """搜索耗时不能算成「UI 丢失」——否则回循环第一个 tick 就退战。"""
        combat = CombatTask(FakeContext(), _ScriptedCheck([True]))
        searcher = EnemySearcher(combat)
        searcher.PROBE_SETTLE_S = 0.0
        combat.searcher = searcher
        combat._last_in_combat_time = time.monotonic() - 100.0

        assert combat._run_enemy_search() is True
        assert combat._last_in_combat_time > time.monotonic() - 1.0
        assert combat.combat_ui_visible is True

