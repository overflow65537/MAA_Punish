"""厄愿潮声事件补全：苦战之后 / 无之烙印 / 旅途结束之前 / 未知事件兜底，接在事件确认之后。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from test_support.r2_pipeline import r2_nodes

ROOT = Path(__file__).resolve().parents[2]
LANGUAGES = ("zh_cn", "zh_tw", "en_us", "ja_jp")
NEW_EVENTS = ("苦战之后_厄愿潮声", "无之烙印_厄愿潮声", "旅途结束之前_厄愿潮声", "未知事件_厄愿潮声")
CRIMSON_MOON = "猩红之月_厄愿潮声"
ABANDONED_ROUND_TABLE = "废弃圆桌_厄愿潮声"


def _inside(roi: list[int], box: list[int]) -> bool:
    x, y, w, h = roi
    bx, by, bw, bh = box
    return x <= bx and y <= by and bx + bw <= x + w and by + bh <= y + h


def _nodes() -> dict:
    return r2_nodes()


def test_new_event_nodes_exist():
    nodes = _nodes()
    for name in NEW_EVENTS:
        assert name in nodes
    for name in (
        "苦战之后_继续_厄愿潮声",
        "苦战之后_进入隧道_厄愿潮声",
        "无之烙印_接受_厄愿潮声",
        "无之烙印_吸收_厄愿潮声",
        "旅途结束之前_选项_厄愿潮声",
        "旅途结束之前_收下_厄愿潮声",
        "未知事件_离开选项_厄愿潮声",
        "未知事件_第一个选项_厄愿潮声",
        "未知事件_右下按钮_厄愿潮声",
    ):
        assert name in nodes


def test_dialog_confirm_reaches_new_events_and_unknown_is_last_resort():
    nxt = _nodes()["事件确定"]["next"]
    for name in NEW_EVENTS:
        assert name in nxt
    # 兜底排在所有已知事件之后，只在其他都不认识时才进
    known = [n for n in nxt if n.endswith("_厄愿潮声") and n != "未知事件_厄愿潮声"]
    assert all(nxt.index(n) < nxt.index("未知事件_厄愿潮声") for n in known)


def test_special_confirm_only_gets_fallback_and_retries_itself_last():
    # 无之烙印 / 旅途结束之前 实测都是普通事件卡（对话事件 → 事件确定），不挂在特殊事件确认后面；
    # 未知事件兜底两种卡都可能遇到，两边都挂
    nxt = _nodes()["特殊事件确定"]["next"]
    assert "未知事件_厄愿潮声" in nxt
    assert "无之烙印_厄愿潮声" not in nxt and "旅途结束之前_厄愿潮声" not in nxt
    assert nxt[-1] == "特殊事件确定"


@pytest.mark.parametrize(
    "text, leave",
    [
        ("默默离开这里", True),
        ("感觉不值，该走了", True),
        ("投入7个姜饼", False),
        ("使用3瓶秘血补全画作", False),
    ],
)
def test_unknown_event_prefers_leave_option(text, leave):
    expected = _nodes()["未知事件_离开选项_厄愿潮声"]["recognition"]["param"]["expected"]
    assert any(re.search(p, text) for p in expected) is leave


def test_crimson_saint_event_wiring():
    """猩红圣女：普通事件卡 →「取走剩下的邀请函」→ 现有「下定决心」→「进行招募」→ 现有招募链 → 回主流程。"""
    nodes = _nodes()

    # 分发：当成普通事件卡，且必须排在兜底「未知事件」之前（next 顺序命中即停）
    nxt = nodes["事件确定"]["next"]
    assert nxt.count("猩红圣女_厄愿潮声") == 1
    assert nxt.index("猩红圣女_厄愿潮声") < nxt.index("未知事件_厄愿潮声")

    # 第一步点的选项；点完接现有的「下定决心」——那个节点自己没有 next，跑完会回到事件节点重扫，
    # 所以事件节点里不能再挂一次「下定决心」，否则会连点两次
    assert nodes["猩红圣女_对话1"]["next"] == ["下定决心_厄愿潮声", "空任务"]
    assert "下定决心_厄愿潮声" not in nodes["猩红圣女_厄愿潮声"]["next"]

    # 下定决心之后的「进行招募」必须挂在事件节点上，否则那一屏没人认、空等到超时
    assert "[JumpBack]进行招募_厄愿潮声" in nodes["猩红圣女_厄愿潮声"]["next"]

    # 进行招募之后：先认回地图（事件结束），再接现有招募链（领人 → 招募/升星 → 下一步）
    assert nodes["进行招募_厄愿潮声"]["next"] == [
        "事件完成_厄愿潮声",
        "领取人物_厄愿潮声",
        "确认招募",
        "确认招募完毕",
        "进行招募_厄愿潮声",
    ]


def test_crimson_moon_is_a_normal_event_card_before_the_unknown_fallback():
    """猩红之月：普通对话事件卡，认在兜底「未知事件」之前。"""
    nxt = _nodes()["事件确定"]["next"]
    assert nxt.count(CRIMSON_MOON) == 1
    assert nxt.index(CRIMSON_MOON) < nxt.index("未知事件_厄愿潮声")


def test_crimson_moon_follows_the_logged_click_order():
    """2026-12-14 20:25 的点击顺序：选项「与月光背道而驰」→ 下定决心 → 秘血卡 → 收集秘血。"""
    nodes = _nodes()
    moon = nodes[CRIMSON_MOON]

    # 事件结束页由「事件完成」收尾（当日实测 20:25:36 认到「第…章 完成度」）
    assert moon["next"][0] == "事件完成_厄愿潮声"
    assert [n for n in moon["next"] if "猩红之月_" in n] == [
        "[JumpBack]猩红之月_对话1",
        "[JumpBack]猩红之月_秘血",
        "[JumpBack]猩红之月_收集秘血",
    ]

    # 选项点完接现有的「下定决心」，那条链跑完回事件节点重扫；这两步不受本事件控制
    assert nodes["猩红之月_对话1"]["next"] == ["下定决心_厄愿潮声", "空任务"]
    assert nodes["猩红之月_对话1"]["recognition"]["param"]["expected"][0] == "与月光背道而驰"

    # 秘血卡点完固定接「收集秘血」：卡片文字点完还在，挂回事件节点会把同一张卡反复点下去
    assert nodes["猩红之月_秘血"]["next"] == ["猩红之月_收集秘血"]
    assert nodes["猩红之月_收集秘血"]["recognition"]["param"]["expected"][0] == "收集秘血"


def test_crimson_moon_boxes_come_from_the_log_rois():
    """ROI 里要真包住日志里的识别框，否则真机又要 20 秒超时。"""
    nodes = _nodes()

    def inside(roi: list[int], box: list[int]) -> bool:
        x, y, w, h = roi
        bx, by, bw, bh = box
        return x <= bx and y <= by and bx + bw <= x + w and by + bh <= y + h

    # 选项「与月光背道而驰」框 [754,409,121,21]
    assert inside(nodes["猩红之月_对话1"]["recognition"]["param"]["roi"], [754, 409, 121, 21])
    # 秘血卡名字框 [905,450,58,18]
    assert inside(nodes["猩红之月_秘血"]["recognition"]["param"]["roi"], [905, 450, 58, 18])
    # 收集按钮 [1085,635,106,33]
    assert inside(nodes["猩红之月_收集秘血"]["recognition"]["param"]["roi"], [1085, 635, 106, 33])


def test_crimson_moon_and_crimson_saint_do_not_cross_match():
    nodes = _nodes()
    moon = nodes[CRIMSON_MOON]["recognition"]["param"]["expected"]
    saint = nodes["猩红圣女_厄愿潮声"]["recognition"]["param"]["expected"]
    assert not re.search(moon, "猩红圣女")
    assert not re.search(saint, "猩红之月")


@pytest.mark.parametrize("lang", LANGUAGES)
def test_crimson_moon_notice_in_every_language(lang):
    data = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
    assert data.get(f"focus.{CRIMSON_MOON}", "").strip(), lang


def test_abandoned_round_table_is_a_normal_event_card_before_the_unknown_fallback():
    """废弃圆桌：普通对话事件卡（实测走「对话事件 → 事件确定」），认在兜底「未知事件」之前。"""
    nxt = _nodes()["事件确定"]["next"]
    assert nxt.count(ABANDONED_ROUND_TABLE) == 1
    assert nxt.index(ABANDONED_ROUND_TABLE) < nxt.index("未知事件_厄愿潮声")


def test_abandoned_round_table_follows_the_logged_click_order():
    """2026-12-14 21:52 的点击顺序：选项「拾起邀请函」→ 下定决心 → 奖励页「招募同伴」。"""
    nodes = _nodes()
    event = nodes[ABANDONED_ROUND_TABLE]

    # 事件结束页由「事件完成」收尾（当日实测 21:52:45 奖励页出现前还停在事件页）
    assert event["next"][0] == "事件完成_厄愿潮声"
    assert [n for n in event["next"] if "废弃圆桌_" in n] == [
        "[JumpBack]废弃圆桌_拾起邀请函",
        "[JumpBack]废弃圆桌_招募同伴",
    ]

    # 选项点完接现有的「下定决心」，那条链跑完回事件节点重扫；这两步不受本事件控制
    assert nodes["废弃圆桌_拾起邀请函"]["next"] == ["下定决心_厄愿潮声", "空任务"]
    assert nodes["废弃圆桌_拾起邀请函"]["recognition"]["param"]["expected"][0] == "拾起邀请函"
    assert "下定决心_厄愿潮声" not in event["next"]

    # 奖励页的「招募同伴」必须挂在事件节点上：点完进招募页，交给现有「领取人物」那条链
    assert nodes["废弃圆桌_招募同伴"]["recognition"]["param"]["expected"] == "招募同伴"
    assert "[JumpBack]领取人物_厄愿潮声" in event["next"]


def test_abandoned_round_table_boxes_come_from_the_log_rois():
    """ROI 里要真包住日志里的识别框，否则真机又要 20 秒超时。"""
    nodes = _nodes()

    # 标题框 [668,106,154,42]（21:52:39 实测）
    assert _inside(nodes[ABANDONED_ROUND_TABLE]["recognition"]["param"]["roi"], [668, 106, 154, 42])
    # 选项「拾起邀请函」框 [750,407,91,24]（21:52:41 实测）
    assert _inside(nodes["废弃圆桌_拾起邀请函"]["recognition"]["param"]["roi"], [750, 407, 91, 24])
    # 奖励页「招募同伴」框 [1084,636,107,32]（21:52:45 实测）
    assert _inside(nodes["废弃圆桌_招募同伴"]["recognition"]["param"]["roi"], [1084, 636, 107, 32])


def test_abandoned_round_table_does_not_cross_match_other_events():
    title = _nodes()[ABANDONED_ROUND_TABLE]["recognition"]["param"]["expected"]
    for other in ("废弃庭院", "另一面圆桌", "猩红之月", "猩红圣女"):
        assert not re.search(title, other)


@pytest.mark.parametrize("lang", LANGUAGES)
def test_abandoned_round_table_notice_in_every_language(lang):
    data = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
    assert data.get(f"focus.{ABANDONED_ROUND_TABLE}", "").strip(), lang
