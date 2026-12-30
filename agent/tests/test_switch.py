"""Tests for action.combat.core.switch."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from action.combat.core import switch
from action.combat.core.switch import (
    attempt_switch_to_color,
    click_qte_by_color,
    detect_visible_team_colors,
    search_action_tick,
)
from action.combat.qte_release import click_any_release_qte, click_release_qte_if_ready
from test_support.fakes import FakeContext, make_hit, make_miss, make_qte_hit


class TestSearchActionTick:
    """角色搜索的盲发：闪避判定 + 两次普攻（不消球、不放大招）。"""

    def test_default_is_dodge_check_plus_two_attacks(self):
        context = FakeContext()
        search_action_tick(context)
        assert context.actions == ["攻击", "攻击"]
        assert context.tasker.controller.clicks == []

    def test_dodges_then_attacks_when_warning_hits(self):
        context = FakeContext(recognition_map={"自动闪避": make_hit()})
        search_action_tick(context)
        assert context.actions == ["闪避", "攻击", "攻击"]

    def test_attack_count_is_configurable(self):
        context = FakeContext()
        search_action_tick(context, attack_count=1)
        assert context.actions == ["攻击"]


class TestDetectVisibleTeamColors:
    def test_sorts_by_vertical_position(self):
        context = FakeContext(
            recognition_map={
                "识别QTE": make_qte_hit(
                    (0, (0, 300, 40, 40)),
                    (4, (0, 100, 40, 40)),
                    (2, (0, 200, 40, 40)),
                ),
            }
        )
        assert detect_visible_team_colors(context, b"img") == ["B", "Y", "R"]
        assert len(context.recognition_calls) == 1

    def test_ready_teammate_can_locate_but_cannot_switch(self):
        hit = make_qte_hit((5, (0, 150, 40, 40)), (2, (0, 260, 40, 40)))
        ctx = switch_context(recognition_map={"识别QTE": hit})
        assert detect_visible_team_colors(ctx, b"img") == ["Y"]
        assert not click_qte_by_color(ctx, "B", b"img")
        assert click_qte_by_color(ctx, "Y", b"img")
        assert ctx.actions == ["qte2"]

    def test_raw_detections_cannot_override_filtered_targets(self):
        hit = make_qte_hit((4, (0, 150, 40, 40)))
        hit.all_results = [
            *hit.filtered_results,
            SimpleNamespace(cls_index=0, score=0.4, box=(0, 260, 40, 40)),
        ]
        ctx = switch_context(recognition_map={"识别QTE": hit})
        assert detect_visible_team_colors(ctx, b"img") == ["B"]
        assert not click_qte_by_color(ctx, "R", b"img")


class TestReleaseQte:
    def test_ready_only_in_requested_order_with_one_inference(self):
        hit = make_qte_hit(
            (0, (0, 100, 40, 40)),
            (3, (0, 200, 40, 40)),
            (5, (0, 300, 40, 40)),
        )
        ctx = FakeContext(recognition_map={"识别QTE": hit})
        assert click_any_release_qte(ctx, b"img") == "B"
        assert len(ctx.recognition_calls) == 1
        assert ctx.tasker.controller.clicks == [(20, 320)]
        assert click_any_release_qte(ctx, b"img", ("y", "B")) == "Y"
        assert ctx.tasker.controller.clicks[-1] == (20, 220)
        assert not click_release_qte_if_ready(ctx, "R", b"img")

    @pytest.mark.parametrize("color, index", [("R", 1), ("Y", 3), ("B", 5)])
    def test_single_ready_color(self, color, index):
        hit = make_qte_hit((index, (20, 30, 80, 80)))
        ctx = FakeContext(recognition_map={"识别QTE": hit})
        assert click_release_qte_if_ready(ctx, color, b"img")
        assert ctx.tasker.controller.clicks == [(60, 70)]
        assert not detect_visible_team_colors(ctx, b"img")


def switch_context(**kwargs):
    ctx = FakeContext(**kwargs)
    ctx.recognition_map["换人区位置"] = SimpleNamespace(hit=True, box=(1171, 136, 84, 184))
    return ctx


class TestClickQteByColor:
    def test_clicks_when_qte_visible(self):
        context = switch_context(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        assert click_qte_by_color(context, "R", b"img", burst=2) is True
        assert context.actions == ["qte1", "qte1"]

    def test_returns_false_when_qte_missing(self):
        context = switch_context(recognition_map={"识别QTE": make_miss()})
        assert click_qte_by_color(context, "R", b"img") is False
        assert not context.actions


class TestAttemptSwitchToColor:
    def test_already_arrived_returns_true_without_qte_click(self, monkeypatch):
        context = switch_context()
        monkeypatch.setattr(
            switch,
            "is_switch_arrived",
            lambda _ctx, _img, cls_name: cls_name == "Spectre",
        )
        assert attempt_switch_to_color(context, "R", "Spectre") is True
        assert not context.actions

    def test_returns_false_when_qte_not_found(self, monkeypatch):
        context = switch_context(recognition_map={"识别QTE": make_miss()})
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args: False)
        assert attempt_switch_to_color(context, "R", "Spectre") is False

    def test_succeeds_after_qte_click(self, monkeypatch):
        context = switch_context(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        calls = {"n": 0}

        def fake_arrived(_ctx, _img, cls_name):
            calls["n"] += 1
            return calls["n"] >= 2 and cls_name == "Spectre"

        monkeypatch.setattr(switch, "is_switch_arrived", fake_arrived)
        monkeypatch.setattr(switch.time, "monotonic", lambda: 0.0)
        monkeypatch.setattr(switch.time, "sleep", lambda _s: None)

        assert attempt_switch_to_color(
            context,
            "R",
            "Spectre",
            verify_timeout=5.0,
            poll_interval=0.01,
        ) is True
        assert context.actions == ["qte1"]

    def test_times_out_when_never_arrives(self, monkeypatch):
        context = switch_context(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args: False)

        clock = {"t": 0.0}

        def monotonic():
            clock["t"] += 1.0
            return clock["t"]

        monkeypatch.setattr(switch.time, "monotonic", monotonic)
        monkeypatch.setattr(switch.time, "sleep", lambda _s: None)

        assert (
            attempt_switch_to_color(
                context,
                "R",
                "Spectre",
                verify_timeout=2.0,
                poll_interval=0.01,
            )
            is False
        )


class TestAttemptSwitchGenericTarget:
    """泛用目标（无 attack_template）走「目标色 QTE 消失 + 短兜底」，不跑 12s。"""

    def test_uses_qte_disappearance_not_templates(self, monkeypatch):
        context = switch_context()
        context.result_seq["识别QTE"] = [
            make_qte_hit((0, (100, 200, 40, 40))),
            make_qte_hit((4, (100, 200, 40, 40))),
        ]
        arrived_calls = {"n": 0}

        def fake_arrived(*_args, **_kwargs):
            arrived_calls["n"] += 1
            return False

        monkeypatch.setattr(switch, "is_switch_arrived", fake_arrived)

        assert attempt_switch_to_color(context, "R", "GeneralFight") is True
        assert arrived_calls["n"] == 0  # 泛用目标不做模板到位判定
        assert context.actions == ["qte1"]

    def test_timeout_assumes_arrived_without_long_wait(self, monkeypatch):
        context = switch_context(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        clock = {"t": 0.0}

        def monotonic():
            clock["t"] += 0.4
            return clock["t"]

        monkeypatch.setattr(switch.time, "monotonic", monotonic)
        monkeypatch.setattr(switch.time, "sleep", lambda _s: None)

        assert attempt_switch_to_color(context, "R", "GeneralFight") is True
        # 1.5s 兜底 + 0.5s 重点间隔，不会像旧逻辑那样连点 12s
        assert 0 < context.actions.count("qte1") <= switch._GENERIC_MAX_CLICKS

    def test_returns_false_when_qte_missing(self):
        context = switch_context(recognition_map={"识别QTE": make_miss()})
        assert attempt_switch_to_color(context, "R", "GeneralFight") is False


class TestSwitchInput:
    def test_uses_detected_slot_and_retries_until_arrival(self, monkeypatch):
        ctx = switch_context(
            recognition_map={"识别QTE": make_qte_hit((4, (1220, 188, 25, 25)))}
        )
        arrived = iter((False, False, True))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_: next(arrived))
        assert attempt_switch_to_color(
            ctx, "B", "Spectre", attacker_callback=lambda: ctx.run_action("攻击"),
        )
        assert ctx.actions == ["攻击", "qte1", "攻击", "qte1"]
        assert not ctx.tasker.controller.clicks

    def test_generic_target_uses_lower_slot(self):
        ctx = switch_context()
        ctx.result_seq["识别QTE"] = [make_qte_hit((2, (1220, 281, 25, 26))), make_miss()]
        assert attempt_switch_to_color(ctx, "Y", "GeneralFight")
        assert ctx.actions == ["qte2"]
        assert not ctx.tasker.controller.clicks

    def test_locates_qte_on_selection_frame_and_verifies_on_new_frame(self, monkeypatch):
        ctx = switch_context()
        ctx.tasker.controller.image = b"after"

        ctx.recognition_map["识别QTE"] = make_qte_hit((4, (1220, 281, 25, 26)))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda _, image, cls: image == b"after")
        assert attempt_switch_to_color(ctx, "B", "Spectre", selection_frame=b"selected")
        assert ctx.actions == ["qte2"]
        assert ctx.tasker.controller.screencap_count == 1
        assert ctx.recognition_calls[0]["image"] == b"selected"


@pytest.mark.parametrize(
    "target_y, other_y, expected",
    [(300, 400, "qte1"), (185, 65, "qte2")],
)
def test_moved_pair_uses_same_detection_including_ready_teammate(target_y, other_y, expected):
    hit = make_qte_hit((5, (1000, other_y, 94, 90)), (0, (1050, target_y, 25, 25)))
    ctx = FakeContext(recognition_map={"识别QTE": hit})
    assert click_qte_by_color(ctx, "R", b"selected")
    assert ctx.actions == [expected]
    assert [c["entry"] for c in ctx.recognition_calls] == ["识别QTE"]
    assert ctx.tasker.controller.screencap_count == 0


@pytest.mark.parametrize("top, y, expected", [(240, 300, "qte1"), (20, 170, "qte2")])
def test_lone_qte_uses_layout_position(top, y, expected):
    ctx = FakeContext(recognition_map={
        "识别QTE": make_qte_hit((0, (1000, y, 20, 20))),
        "换人区位置": SimpleNamespace(hit=True, box=(950, top, 96, 184)),
    })
    assert click_qte_by_color(ctx, "R")
    assert ctx.actions == [expected]
    assert ctx.tasker.controller.screencap_count == 1


def test_lone_qte_without_a_layout_does_not_guess():
    ctx = FakeContext(recognition_map={"识别QTE": make_qte_hit((4, (100, 200, 40, 40)))})
    assert not click_qte_by_color(ctx, "B", b"selected")
    assert not ctx.actions
