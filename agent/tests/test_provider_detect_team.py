"""进战时用队友头像确定战前名单里的首发色位。"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from action.combat.core.provider import CombatCheck
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_ROSTER_NODE,
)

from test_support.fakes import FakeContext, FakeRecognitionResult

R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"


@dataclass
class _FakeCombat:
    frame: bytes | None = b"img"
    current_role_name: str = ""


def _context(attach: dict | None) -> FakeContext:
    context = FakeContext()
    if attach is not None:
        context.node_data[TEAM_ROSTER_NODE] = {"attach": attach}
    return context


def _attach(**overrides) -> dict:
    attach = {
        "R": R_CLS,
        "B": B_CLS,
        "Y": Y_CLS,
        "names": {"R": R_NAME, "B": B_NAME, "Y": Y_NAME},
        "source": "read",
    }
    attach.update(overrides)
    return attach


def _portraits(*labels):
    return FakeRecognitionResult(
        hit=True,
        filtered_results=[
            SimpleNamespace(cls_index=label, box=(1223, 179 + i * 114, 31, 30))
            for i, label in enumerate(labels)
        ],
    )


class TestDetectTeamFromRoster:
    def test_uses_pre_battle_roster(self):
        context = _context(_attach())
        combat = _FakeCombat()

        snapshot = CombatCheck().detect_team(context, combat)

        assert snapshot is not None
        assert snapshot.R == R_CLS
        assert snapshot.B == B_CLS
        assert snapshot.Y == Y_CLS
        assert snapshot.current == "R"
        assert combat.current_role_name == R_NAME

    @pytest.mark.parametrize(
        "labels, expected, name",
        [
            ((4, 2), "R", R_NAME),
            ((1, 3), "B", B_NAME),
            ((5, 0), "Y", Y_NAME),
            ((4,), "R", R_NAME),
            ((0, 1), "R", R_NAME),
            ((0, 2, 4), "R", R_NAME),
        ],
    )
    def test_starting_color(self, labels, expected, name):
        context = _context(_attach())
        context.recognition_map["进战队友头像"] = _portraits(*labels)
        combat = _FakeCombat()
        snapshot = CombatCheck().detect_team(context, combat)

        assert snapshot.current == expected
        assert combat.current_role_name == name
        assert [call["entry"] for call in context.recognition_calls] == ["进战队友头像"]
        assert context.check_role_calls == []

    def test_ambiguous_portrait(self):
        context = _context(_attach())
        result = _portraits(0, 4)
        result.filtered_results[1].box = result.filtered_results[0].box
        context.recognition_map["进战队友头像"] = result
        assert CombatCheck().detect_team(context, _FakeCombat()).current == "R"

    def test_pair_ignores_unlisted_color(self):
        context = _context(_attach(B=""))
        context.result_seq["进战队友头像"] = [_portraits(1), _portraits(0, 4)]
        check = CombatCheck()
        assert check.detect_team(context, _FakeCombat()).current == "Y"
        assert check.detect_team(context, _FakeCombat()).current == "R"

    def test_no_red_pair_uses_visible_blue_to_select_yellow(self):
        context = _context(_attach(R="", empty_colors=["R"]))
        context.recognition_map["进战队友头像"] = _portraits(5)
        combat = _FakeCombat()
        snapshot = CombatCheck().detect_team(context, combat)

        assert snapshot.current == "Y"
        assert snapshot.current_cls() == Y_CLS
        assert combat.current_role_name == Y_NAME

    def test_solo_side_slot_skips_portrait_detection(self):
        context = _context(_attach(R="", B="", source="read", empty_colors=["R", "B"]))
        combat = _FakeCombat()
        snapshot = CombatCheck().detect_team(context, combat)

        assert snapshot.current == "Y"
        assert snapshot.is_solo()
        assert combat.current_role_name == Y_NAME
        assert context.recognition_calls == []

    def test_cage_preset_with_generic_red_and_yellow_starter(self):
        context = _context(_attach(
            R=GENERIC_CLS_NAME, B="CrimsonWeave", Y="Startrail",
            names={"R": "森息", "B": "深红囚影", "Y": "芒星之迹"},
        ))
        context.result_seq["进战队友头像"] = [_portraits(4, 0), _portraits(2, 0)]
        combat = _FakeCombat()
        check = CombatCheck()
        assert check.detect_team(context, combat).current_cls() == "Startrail"
        assert combat.current_role_name == "芒星之迹"
        assert check.detect_team(context, combat).current_cls() == "CrimsonWeave"
        assert combat.current_role_name == "深红囚影"

    def test_battle_entry_does_not_consume_roster(self):
        """名单不按场消费：同一区连续挑战（囚笼 3 次）要复用同一份。"""
        context = _context(_attach())
        check = CombatCheck()

        first = check.detect_team(context, _FakeCombat())
        second = check.detect_team(context, _FakeCombat())

        assert first is not None and second is not None
        assert second.R == R_CLS and second.B == B_CLS and second.Y == Y_CLS
        assert context.node_data[TEAM_ROSTER_NODE]["attach"]["R"] == R_CLS

    def test_display_name_falls_back_to_cls_label_without_names(self):
        attach = _attach()
        attach.pop("names")
        context = _context(attach)
        combat = _FakeCombat()

        CombatCheck().detect_team(context, combat)

        assert combat.current_role_name  # 至少不是空串

    def test_solo_roster_is_accepted(self):
        context = _context(
            {
                "R": R_CLS,
                "B": "",
                "Y": "",
                "names": {"R": R_NAME, "B": "", "Y": ""},
                "source": "select",
            }
        )

        snapshot = CombatCheck().detect_team(context, _FakeCombat())

        assert snapshot is not None
        assert snapshot.is_solo() is True
        assert snapshot.R == R_CLS
        assert context.recognition_calls == []

    def test_untouched_default_roster_notifies(self):
        """节点还停在缺省值（source=generic、没有名字）= 本轮没人写过 → 播报。"""
        context = _context(
            {
                "R": GENERIC_CLS_NAME,
                "B": "",
                "Y": "",
                "names": {"R": "", "B": "", "Y": ""},
                "source": "generic",
            }
        )

        snapshot = CombatCheck().detect_team(context, _FakeCombat())

        assert snapshot is not None
        assert snapshot.R == GENERIC_CLS_NAME
        assert context.tasks, "缺省通用作战要播报"

    def test_preset_placeholder_roster_runs_generic_silently(self):
        """使用预设编队：R/B/Y 都是 GeneralFight，按通用跑但不播报。"""
        context = _context(
            {
                "R": GENERIC_CLS_NAME,
                "B": GENERIC_CLS_NAME,
                "Y": GENERIC_CLS_NAME,
                "names": {"R": "", "B": "", "Y": ""},
                "source": "preset",
            }
        )

        snapshot = CombatCheck().detect_team(context, _FakeCombat())

        assert snapshot is not None
        assert snapshot.R == GENERIC_CLS_NAME
        assert context.tasks == []


class TestDetectTeamFallback:
    def _assert_default(self, context: FakeContext, combat: _FakeCombat):
        snapshot = CombatCheck().detect_team(context, combat)
        assert snapshot is not None
        assert snapshot.R == GENERIC_CLS_NAME
        assert snapshot.B == ""
        assert snapshot.Y == ""
        assert snapshot.is_solo() is True
        assert context.tasks, "没读到编队要播报一条焦点消息"

    def test_missing_roster_falls_back_to_generic(self):
        self._assert_default(_context(None), _FakeCombat())

    def test_current_slot_empty_falls_back_to_generic(self):
        """名单里红位是空的（组不成队伍）→ 缺省通用作战。"""
        self._assert_default(
            _context(_attach(R="")),
            _FakeCombat(),
        )
