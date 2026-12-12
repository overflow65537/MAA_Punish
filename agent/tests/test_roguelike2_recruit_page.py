"""厄愿潮声招募页与「姜饼多先进商店」的默认行为（开关已删除）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
R2 = ROOT / "resource/base/pipeline/Roguelike_2"


def _nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Event.jsonc"):
        nodes.update(json.loads((R2 / name).read_text(encoding="utf-8")))
    return nodes


@pytest.mark.parametrize(
    "title, hit",
    [
        ("里·超刻之邀约LV1", True),
        ("神秘邀约LV1", True),  # 战斗 / 事件给的邀约，没有「之」字
        ("请选择宝箱奖励", False),
    ],
)
def test_recruit_page_title(title, hit):
    expected = _nodes()["招募页标题_厄愿潮声"]["recognition"]["param"]["expected"]
    assert any(re.search(p, title) for p in expected) is hit


def test_remaining_recruit_uses_title_and_count():
    node = _nodes()["剩余招募_厄愿潮声"]
    assert node["recognition"]["param"]["all_of"] == ["招募页标题_厄愿潮声", "招募次数大于0_厄愿潮声"]
    assert "[JumpBack]剩余招募_厄愿潮声" in _nodes()["厄愿潮声"]["next"]


def test_ginger_shop_is_default_behaviour():
    # 用户 2026-12-12：开关删掉，姜饼多先进商店改成默认行为
    task = json.loads((ROOT / "tasks" / "厄愿潮声.json").read_text(encoding="utf-8"))
    assert "厄愿潮声姜饼多先进商店" not in task["task"][0]["option"]
    assert "厄愿潮声姜饼多先进商店" not in task["option"]
    nodes = _nodes()
    assert nodes["商店事件_姜饼多_厄愿潮声"].get("enabled", True) is True
    assert "[JumpBack]商店事件_姜饼多_厄愿潮声" in nodes["肉鸽内部_厄愿潮声"]["next"]
