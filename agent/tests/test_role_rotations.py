"""从编队角色名到按键节点，逐帧回放各角色的轮切。"""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.core.team import TEAM_ROSTER_NODE, publish_team_roster, role_display_name_to_cls
from test_support.fakes import FakeContext, make_hit, make_miss


NAMES = {"21号·森息": "Feral", "渡边·尘铭": "Epitaph", "万事·明晰梦": "LucidDreamer"}
COLORS = {"r": "red", "b": "blue", "y": "yellow", "-": None}


def make_role(name, *, solo=False):
    context = FakeContext()
    cls = role_display_name_to_cls(name)
    assert cls == {**NAMES, "阿德莱德·破渊": "Adelaide"}[name]
    context.node_data[TEAM_ROSTER_NODE] = {
        "attach": {"R": cls, "B": "" if solo else "Startrail", "Y": "", "source": "read"}
    }
    combat = CombatTask(context, CombatCheck())
    assert combat.load_team()
    role = combat.get_current_role()
    assert type(role).__name__ == cls
    assert tick(role) == ["锁定视角"]
    return role


def tick(role, balls="", *, ready=False, energy=0, image=None):
    combat = role.combat
    context = combat.context
    start = len(context.actions)
    combat.frame = b"frame" if image is None else image
    combat.snapshot = BattleSnapshot(
        ball_sequence=tuple(COLORS[c] for c in balls),
        ball_count=len(balls.replace("-", "")),
        energy_ready=ready,
        energy_value=energy,
    )
    role.perform()
    assert context.tasker.controller.screencap_count == 0
    return context.actions[start:]


def test_feral_opens_field_then_pursues_twice_before_ult():
    role = make_role("21号·森息")
    assert tick(role, "brrry") == ["消球2"]
    assert tick(role, "bbby") == ["消球4"]
    assert tick(role) == ["攻击"] * 4
    assert tick(role, "bbb", ready=True) == ["消球1"]
    assert tick(role) == ["攻击"] * 4
    assert tick(role, ready=True) == ["长按攻击"]
    assert tick(role, ready=True) == ["技能"]
    assert role.phase == "confirm"
    tick(role)
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"
    assert role._pursuits == 0


def keycap(image, x, y):
    image[y-5:y+6, x-5:x+6] = 255
    image[y-4:y+4, x] = 0


def pc_frame():
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    keycap(image, 1054, 683)
    return image


def test_feral_full_on_entry_skips_triples(monkeypatch):
    role = make_role("21号·森息")
    image = pc_frame()
    image[622:633, 617:663] = (235, 120, 153)
    partial = pc_frame()
    partial[622:633, 617:625] = (235, 120, 153)
    capture = fire_frames(role, monkeypatch, image, partial, pc_frame(), partial, pc_frame(), pc_frame())
    clock = Mock(side_effect=[i / 4 for i in range(50)])
    monkeypatch.setattr("action.combat.roles._rotation.time.monotonic", clock)
    assert tick(role, "rybybby", image=image) == ["按下攻击", "松开攻击"]
    assert capture.call_count == 6
    assert tick(role, ready=True, image=image) == ["技能"]
    assert tick(role, image=np.zeros_like(image)) == []
    assert role.phase == "confirm"
    tick(role, image=image)
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def test_feral_stalled_release_closes_gap_instead_of_repeating_hold(monkeypatch):
    role = make_role("21号·森息")
    image = pc_frame()
    image[622:633, 617:663] = (235, 120, 153)
    fire_frames(role, monkeypatch, image, image)
    clock = Mock(side_effect=[1, 1, 1, 7, 8, 8, 8, 14])
    monkeypatch.setattr("action.combat.roles._rotation.time.monotonic", clock)
    assert tick(role, "yyyrb", image=image) == ["按下攻击", "松开攻击"]
    assert tick(role, "yyyrb", image=image) == ["消球1"]
    assert tick(role, "rb", image=image) == ["消球1"]
    assert tick(role, "b", image=image) == ["攻击"] * 4
    assert tick(role, "b", image=image) == ["按下攻击", "松开攻击"]


def test_cutscene_false_ready_does_not_repeat_ult():
    role = make_role("万事·明晰梦")
    image = pc_frame()
    role.combat.frame = image
    role.finish()
    cutscene = np.full_like(image, 255)
    assert not role.action.build_snapshot(cutscene).energy_ready
    for _ in range(4):
        assert tick(role, ready=True, image=cutscene) == []
    assert role.phase == "confirm"
    assert tick(role, image=image) == []
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def torch_image(marks, stars):
    image = pc_frame()
    keycap(image, 1035, 547)
    for x in (580, 643, 705)[:marks]:
        image[623:630, x-7:x+7] = (74, 40, 235)
    for x in (1207, 1121, 1035)[:stars]:
        image[452:466, x-5:x+5] = 250
    return image


def test_adelaide_uses_stored_echo_before_farming(monkeypatch):
    role = make_role("阿德莱德·破渊")
    empty = torch_image(0, 0)
    capture = fire_frames(role, monkeypatch, torch_image(2, 0), empty, pc_frame(), torch_image(1, 0), empty, empty)
    assert tick(role, image=torch_image(3, 0)) == ["按下3号球", "松开3号球"]
    assert capture.call_count == 6
    assert tick(role, image=empty, ready=True) == ["技能"]
    assert tick(role, image=empty) == []
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def test_adelaide_torch_single_ult(monkeypatch):
    role = make_role("阿德莱德·破渊")
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.adelaide.time.monotonic", clock)
    empty = torch_image(0, 3)
    assert tick(role, image=empty) == ["消球2"]
    clock.return_value = 10.6
    assert tick(role, image=empty) == []
    clock.return_value = 11.1
    assert tick(role, image=torch_image(0, 2)) == ["攻击"] * 3
    for start in (12, 13):
        clock.return_value = start
        assert tick(role, image=empty) == ["消球3"]
        clock.return_value = start + 0.5
        assert tick(role, image=torch_image(1, 0)) == []
        fire_frames(role, monkeypatch, torch_image(1, 1), empty, empty)
        assert tick(role, image=torch_image(3, 0)) == ["按下3号球", "松开3号球"]
    assert tick(role, image=empty, ready=True) == ["技能"]
    assert tick(role, image=empty) == []
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"
    assert "消球1" not in role.combat.context.actions


def test_adelaide_releases_on_lost_frame(monkeypatch):
    role = make_role("阿德莱德·破渊")
    fire_frames(role, monkeypatch, None)
    assert tick(role, image=torch_image(3, 0)) == ["按下3号球", "松开3号球"]
    assert role.phase == "idle"


def test_adelaide_touch_uses_long_press(monkeypatch):
    role = make_role("阿德莱德·破渊")
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.adelaide.time.monotonic", clock)
    assert tick(role) == ["消球2"]
    clock.return_value = 12
    assert tick(role) == ["消球3"]
    clock.return_value = 13
    assert tick(role) == ["长按3号球"]


def test_feral_partial_charge_and_bridge():
    role = make_role("21号·森息")
    image = pc_frame()
    image[622:633, 617:649] = (235, 120, 153)
    role.phase = "release"
    assert tick(role, "rybybby", image=image) == ["消球4"]
    assert tick(role, "rybbby", image=image) == ["消球3"]


def test_feral_beam_is_not_a_full_gauge():
    role = make_role("21号·森息")
    image = pc_frame()
    image[600:660, 605:670] = (247, 104, 167)
    assert tick(role, "bybryy", image=image) == ["消球3"]
    assert tick(role, "byryy", image=image) == ["消球3"]
    assert tick(role, "byyy", image=image) == ["消球2"]


def test_pc_snapshot_stops_at_missing_key_in_colored_scene():
    role = make_role("21号·森息")
    image = pc_frame()
    image[478:522] = (255, 0, 0)
    for x in (1207, 1121, 949):
        keycap(image, x, 539)
    frame = role.action.build_snapshot(image)
    assert frame.ball_count == 2
    assert frame.ball_sequence == ("blue", "blue")
    assert not frame.energy_ready


def test_epitaph_separates_skills_and_waits_for_red_slots():
    role = make_role("渡边·尘铭")
    assert tick(role, "yyy") == ["消球1"]
    assert tick(role, "bbb", energy=15) == ["技能"]
    assert tick(role, "bbb", ready=True) == ["消球1"]
    for _ in range(3):
        assert tick(role, "rrrr", ready=True) == ["消球1"]
        assert tick(role, "r") == ["攻击"]
        assert tick(role, "r") == ["消球1"]
    assert tick(role, "rrr", ready=True) == ["技能"]
    tick(role, "yyy")
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def test_epitaph_no_red_target_does_not_count_as_burn():
    role = make_role("渡边·尘铭")
    for _ in range(4):
        tick(role, "rrr")
        tick(role, "r")
        assert tick(role, ready=True) == ["攻击"]
    assert "技能" not in role.combat.context.actions


@pytest.mark.parametrize("triples, duration", [(1, 2650), (2, 680)])
def test_lucid_dreamer_calibrates_then_reloads(triples, duration):
    role = make_role("万事·明晰梦", solo=True)
    for _ in range(triples):
        assert tick(role, "rbbb", ready=True) == ["消球2"]
    context = role.combat.context
    context.run_action = Mock(wraps=context.run_action)
    assert tick(role, "r") == ["长按闪避"]
    patch = context.run_action.call_args.kwargs["pipeline_override"]
    assert patch["长按闪避"]["action"]["param"]["duration"] == duration
    assert "长按闪避" not in context.node_data
    assert tick(role, "r") == ["长按攻击"]
    assert tick(role, "r") == ["消球1"]
    assert tick(role, "r") == ["长按攻击"]
    assert tick(role, "r") == ["消球1"]
    assert tick(role, "r") == ["消球1"]
    assert tick(role, "r") == ["长按攻击"]
    assert tick(role, ready=True) == ["技能"]
    tick(role)
    assert role.phase == "idle"
    assert not role.combat.telemetry.switch_requests


def show_calibration_icon(image):
    keycap(image, 1207, 539)
    icon = image[480:530, 1182:1232]
    icon[18:23, 5:13] = 235
    icon[5:12, 21:24] = 230
    icon[37:43, 36:42] = 160


def fire_frames(role, monkeypatch, *images):
    capture = Mock()
    capture.return_value.wait.return_value.get.side_effect = images
    monkeypatch.setattr(role.combat.context.tasker.controller, "post_screencap", capture)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.sleep", lambda _: None)
    return capture


def full_stacks():
    image = pc_frame()
    show_calibration_icon(image)
    digits = [
        "..###...###.", "######.#####", "....##.#..##",
        "....##.#..##", "..###..#..##", "...##.##..##",
        "#...#.##..##", "##..#.##..##", ".###...####.",
    ]
    image[622:631, 634:646][np.array([list(row) for row in digits]) == "#"] = (240, 210, 70)
    return image


def test_lucid_dreamer_uses_existing_calibration_and_ends_on_30(monkeypatch):
    role = make_role("万事·明晰梦")
    image = pc_frame()
    image[600:607, 637:644] = (240, 210, 70)
    for x in (614, 666):
        image[655:660, x-2:x+3] = (240, 210, 70)
    context = role.combat.context
    context.run_action = Mock(wraps=context.run_action)
    assert tick(role, "rbbb", image=image) == ["长按闪避"]
    patch = context.run_action.call_args.kwargs["pipeline_override"]
    assert patch["长按闪避"]["action"]["param"]["duration"] == 680
    assert role.phase == "check_calibration"
    assert tick(role, "r", image=image, ready=True) == []
    show_calibration_icon(image)
    capture = fire_frames(role, monkeypatch, image, full_stacks(), image)
    assert tick(role, "r", image=image, ready=True) == ["按下攻击", "松开攻击"]
    assert capture.call_count == 2
    assert tick(role, "r", image=full_stacks(), ready=True) == ["技能"]



def test_lucid_dreamer_recovers_if_red_disappears():
    role = make_role("万事·明晰梦")
    for balls in ("ryyy", "r", "r"):
        tick(role, balls)
    for _ in range(3):
        assert tick(role, "-bbb") == ["攻击"]
    tick(role)
    assert role.phase == "idle"


def test_lucid_dreamer_holds_through_reload_and_waits_for_last_round(monkeypatch):
    role = make_role("万事·明晰梦")
    empty = pc_frame()
    show_calibration_icon(empty)
    last = empty.copy()
    last[600:607, 637:644] = (230, 244, 64)
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    shifted = empty.copy()
    shifted[595:602, 632:639] = (230, 244, 64)
    role.combat.context.recognition_map["自动闪避"] = make_hit()
    capture = fire_frames(
        role, monkeypatch, last, pc_frame(), empty, shifted, empty, last,
        empty, empty, last, full_stacks(),
    )
    assert tick(role, "r", image=last, ready=True) == ["按下攻击", "消球1", "松开攻击"]
    assert role.combat.telemetry.ball_eliminations == 1
    assert capture.call_count == 10
    assert role.phase == "finisher"


def test_lucid_dreamer_releases_on_capture_error(monkeypatch):
    role = make_role("万事·明晰梦")
    image = pc_frame()
    show_calibration_icon(image)
    fire_frames(role, monkeypatch, RuntimeError("capture failed"))
    with pytest.raises(RuntimeError, match="capture failed"):
        tick(role, image=image)
    assert role.combat.context.actions[-2:] == ["按下攻击", "松开攻击"]


def test_lucid_dreamer_timeout_releases_attack(monkeypatch):
    role = make_role("万事·明晰梦")
    image = pc_frame()
    show_calibration_icon(image)
    clock = Mock(side_effect=[1, 1, 1, 1, 9])
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    fire_frames(role, monkeypatch, image)
    assert tick(role, image=image) == ["按下攻击", "松开攻击"]


@pytest.mark.parametrize("loaded", [False, True])
def test_lucid_dreamer_unconfirmed_mode_only_retries_once(monkeypatch, loaded):
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    role = make_role("万事·明晰梦")
    image = pc_frame()
    if loaded:
        image[600:655, 612:668] = (240, 210, 70)
    for x in (614, 666):
        image[655:660, x-2:x+3] = (240, 210, 70)
    keycap(image, 1207, 539)
    image[480:530, 1182:1232] = 245
    assert tick(role, "r", image=image) == ["长按闪避"]
    assert tick(role, "r", image=image) == []
    clock.return_value = 10.4
    assert tick(role, "r", image=image) == ["长按闪避"]
    clock.return_value = 10.8
    assert tick(role, "r", image=image) == []
    assert role.phase == "idle"
    assert role._volleys == 0


def test_lucid_dreamer_fires_when_retry_enters_calibration(monkeypatch):
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    role = make_role("万事·明晰梦")
    image = pc_frame()
    image[600:607, 637:644] = (240, 210, 70)
    assert tick(role, "rbbb", image=image) == ["消球2"]
    assert tick(role, "r", image=image) == ["长按闪避"]
    clock.return_value = 10.4
    assert tick(role, "r", image=image) == ["长按闪避"]
    show_calibration_icon(image)
    fire_frames(role, monkeypatch, full_stacks())
    assert tick(role, "r", image=image) == ["按下攻击", "松开攻击"]
    assert role.phase == "finisher"


@pytest.mark.parametrize("name", NAMES)
def test_invalid_slots_stop_and_failed_action(name, monkeypatch):
    role = make_role(name)
    assert tick(role, "---b") == ["攻击"] * 3
    monkeypatch.setattr(role.action, "ball_elimination_target", lambda _: SimpleNamespace(success=False))
    tick(role, "bbb")
    assert role.phase == "farm"
    role.combat.context.tasker.stopping = True
    assert tick(role, "rrr", ready=True) == []


@pytest.mark.parametrize("name", NAMES)
def test_persistent_ready_never_switches_or_spams_ult(name):
    role = make_role(name)
    role.finish()
    for _ in range(3):
        tick(role, ready=True)
    assert role.phase == "idle"
    assert role.combat.context.actions[-1] == "攻击"
    assert role.combat.context.actions.count("技能") == 3


def test_failed_hold_does_not_continue_to_volley(monkeypatch):
    role = make_role("万事·明晰梦")
    tick(role, "rbbb")
    monkeypatch.setattr(role.combat.context, "run_action", lambda *a, **k: None)
    tick(role, "r")
    assert role.phase == "idle"


def test_no_switch_when_disabled():
    role = make_role("渡边·尘铭")
    role.combat.SWITCH_DISABLED = True
    role.finish()
    tick(role)
    assert role.phase == "idle"


@pytest.mark.parametrize("name", NAMES)
def test_lost_triples_can_still_finish(name):
    role = make_role(name)
    for _ in range(9):
        tick(role, "r", ready=True)
    assert role.phase == "confirm"


@pytest.mark.parametrize(
    "outgoing, incoming",
    [
        ("21号·森息", "阿德莱德·破渊"),
        ("阿德莱德·破渊", "万事·明晰梦"),
        ("万事·明晰梦", "渡边·尘铭"),
        ("渡边·尘铭", "21号·森息"),
    ],
)
def test_rotation_switches_through_combat_task(monkeypatch, outgoing, incoming):
    # 只给出编队和识别结果，选人、点击、重试、到位和离场冷却走正式逻辑。
    ctx = FakeContext()
    names = {"R": outgoing, "Y": incoming, "B": "七实·芒星之迹"}
    roster = {color: role_display_name_to_cls(name) for color, name in names.items()}
    publish_team_roster(ctx, roster, names=names, source="read")
    combat = CombatTask(ctx, CombatCheck(), field_min_stay=0)
    assert combat.load_team()
    combat.combat_ui_visible = True
    combat.frame = pc_frame()
    ctx.tasker.controller.image = pc_frame()
    ctx.recognition_map["切换蓝色QTE"] = make_hit((1200, 170, 24, 26))
    ctx.recognition_map["切换黄色QTE"] = make_hit((1200, 280, 24, 26))
    combat.field.mark_dead("B")
    monkeypatch.setattr("action.combat.core.role_detect._role_nodes_available", True)
    target = "检查角色_" + roster["Y"]
    ctx.result_seq[target] = [make_miss(), make_miss(), make_hit()]
    role = combat.get_current_role()
    role.finish()
    combat.frame = pc_frame()
    selected = combat.frame
    recognize = Mock(wraps=ctx.run_recognition)
    monkeypatch.setattr(ctx, "run_recognition", recognize)
    combat._refresh_snapshot()
    assert set(combat.snapshot.qte_colors) == {"B", "Y"}
    combat.perform()
    assert combat.telemetry.switch_requests == combat.telemetry.switch_successes == 1
    assert combat.get_current_role() is combat.roles["Y"]
    assert combat.team.current == "Y"
    assert combat.role_reentry_cooldown_remaining("R") > 0
    assert role.phase == combat.roles["Y"].phase == "idle"
    assert ctx.actions == ["技能", "攻击", "攻击"]
    assert ctx.tasker.controller.clicks == [(1212, 293)] * 2
    assert not ctx.result_seq[target]
    # 选人和定位共享当前帧，两次点击后的到位检查都要读取新帧。
    frames = [call.args[1] for call in recognize.call_args_list if call.args[0] == target]
    assert frames[0] is selected
    assert len(frames) == 3
    assert all(image is ctx.tasker.controller.image for image in frames[1:])


def test_rotation_respects_switch_gate_and_cooldown():
    role = make_role("21号·森息")
    combat = role.combat
    ctx = combat.context
    ctx.recognition_map["切换蓝色QTE"] = make_hit()
    ctx.node_data["换人开关"] = {"enabled": False}
    role.finish()
    tick(role)
    assert not combat.telemetry.switch_requests
    ctx.node_data["换人开关"]["enabled"] = True
    role.finish()
    tick(role)
    assert combat.telemetry.switch_requests == 1
    assert combat.get_current_role() is role
    assert not ctx.tasker.controller.clicks
    assert role.phase == "idle"


def test_rotation_keeps_attacking_when_no_qte_is_available():
    role = make_role("阿德莱德·破渊")
    combat = role.combat
    combat.field_min_stay = 0
    role.finish()
    tick(role)
    assert combat.switch_retry_cooldown_remaining() > 0
    assert not combat.telemetry.switch_successes
    assert tick(role) == ["锁定视角"]
    assert tick(role) == ["消球2"]


def test_rotation_releases_held_key_when_task_stops(monkeypatch):
    role = make_role("21号·森息")
    image = pc_frame()
    image[622:633, 617:663] = (235, 120, 153)

    def stop(*, fresh):
        assert fresh
        role.combat.context.tasker.stopping = True
        return image

    monkeypatch.setattr(role.action, "vision_frame", stop)
    assert tick(role, image=image) == ["按下攻击", "松开攻击"]
    assert role.phase == "idle"
    assert not role.combat.telemetry.switch_requests
