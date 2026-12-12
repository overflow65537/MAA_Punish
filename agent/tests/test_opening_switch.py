"""开局切回红位：队友首发时进战先切到主角色（红位），之后照旧单人作战。"""

from __future__ import annotations

import json
from pathlib import Path

from action.combat.core import opening_switch as O
from test_support.fakes import FakeContext

ROOT = Path(__file__).resolve().parents[2]


def _ctx(enabled: bool | None, roster_r: str = "Lamia") -> FakeContext:
    ctx = FakeContext()
    if enabled is not None:
        ctx.node_data[O.OPENING_SWITCH_NODE] = {"attach": {"enabled": enabled}}
    ctx.node_data["战斗队伍色位"] = {"attach": {"R": roster_r, "B": "", "Y": ""}}
    return ctx


def _patch(monkeypatch, *frames):
    """每次截图依次返回 frames 里的可见色位（从上到下），最后一帧一直重复。"""
    seq = [list(f) for f in frames]
    monkeypatch.setattr(
        O, "detect_visible_team_colors", lambda ctx, image=None: seq.pop(0) if len(seq) > 1 else seq[0]
    )
    monkeypatch.setattr(O.time, "sleep", lambda s: None)


def test_disabled_or_missing_node_does_nothing(monkeypatch):
    _patch(monkeypatch, ["R", "Y"])
    for ctx in (_ctx(False), _ctx(None)):
        assert O.opening_switch_to_red(ctx) is None
        assert ctx.actions == []


def test_skip_when_red_not_in_switch_area(monkeypatch):
    # 主角色已在场 / 没带队友：换人区没有红位头像
    _patch(monkeypatch, ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is None
    assert ctx.actions == []


def test_red_on_top_uses_qte1(monkeypatch):
    # 2026-12-11 16:18：蓝位首发，红在上、黄在下 → qte1（PC 的 Q）
    _patch(monkeypatch, ["R", "Y"], ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is True
    assert ctx.actions == ["qte1"]


def test_red_below_uses_qte2(monkeypatch):
    _patch(monkeypatch, ["B", "R"], ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is True
    assert ctx.actions == ["qte2"]


def test_retries_until_red_leaves_switch_area(monkeypatch):
    _patch(monkeypatch, ["R", "Y"], ["R", "Y"], ["R", "Y"], ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is True
    assert ctx.actions == ["qte1", "qte1", "qte1"]


def test_switch_failure_is_reported_not_raised(monkeypatch):
    _patch(monkeypatch, ["R", "Y"])
    clock = iter(range(0, 100))
    monkeypatch.setattr(O.time, "monotonic", lambda: next(clock))
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is False
    assert 0 < len(ctx.actions) <= O.TIMEOUT + 1


def test_switch_area_hidden_is_not_success(monkeypatch):
    # 2026-12-12 09:41：按 1 次后换人区整个没显示（看不到红位）就算成功，实际还是队友在场。
    # 现在要看得到队友头像且连续两次一致才算；红位头像又出来就再按
    _patch(monkeypatch, ["R", "Y"], [], ["R", "Y"], ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is True
    assert ctx.actions == ["qte1", "qte1"]


def test_needs_two_matching_frames(monkeypatch):
    # 只闪一帧「没有红位」不算：第二次又看到红位就继续按
    _patch(monkeypatch, ["R", "Y"], ["B", "Y"], ["R", "Y"], ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is True
    assert ctx.actions == ["qte1", "qte1"]


def test_waits_for_switch_area_at_start(monkeypatch):
    # 进战时换人区还没显示：先等它出来，再按红位所在的位置
    _patch(monkeypatch, [], ["B", "R"], ["B", "Y"])
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is True
    assert ctx.actions == ["qte2"]


def test_switch_area_never_shows_skips(monkeypatch):
    _patch(monkeypatch, [])
    clock = iter(range(0, 100))
    monkeypatch.setattr(O.time, "monotonic", lambda: next(clock))
    ctx = _ctx(True)
    assert O.opening_switch_to_red(ctx) is None
    assert ctx.actions == []


def test_errors_never_break_combat(monkeypatch):
    def boom(ctx, image=None):
        raise RuntimeError("x")

    monkeypatch.setattr(O, "detect_visible_team_colors", boom)
    assert O.opening_switch_to_red(_ctx(True)) is False


def test_task_option_enables_the_node_and_node_defaults_off():
    nodes = json.loads(
        (ROOT / "resource/base/pipeline/Roguelike_2/Roguelike_2.jsonc").read_text(encoding="utf-8")
    )
    assert nodes[O.OPENING_SWITCH_NODE]["attach"] == {"enabled": False}
    task = json.loads((ROOT / "tasks" / "厄愿潮声.json").read_text(encoding="utf-8"))
    assert "厄愿潮声队友首发" in task["task"][0]["option"]
    opt = task["option"]["厄愿潮声队友首发"]
    yes = next(c for c in opt["cases"] if c["name"] == "Yes")
    assert yes["pipeline_override"][O.OPENING_SWITCH_NODE] == {"attach": {"enabled": True}}
