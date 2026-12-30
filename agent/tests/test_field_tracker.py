"""Tests for action.combat.core.field.FieldTracker（死亡换人跟随 / 上限表）。

语义（2026-12 重构）：

- 每 tick 只采样一次 (当前, 上限)；上限不变就绝不认人；
- 上限变了：自己发起的换人 → 记账 + 到位校验；非预期变化连续确认 → 上一角色阵亡（游戏自动
  换人）→ 标死旧色位 → 查上限表跟随（命中零识别）→ 唯一存活候选 → 编队内模板 → 通用。
"""

from __future__ import annotations

from dataclasses import dataclass

from action.combat.core import field as field_mod
from action.combat.core.provider import BaseCombatCheck
from action.combat.core.role_factory import create_role
from action.combat.core.session import CombatTask
from action.combat.core.team import GENERIC_CLS_NAME, TeamSnapshot
from test_support.fakes import FakeContext

R_CLS, B_CLS, Y_CLS = "InverseCrown", "Spectre", "Aeternion"
R_NAME, B_NAME, Y_NAME = "逆冕", "骇影", "不落日"


@dataclass
class _FixedTeamCheck(BaseCombatCheck):
    snapshot: TeamSnapshot
    hp: tuple[int | None, int | None] = (100, 1000)

    def in_combat(self, context, combat) -> bool:
        return True

    def in_outer_interface(self, context, combat) -> bool:
        return False

    def detect_team(self, context, combat):
        return self.snapshot

    def read_hp_pair(self, context, combat):
        return self.hp


def _snapshot(r=GENERIC_CLS_NAME, b="", y="") -> TeamSnapshot:
    return TeamSnapshot(R=r, B=b, Y=y, current="R")


def _combat(snapshot: TeamSnapshot, hp=(100, 1000)) -> CombatTask:
    context = FakeContext()
    check = _FixedTeamCheck(snapshot, hp)
    combat = CombatTask(context, check)
    combat.frame = b"img"
    assert combat.load_team() is True
    return combat


def _set_hp(combat: CombatTask, pair: tuple[int | None, int | None]) -> None:
    combat.combat_check.hp = pair


def _sample(combat: CombatTask, pair: tuple[int | None, int | None]) -> bool:
    _set_hp(combat, pair)
    combat.field.sample_hp()
    return combat.field.process()


def _no_scan(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def fake_detect(*_args, **kwargs):
        calls.append(kwargs)
        return "未知", GENERIC_CLS_NAME

    monkeypatch.setattr(field_mod, "detect_current_role", fake_detect)
    return calls


class TestBaseline:
    def test_first_sample_records_current_color_max(self):
        combat = _combat(_snapshot(R_CLS, B_CLS))

        assert _sample(combat, (100, 1000)) is False

        assert combat.field.hp_max_by_color == {"R": 1000}

    def test_same_max_does_nothing_and_never_scans(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))
        calls = _no_scan(monkeypatch)

        assert _sample(combat, (50, 1000)) is False
        assert calls == []
        assert combat.team is not None and combat.team.current == "R"

    def test_unreadable_max_is_ignored(self):
        combat = _combat(_snapshot(R_CLS))
        assert _sample(combat, (None, None)) is False
        assert combat.field.hp_max_by_color == {}


class TestExpectedSwitch:
    def test_records_target_color_max(self):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        combat.field.expect_switch_to("B")

        assert _sample(combat, (100, 2000)) is False

        assert combat.field.hp_max_by_color["B"] == 2000
        assert combat.field.dead_colors == set()

    def test_arrival_mismatch_is_reported_and_reidentified(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        combat.field._hp_max_by_color["B"] = 2000
        combat.field.expect_switch_to("B")
        monkeypatch.setattr(
            field_mod, "detect_current_role", lambda *_a, **_k: ("骇影", B_CLS)
        )

        handled = _sample(combat, (100, 3000))

        assert handled is True
        assert combat.team is not None and combat.team.current == "B"
        assert combat.field.hp_max_by_color["B"] == 3000


class TestDeathDebounce:
    def test_transient_changes_do_not_commit_or_scan(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))
        calls = _no_scan(monkeypatch)

        for max_hp in (2000, 1000, 2000, 3000, 2000):
            assert _sample(combat, (50, max_hp)) is False
            assert combat.field.process() is False  # 同一次采样不能确认两次
            assert combat.field.hp_current == 50
            assert combat.field.dead_colors == set()
            assert combat.field.hp_max_by_color == {"R": 1000}
            assert combat.get_current_role() is combat.roles["R"]
        assert calls == []

    def test_unreadable_sample_does_not_count_or_cancel(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        now = 10.0
        monkeypatch.setattr(field_mod.time, "monotonic", lambda: now)
        assert _sample(combat, (100, 2000)) is False
        assert _sample(combat, (None, None)) is False
        assert combat.field.dead_colors == set()
        now += 3.0
        assert _sample(combat, (90, 2000)) is True
        assert combat.field.dead_colors == {"R"}

    def test_expired_candidate_requires_another_sample(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        now = 10.0
        monkeypatch.setattr(field_mod.time, "monotonic", lambda: now)
        assert _sample(combat, (100, 2000)) is False
        now += 3.1
        assert _sample(combat, (90, 2000)) is False
        assert combat.field.dead_colors == set()
        assert _sample(combat, (80, 2000)) is True

    def test_expected_switch_discards_pending_death(self):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        assert _sample(combat, (100, 2000)) is False
        combat.field.adopt_color("B")
        combat.field.expect_switch_to("B")
        assert _sample(combat, (100, 3000)) is False
        assert combat.field.hp_max_by_color == {"R": 1000, "B": 3000}
        assert _sample(combat, (100, 2000)) is False
        assert combat.field.dead_colors == set()

    def test_new_battle_discards_pending_death(self):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        assert _sample(combat, (100, 2000)) is False
        combat.field.reset()
        _sample(combat, (100, 1000))
        assert _sample(combat, (100, 2000)) is False
        assert combat.field.dead_colors == set()


class TestDeathFollow:
    def test_unexpected_change_marks_previous_dead_and_follows_table(self):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))
        # 先学到 Y 的上限
        combat.field.expect_switch_to("Y")
        _sample(combat, (100, 2000))
        # 回到 R（自己切回来）
        combat.field.adopt_color("R")
        combat.field.expect_switch_to("R")
        _sample(combat, (100, 1000))

        # R 阵亡，游戏自动切回 Y
        assert _sample(combat, (100, 2000)) is False
        handled = _sample(combat, (100, 2000))

        assert handled is True
        assert "R" in combat.field.dead_colors
        assert combat.team is not None and combat.team.current == "Y"

    def test_solo_team_max_change_is_buff_not_death(self, monkeypatch):
        # 单人上场（厄愿潮声）：战斗中加上限的增益让上限一路涨，不能当成阵亡
        combat = _combat(_snapshot(R_CLS))
        _sample(combat, (100, 8822))
        calls = _no_scan(monkeypatch)

        assert _sample(combat, (100, 9077)) is False
        assert _sample(combat, (100, 9332)) is False

        assert calls == []
        assert combat.field.dead_colors == set()
        assert combat.team is not None and combat.team.current == "R"
        assert combat.field.hp_max_by_color == {"R": 9332}

    def test_last_alive_max_change_is_not_death(self, monkeypatch):
        # 其他色位都已阵亡：游戏同样无人可换
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))
        combat.field.mark_dead("B")
        combat.field.mark_dead("Y")
        calls = _no_scan(monkeypatch)

        assert _sample(combat, (100, 1255)) is False

        assert calls == []
        assert "R" not in combat.field.dead_colors
        assert combat.team is not None and combat.team.current == "R"

    def test_single_alive_candidate_adopted_without_recognition(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        calls = _no_scan(monkeypatch)

        assert _sample(combat, (100, 2000)) is False
        handled = _sample(combat, (100, 2000))

        assert handled is True
        assert calls == []
        assert "R" in combat.field.dead_colors
        assert combat.team is not None and combat.team.current == "B"
        assert combat.field.hp_max_by_color["B"] == 2000

    def test_scans_only_roster_cls_with_two_attacks_per_recognition(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))
        calls: list[dict] = []

        def fake_detect(*_args, **kwargs):
            kwargs["on_tick"]()
            calls.append(kwargs)
            return "骇影", B_CLS

        monkeypatch.setattr(field_mod, "detect_current_role", fake_detect)

        assert _sample(combat, (100, 2000)) is False
        handled = _sample(combat, (100, 2000))

        assert handled is True
        assert len(calls) == 1
        assert calls[0]["restrict_cls"] == [B_CLS, Y_CLS]
        assert calls[0]["prefer_cls"] == [B_CLS, Y_CLS]
        # 搜索盲发：两次普攻（闪避未命中）
        assert combat.context.actions[-2:] == ["攻击", "攻击"]
        assert combat.team is not None and combat.team.current == "B"

    def test_generic_candidates_adopt_first_and_record_best_effort(self):
        combat = _combat(
            _snapshot(GENERIC_CLS_NAME, GENERIC_CLS_NAME, GENERIC_CLS_NAME)
        )
        _sample(combat, (100, 1000))

        assert _sample(combat, (100, 2000)) is False
        handled = _sample(combat, (100, 2000))

        assert handled is True
        assert "R" in combat.field.dead_colors
        assert combat.team is not None and combat.team.current == "B"
        assert combat.field.hp_max_by_color["B"] == 2000

    def test_unknown_max_is_memoized(self, monkeypatch):
        """同一个「认不出的上限」只扫一次：两个不认识的角色来回换也不重复扫。"""
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))
        calls: list[int] = []

        def fake_detect(*_args, **_kwargs):
            calls.append(1)
            return "未知", GENERIC_CLS_NAME

        monkeypatch.setattr(field_mod, "detect_current_role", fake_detect)

        assert _sample(combat, (100, 2000)) is False
        assert _sample(combat, (100, 2000)) is True  # 不认识的 A
        assert len(calls) == 1
        assert 2000 in combat.field._unknown_hp_max

        assert _sample(combat, (100, 3000)) is False
        assert _sample(combat, (100, 3000)) is True  # 不认识的 B
        assert len(calls) == 2

        # 变回 A：上限已记忆，不再扫模板
        assert _sample(combat, (100, 2000)) is False
        assert _sample(combat, (100, 2000)) is False
        assert len(calls) == 2


class TestCollision:
    def test_same_max_on_two_colors_invalidates_both(self):
        """两个色位上限撞值：两边作废，不能拿上限当身份证据。"""
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 1000))  # R=1000
        combat.field.expect_switch_to("Y")
        _sample(combat, (100, 2000))  # Y=2000
        combat.field.expect_switch_to("B")

        # B 的上限也是 1000（与 R 撞值）
        assert _sample(combat, (100, 1000)) is False

        assert "R" not in combat.field.hp_max_by_color
        assert "B" not in combat.field.hp_max_by_color
        # Y 的 2000 不撞值，保留
        assert combat.field.hp_max_by_color.get("Y") == 2000


class TestDeadColors:
    def test_dead_color_is_not_a_switch_target(self, monkeypatch):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        combat.field.mark_dead("Y")
        monkeypatch.setattr(
            combat.combat_check,
            "detect_qte_colors",
            lambda *_a, **_k: ["B", "Y"],
        )

        target = combat.choose_switch_color(combat.roles["R"])

        assert target == "B"

    def test_dead_color_never_adopted_by_table(self):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        _sample(combat, (100, 5000))  # 基线：R=5000
        combat.field._hp_max_by_color.update({"Y": 2000, "B": 3000})
        combat.field.mark_dead("Y")

        assert _sample(combat, (100, 2000)) is False
        handled = _sample(combat, (100, 2000))

        assert handled is True
        assert combat.team is not None and combat.team.current != "Y"


class TestReset:
    def test_combat_end_clears_everything(self):
        combat = _combat(_snapshot(R_CLS, B_CLS))
        _sample(combat, (100, 1000))
        combat.field.mark_dead("B")

        combat.combat_end()

        assert combat.field.hp_max_by_color == {}
        assert combat.field.dead_colors == set()
        assert combat.field.role is None

    def test_generic_fallback_role_is_created_for_current_color(self):
        combat = _combat(_snapshot(GENERIC_CLS_NAME))
        assert combat.field.role is not None
        assert combat.field.role.cls_name == GENERIC_CLS_NAME

    def test_roles_are_built_for_every_filled_color(self):
        combat = _combat(_snapshot(R_CLS, B_CLS, Y_CLS))
        assert set(combat.roles) == {"R", "B", "Y"}
        assert all(isinstance(role, object) for role in combat.roles.values())
        assert create_role is not None
