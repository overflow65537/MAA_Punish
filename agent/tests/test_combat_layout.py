"""战斗布局偏移应同时作用于识别和触控，键盘操作保留用户的键位。"""

import json
from types import SimpleNamespace

import numpy as np

from action.basics.InterfaceZone import LoadRoiZone as layout
from action.combat.actions.CombatActions import CombatActions
from action.combat.actions.signal_ball_layout import slot_index_from_box
from action.combat.actions.signal_ball_vision import detect_balls
from test_support.fakes import FakeContext


def test_cached_layout_shifts_fixed_touches_and_composite_regions(tmp_path, monkeypatch):
    ctx = FakeContext()
    offset = [-70, -40, 0, 0]
    path = tmp_path / "layout.json"
    path.write_text(json.dumps({
        "signal_zone": {"hit": True, "offset": [-70, -40, 3, -5]},
        "atk_zone": {"hit": True, "offset": [25, -14, 3, -5]},
        "switch_zone": {"hit": False, "offset": offset},
    }), encoding="utf-8")
    monkeypatch.setattr(layout, "offset_path", lambda _: path)
    part = {"recognition": {"type": "ColorMatch", "param": {"roi": [100, 80, 5, 2]}}}
    ctx.node_data.update({
        "按下3号球": {"action": {"param": {"target": [1003, 500]}}},
        "消球8": {"action": {"param": {"target": [460, 500]}}},
        "破渊_三颗白球": {"recognition": {"param": {"all_of": [part, "引用"]}}},
        "按下攻击": {"action": {"type": "KeyDown", "param": {"key": 72}}},
        "长按攻击": {"action": {"param": {"begin": [1200, 620], "end": [1200, 620]}}},
        "qte1": {"action": {"param": {"target": [1208, 154]}}},
    })
    ctx.tasker.resource.node_list = list(ctx.node_data)
    layout.LoadRoiZone().apply_offsets(ctx, "test")

    applied = ctx.pipeline_overrides[-1]
    for name in ("按下3号球", "消球8"):
        assert applied[name]["action"]["param"]["target_offset"] == offset
    parts = applied["破渊_三颗白球"]["recognition"]["param"]["all_of"]
    assert parts[0]["recognition"]["param"]["roi_offset"] == offset
    assert parts[1] == "引用"
    assert "roi_offset" not in part["recognition"]["param"]
    drag = applied["长按攻击"]["action"]["param"]
    assert drag["begin_offset"] == drag["end_offset"] == [25, -14, 0, 0]
    assert "按下攻击" not in applied
    assert "qte1" not in applied


def test_shifted_signal_bar_uses_same_slots_for_hsv_projection_and_templates():
    ctx = FakeContext()
    ctx.recognition_map["信号球区位置"] = SimpleNamespace(hit=True, box=(330, 370, 880, 75))
    actions = CombatActions(ctx)
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[382:418, 1132:1168] = (0, 0, 255)
    image[382:418, 372:408] = (255, 0, 0)
    balls = actions._observations(image)
    assert balls == ["red", None, None, None, None, None, None, "blue"]
    cfg = actions._ball_layout(image)
    assert [b.color for b in detect_balls(image, cfg)] == ["red", "blue"]
    assert slot_index_from_box((372, 382, 36, 36), cfg.offset) == 7
    assert len(ctx.recognition_calls) == 1
    assert ctx.tasker.controller.screencap_count == 0
