"""厄愿潮声通关后的「告别」结算页。

2026-12-14 13:28：第五章 BOSS 打完、剧情跳过后停在「告别」页（右下金色「下一步」），
链路上没有能认这一页的节点，干等到超时 → 返回主菜单 → 重启游戏，在告别页上按 esc
空转二十多分钟。现在拆成两个节点：`肉鸽通关_告别_厄愿潮声` 只认页面（BOSS 链路里用它
认出来，免得被通用「点击继续」当普通过场点掉），`结局_告别_厄愿潮声` 负责点掉并播报。
"""

from __future__ import annotations

from test_support.r2_pipeline import r2_nodes

PAGE = "肉鸽通关_告别_厄愿潮声"
NODE = "结局_告别_厄愿潮声"


def test_clear_page_is_recognised_on_the_boss_chain():
    assert PAGE in r2_nodes()["BOSS战_继续作战_厄愿潮声"]["next"]


def test_clear_page_matches_the_farewell_text():
    param = r2_nodes()[PAGE]["recognition"]["param"]
    assert param["expected"] == ["告别", "在潮声已止的世界中", "少女向你献上告别"]


def test_farewell_ending_is_clicked_from_the_map_loop():
    nodes = r2_nodes()
    assert NODE in nodes["肉鸽内部_厄愿潮声"]["next"]

    node = nodes[NODE]
    assert node["recognition"]["param"]["all_of"] == [PAGE]
    assert node["action"] == {"type": "Click"}
    assert node["pre_delay"] >= 1000
    assert node["post_delay"] >= 1000
