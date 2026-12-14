"""厄愿潮声局内招募：同属性优先 → 刷新 → 原来那套羁绊颜色。

「属性_<元素>_厄愿潮声」读编队时按红位角色把「招募目标_左/中/右」的名单写成那一档，
并打开「刷新找同属性」；两个默认都是哨兵/关闭，认不出红位时行为和以前完全一样（只按金 → 紫 → 蓝招）。
"""

from __future__ import annotations

from test_support.r2_pipeline import r2_nodes

from action.basics import roguelike2_roster as roster

TARGET_NODES = tuple(f"招募目标_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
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


def test_target_nodes_are_off_in_the_default_pipeline():
    """没读到红位属性时不动作：名单是哨兵（永不命中），刷新节点默认关。"""
    nodes = _nodes()
    for node in TARGET_NODES:
        ocr = nodes[node]["recognition"]["param"]["all_of"][0]["recognition"]["param"]
        assert ocr["expected"] == SENTINEL, node
    assert nodes["刷新找同属性_厄愿潮声"]["enabled"] is False


def test_target_node_matches_name_then_clicks_above_it():
    """每张卡一个节点：OCR 名字格 + 该卡按钮是「招募/升星」，点名字框上方 60px 的招募按钮。"""
    nodes = _nodes()
    for index, node in enumerate(TARGET_NODES):
        rec = nodes[node]["recognition"]
        assert rec["type"] == "And"
        ocr = rec["param"]["all_of"][0]["recognition"]["param"]
        assert ocr["roi"] == NAME_ROIS[index]
        assert ocr["only_rec"] is True
        # 已经招过的卡（「已招募」）不算，否则点了没反应还会一直重试
        assert rec["param"]["all_of"][1] == f"羁绊卡{index + 1}可招募_厄愿潮声"
        # 偏移和「选择人物N_厄愿潮声」点招募按钮那套一致
        assert nodes[node]["action"] == {
            "type": "Click",
            "param": {"target_offset": [40, -60, -90, 0]},
        }
        assert "next" not in nodes[node]  # 点完回「领取人物」，由它接着点弹窗里的「确认招募」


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
    """「属性_<元素>」只写自己那一档名单，不会把别的属性写进来。"""
    nodes = _nodes()
    for element in roster.ELEMENTS:
        patch = nodes[f"属性_{element}_厄愿潮声"]["action"]["param"]["custom_action_param"]
        names = list(roster.ocr_names(element))
        assert patch["刷新找同属性_厄愿潮声"] == {"enabled": True}
        for node in TARGET_NODES:
            assert patch[node] == {"recognition": {"param": {"expected": names}}}, node


def test_roster_names_all_shipped_to_pipeline():
    """名单里的每个名字都得真的进 pipeline，不然那个角色永远招不到。"""
    nodes = _nodes()
    shipped = set(nodes["招募目标_左_厄愿潮声"]["recognition"]["param"]["all_of"][0][
        "recognition"
    ]["param"]["expected"])
    assert shipped == set(SENTINEL)  # 默认是哨兵，由属性节点写入真名单
    for element in roster.ELEMENTS:
        patch = nodes[f"属性_{element}_厄愿潮声"]["action"]["param"]["custom_action_param"]
        assert set(patch["招募目标_左_厄愿潮声"]["recognition"]["param"]["expected"]) == set(
            roster.ocr_names(element)
        )


def test_shop_and_event_entries_still_go_through_recruit_person():
    """买完邀约、战斗完成、事件给人都得回到「领取人物」，新规则才会生效。"""
    nodes = _nodes()
    for name in ("购买邀约确认_厄愿潮声", "战斗完成_厄愿潮声"):
        nxt = [str(x).removeprefix("[JumpBack]") for x in nodes[name]["next"]]
        assert "领取人物_厄愿潮声" in nxt, name
