"""厄愿潮声局内招募：同属性优先 → 刷新 → 原来那套羁绊颜色。

「属性_<元素>_厄愿潮声」读编队时按红位角色，把「招募目标_左/中/右_文字」的 expected 写成那一档，
并打开「刷新找同属性」；默认都是哨兵/关闭，认不出红位时行为和以前完全一样（只按金 → 紫 → 蓝招）。

名字格必须是**独立节点**：Override 只能改整节点的字段，改不了写在 And 里的内联识别
（2026-12-14 21:14 实测：属性_物理 把名单写进 And 节点，内联 OCR 的 expected 还是哨兵，36 次检查零命中）。
"""

from __future__ import annotations

from test_support.r2_pipeline import r2_nodes

from action.basics import roguelike2_roster as roster

TARGET_NODES = tuple(f"招募目标_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
TEXT_NODES = tuple(f"招募目标_{pos}_文字_厄愿潮声" for pos in ("左", "中", "右"))
COLOR_NODES = tuple(
    f"选择羁绊_{color}{index}" for color in ("金色", "紫色", "蓝色") for index in (1, 2, 3)
)
SENTINEL = ["^招募目标未设置$"]
NAME_ROIS = ([242, 440, 145, 24], [577, 440, 145, 24], [903, 440, 145, 24])


def _nodes() -> dict:
    return r2_nodes()


def test_recruit_chain_priority():
    """领取人物：弹窗 → 同属性三张卡 → 刷新 → 颜色 9 档 → 兜底。"""
    nxt = [str(x).removeprefix("[JumpBack]") for x in _nodes()["领取人物_厄愿潮声"]["next"]]
    assert nxt == [
        "确认招募",
        *TARGET_NODES,
        "刷新找同属性_厄愿潮声",
        *COLOR_NODES,
        "没有羁绊",
        "意外点击_羁绊选择",
    ]


def test_name_ocr_is_a_standalone_node():
    """名字格必须是独立节点：Override 改不到 And 里内联的识别。"""
    nodes = _nodes()
    for index, (text_node, target) in enumerate(zip(TEXT_NODES, TARGET_NODES, strict=True)):
        rec = nodes[text_node]["recognition"]
        assert rec["type"] == "OCR", text_node
        assert rec["param"]["roi"] == NAME_ROIS[index]
        assert rec["param"]["only_rec"] is True
        assert rec["param"]["expected"] == SENTINEL, text_node
        # 外层 And 只引用它，别再把 roi/expected 抄回 And 的 param（抄了也改不动）
        all_of = nodes[target]["recognition"]["param"]["all_of"]
        assert all_of == [text_node, f"羁绊卡{index + 1}可招募_厄愿潮声"]


def test_target_nodes_attack_the_card_above_the_name():
    """命中后按「选择人物N」那套偏移，点名字框上方 60px 的蓝色招募按钮。"""
    nodes = _nodes()
    for node in TARGET_NODES:
        assert nodes[node]["action"] == {
            "type": "Click",
            "param": {"target_offset": [40, -60, -90, 0]},
        }
        assert "next" not in nodes[node]  # 点完回「领取人物」，由它接着点弹窗里的「确认招募」


def test_refresh_is_off_until_an_element_is_known():
    """没读到红位属性时不动作：名单是哨兵（永不命中），刷新节点默认关。"""
    nodes = _nodes()
    assert nodes["刷新找同属性_厄愿潮声"]["enabled"] is False


def test_refresh_only_runs_while_count_left():
    """刷新节点：要同时看到「刷新 N（N≥1）」和「刷新」两个字，认不出数字就不刷。"""
    nodes = _nodes()
    refresh = nodes["刷新找同属性_厄愿潮声"]
    assert refresh["recognition"]["type"] == "And"
    assert refresh["recognition"]["param"]["all_of"] == [
        "刷新次数大于0_厄愿潮声",
        "刷新人物_厄愿潮声",
    ]
    assert refresh["recognition"]["param"]["box_index"] == 1
    assert refresh["action"] == {"type": "Click"}
    # 翻牌动画没停就回「领取人物」重看会被当成"没有目标"再刷一次，所以要等画面停住
    assert refresh["post_wait_freezes"]["time"] > 0

    count = nodes["刷新次数大于0_厄愿潮声"]
    assert count["recognition"]["type"] == "And"
    assert count["recognition"]["param"]["all_of"][0] == "刷新次数为0_厄愿潮声_颜色"
    ocr = count["recognition"]["param"]["all_of"][1]["recognition"]["param"]
    assert ocr["expected"] == ["[1-9]\\d*"]
    assert ocr["only_rec"] is True
    assert ocr["roi"] == "刷新次数为0_厄愿潮声_颜色"


def test_every_element_writes_its_own_roster():
    """「属性_<元素>」只写自己那一档名单，写到独立的名字格节点上。"""
    nodes = _nodes()
    for element in roster.ELEMENTS:
        patch = nodes[f"属性_{element}_厄愿潮声"]["action"]["param"][
            "custom_action_param"
        ]["patch"]
        names = list(roster.ocr_names(element))
        assert patch["刷新找同属性_厄愿潮声"] == {"enabled": True}
        for node in TEXT_NODES:
            assert patch[node] == {"recognition": {"param": {"expected": names}}}, node


def test_roster_names_all_shipped_to_pipeline():
    """名单里的每个名字都得真的进 pipeline，不然那个角色永远招不到。"""
    nodes = _nodes()
    for element in roster.ELEMENTS:
        patch = nodes[f"属性_{element}_厄愿潮声"]["action"]["param"][
            "custom_action_param"
        ]["patch"]
        assert set(patch[TEXT_NODES[0]]["recognition"]["param"]["expected"]) == set(
            roster.ocr_names(element)
        )


def test_shop_and_event_entries_still_go_through_recruit_person():
    """买完邀约、战斗完成、事件给人都得回到「领取人物」，新规则才会生效。"""
    nodes = _nodes()
    for name in ("购买邀约确认_厄愿潮声", "战斗完成_厄愿潮声"):
        nxt = [str(x).removeprefix("[JumpBack]") for x in nodes[name]["next"]]
        assert "领取人物_厄愿潮声" in nxt, name
