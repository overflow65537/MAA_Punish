"""战斗布局偏移应同时作用于识别和触控，键盘操作保留用户的键位。"""

import json
from types import SimpleNamespace

import numpy as np

from action.basics.InterfaceZone import LoadRoiZone as layout
from action.combat.core import layout as battle_layout
from action.combat.actions.CombatActions import CombatActions
from action.combat.actions.signal_ball_layout import slot_index_from_box
from action.combat.actions.signal_ball_vision import detect_balls
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult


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


def _touch_skeleton(ctx: FakeContext) -> None:
    """触发自动布局所需的最小节点集合（触控布局）。"""
    ctx.node_data.update({
        "攻击": {"action": {"type": "Click", "param": {"target": [1200, 620]}}},
        "长按攻击": {
            "action": {
                "type": "Swipe",
                "param": {"begin": [1200, 620], "end": [1200, 620]},
            }
        },
        "闪避": {"action": {"type": "Click", "param": {"target": [1048, 620]}}},
        "技能": {"action": {"type": "Click", "param": {"target": [915, 690]}}},
        "消球1": {"action": {"type": "Click", "param": {"target": [1220, 500]}}},
        "qte1": {"action": {"type": "Click", "param": {"target": [1208, 154]}}},
        "索敌": {"action": {"type": "Click", "param": {"target": [1110, 385]}}},
        "检查闪避": {
            "recognition": {
                "type": "TemplateMatch",
                "param": {"roi": [950, 567, 171, 131]},
            }
        },
        "检查血量": {
            "recognition": {"type": "OCR", "param": {"roi": [19, 15, 190, 29]}}
        },
        "技能_能量条": {
            "recognition": {
                "type": "ColorMatch",
                "param": {"roi": [15, 49, 290, 32]},
            }
        },
        "战斗中": {
            "recognition": {
                "type": "TemplateMatch",
                "param": {"roi": [1100, 0, 180, 100]},
            }
        },
        "点击作战开始_速通": {
            "recognition": {
                "type": "OCR",
                "param": {"roi": [976, 640, 194, 56], "expected": "作战开始"},
            }
        },
    })
    ctx.tasker.resource.node_list = list(ctx.node_data)


def test_auto_layout_detects_inset_hud_offsets():
    ctx = FakeContext()
    ctx.node_data["攻击"] = {"action": {"type": "Click", "param": {"target": [1200, 620]}}}
    ctx.recognition_map["战斗中"] = FakeRecognitionResult(
        hit=True, best_result=FakeBestResult(box=(1146, 26, 58, 49))
    )
    ctx.recognition_map["检查血量"] = FakeRecognitionResult(
        hit=True, best_result=FakeBestResult(box=(73, 21, 103, 18), text="10113/10113")
    )
    result = battle_layout.detect_battle_layout(ctx, image=object())
    assert result == battle_layout.BattleLayout(right_dx=-45, left_dx=48)

    ctx.recognition_map["检查血量"] = FakeRecognitionResult(hit=False)
    fallback = battle_layout.detect_battle_layout(ctx, image=object())
    assert fallback == battle_layout.BattleLayout(right_dx=-45, left_dx=45)


def test_auto_layout_shifts_touch_targets_and_hud_rois():
    ctx = FakeContext()
    _touch_skeleton(ctx)
    result = battle_layout.apply_battle_layout(
        ctx, battle_layout.BattleLayout(right_dx=-45, left_dx=48)
    )
    expected = [-45, 0, 0, 0]
    for name in ("攻击", "闪避", "技能", "消球1", "qte1", "索敌"):
        assert result[name]["action"]["param"]["target_offset"] == expected
    for name in ("检查闪避", "战斗中"):
        assert result[name]["recognition"]["param"]["roi_offset"] == expected
    for name in ("检查血量", "技能_能量条"):
        assert result[name]["recognition"]["param"]["roi_offset"] == [48, 0, 0, 0]
    assert "点击作战开始_速通" not in result
    assert "走位_前进" not in result


def test_auto_layout_keeps_standard_and_cached_custom_layouts():
    ctx = FakeContext()
    _touch_skeleton(ctx)
    assert battle_layout.apply_battle_layout(ctx, battle_layout.BattleLayout()) == {}
    assert ctx.pipeline_overrides == []

    # 用户缓存布局（非零 target_offset）已生效时，不再覆盖已映射的 zone 节点
    ctx = FakeContext()
    _touch_skeleton(ctx)
    ctx.node_data["攻击"]["action"]["param"]["target_offset"] = [-70, 0, 0, 0]
    result = battle_layout.apply_battle_layout(
        ctx, battle_layout.BattleLayout(right_dx=-45, left_dx=48)
    )
    assert "攻击" not in result
    assert "检查血量" in result
    assert "战斗中" in result


def test_auto_layout_skips_keyboard_actions():
    ctx = FakeContext()
    _touch_skeleton(ctx)
    ctx.node_data["攻击"] = {"action": {"type": "ClickKey", "param": {"key": 74}}}
    result = battle_layout.apply_battle_layout(
        ctx, battle_layout.BattleLayout(right_dx=-45, left_dx=48)
    )
    assert result == {}
