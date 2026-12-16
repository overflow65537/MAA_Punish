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

from test_support.fakes import FakeContext, make_hit, make_miss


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
                "切换红色QTE": make_hit((0, 300, 40, 40)),
                "切换蓝色QTE": make_hit((0, 100, 40, 40)),
                "切换黄色QTE": make_hit((0, 200, 40, 40)),
            }
        )
        assert detect_visible_team_colors(context, b"img") == ["B", "Y", "R"]


def switch_context(**kwargs):
    ctx = FakeContext(**kwargs)
    ctx.recognition_map["换人区位置"] = SimpleNamespace(hit=True, box=(1171, 136, 84, 184))
    return ctx


class TestClickQteByColor:
    def test_clicks_when_qte_visible(self):
        context = switch_context(
            recognition_map={"切换红色QTE": make_hit((100, 200, 40, 40))}
        )
        assert click_qte_by_color(context, "R", b"img", burst=2) is True
        assert context.actions == ["qte1", "qte1"]

    def test_returns_false_when_qte_missing(self):
        context = switch_context(recognition_map={"切换红色QTE": make_miss()})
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
        context = switch_context(recognition_map={"切换红色QTE": make_miss()})
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args: False)
        assert attempt_switch_to_color(context, "R", "Spectre") is False

    def test_succeeds_after_qte_click(self, monkeypatch):
        context = switch_context(
            recognition_map={"切换红色QTE": make_hit((100, 200, 40, 40))}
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
            recognition_map={"切换红色QTE": make_hit((100, 200, 40, 40))}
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
        context = switch_context(
            recognition_map={"切换红色QTE": make_hit((100, 200, 40, 40))}
        )
        seen = {"n": 0}

        def fake_recognize(_ctx, _color, _image):
            seen["n"] += 1
            return make_hit((100, 200, 40, 40)) if seen["n"] == 1 else None

        arrived_calls = {"n": 0}

        def fake_arrived(*_args, **_kwargs):
            arrived_calls["n"] += 1
            return False

        monkeypatch.setattr(switch, "_recognize_qte", fake_recognize)
        monkeypatch.setattr(switch, "is_switch_arrived", fake_arrived)

        assert attempt_switch_to_color(context, "R", "GeneralFight") is True
        assert arrived_calls["n"] == 0  # 泛用目标不做模板到位判定
        assert context.actions == ["qte1"]

    def test_timeout_assumes_arrived_without_long_wait(self, monkeypatch):
        context = switch_context(
            recognition_map={"切换红色QTE": make_hit((100, 200, 40, 40))}
        )
        monkeypatch.setattr(
            switch, "_recognize_qte", lambda *_args, **_kwargs: make_hit()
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
        context = switch_context(recognition_map={"切换红色QTE": make_miss()})
        assert attempt_switch_to_color(context, "R", "GeneralFight") is False


class TestSwitchInput:
    def test_uses_detected_slot_and_retries_until_arrival(self, monkeypatch):
        ctx = switch_context(recognition_map={"切换蓝色QTE": make_hit((1220, 188, 25, 25))})
        arrived = iter((False, False, True))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_: next(arrived))
        assert attempt_switch_to_color(
            ctx, "B", "Spectre", attacker_callback=lambda: ctx.run_action("攻击"),
        )
        assert ctx.actions == ["攻击", "qte1", "攻击", "qte1"]
        assert not ctx.tasker.controller.clicks

    def test_generic_target_uses_lower_slot(self):
        ctx = switch_context()
        ctx.result_seq["切换黄色QTE"] = [make_hit((1220, 281, 25, 26)), make_miss()]
        assert attempt_switch_to_color(ctx, "Y", "GeneralFight")
        assert ctx.actions == ["qte2"]
        assert not ctx.tasker.controller.clicks

    def test_locates_qte_on_selection_frame_and_verifies_on_new_frame(self, monkeypatch):
        ctx = switch_context()
        ctx.tasker.controller.image = b"after"

        def recognize(context, color, image):
            return make_hit((1220, 281, 25, 26)) if image == b"selected" else None

        monkeypatch.setattr(switch, "_recognize_qte", recognize)
        monkeypatch.setattr(switch, "is_switch_arrived", lambda _, image, cls: image == b"after")
        assert attempt_switch_to_color(ctx, "B", "Spectre", selection_frame=b"selected")
        assert ctx.actions == ["qte2"]
        assert ctx.tasker.controller.screencap_count == 1


@pytest.mark.parametrize(
    "target_y, other_y, expected",
    [(300, 400, "qte1"), (185, 65, "qte2")],
)
def test_moved_pair_uses_same_detection_including_ready_teammate(target_y, other_y, expected):
    target = SimpleNamespace(box=(1050, target_y, 25, 25), cls_index=0, score=0.95)
    other = SimpleNamespace(box=(1000, other_y, 94, 90), cls_index=5, score=0.88)
    hit = SimpleNamespace(hit=True, best_result=target, all_results=[other, target])
    ctx = FakeContext(recognition_map={"切换红色QTE": hit})
    assert click_qte_by_color(ctx, "R", b"selected")
    assert ctx.actions == [expected]
    assert [c["entry"] for c in ctx.recognition_calls] == ["切换红色QTE"]
    assert ctx.tasker.controller.screencap_count == 0


@pytest.mark.parametrize("top, y, expected", [(240, 300, "qte1"), (20, 170, "qte2")])
def test_lone_qte_uses_layout_position(top, y, expected):
    ctx = FakeContext(recognition_map={
        "切换红色QTE": make_hit((1000, y, 20, 20)),
        "换人区位置": SimpleNamespace(hit=True, box=(950, top, 96, 184)),
    })
    assert click_qte_by_color(ctx, "R")
    assert ctx.actions == [expected]
    assert ctx.tasker.controller.screencap_count == 1


def test_lone_qte_without_a_layout_does_not_guess():
    ctx = FakeContext(recognition_map={"切换蓝色QTE": make_hit()})
    assert not click_qte_by_color(ctx, "B", b"selected")
    assert not ctx.actions
