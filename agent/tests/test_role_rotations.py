"""从编队角色名到按键节点，逐帧回放各角色的轮切。"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.core.team import (
    TEAM_ROSTER_NODE,
    publish_team_roster,
    role_display_name_to_cls,
)
from test_support.fakes import FakeContext, make_hit, make_miss, make_qte_hit

NAMES = {"21号·森息": "Feral", "万事·明晰梦": "LucidDreamer"}
COLORS = {"r": "red", "b": "blue", "y": "yellow", "-": None}


class RotationContext(FakeContext):
    """以每帧命中的节点驱动手法，按钮、切人和消球仍走正式入口。"""

    def run_recognition(self, entry, image=None, pipeline_override=None):
        if isinstance(image, dict) and entry in image:
            return make_hit()
        return super().run_recognition(entry, image, pipeline_override)


def make_role(name, *, solo=False):
    context = RotationContext()
    cls = role_display_name_to_cls(name)
    assert cls == {**NAMES, "阿德莱德·破渊": "Anabasis"}[name]
    context.node_data[TEAM_ROSTER_NODE] = {
        "attach": {"R": cls, "B": "" if solo else "Startrail", "Y": "", "source": "read"}
    }
    combat = CombatTask(context, CombatCheck())
    assert combat.load_team()
    role = combat.get_current_role()
    assert type(role).__name__ == cls
    assert tick(role) == ["锁定视角"]
    return role


def tick(role, balls="", *, ready=False, image=None):
    combat = role.combat
    context = combat.context
    start = len(context.actions)
    combat.frame = battle_frame() if image is None else image.copy()
    if ready:
        combat.frame["轮切_必杀就绪"] = True
    combat.snapshot = BattleSnapshot(
        ball_sequence=tuple(COLORS[c] for c in balls),
        ball_count=len(balls.replace("-", "")),
        energy_ready=ready,
    )
    role.perform()
    assert context.tasker.controller.screencap_count == 0
    return context.actions[start:]


def test_rotation_base_is_not_a_playable_role():
    from action.combat.core.role_factory import ROLE_CLASS_MAP

    assert "Rotation" not in ROLE_CLASS_MAP


def test_feral_opens_field_then_pursues_twice_before_ult(monkeypatch):
    role = make_role("21号·森息")
    assert tick(role, "brrry") == ["消球2"]
    assert tick(role, "bbby") == ["消球4"]
    assert tick(role) == ["攻击"] * 4
    assert tick(role, "bbb", ready=True) == ["消球1"]
    assert tick(role) == ["攻击"] * 4
    full = battle_frame("森息_超束过半", "森息_超束满")
    fire_frames(role, monkeypatch, battle_frame(), battle_frame())
    clock = Mock(side_effect=[i / 4 for i in range(30)])
    monkeypatch.setattr("action.combat.core.rotation.time.monotonic", clock)
    assert tick(role, ready=True, image=full) == ["按下攻击", "松开攻击"]
    assert tick(role, ready=True) == ["技能"]
    assert role.phase == "confirm"
    tick(role)
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"
    assert role._pursuits == 0


def battle_frame(*nodes):
    return dict.fromkeys(("轮切_操作栏可见", *nodes), True)


def test_feral_full_on_entry_skips_triples(monkeypatch):
    role = make_role("21号·森息")
    image = battle_frame("森息_超束剩余", "森息_超束过半", "森息_超束满")
    partial = battle_frame("森息_超束剩余")
    capture = fire_frames(role, monkeypatch, image, partial, battle_frame(), partial, battle_frame(), battle_frame())
    clock = Mock(side_effect=[i / 4 for i in range(50)])
    monkeypatch.setattr("action.combat.core.rotation.time.monotonic", clock)
    assert tick(role, "rybybby", image=image) == ["按下攻击", "松开攻击"]
    assert capture.call_count == 6
    assert tick(role, ready=True, image=image) == ["技能"]
    assert tick(role, image={}) == []
    assert role.phase == "confirm"
    tick(role, image=image)
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def test_feral_stalled_release_closes_gap_instead_of_repeating_hold(monkeypatch):
    role = make_role("21号·森息")
    image = battle_frame("森息_超束剩余", "森息_超束过半", "森息_超束满")
    fire_frames(role, monkeypatch, image, image)
    clock = Mock(side_effect=[1, 1, 1, 7, 8, 8, 8, 14])
    monkeypatch.setattr("action.combat.core.rotation.time.monotonic", clock)
    assert tick(role, "yyyrb", image=image) == ["按下攻击", "松开攻击"]
    assert tick(role, "yyyrb", image=image) == ["消球1"]
    assert tick(role, "rb", image=image) == ["消球1"]
    assert tick(role, "b", image=image) == ["攻击"] * 4
    assert tick(role, "b", image=image) == ["按下攻击", "松开攻击"]


def test_cutscene_false_ready_does_not_repeat_ult():
    role = make_role("万事·明晰梦")
    image = battle_frame()
    role.combat.frame = image
    role.finish()
    cutscene = {}
    for _ in range(4):
        assert tick(role, ready=True, image=cutscene) == []
    assert role.phase == "confirm"
    assert tick(role, image=image) == []
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def torch_image(marks, stars):
    image = battle_frame(*(f"破渊_回响{i+1}" for i in range(marks)))
    if stars == 3:
        image["破渊_三颗白球"] = True
    return image


def test_anabasis_uses_stored_echo_before_farming(monkeypatch):
    role = make_role("阿德莱德·破渊")
    empty = torch_image(0, 0)
    capture = fire_frames(role, monkeypatch, torch_image(2, 0), empty, {}, torch_image(1, 0), empty, empty)
    assert tick(role, image=torch_image(3, 0)) == ["按下3号球", "松开3号球"]
    assert capture.call_count == 6
    assert tick(role, image=empty, ready=True) == ["技能"]
    assert tick(role, image=empty) == []
    assert role.combat.telemetry.switch_requests == 1
    assert role.phase == "idle"


def test_anabasis_torch_single_ult(monkeypatch):
    role = make_role("阿德莱德·破渊")
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.anabasis.time.monotonic", clock)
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


def test_anabasis_releases_on_lost_frame(monkeypatch):
    role = make_role("阿德莱德·破渊")
    fire_frames(role, monkeypatch, None)
    assert tick(role, image=torch_image(3, 0)) == ["按下3号球", "松开3号球"]
    assert role.phase == "idle"


def test_anabasis_waits_for_full_echo_before_charging(monkeypatch):
    role = make_role("阿德莱德·破渊")
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.anabasis.time.monotonic", clock)
    assert tick(role, image=torch_image(0, 3)) == ["消球2"]
    clock.return_value = 12
    assert tick(role, image=torch_image(0, 3)) == ["消球3"]
    clock.return_value = 13
    assert tick(role, image=torch_image(1, 0)) == ["攻击"] * 3
    assert tick(role, image=torch_image(2, 0)) == ["攻击"] * 3
    empty = torch_image(0, 0)
    fire_frames(role, monkeypatch, empty, empty)
    assert tick(role, image=torch_image(3, 0)) == ["按下3号球", "松开3号球"]


def test_feral_partial_charge_does_not_count_rearranging_as_triple():
    role = make_role("21号·森息")
    role.phase = "release"
    role._pursuits = 2
    image = battle_frame("森息_超束过半")
    actions = tick(role, "rybybby", image=image)
    assert role.combat.snapshot.to_plan().target < 0
    assert actions == [f"消球{abs(role.combat.snapshot.to_plan().target)}"]
    assert role.phase == "farm"
    assert tick(role, "rybbby", image=image) == ["消球3"]
    # 领域已经开过，补一次追击即可再次检查超束。
    assert role.phase == "pursuit"
    assert tick(role, image=image) == ["攻击"] * 4
    assert role.phase == "release"


def test_feral_beam_is_not_a_full_gauge():
    role = make_role("21号·森息")
    image = battle_frame("森息_超束光效", "森息_超束过半", "森息_超束满")
    assert tick(role, "byyy", image=image) == ["消球2"]


@pytest.mark.parametrize("name", NAMES)
def test_rotation_uses_framework_snapshot(monkeypatch, name):
    role = make_role(name)
    image = battle_frame()
    sequence = ["red", "blue", "blue", "blue"]
    observations = Mock(return_value=sequence)
    monkeypatch.setattr(role.action, "_observations", observations)
    monkeypatch.setattr(role.action, "count_signal_balls", lambda image: 4)
    role.combat.frame = image
    role.combat._refresh_snapshot()
    role.perform()
    observations.assert_called_once_with(image)
    assert role.combat.context.actions[-1] == "消球2"


@pytest.mark.parametrize("triples, duration", [(1, 2650), (2, 680)])
def test_lucid_dreamer_calibrates_then_reloads(monkeypatch, triples, duration):
    role = make_role("万事·明晰梦", solo=True)
    for _ in range(triples):
        assert tick(role, "rbbb", ready=True) == ["消球2"]
    context = role.combat.context
    context.run_action = Mock(wraps=context.run_action)
    assert tick(role, "r") == ["长按闪避"]
    patch = context.run_action.call_args.kwargs["pipeline_override"]
    assert patch["长按闪避"]["action"]["param"]["duration"] == duration
    assert "长按闪避" not in context.node_data
    empty = battle_frame("明晰梦_校准图标")
    fire_frames(role, monkeypatch, empty, empty, full_stacks())
    assert tick(role, "r", image=empty) == ["按下持续射击", "消球1", "松开持续射击"]
    assert tick(role, ready=True) == ["技能"]
    tick(role)
    assert role.phase == "idle"
    assert not role.combat.telemetry.switch_requests


def show_calibration_icon(image):
    image.update({"明晰梦_校准图标": True})


def fire_frames(role, monkeypatch, *images):
    capture = Mock()
    capture.return_value.wait.return_value.get.side_effect = images
    monkeypatch.setattr(role.combat.context.tasker.controller, "post_screencap", capture)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.sleep", lambda _: None)
    return capture


def full_stacks():
    return battle_frame("明晰梦_校准图标", "明晰梦_三十层")


def test_lucid_dreamer_uses_existing_calibration_and_ends_on_30(monkeypatch):
    role = make_role("万事·明晰梦")
    image = battle_frame()
    image["明晰梦_主弹仓有弹"] = True
    image["明晰梦_校准就绪"] = True
    context = role.combat.context
    context.run_action = Mock(wraps=context.run_action)
    assert tick(role, "rbbb", image=image) == ["长按闪避"]
    patch = context.run_action.call_args.kwargs["pipeline_override"]
    assert patch["长按闪避"]["action"]["param"]["duration"] == 680
    assert role.phase == "check_calibration"
    assert tick(role, "r", image=image, ready=True) == []
    show_calibration_icon(image)
    capture = fire_frames(role, monkeypatch, image, full_stacks(), image)
    assert tick(role, "r", image=image, ready=True) == ["按下持续射击", "松开持续射击"]
    assert capture.call_count == 2
    assert tick(role, "r", image=full_stacks(), ready=True) == ["技能"]


def test_lucid_dreamer_leaves_calibration_without_reloading(monkeypatch):
    role = make_role("万事·明晰梦")
    clock = Mock(side_effect=[i / 4 for i in range(20)])
    monkeypatch.setattr("action.combat.core.rotation.time.monotonic", clock)
    fire_frames(role, monkeypatch, battle_frame(), battle_frame())
    assert tick(role, image=battle_frame("明晰梦_校准图标")) == ["按下持续射击", "松开持续射击"]
    assert role.phase == "finisher"


def test_lucid_dreamer_holds_through_reload_and_waits_for_last_round(monkeypatch):
    role = make_role("万事·明晰梦")
    empty = battle_frame()
    show_calibration_icon(empty)
    last = empty.copy()
    last["明晰梦_主弹仓有弹"] = True
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    shifted = empty.copy()
    shifted["明晰梦_主弹仓有弹"] = True
    role.combat.context.recognition_map["自动闪避"] = make_hit()
    capture = fire_frames(
        role, monkeypatch, last, battle_frame(), empty, shifted, empty, last,
        empty, empty, last, full_stacks(),
    )
    assert tick(role, "r", image=last, ready=True) == ["按下持续射击", "消球1", "松开持续射击"]
    assert role.combat.telemetry.ball_eliminations == 1
    assert capture.call_count == 10
    assert role.phase == "finisher"


def test_lucid_dreamer_releases_on_capture_error(monkeypatch):
    role = make_role("万事·明晰梦")
    image = battle_frame()
    show_calibration_icon(image)
    fire_frames(role, monkeypatch, RuntimeError("capture failed"))
    with pytest.raises(RuntimeError, match="capture failed"):
        tick(role, image=image)
    assert role.combat.context.actions[-2:] == ["按下持续射击", "松开持续射击"]


def test_lucid_dreamer_timeout_releases_attack(monkeypatch):
    role = make_role("万事·明晰梦")
    image = battle_frame()
    show_calibration_icon(image)
    clock = Mock(side_effect=[1, 1, 1, 1, 9])
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    fire_frames(role, monkeypatch, image)
    assert tick(role, image=image) == ["按下持续射击", "松开持续射击"]


@pytest.mark.parametrize("loaded", [False, True])
def test_lucid_dreamer_unconfirmed_mode_only_retries_once(monkeypatch, loaded):
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    role = make_role("万事·明晰梦")
    image = battle_frame()
    if loaded:
        image["明晰梦_主弹仓有弹"] = True
    image["明晰梦_校准就绪"] = True
    show_calibration_icon(image)
    image["明晰梦_图标过亮"] = True
    assert tick(role, "r", image=image) == ["长按闪避"]
    assert tick(role, "r", image=image) == []
    clock.return_value = 10.4
    assert tick(role, "r", image=image) == ["长按闪避"]
    clock.return_value = 10.8
    assert tick(role, "r", image=image) == []
    assert role.phase == "idle"
    assert "按下持续射击" not in role.combat.context.actions


def test_lucid_dreamer_fires_when_retry_enters_calibration(monkeypatch):
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.roles.lucid_dreamer.time.monotonic", clock)
    role = make_role("万事·明晰梦")
    image = battle_frame()
    image["明晰梦_主弹仓有弹"] = True
    assert tick(role, "rbbb", image=image) == ["消球2"]
    assert tick(role, "r", image=image) == ["长按闪避"]
    clock.return_value = 10.4
    assert tick(role, "r", image=image) == ["长按闪避"]
    show_calibration_icon(image)
    fire_frames(role, monkeypatch, full_stacks())
    assert tick(role, "r", image=image) == ["按下持续射击", "松开持续射击"]
    assert role.phase == "finisher"


@pytest.mark.parametrize("name", NAMES)
def test_invalid_slots_stop_and_failed_action(name, monkeypatch):
    role = make_role(name)
    assert tick(role, "---b") == ["攻击"] * 3
    monkeypatch.setattr(role.action, "ball_elimination_target", lambda _: False)
    tick(role, "bbb")
    assert role.phase == "farm"
    role.combat.context.tasker.stopping = True
    assert tick(role, "rrr", ready=True) == []


@pytest.mark.parametrize("name", [*NAMES, "阿德莱德·破渊"])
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
    role = make_role("21号·森息")
    role.combat.SWITCH_DISABLED = True
    role.finish()
    tick(role)
    assert role.phase == "idle"


def begin_ult_cutscene(role):
    combat = role.combat
    combat.frame = battle_frame("检查闪避")
    combat._check_dodge_watchdog()
    role.finish()
    # 演出保留暂停键，但隐藏了闪避键和技能栏。
    combat.frame = battle_frame()
    combat._check_dodge_watchdog()


@pytest.mark.parametrize("solo", [True, False])
def test_ult_waits_for_dodge_to_return_when_staying_on_field(solo, monkeypatch):
    role = make_role("阿德莱德·破渊", solo=solo)
    combat = role.combat
    if not solo:
        combat.context.node_data["换人开关"] = {"enabled": False}
    begin_ult_cutscene(role)
    recognize = Mock(wraps=combat.context.run_recognition)
    monkeypatch.setattr(combat.context, "run_recognition", recognize)
    for image in (battle_frame(), torch_image(3, 0), torch_image(0, 3)):
        assert tick(role, image=image) == []
        assert role.phase == "confirm"
    recognize.assert_not_called()
    assert not combat.telemetry.switch_requests

    combat.frame = battle_frame("检查闪避")
    combat._check_dodge_watchdog()
    assert tick(role, image=combat.frame) == []
    assert role.phase == "idle"


def test_missing_dodge_does_not_delay_ult_switch():
    role = make_role("阿德莱德·破渊")
    begin_ult_cutscene(role)
    tick(role)
    assert role.combat.telemetry.switch_requests == 1


def test_ult_wait_for_dodge_keeps_original_timeout(monkeypatch):
    role = make_role("21号·森息", solo=True)
    clock = Mock(return_value=10)
    monkeypatch.setattr("action.combat.core.rotation.time.monotonic", clock)
    begin_ult_cutscene(role)
    clock.return_value = 16.9
    assert tick(role, ready=True) == []
    assert role.phase == "confirm"
    clock.return_value = 17.0
    assert tick(role) == []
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
        ("万事·明晰梦", "21号·森息"),
    ],
)
def test_rotation_switches_through_combat_task(monkeypatch, outgoing, incoming):
    # 只给出编队和识别结果，选人、点击、重试、到位和离场冷却走正式逻辑。
    ctx = RotationContext()
    names = {"R": outgoing, "Y": incoming, "B": "七实·芒星之迹"}
    roster = {color: role_display_name_to_cls(name) for color, name in names.items()}
    publish_team_roster(ctx, roster, names=names, source="read")
    combat = CombatTask(ctx, CombatCheck(), field_min_stay=0)
    assert combat.load_team()
    combat.combat_ui_visible = True
    combat.frame = battle_frame()
    ctx.tasker.controller.image = battle_frame()
    ctx.recognition_map["识别QTE"] = make_qte_hit(
        (4, (1200, 170, 24, 26)), (2, (1200, 280, 24, 26))
    )
    ctx.recognition_map["换人区位置"] = SimpleNamespace(hit=True, box=(1171, 136, 84, 184))
    combat.field.mark_dead("B")
    monkeypatch.setattr("action.combat.core.role_detect._role_nodes_available", True)
    target = "检查角色_" + roster["Y"]
    ctx.result_seq[target] = [make_miss(), make_miss(), make_hit()]
    role = combat.get_current_role()
    role.finish()
    combat.frame = battle_frame()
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
    assert ctx.actions == ["技能", "攻击", "qte2", "攻击", "qte2"]
    assert not ctx.tasker.controller.clicks
    assert not ctx.result_seq[target]
    # 选人和定位共享当前帧，两次点击后的到位检查都要读取新帧。
    qte_frames = [call.args[1] for call in recognize.call_args_list if call.args[0] == "识别QTE"]
    assert len(qte_frames) == 1 and qte_frames[0] is selected
    frames = [call.args[1] for call in recognize.call_args_list if call.args[0] == target]
    assert frames[0] is selected
    assert len(frames) == 3
    assert all(image is ctx.tasker.controller.image for image in frames[1:])


def test_qte_cache_includes_misses_and_expires_on_new_frame():
    combat = make_role("21号·森息").combat
    ctx = combat.context
    ctx.result_seq["识别QTE"] = [
        make_miss(),
        make_qte_hit((4, (1200, 170, 24, 26))),
    ]
    combat.frame = battle_frame()
    combat._refresh_snapshot()
    assert combat.snapshot.qte_colors == ()
    assert combat.combat_check.detect_qte_colors(ctx, combat) == []
    combat.frame = combat.frame.copy()
    assert combat.combat_check.detect_qte_colors(ctx, combat) == ["B"]
    assert combat.combat_check.detect_qte_colors(ctx, combat) == ["B"]
    assert sum(c["entry"] == "识别QTE" for c in ctx.recognition_calls) == 2
    combat.combat_end()
    assert combat.qte_frame is None


def test_rotation_respects_switch_gate_and_cooldown():
    role = make_role("21号·森息")
    combat = role.combat
    ctx = combat.context
    ctx.recognition_map["识别QTE"] = make_qte_hit((4, (1200, 170, 24, 26)))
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
    image = battle_frame("森息_超束剩余", "森息_超束过半", "森息_超束满")

    def stop(*, fresh):
        assert fresh
        role.combat.context.tasker.stopping = True
        return image

    monkeypatch.setattr(role.action, "vision_frame", stop)
    assert tick(role, image=image) == ["按下攻击", "松开攻击"]
    assert role.phase == "idle"
    assert not role.combat.telemetry.switch_requests
