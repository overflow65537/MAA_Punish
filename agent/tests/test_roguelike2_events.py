"""厄愿潮声事件补全：苦战之后 / 无之烙印 / 旅途结束之前 / 未知事件兜底，接在事件确认之后。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

R2 = Path(__file__).resolve().parents[2] / "resource/base/pipeline/Roguelike_2"

NEW_EVENTS = ("苦战之后_厄愿潮声", "无之烙印_厄愿潮声", "旅途结束之前_厄愿潮声", "未知事件_厄愿潮声")


def _nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Event.jsonc"):
        nodes.update(json.loads((R2 / name).read_text(encoding="utf-8")))
    return nodes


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
