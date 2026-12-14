"""厄愿潮声「队友首发」的编队流水线（Roguelike_2_Team.jsonc）：补队友、首个进场的挂接与开关。"""

from __future__ import annotations

import json
from pathlib import Path

from test_support.r2_pipeline import r2_nodes

ROOT = Path(__file__).resolve().parents[2]
ENTRY = "补队友_厄愿潮声"
FIRST = "首个进场_厄愿潮声"
BATTLE_GATE = "[JumpBack]作战开始_厄愿潮声"
PICKS = [f"补队友_选人{i}_厄愿潮声" for i in range(1, 5)]


def _yes_override() -> dict:
    task = json.loads((ROOT / "tasks" / "厄愿潮声.json").read_text(encoding="utf-8"))
    opt = task["option"]["厄愿潮声队友首发"]
    assert opt["default_case"] == "Yes"
    return next(c for c in opt["cases"] if c["name"] == "Yes")["pipeline_override"]


def test_entries_default_off_and_option_turns_them_on():
    nodes = r2_nodes()
    assert nodes[ENTRY]["enabled"] is False
    assert nodes[FIRST]["enabled"] is False
    yes = _yes_override()
    assert yes[ENTRY] == {"enabled": True}
    assert yes[FIRST] == {"enabled": True}


def test_every_battle_gate_tries_fill_then_first_entry_before_starting():
    nodes = r2_nodes()
    gates = [name for name, node in nodes.items() if BATTLE_GATE in node.get("next", [])]
    assert len(gates) == 4, gates
    for name in gates:
        nxt = nodes[name]["next"]
        i = nxt.index(BATTLE_GATE)
        assert nxt[i - 2 : i] == [f"[JumpBack]{ENTRY}", f"[JumpBack]{FIRST}"], name


def test_no_candidate_disables_entry_and_recruit_rearms_it():
    nodes = r2_nodes()
    off = nodes["补队友_没人可补_厄愿潮声"]["action"]["param"]
    assert off["custom_action"] == "PPOverride"
    assert off["custom_action_param"] == {ENTRY: {"enabled": False}}
    # 重新打开只挂在任务选项里：选项关着时招募不会把补队友打开
    assert "action" not in nodes["领取人物_厄愿潮声"]
    rearm = _yes_override()["领取人物_厄愿潮声"]["action"]["param"]
    assert rearm["custom_action"] == "PPOverride"
    assert rearm["custom_action_param"] == {ENTRY: {"enabled": True}}


def test_picks_try_cards_top_down_and_always_have_a_way_out():
    nodes = r2_nodes()
    for i, name in enumerate(PICKS):
        node = nodes[name]
        power = node["recognition"]["param"]["all_of"][1]["recognition"]["param"]
        assert power["index"] == i
        assert power["order_by"] == "Vertical"
        assert power["expected"] == ["^[1-9]\\d{3,4}$"]
        nxt = node["next"]
        assert nxt[0] == f"补队友_编入{i + 1}_厄愿潮声"
        assert nxt[-1] == "补队友_没人可补_厄愿潮声"
        if i + 1 < len(PICKS):
            assert PICKS[i + 1] in nxt
    for slot in ("蓝", "黄"):
        nxt = nodes[f"补队友_点空位_{slot}_厄愿潮声"]["next"]
        assert nxt[:2] == [PICKS[0], "补队友_没人可补_厄愿潮声"]


def test_first_entry_router_only_hits_when_a_change_is_needed():
    nodes = r2_nodes()
    router = nodes[FIRST]
    any_of = router["recognition"]["param"]["all_of"][2]["recognition"]["param"]["any_of"]
    assert any_of == router["next"]
    for name in router["next"]:
        assert nodes[name]["action"]["type"] == "Click"
        assert "next" not in nodes[name]


def test_same_character_toast_moves_on_to_the_next_card():
    # 2026-12-14：第 1 张是主角色自己的试玩卡（编队中已有相同构造体），按钮照样是「编入队伍」，
    # 点了只弹「上阵了同一个角色」，原来的共用编入节点一直在原地点
    nodes = r2_nodes()
    for i in range(1, 5):
        join = nodes[f"补队友_编入{i}_厄愿潮声"]
        assert join["next"] == [
            "补队友_回到编队_厄愿潮声",
            f"补队友_同一角色{i}_厄愿潮声",
            "[JumpBack]关闭未拥有人物提示",  # 战力不足 2000 的「标记提示」点取消
            f"补队友_编入{i}_厄愿潮声",
        ]
        same = nodes[f"补队友_同一角色{i}_厄愿潮声"]
        assert same["recognition"]["param"]["all_of"] == ["补队友_同一角色提示_厄愿潮声"]
        assert same["next"][-1] == "补队友_没人可补_厄愿潮声"
        if i < 4:
            assert same["next"][0] == f"补队友_选人{i + 1}_厄愿潮声"
    assert "补队友_编入_厄愿潮声" not in nodes
