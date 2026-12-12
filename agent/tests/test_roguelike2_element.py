"""厄愿潮声秘藏品「本属性」档：进战斗前读编队 → 按角色名判属性 → PPOverride（纯流水线）。

按羁绊挑人招募的自定义动作已经删掉，招募回到「领取人物_厄愿潮声」的颜色规则，
所以这里只守秘藏品这一段链路。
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
CN_TO_EN = {"物理": "physical", "火": "fire", "冰": "ice", "雷": "lightning", "暗": "dark"}
ELEMENTS = ("物理", "火", "雷", "冰", "暗")
# ReadTeamRoster window 模式三条名字 ROI 的并集：pos1 200..480 / pos2 510..780 / pos3 815..1075，纵向 288..330
NAME_ROI = [200, 288, 875, 42]


def _nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Event.jsonc", "Roguelike_2_Collectible.jsonc"):
        nodes.update(json.loads((R2 / name).read_text(encoding="utf-8")))
    return nodes


def relic_override(element: str) -> dict:
    expected = ELEMENT_EXPECTED[element]
    return {node: {"recognition": {"param": {"expected": list(expected)}}} for node in RELIC_NODES}


def test_element_nodes_use_ocr_on_team_window():
    """五个属性节点直接 OCR 编队窗口里的角色名，命中后自己 PPOverride。"""
    nodes = _nodes()
    for element in ELEMENTS:
        node = nodes[f"主属性_{element}_厄愿潮声"]
        assert node["recognition"]["type"] == "OCR"
        assert node["recognition"]["param"]["roi"] == NAME_ROI
        assert node["action"]["param"]["custom_action"] == "PPOverride"
        assert node["action"]["param"]["custom_action_param"] == relic_override(element)
        assert node["next"] == ["关闭编队窗口_厄愿潮声"]
    for node in RELIC_NODES:
        assert node in nodes  # 三格文字节点都在（默认是 ^本属性未设置$，不会命中）


def test_element_names_match_role_table():
    """名单必须和选人数据（ROLE_ACTIONS 的 metadata 元素分）完全一致，新角色忘了补会红。"""
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    nodes = _nodes()
    for chinese, element in CN_TO_EN.items():
        expected = set(nodes[f"主属性_{chinese}_厄愿潮声"]["recognition"]["param"]["expected"])
        want: set[str] = set()
        for key, info in ROLE_ACTIONS.items():
            if element_of(info) != element:
                continue
            want.add(key)
            short = str(info.get("name") or "").strip()
            if short:
                want.add(short)
        assert expected == want, chinese


def test_element_names_exclude_nihil():
    """nihil（终焉 / 幻日 / 亡歌）没有对应的秘藏品文字，不能混进任何一份名单。"""
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    nodes = _nodes()
    used: set[str] = set()
    for chinese in ELEMENTS:
        used |= set(nodes[f"主属性_{chinese}_厄愿潮声"]["recognition"]["param"]["expected"])
    nihil = {
        name
        for key, info in ROLE_ACTIONS.items()
        if element_of(info) == "nihil"
        for name in (key, str(info.get("name") or "").strip())
        if name
    }
    assert nihil
    assert not (nihil & used)


def test_element_judgement_hangs_off_roster_read():
    """读完编队就直接判属性：读取编队 → 主属性_X → 关窗，中间没有多余的路由节点。"""
    nodes = _nodes()
    read = nodes["读取编队_厄愿潮声"]
    assert read["recognition"]["param"]["expected"] == ["队长技设置"]
    assert read["action"]["param"]["custom_action"] == "ReadTeamRoster"
    assert read["next"] == [
        *(f"主属性_{element}_厄愿潮声" for element in ELEMENTS),
        "关闭编队窗口_厄愿潮声",
    ]
    assert "读取属性_厄愿潮声" not in nodes  # 纯直通节点已经删掉
    assert "记录主羁绊_厄愿潮声" not in nodes


def test_battle_entries_read_roster_first():
    """两条战斗链都必须先走「读取编队」，否则属性拿不到名单。"""
    nodes = _nodes()
    for name in ("战斗事件_厄愿潮声", "困难战斗事件_厄愿潮声"):
        nxt = [str(x).replace("[JumpBack]", "") for x in nodes[name]["next"]]
        assert "读取编队_厄愿潮声" in nxt, name


def test_only_battle_entries_and_event_fallback_close_window():
    """指向「关闭编队窗口」的只允许是读编队 / 五个属性节点 / 未知事件（事件保持直连）。"""
    nodes = _nodes()
    allowed = {"读取编队_厄愿潮声", "未知事件_厄愿潮声"} | {
        f"主属性_{element}_厄愿潮声" for element in ELEMENTS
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
