"""厄愿潮声打通关后的「告别」结算页。

2026-12-14 13:28：第五章 BOSS 打完、剧情跳过后停在「告别」页（右下金色「下一步」），
「BOSS战_打通关_厄愿潮声」的 next 里没有能认这一页的节点，干等到超时 → 返回主菜单 →
重启游戏，在告别页上按 esc 空转二十多分钟。入口里的「下一步_厄愿潮声」认蓝色按钮，
点不到金色的这一个，所以「通关_厄愿潮声」自己点，离开后交回入口节点开下一局。
"""

from __future__ import annotations

from test_support.r2_pipeline import r2_nodes

NODE = "通关_厄愿潮声"


def test_farewell_page_is_reachable_and_hands_back_to_entry():
    nodes = r2_nodes()
    assert NODE in nodes["BOSS战_打通关_厄愿潮声"]["next"]

    node = nodes[NODE]
    assert node["action"]["type"] == "Click"
    assert node.get("pre_delay", 0) >= 1000
    # 点完还在告别页就再点自己，离开后交回入口（入口不带识别，必须放最后）
    assert node["next"] == [NODE, "厄愿潮声"]
    # 点的是「下一步」那一项
    param = node["recognition"]["param"]
    assert param["box_index"] == 1
    assert param["all_of"][1]["recognition"]["param"]["expected"] == "下一步"
