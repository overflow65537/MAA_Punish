"""厄愿潮声秘藏品「本属性」档：进战斗前读编队 → 按**角色名**路由 → PPOverride（纯流水线）。

只给厄愿潮声会出现的角色建节点（角色池来自招募页 `选择人物1/2/3_厄愿潮声` 的名单）。
按羁绊挑人招募的自定义动作已经删掉，招募回到「领取人物_厄愿潮声」的颜色规则。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
R2 = ROOT / "resource" / "base" / "pipeline" / "Roguelike_2"

RELIC_NODES = tuple(f"藏品文字_本属性_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
ELEMENT_EXPECTED = {
    "物理": ["物理(属性|额外)"],  # 物理秘藏品写「物理额外伤害加成」，没有「属性」二字
    "火": ["火属性"],
    "雷": ["雷属性"],
    "冰": ["冰属性"],
    "暗": ["暗属性"],
}
# 肉鸽2 会出现的角色：短名 → 属性（由 ROLE_ACTIONS 反查得到，测试里会校验）
CHARACTERS = {
    "囚影": "雷",
    "誓焰": "火",
    "超刻": "火",
    "深谣": "暗",
    "深痕": "物理",
    "启明": "冰",
}
POOL_NODES = ("选择人物1_厄愿潮声", "选择人物2_厄愿潮声", "选择人物3_厄愿潮声")
# ReadTeamRoster window 模式三条名字 ROI 的并集：pos1 200..480 / pos2 510..780 / pos3 815..1075，纵向 288..330
NAME_ROI = [200, 288, 875, 42]


def _nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Event.jsonc", "Roguelike_2_Collectible.jsonc"):
        nodes.update(json.loads((R2 / name).read_text(encoding="utf-8")))
    return nodes


def _relic_override(element: str) -> dict:
    expected = ELEMENT_EXPECTED[element]
    return {node: {"recognition": {"param": {"expected": list(expected)}}} for node in RELIC_NODES}


def _pool_roles() -> set[str]:
    """招募页候选名单 → ROLE_ACTIONS 全名（认不出的残读如「红网」「深红内」跳过）。"""
    from action.basics.ReadTeamRoster import match_role_name

    names: set[str] = set()
    for node in POOL_NODES:
        for text in _nodes()[node]["recognition"]["param"]["expected"]:
            full = match_role_name(text)
            if full:
                names.add(full)
    return names


def test_character_nodes_have_own_override():
    """每个角色一个节点：OCR 自己的名字，命中后把秘藏品「本属性」档改成自己的属性。"""
    nodes = _nodes()
    for short, element in CHARACTERS.items():
        node = nodes[f"属性_{short}_厄愿潮声"]
        assert node["recognition"]["type"] == "OCR"
        assert node["recognition"]["param"]["roi"] == NAME_ROI
        assert len(node["recognition"]["param"]["expected"]) == 2  # 全名 + 短名
        assert short in node["recognition"]["param"]["expected"]
        assert node["action"]["param"]["custom_action"] == "PPOverride"
        assert node["action"]["param"]["custom_action_param"] == _relic_override(element)
        assert node["next"] == ["关闭编队窗口_厄愿潮声"]
    for relic in RELIC_NODES:
        assert relic in nodes  # 三格文字节点都在（默认 ^本属性未设置$，不会误命中）


def test_character_nodes_cover_exactly_the_roguelike2_pool():
    """节点里的角色必须正好是肉鸽2 角色池里「有属性秘藏品」的那些，多一个少一个都红。"""
    from action.basics.ReadTeamRoster import match_role_name
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    nodes = _nodes()
    pool = _pool_roles()
    assert pool  # 招募页名单至少能认出人

    node_short = {name.removeprefix("属性_").removesuffix("_厄愿潮声") for name in nodes if name.startswith("属性_")}
    assert node_short == set(CHARACTERS)

    cn_to_en = {"物理": "physical", "火": "fire", "冰": "ice", "雷": "lightning", "暗": "dark"}
    for short, element in CHARACTERS.items():
        full = match_role_name(short)
        assert full, short
        assert full in pool, (short, full)
        assert element_of(ROLE_ACTIONS[full]) == cn_to_en[element]
        assert nodes[f"属性_{short}_厄愿潮声"]["recognition"]["param"]["expected"] == [full, short]

    # 池子里没有属性秘藏品文字的角色（nihil，如露娜·终焉）不建节点
    covered = {match_role_name(short) for short in CHARACTERS}
    for full in pool - covered:
        assert element_of(ROLE_ACTIONS[full]) not in cn_to_en.values(), full


def test_element_judgement_hangs_off_roster_read():
    """读完编队就直接按角色路由：读取编队 → 属性_<角色> → 关窗。"""
    nodes = _nodes()
    read = nodes["读取编队_厄愿潮声"]
    assert read["recognition"]["param"]["expected"] == ["队长技设置"]
    assert read["action"]["param"]["custom_action"] == "ReadTeamRoster"
    assert read["next"] == [
        *(f"属性_{short}_厄愿潮声" for short in CHARACTERS),
        "关闭编队窗口_厄愿潮声",
    ]
    assert not [k for k in nodes if k.startswith("主属性_")]  # 按属性的老节点已经换成按角色


def test_battle_entries_read_roster_first():
    """两条战斗链都必须先走「读取编队」，否则属性拿不到名单。"""
    nodes = _nodes()
    for name in ("战斗事件_厄愿潮声", "困难战斗事件_厄愿潮声"):
        nxt = [str(x).replace("[JumpBack]", "") for x in nodes[name]["next"]]
        assert "读取编队_厄愿潮声" in nxt, name


def test_only_battle_entries_and_event_fallback_close_window():
    """指向「关闭编队窗口」的只允许是读编队 / 属性节点 / 未知事件（事件保持直连）。"""
    nodes = _nodes()
    allowed = {"读取编队_厄愿潮声", "未知事件_厄愿潮声"} | {
        f"属性_{short}_厄愿潮声" for short in CHARACTERS
    }
    for name, node in nodes.items():
        nxt = [str(x).replace("[JumpBack]", "") for x in node.get("next") or []]
        if "关闭编队窗口_厄愿潮声" in nxt:
            assert name in allowed, name


def test_bond_recruit_action_is_gone():
    """按羁绊挑人的自定义动作已删，招募入口回到「领取人物」的颜色规则。"""
    nodes = _nodes()
    assert not [k for k in nodes if "羁绊招募" in k]
    assert not [
        k for k, v in nodes.items() if "Roguelike2BondRecruit" in json.dumps(v, ensure_ascii=False)
    ]
    for name in ("剩余招募_厄愿潮声", "购买邀约确认_厄愿潮声"):
        nxt = [str(x).replace("[JumpBack]", "") for x in nodes[name]["next"]]
        assert "领取人物_厄愿潮声" in nxt, name
    nxt = [str(x).replace("[JumpBack]", "") for x in nodes["领取人物_厄愿潮声"]["next"]]
    assert "确认招募" in nxt
