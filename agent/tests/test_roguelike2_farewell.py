"""厄愿潮声通关后的「告别」结算页。

2026-12-14 13:28：第五章 BOSS 打完、停在「告别」页，链路上没有能认这一页的节点，干等到超时。
现在拆成两个节点：`肉鸽通关_告别_厄愿潮声` 只认页面（BOSS 链路里用它认出来，免得被通用
「点击继续」当普通过场点掉），`结局_告别_厄愿潮声` 是「告别」结局的播报节点（focus 播报，
不点任何东西，和 `结局_潮噬_厄愿潮声` 同形）——点掉这一页交给外层链路的下一步 / 点击继续。
"""

from __future__ import annotations

from test_support.r2_pipeline import r2_nodes

PAGE = "肉鸽通关_告别_厄愿潮声"
NODE = "结局_告别_厄愿潮声"
ROI = [486, 0, 315, 125]
EXPECTED = ["告别"]


def test_clear_page_is_recognised_on_the_boss_chain():
    assert PAGE in r2_nodes()["BOSS战_继续作战_厄愿潮声"]["next"]


def test_clear_page_matches_the_farewell_text():
    param = r2_nodes()[PAGE]["recognition"]["param"]
    assert param["roi"] == ROI
    assert param["expected"] == EXPECTED


def test_farewell_ending_is_recognised_in_the_map_loop():
    nodes = r2_nodes()
    assert NODE in nodes["肉鸽内部_厄愿潮声"]["next"]

    node = nodes[NODE]
    # 结局页只看标题、只播报：动作留空（DoNothing），点页面的活交给外层
    assert node["recognition"]["type"] == "OCR"
    assert node["recognition"]["param"]["roi"] == ROI
    assert node["recognition"]["param"]["expected"] == EXPECTED
    assert "action" not in node
    assert node["pre_delay"] >= 1000
    assert node["post_delay"] >= 1000
    assert node["focus"] == {"Node.Recognition.Succeeded": "$focus.结局_告别_厄愿潮声"}


def test_farewell_page_and_ending_use_the_same_recognition():
    """两个节点认的是同一块标题，别改一个忘另一个（改了也只算一次识别，不会漂）。"""
    nodes = r2_nodes()
    assert nodes[PAGE]["recognition"] == nodes[NODE]["recognition"]
