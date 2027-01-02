"""卡俄斯的编队映射、信号球位置和两段必杀。"""

from action.basics.ReadTeamRoster import match_role_name
from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from action.combat.core.team import TEAM_ROSTER_NODE, role_display_name_to_cls
from test_support.fakes import FakeContext, make_hit


def make_role(solo=False):
    ctx = FakeContext()
    name = match_role_name("卡俄斯")
    assert name == "卡俄斯·卡俄斯"
    cls = role_display_name_to_cls(name)
    assert cls == "Chaos"
    ctx.node_data[TEAM_ROSTER_NODE] = {
        "attach": {"R": cls, "B": "" if solo else "Pyroath", "Y": "", "source": "read"}
    }
    combat = CombatTask(ctx, CombatCheck())
    assert combat.load_team()
    role = combat.get_current_role()
    assert type(role).__name__ == cls
    assert tick(role) == ["锁定视角"]
    return role


def tick(role, balls="", *, count=None, ready=False, hud=True, nodes=(), skill=None):
    combat = role.combat
    ctx = combat.context
    start = len(ctx.actions)
    combat.frame = {}
    ctx.recognition_map = {key: make_hit() for key in nodes}
    if hud:
        ctx.recognition_map["轮切_操作栏可见"] = make_hit()
    if skill is None:
        skill = ready
    if skill:
        ctx.recognition_map["轮切_必杀就绪"] = make_hit()
    colors = {"r": "red", "b": "blue", "y": "yellow", "-": None}
    combat.snapshot = BattleSnapshot(
        ball_sequence=tuple(colors[c] for c in balls),
        ball_count=len(balls) if count is None else count,
        energy_ready=ready,
    )
    role.perform()
    assert ctx.tasker.controller.screencap_count == 0
    return ctx.actions[start:]


def test_chaos_ignores_red_glare_and_empty_slots():
    role = make_role()
    assert tick(role, "ybbyyy", count=3) == ["消球2"]
    assert tick(role, "rrry") == ["消球4"]
    assert tick(role, "bbbyyy", count=0) == ["攻击"] * 3
    assert tick(role, "rrr", count=1) == ["攻击"] * 3


def test_chaos_second_form_excludes_omen_from_count():
    role = make_role()
    assert tick(role, "rryyyr", count=4, nodes=("卡俄斯_圣胤",)) == ["消球3"]
    assert tick(role, "ryyy", count=3) == ["消球2"]
    assert tick(role, "r", count=0) == ["攻击"] * 3


WINGS = ("卡俄斯_颂荣就绪", "卡俄斯_兆示球亮起")
STOCK = ("卡俄斯_白球库存", "卡俄斯_兆示球亮起")


def finish_wings(role):
    assert tick(role, ready=True, nodes=WINGS) == ["消球1"]
    assert tick(role, ready=True, hud=False) == []
    for _ in range(4):
        assert tick(role, ready=True, nodes=STOCK) == ["消球1"]
    assert tick(role, ready=True) == ["长按攻击"]
    assert tick(role, ready=True) == ["技能"]


def test_chaos_two_ults_and_switch():
    role = make_role()
    assert tick(role, "byyy") == ["消球2"]
    assert tick(role, nodes=("卡俄斯_祈言就绪",)) == ["长按攻击"]
    assert tick(role, "yy", nodes=("卡俄斯_祈言就绪",)) == ["消球1"]
    assert tick(role, ready=True) == ["技能"]
    assert tick(role, ready=True, hud=False) == []
    assert tick(role, hud=False) == []
    assert tick(role, "-rrryyy", count=6, nodes=("卡俄斯_圣胤",)) == ["消球2"]
    assert tick(role, "-yyy", count=3) == ["消球2"]
    finish_wings(role)
    assert role.phase == "confirm"
    assert tick(role, hud=False) == []
    assert role.combat.telemetry.switch_requests == 0
    tick(role)
    assert role.combat.telemetry.switch_requests == 1


def test_chaos_solo_restarts_without_switch():
    role = make_role(solo=True)
    assert tick(role, "-rrr", ready=True, nodes=("卡俄斯_圣胤",)) == ["消球2"]
    finish_wings(role)
    assert tick(role) == []
    assert role.phase == "idle"
    assert role.combat.telemetry.switch_requests == 0
    assert tick(role) == ["锁定视角"]
    assert tick(role, "bbb") == ["消球1"]


def test_chaos_opening_retries_are_bounded():
    role = make_role()
    assert tick(role, nodes=("卡俄斯_祈言就绪",)) == ["长按攻击"]
    for _ in range(3):
        assert tick(role, ready=True) == ["技能"]
    assert tick(role, ready=True) == ["攻击"]
    assert role.phase == "idle"


def test_chaos_first_ult_immediately_after_hold_with_triple_available():
    role = make_role()
    full = ("卡俄斯_祈言就绪",)
    assert tick(role, "yyy", nodes=full) == ["长按攻击"]
    assert tick(role, "yyy", ready=True, nodes=full) == ["技能"]
    assert role.phase == "opening"
    assert tick(role, hud=False) == []
    assert tick(role, "-rrr", nodes=("卡俄斯_圣胤",), count=3) == ["消球2"]


def test_chaos_skill_button_can_light_up_before_bar_match():
    role = make_role()
    assert tick(role, "bbb", nodes=("卡俄斯_祈言就绪",)) == ["长按攻击"]
    assert tick(role, "bbb", ready=False, skill=True) == ["技能"]


def test_chaos_flash_or_interrupted_ult_does_not_change_form():
    role = make_role()
    assert tick(role, nodes=("卡俄斯_祈言就绪",)) == ["长按攻击"]
    assert tick(role, "b", ready=True, skill=False) == ["消球1"]
    assert tick(role, ready=True) == ["技能"]
    assert tick(role, "b") == ["消球1"]
    assert tick(role, "brrr", nodes=("卡俄斯_圣胤",), count=3) == ["消球2"]


def test_chaos_waits_for_white_stock_and_retries_missed_press():
    role = make_role()
    assert tick(role, nodes=("卡俄斯_圣胤", *WINGS)) == ["消球1"]
    assert tick(role, ready=True) == []
    for _ in range(3):
        assert tick(role, ready=True, nodes=STOCK) == ["消球1"]
    assert tick(role, ready=True) == []
    for _ in range(2):
        assert tick(role, ready=True, nodes=STOCK) == ["消球1"]
    assert tick(role) == ["长按攻击"]
    assert tick(role, skill=True, ready=False) == []
    assert tick(role, ready=True) == ["技能"]


def test_chaos_wing_timeout_without_white_stock_rechecks_form():
    role = make_role()
    assert tick(role, nodes=("卡俄斯_圣胤", *WINGS)) == ["消球1"]
    role._wing_start -= 13
    assert tick(role, ready=True) == []
    assert role.phase == "idle"


def consume_white_balls():
    role = make_role()
    assert tick(role, nodes=("卡俄斯_圣胤", *WINGS)) == ["消球1"]
    for _ in range(4):
        assert tick(role, nodes=STOCK) == ["消球1"]
    return role


def test_chaos_late_stock_confirmation_still_requires_final_hold():
    role = consume_white_balls()
    role._wing_start -= 13
    assert tick(role, ready=True) == ["长按攻击"]
    assert tick(role, ready=True) == ["技能"]


def test_chaos_second_ult_ready_after_wing_timeout():
    role = consume_white_balls()
    assert tick(role) == ["长按攻击"]
    role._wing_start -= 13
    assert tick(role, ready=True) == ["技能"]
    assert role.phase == "confirm"


def test_chaos_interrupted_final_hold_retries_after_wing_timeout():
    role = consume_white_balls()
    assert tick(role) == ["长按攻击"]
    role._wing_start -= 13
    assert tick(role, skill=True) == []
    role._last_hold -= 3
    assert tick(role, ready=True, skill=False) == ["长按攻击"]
    assert tick(role, ready=True) == ["技能"]


def test_chaos_repeatedly_interrupted_final_hold_rechecks_form():
    role = consume_white_balls()
    for _ in range(3):
        assert tick(role) == ["长按攻击"]
        role._last_hold -= 3
    assert tick(role) == []
    assert role.phase == "idle"
    assert tick(role) == ["锁定视角"]
    assert tick(role, "b") == ["消球1"]
