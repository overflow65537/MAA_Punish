"""队友首发：进战名单只留红位，局内加血上限不会被当成主角色阵亡（2026-12-12 11:49）。"""

from __future__ import annotations

from dataclasses import dataclass

from action.combat.core import field as field_mod
from action.combat.core import opening_switch as O
from action.combat.core.provider import BaseCombatCheck
from action.combat.core.session import CombatTask
from action.combat.core.team import GENERIC_CLS_NAME, TeamSnapshot
from test_support.fakes import FakeContext

R_CLS = "InverseCrown"


def _ctx(enabled: bool) -> FakeContext:
    ctx = FakeContext()
    ctx.node_data[O.OPENING_SWITCH_NODE] = {"attach": {"enabled": enabled}}
    return ctx


def _team(r=R_CLS, b="", y=GENERIC_CLS_NAME, current="R") -> TeamSnapshot:
    return TeamSnapshot(R=r, B=b, Y=y, current=current)


def test_keeps_only_red_when_switched():
    out = O.keep_main_only(_ctx(True), _team(b=GENERIC_CLS_NAME), True)
    assert (out.R, out.B, out.Y, out.current) == (R_CLS, "", "", "R")
    assert out.is_solo()


def test_main_started_first_also_keeps_only_red():
    # 主角色本来就首发（没切，返回 None）：同样只留红位
    out = O.keep_main_only(_ctx(True), _team(), None)
    assert out.is_solo() and out.current == "R"


def test_untouched_when_switch_failed_or_option_off_or_already_solo():
    team = _team()
    assert O.keep_main_only(_ctx(True), team, False) is team  # 切人没确认成功：按原流程
    assert O.keep_main_only(_ctx(False), team, True) is team  # 没开队友首发
    solo = _team(y="")
    assert O.keep_main_only(_ctx(True), solo, True) is solo
    assert O.keep_main_only(_ctx(True), None, True) is None
    no_red = _team(r="")
    assert O.keep_main_only(_ctx(True), no_red, True) is no_red


@dataclass
class _Check(BaseCombatCheck):
    snapshot: TeamSnapshot
    hp: tuple = (100, 13512)

    def in_combat(self, context, combat) -> bool:
        return True

    def in_outer_interface(self, context, combat) -> bool:
        return False

    def detect_team(self, context, combat):
        return self.snapshot

    def read_hp_pair(self, context, combat):
        return self.hp


def _sample(combat: CombatTask, pair) -> bool:
    combat.combat_check.hp = pair
    combat.field.sample_hp()
    return combat.field.process()


def test_hp_max_buff_is_not_death_with_recruited_teammate_on_roster(monkeypatch):
    # 11:49：名单 R=超刻 / Y=通用作战，上限 13512 -> 14158（加成）被判成 R 阵亡，之后按通用战斗打
    scans = []
    monkeypatch.setattr(field_mod, "detect_current_role", lambda *a, **k: scans.append(k) or ("未知", GENERIC_CLS_NAME))
    combat = CombatTask(_ctx(True), _Check(_team()))
    combat.frame = b"img"
    combat._opening_switched = True
    assert combat.load_team() is True
    assert combat.team.is_solo()

    _sample(combat, (100, 13512))
    assert _sample(combat, (100, 14158)) is False
    assert combat.field.dead_colors == set()
    assert combat.team.current == "R"
    assert scans == []


def test_without_fix_the_same_roster_marks_red_dead(monkeypatch):
    # 对照：不开队友首发（名单保留队友）时，同样的上限变化会被当成 R 阵亡——这正是要避开的
    monkeypatch.setattr(field_mod, "detect_current_role", lambda *a, **k: ("未知", GENERIC_CLS_NAME))
    combat = CombatTask(_ctx(False), _Check(_team()))
    combat.frame = b"img"
    assert combat.load_team() is True
    _sample(combat, (100, 13512))
    assert _sample(combat, (100, 14158)) is False
    assert combat.field.dead_colors == set()
    _sample(combat, (100, 14158))
    assert "R" in combat.field.dead_colors
