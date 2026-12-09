"""Tests for the 「前往目标点」 navigator (action/combat/core/goal_nav.py)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from action.combat.core import goal_nav as G
from action.combat.core.goal_nav import GoalNavigator
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask

from test_support.fakes import FakeContext, make_hit, make_miss

PRESS = {"按下前进": "前", "按下左移": "左", "按下右移": "右", "按下后退": "后"}
RELEASE = {"松开前进": "前", "松开左移": "左", "松开右移": "右", "松开后退": "后"}


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(G.time, "monotonic", c.monotonic)
    monkeypatch.setattr(G.time, "sleep", c.sleep)
    return c


class _World(FakeContext):
    """假场景：标记横坐标 x、到目标点的距离 dist；按住的方向键随时间改变它们。

    - 按住「前」：dist 每秒减 6；同时按「左 / 右」：标记每秒向画面中线靠 300 px。
    - visible_after：只有满足条件（左右平移过 / 后退满若干秒）标记才进画面。
    """

    def __init__(self, clock: _Clock, *, x: int = 640, dist: float = 10.0, **cond: Any):
        super().__init__()
        self.clock = clock
        self.x = float(x)
        self.dist = dist
        self.cond = cond
        self.held: set[str] = set()
        self.log: list[str] = []
        self.moved_lr = False
        self.back_s = 0.0
        self._t = clock.now
        self.unknown_nodes: set[str] = set()

    def _advance(self) -> None:
        dt = self.clock.now - self._t
        self._t = self.clock.now
        if "前" in self.held:
            self.dist -= 6 * dt
            if "右" in self.held:
                self.x -= 300 * dt
            if "左" in self.held:
                self.x += 300 * dt
        if "后" in self.held:
            self.back_s += dt
            if self.cond.get("back_touch"):
                self.dist -= 6 * dt

    def _visible(self) -> bool:
        if self.cond.get("never"):
            return False
        if self.cond.get("blocked") and not self.moved_lr:
            return False
        if self.back_s < self.cond.get("need_back", 0.0):
            return False
        return 0 <= self.x < 1280 and self.dist > 0.5

    def frame(self) -> np.ndarray:
        self._advance()
        img = np.zeros((720, 1280, 3), np.uint8)
        if self._visible():
            x = int(self.x)
            img[200:240, x - 20 : x + 20] = (255, 255, 255)  # 白边
            img[212:228, x - 6 : x + 6] = (60, 100, 230)  # 橙色图案（BGR）
        return img

    def run_recognition(self, entry, image=None, pipeline_override=None):
        self._advance()
        self.recognition_calls.append({"entry": entry, "pipeline_override": pipeline_override})
        if entry == GoalNavigator.TEXT_NODE:
            return make_hit() if self.dist > 0 else make_miss()
        if entry == GoalNavigator.MARKER_NODE and self._visible():
            x = int(self.x)
            return make_hit((x - 20, 200, 40, 40))
        return make_miss()

    def run_action(self, entry, pipeline_override=None):
        self._advance()
        if entry in self.unknown_nodes:
            return None
        self.actions.append(entry)
        if entry in PRESS:
            self.held.add(PRESS[entry])
            self.log.append("+" + PRESS[entry])
            if PRESS[entry] in "左右":
                self.moved_lr = True
        elif entry in RELEASE:
            self.held.discard(RELEASE[entry])
            self.log.append("-" + RELEASE[entry])
        return True


class _Task:
    """GoalNavigator 只用到战斗会话的这几样东西。"""

    def __init__(self, ctx: _World) -> None:
        import logging

        self.context = ctx
        self.logger = logging.getLogger("test_goal_nav")
        self.frame: np.ndarray | None = None
        self.arrived = 0

    def _capture_frame(self) -> np.ndarray:
        self.frame = self.context.frame()
        return self.frame

    def on_goal_arrived(self) -> None:
        self.arrived += 1


def _run(nav: GoalNavigator, task: _Task, clock: _Clock, max_ticks: int = 400) -> str:
    """模拟战斗主循环：每 tick 截一帧再调 tick，直到到达或超时。"""
    result = ""
    for _ in range(max_ticks):
        task._capture_frame()
        result = nav.tick()
        if result == "timeout" or (task.context.dist <= 0 and not nav.active):
            break
        clock.now += 0.3
    return result


def _setup(clock: _Clock, **kw: Any) -> tuple[GoalNavigator, _Task, _World]:
    world = _World(clock, **kw)
    task = _Task(world)
    return GoalNavigator(task), task, world


class TestTrigger:
    def test_idle_without_prompt(self, clock):
        nav, task, world = _setup(clock, dist=0)
        task._capture_frame()
        assert nav.tick() == ""
        assert nav.active is False
        assert world.actions == []

    def test_prompt_checked_once_per_interval(self, clock):
        nav, task, world = _setup(clock, dist=0)
        task._capture_frame()
        nav.tick()
        nav.tick()
        texts = [c for c in world.recognition_calls if c["entry"] == nav.TEXT_NODE]
        assert len(texts) == 1

    def test_prompt_stops_attack_first(self, clock):
        nav, task, world = _setup(clock)
        task._capture_frame()
        assert nav.tick() == "handled"
        assert world.actions[:2] == ["松开攻击", "松开闪避"]


class TestWalk:
    def test_walks_straight_to_centered_marker(self, clock):
        nav, task, world = _setup(clock, x=650)
        _run(nav, task, clock)
        assert task.arrived == 1
        assert nav.active is False
        assert world.log[0] == "+前"
        assert "+左" not in world.log and "+右" not in world.log
        assert world.held == set()

    def test_steers_toward_offset_marker(self, clock):
        nav, task, world = _setup(clock, x=1000)
        _run(nav, task, clock)
        assert task.arrived == 1
        assert "+右" in world.log
        assert world.held == set()

    def test_tracking_uses_few_templates_near_last_size(self, clock):
        nav, task, world = _setup(clock, x=640, dist=3)
        _run(nav, task, clock)
        tracks = [
            c["pipeline_override"][nav.MARKER_NODE]["recognition"]["param"]
            for c in world.recognition_calls
            if c["entry"] == nav.MARKER_NODE and c["pipeline_override"]
        ]
        small = [p for p in tracks if p["roi"] != list(nav.SEARCH_ROI)]
        assert small, "走路途中应只在上次位置附近跟踪"
        assert all(len(p["template"]) <= 5 for p in small)


class TestSearch:
    def test_strafe_reveals_blocked_marker(self, clock):
        nav, task, world = _setup(clock, blocked=True)
        _run(nav, task, clock)
        assert task.arrived == 1
        assert world.log[:2] == ["+左", "-左"]
        assert "+后" not in world.log

    def test_backs_off_when_strafing_does_not_help(self, clock):
        nav, task, world = _setup(clock, need_back=3.0)
        _run(nav, task, clock)
        assert task.arrived == 1
        assert world.log[:6] == ["+左", "-左", "+右", "-右", "+后", "-后"]
        # 后退途中看到标记就停：没有退满 6 秒
        assert 3.0 <= world.back_s < 6.0

    def test_touching_marker_while_backing_counts_as_arrival(self, clock):
        nav, task, world = _setup(clock, never=True, back_touch=True, dist=8)
        _run(nav, task, clock)
        assert task.arrived == 1
        assert world.held == set()

    def test_times_out_and_releases_keys(self, clock):
        nav, task, world = _setup(clock, never=True, dist=1e9)
        assert _run(nav, task, clock) == "timeout"
        assert world.held == set()
        assert nav.active is False


class TestSafety:
    def test_disables_when_move_node_missing(self, clock):
        nav, task, world = _setup(clock)
        world.unknown_nodes.add("按下前进")
        task._capture_frame()
        nav.tick()
        assert nav.disabled is True
        task._capture_frame()
        assert nav.tick() == ""

    def test_rejects_hit_without_marker_colors(self, clock):
        nav, task, world = _setup(clock)
        plain = np.full((720, 1280, 3), 255, np.uint8)  # 纯白：模板命中也不算
        assert nav._find_marker(plain) is None


class _AlwaysInCombat(CombatCheck):
    def in_combat(self, context, combat) -> bool:
        return True

    def read_current_hp(self, context, combat) -> int | None:
        return 100

    def in_outer_interface(self, context, combat) -> bool:
        return False


class TestSessionIntegration:
    def test_arrival_restarts_retreat_timer(self):
        combat = CombatTask(FakeContext(), _AlwaysInCombat())
        combat._combat_started_at = 1.0
        combat._retreat_active = True
        combat.on_goal_arrived()
        assert combat._retreat_active is False
        assert combat._combat_started_at > 1.0

    def test_combat_end_resets_navigator(self):
        combat = CombatTask(FakeContext(), _AlwaysInCombat())
        combat.goal_nav.active = True
        combat.combat_end()
        assert combat.goal_nav.active is False
