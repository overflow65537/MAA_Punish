"""厄愿潮声「鲨鲨特卖」卡：点卡要等、没选中再点；确认后可能是「鲨鲨置物箱」事件（2026-12-11 两次丢局）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

R2 = Path(__file__).resolve().parents[2] / "resource/base/pipeline/Roguelike_2"


def _nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Event.jsonc"):
        nodes.update(json.loads((R2 / name).read_text(encoding="utf-8")))
    return nodes


def test_shop_card_waits_and_retries_like_other_cards():
    card = _nodes()["商店事件_厄愿潮声"]
    assert card["pre_delay"] >= 1500
    assert card["next"] == ["商店确认_厄愿潮声", "商店事件_厄愿潮声"]


def test_shop_confirm_also_accepts_unknown_event():
    nxt = _nodes()["商店确认_厄愿潮声"]["next"]
    assert nxt[0] == "商店_厄愿潮声"
    assert "未知事件_厄愿潮声" in nxt
    assert nxt.index("未知事件_厄愿潮声") < nxt.index("商店确认_厄愿潮声")


def test_leave_option_covers_shark_box():
    expected = _nodes()["未知事件_离开选项_厄愿潮声"]["recognition"]["param"]["expected"]
    assert any(re.search(p, "感觉不值，该走了") for p in expected)
    assert not any(re.search(p, "投入7个姜饼") for p in expected)


def test_buy_cancel_waits_and_retries():
    # 2026-12-12 10:10:59：买不起时点「取消」没点上，购买框还开着，只等「结束交易」20 秒超时 →
    # 返回主菜单 → 终止整局。点前等动画结束，next 末尾带自己：没关上就再点一次。
    node = _nodes()["购买邀约取消_厄愿潮声"]
    assert node["pre_delay"] >= 1000
    assert node["next"] == ["结束交易_厄愿潮声", "购买邀约取消_厄愿潮声"]


def test_shop_buys_blood_after_invitations():
    # 用户 2026-12-12：「可以加入购买量贩仿生秘血」。邀约优先，秘血排在邀约后面、离店之前
    nodes = _nodes()
    shop = nodes["商店_厄愿潮声"]["next"]
    blood = shop.index("[JumpBack]购买秘血_厄愿潮声")
    assert shop.index("[JumpBack]购买折扣邀约_厄愿潮声") < blood
    assert shop.index("[JumpBack]购买邀约_厄愿潮声") < blood
    assert blood < shop.index("[JumpBack]结束交易_厄愿潮声")
    # 点邀约没弹购买框（已售罄被误认）时先看秘血，不直接离店
    for n in ("购买邀约_厄愿潮声", "购买折扣邀约_厄愿潮声"):
        assert nodes[n]["next"][-2:] == ["购买秘血_厄愿潮声", "结束交易_厄愿潮声"]


def test_blood_purchase_flow():
    nodes = _nodes()
    buy = nodes["购买秘血_厄愿潮声"]
    assert buy["recognition"]["param"]["all_of"] == [
        "商店_秘血商品名_厄愿潮声", "商店_秘血价格_厄愿潮声", "商店_秘血未售_厄愿潮声"
    ]
    assert buy["next"] == ["购买秘血确认_厄愿潮声", "结束交易_厄愿潮声"]
    confirm = nodes["购买秘血确认_厄愿潮声"]
    assert confirm["pre_delay"] >= 1000
    # 买到后回商店列表收尾（JumpBack 回商店再看），买不起由姜饼不足 / 取消接住
    assert confirm["next"][0] == "姜饼不足_厄愿潮声"
    assert confirm["next"][-2:] == ["购买秘血取消_厄愿潮声", "商店列表_厄愿潮声"]
    assert "next" not in nodes["商店列表_厄愿潮声"]
    cancel = nodes["购买秘血取消_厄愿潮声"]
    assert cancel["pre_delay"] >= 1000
    assert cancel["next"] == ["结束交易_厄愿潮声", "购买秘血取消_厄愿潮声"]


def test_shop_confirm_waits_before_retry_and_closes_stray_box():
    # 2026-12-12 11:25：点完「确认选择」过渡动画里它还在，补点打到商店页上开了秘血(大)购买框，
    # 购买框挡住商店标题，25 秒超时丢局。点完多等 2 秒再认；误开的购买框点「取消」回商店。
    nodes = _nodes()
    confirm = nodes["商店确认_厄愿潮声"]
    assert confirm["post_delay"] >= 2000
    assert confirm["next"] == ["商店_厄愿潮声", "购买框_误开_厄愿潮声", "未知事件_厄愿潮声", "商店确认_厄愿潮声"]
    stray = nodes["购买框_误开_厄愿潮声"]
    assert stray["recognition"]["param"]["all_of"] == ["购买框_取消按钮_厄愿潮声", "购买框_购买按钮_厄愿潮声"]
    assert stray["recognition"]["param"]["box_index"] == 0  # 点「取消」
    assert stray["pre_delay"] >= 1000
    assert stray["next"] == ["商店_厄愿潮声", "购买框_误开_厄愿潮声"]
