"""Tests for action.combat.core.team."""

from __future__ import annotations

from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_ROSTER_NODE,
    TeamSnapshot,
    default_team_snapshot,
    is_placeholder_cls,
    is_team_roster_consumed,
    load_team_names_from_context,
    load_team_roster_from_context,
    mark_team_roster_consumed,
    publish_team_roster,
    role_display_name_to_cls,
)

from test_support.fakes import FakeContext


class TestRoleDisplayNameToCls:
    def test_known_role(self):
        assert role_display_name_to_cls("露西亚·逆冕") == "InverseCrown"

    def test_trial_prefix_stripped(self):
        assert role_display_name_to_cls("[试用]露西亚·逆冕") == "InverseCrown"

    def test_empty_returns_empty(self):
        assert role_display_name_to_cls(None) == ""
        assert role_display_name_to_cls("") == ""
        assert role_display_name_to_cls("[试用]") == ""


class TestTeamSnapshot:
    def test_from_dict_valid(self):
        snap = TeamSnapshot.from_dict(
            {"R": "InverseCrown", "B": "Spectre", "Y": "", "current": "R"}
        )
        assert snap is not None
        assert snap.current_cls() == "InverseCrown"
        assert snap.filled_colors() == ("R", "B")
        assert snap.is_solo() is False

    def test_from_dict_missing_field_returns_none(self):
        assert TeamSnapshot.from_dict({"R": "InverseCrown", "B": "", "Y": ""}) is None

    def test_from_dict_invalid_current_returns_none(self):
        assert (
            TeamSnapshot.from_dict(
                {"R": "InverseCrown", "B": "", "Y": "", "current": "X"}
            )
            is None
        )

    def test_from_dict_empty_current_color_cls_returns_none(self):
        assert (
            TeamSnapshot.from_dict(
                {"R": "", "B": "Spectre", "Y": "", "current": "R"}
            )
            is None
        )

    def test_solo_and_helpers(self):
        snap = TeamSnapshot.solo("Hyperreal", current="B")
        assert snap.cls_at("B") == "Hyperreal"
        assert snap.is_solo() is True
        assert snap.other_colors() == ("R", "Y")
        assert snap.other_filled_colors() == ()

    def test_cls_at_invalid_color_raises(self):
        snap = TeamSnapshot.solo("Hyperreal")
        try:
            snap.cls_at("Z")
            assert False, "expected KeyError"
        except KeyError:
            pass


class TestTeamRosterContext:
    def test_publish_and_load_roundtrip(self):
        context = FakeContext()
        roster = {"R": "InverseCrown", "B": "Spectre", "Y": "Aeternion"}
        publish_team_roster(context, roster, source="select")

        attach = context.pipeline_overrides[-1][TEAM_ROSTER_NODE]["attach"]
        assert {color: attach[color] for color in ("R", "B", "Y")} == roster
        assert attach["source"] == "select"
        assert attach["consumed"] is False
        assert load_team_roster_from_context(context) == roster

    def test_publish_writes_names_when_given(self):
        context = FakeContext()
        publish_team_roster(
            context,
            {"R": "InverseCrown", "B": "", "Y": ""},
            names={"R": "露西亚·逆冕", "B": "", "Y": ""},
        )
        attach = context.pipeline_overrides[-1][TEAM_ROSTER_NODE]["attach"]
        assert attach["names"] == {"R": "露西亚·逆冕", "B": "", "Y": ""}
        assert load_team_names_from_context(context) == {
            "R": "露西亚·逆冕",
            "B": "",
            "Y": "",
        }

    def test_publish_without_names_keeps_names_out_of_patch(self):
        context = FakeContext()
        publish_team_roster(context, {"R": "InverseCrown", "B": "", "Y": ""})
        attach = context.pipeline_overrides[-1][TEAM_ROSTER_NODE]["attach"]
        assert "names" not in attach

    def test_consumed_marker_roundtrip(self):
        context = FakeContext()
        publish_team_roster(context, {"R": "InverseCrown", "B": "", "Y": ""})
        assert is_team_roster_consumed(context) is False

        mark_team_roster_consumed(context)

        assert is_team_roster_consumed(context) is True
        # 只加标记，不动名单本身（attach 是按 key merge）
        assert load_team_roster_from_context(context) == {
            "R": "InverseCrown",
            "B": "",
            "Y": "",
        }

    def test_load_returns_none_when_attach_missing(self):
        context = FakeContext()
        assert load_team_roster_from_context(context) is None

    def test_load_returns_none_when_all_empty(self):
        context = FakeContext(
            node_data={TEAM_ROSTER_NODE: {"attach": {"R": "", "B": "", "Y": ""}}}
        )
        assert load_team_roster_from_context(context) is None


class TestRosterPlaceholderAndDefaults:
    def test_placeholder_detection(self):
        assert is_placeholder_cls("") is True
        assert is_placeholder_cls(None) is True
        assert is_placeholder_cls(GENERIC_CLS_NAME) is True
        assert is_placeholder_cls("InverseCrown") is False

    def test_default_snapshot_is_solo_generic(self):
        snap = default_team_snapshot()
        assert snap.R == GENERIC_CLS_NAME
        assert snap.B == ""
        assert snap.Y == ""
        assert snap.current == "R"
        assert snap.is_solo() is True

    def test_load_names_default_empty(self):
        assert load_team_names_from_context(FakeContext()) == {
            "R": "",
            "B": "",
            "Y": "",
        }
