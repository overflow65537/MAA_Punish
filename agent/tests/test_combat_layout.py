"""战斗布局偏移应同时作用于识别和触控，键盘操作保留用户的键位。"""

import json
from types import SimpleNamespace

import numpy as np
from maa.define import Rect

from action.basics.InterfaceZone import LoadRoiZone as layout
from action.combat.actions.CombatActions import CombatActions
from action.combat.actions.energy_vision import energy_bar_value
from action.combat.actions.signal_ball_layout import (
    slot_index_from_box,
    slots_from_roi,
)
from action.combat.actions.signal_ball_vision import (
    detect_balls,
    detect_balls_slotwise,
)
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
        "信号球区位置": {
            "recognition": {
                "type": "DirectHit",
                "param": {"roi": [436, 476, 809, 49]},
            }
        },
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
    # 球色识别几何节点与球栏同属 signal_zone，一次校准同时平移它。
    assert applied["信号球区位置"]["recognition"]["param"]["roi_offset"] == [
        -70,
        -40,
        3,
        -5,
    ]
    drag = applied["长按攻击"]["action"]["param"]
    assert drag["begin_offset"] == drag["end_offset"] == [25, -14, 0, 0]
    assert "按下攻击" not in applied
    assert "qte1" not in applied


def test_shifted_signal_bar_uses_same_slots_for_hsv_projection_and_templates():
    ctx = FakeContext()
    # 校准后的有效 ROI（相对标准带左移 70、上移 100）；Python 不再保留第二套槽心表。
    ctx.recognition_map["信号球区位置"] = SimpleNamespace(
        hit=True, box=(366, 376, 809, 49)
    )
    actions = CombatActions(ctx)
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[382:418, 1132:1168] = (0, 0, 255)
    image[382:418, 372:408] = (255, 0, 0)
    balls = actions._observations(image)
    assert balls == ["red", None, None, None, None, None, None, "blue"]
    slots = actions._ball_layout(image)
    assert slots.centers[0] == (1150, 400) and slots.centers[7] == (390, 400)
    assert [b.color for b in detect_balls(image, slots)] == ["red", "blue"]
    assert slot_index_from_box((372, 382, 36, 36), slots) == 7
    assert len(ctx.recognition_calls) == 1
    assert ctx.tasker.controller.screencap_count == 0


def test_missing_signal_roi_disables_ball_vision_without_guessing_geometry():
    ctx = FakeContext()
    actions = CombatActions(ctx)
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    assert actions._observations(image) == []
    assert [call["entry"] for call in ctx.recognition_calls] == ["信号球区位置"]


def test_snapshot_energy_value_comes_from_pipeline_hsv_match():
    ctx = FakeContext()
    ctx.recognition_map["信号球区位置"] = SimpleNamespace(
        hit=True, box=(436, 476, 809, 49)
    )
    ctx.recognition_map["必杀能量条_数值"] = SimpleNamespace(
        hit=True,
        best_result=SimpleNamespace(box=(15, 52, 122, 20), count=1234),
    )
    actions = CombatActions(ctx)
    snapshot = actions.build_snapshot(np.zeros((720, 1280, 3), dtype=np.uint8))

    assert snapshot.energy_value == 60
    assert any(call["entry"] == "必杀能量条_数值" for call in ctx.recognition_calls)


def _paint_disk(image, center, color, radius=15):
    cx, cy = center
    yy, xx = np.mgrid[0 : image.shape[0], 0 : image.shape[1]]
    mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= radius * radius
    image[mask] = color


def test_rect_box_from_recognition_drives_ball_vision():
    ctx = FakeContext()
    ctx.recognition_map["信号球区位置"] = SimpleNamespace(
        hit=True, box=Rect(436, 476, 809, 49)
    )
    actions = CombatActions(ctx)
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    _paint_disk(image, (1220, 500), (0, 0, 255))  # 1 号槽红球

    assert actions._observations(image) == [
        "red",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]


def test_slotwise_geometry_comes_only_from_roi():
    standard_slots = slots_from_roi((436, 476, 809, 49))
    calibrated_slots = slots_from_roi((391, 476, 809, 49))

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    _paint_disk(image, calibrated_slots.centers[0], (0, 255, 255))  # yellow
    _paint_disk(image, calibrated_slots.centers[3], (0, 0, 255))  # red
    _paint_disk(image, calibrated_slots.centers[7], (255, 0, 0))  # blue
    # 避让布局必须由校准 ROI 承担；默认标准 ROI 不再自动尝试 -45px 槽心。
    assert detect_balls_slotwise(image, standard_slots) == []
    calibrated = detect_balls_slotwise(image, calibrated_slots)
    calibrated_seq = [None] * 8
    for obs in calibrated:
        calibrated_seq[obs.slot] = obs.color
    assert calibrated_seq == ["yellow", None, None, "red", None, None, None, "blue"]

    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    _paint_disk(image, standard_slots.centers[0], (255, 0, 0))  # blue
    _paint_disk(image, standard_slots.centers[7], (0, 0, 255))  # red
    standard = detect_balls_slotwise(image, standard_slots)
    standard_seq = [None] * 8
    for obs in standard:
        standard_seq[obs.slot] = obs.color
    assert standard_seq == ["blue", None, None, None, None, None, None, "red"]


def test_slot_index_from_box_uses_effective_roi_centers():
    for slots in (
        slots_from_roi((436, 476, 809, 49)),
        slots_from_roi((391, 476, 809, 49)),
    ):
        for idx, (cx, cy) in enumerate(slots.centers):
            box = (cx - 28, cy - 28, 56, 56)
            assert slot_index_from_box(box, slots) == idx


def test_energy_bar_value_handles_shifted_left_hud():
    standard = SimpleNamespace(
        hit=True, best_result=SimpleNamespace(box=(15, 52, 122, 20))
    )
    shifted = SimpleNamespace(
        hit=True, best_result=SimpleNamespace(box=(60, 52, 122, 20))
    )
    assert energy_bar_value(standard) == energy_bar_value(shifted) == 60


def test_joystick_zone_map_only_lists_movement_nodes():
    expected = {
        "走位_前进",
        "移动_鲸律星屿",
        "移动_经典舱室",
        "移动_庭梨栖雪",
        "移动_岁雪新宵",
        "移动_蔚蓝之夏",
        "移动_云海空岛",
        "移动_漫花清夏",
    }
    assert set(layout.LoadRoiZone().JOYSTICK_ROI_ZONE) == expected
    from action.basics.InterfaceZone import roi_zone_classify

    zone_map = roi_zone_classify.build_node_zone_map()
    assert {
        name for name, zone in zone_map.items() if zone == "joystick_zone"
    } == expected


def test_cached_layout_shifts_joystick_movement_targets(tmp_path, monkeypatch):
    ctx = FakeContext()
    path = tmp_path / "layout.json"
    path.write_text(
        json.dumps(
            {"joystick_zone": {"hit": True, "offset": [57, 0, 0, 0]}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(layout, "offset_path", lambda _: path)
    ctx.node_data.update(
        {
            "走位_前进": {
                "action": {
                    "type": "TouchDown",
                    "param": {"target": [186, 490], "contact": 1},
                }
            },
            "走位_停": {
                "action": {"type": "TouchUp", "param": {"contact": 1}}
            },
            "移动_鲸律星屿": {
                "recognition": {
                    "type": "And",
                    "param": {"all_of": ["识别文字颜色", "识别_鲸律星屿"]},
                },
                "action": {
                    "type": "Swipe",
                    "param": {"begin": [281, 451], "end": [281, 451]},
                },
            },
            "移动_蔚蓝之夏": {
                "action": {
                    "type": "Swipe",
                    "param": {"begin": [100, 480], "end": [100, 480]},
                }
            },
        }
    )
    ctx.tasker.resource.node_list = list(ctx.node_data)
    layout.LoadRoiZone().apply_offsets(ctx, "test")

    applied = ctx.pipeline_overrides[-1]
    assert applied["走位_前进"]["action"]["param"]["target_offset"] == [57, 0, 0, 0]
    assert "走位_停" not in applied
    for name in ("移动_鲸律星屿", "移动_蔚蓝之夏"):
        param = applied[name]["action"]["param"]
        assert param["begin_offset"] == param["end_offset"] == [57, 0, 0, 0]


def test_capture_roi_zones_records_joystick_offset(tmp_path, monkeypatch):
    from action.basics.InterfaceZone import ReadRoiZone as read_zone
    from action.basics.InterfaceZone.roi_zone_controller import zones_for

    zones = zones_for("adb")
    assert [key for key, _, _ in zones].count("joystick_zone") == 1
    assert not any(key == "joystick_zone" for key, _, _ in zones_for("win32"))

    ctx = FakeContext()
    for key, node, default in zones:
        box = tuple(default)
        if key == "joystick_zone":
            box = (152, 442, 183, 184)
        ctx.recognition_map[node] = SimpleNamespace(hit=True, box=box)

    path = tmp_path / "adb_zone_offset.json"
    monkeypatch.setattr(read_zone, "offset_path", lambda _: path)
    assert read_zone.capture_roi_zones(ctx, "adb") is True

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["joystick_zone"] == {
        "default": [95, 442, 183, 184],
        "recognized": [152, 442, 183, 184],
        "offset": [57, 0, 0, 0],
        "hit": True,
    }
    assert all(zone["hit"] for zone in data.values())


def test_adb_cache_without_joystick_zone_must_be_recollected(tmp_path, monkeypatch):
    from action.basics.InterfaceZone import roi_zone_controller as controller

    path = tmp_path / "adb_zone_offset.json"
    monkeypatch.setattr(controller, "offset_path", lambda _: path)
    old_cache = {"atk_zone": {"hit": True, "offset": [0, 0, 0, 0]}}
    path.write_text(json.dumps(old_cache), encoding="utf-8")
    assert controller.cache_is_ready("adb") is False
    assert controller.cache_is_ready("win32") is True

    old_cache["joystick_zone"] = {"hit": True, "offset": [45, 0, 0, 0]}
    path.write_text(json.dumps(old_cache), encoding="utf-8")
    assert controller.cache_is_ready("adb") is True
