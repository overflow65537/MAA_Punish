"""意识重启：秘血不够时不在弹窗上无限点「重启」（2026-12-14 18:15 点了 12 分钟）。"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
R4 = ROOT / "resource/base/pipeline/Roguelike_4/Roguelike_4.jsonc"
CHAIN = ["重启_寒境曙光", "重启_再点一次_寒境曙光", "重启_第三次_寒境曙光", "重启_第四次_寒境曙光"]


def _load():
    text = re.sub(r"^\s*//.*$", "", R4.read_text(encoding="utf-8"), flags=re.M)
    return json.loads(text)


def test_each_click_checks_not_enough_first_and_waits():
    data = _load()
    for name in CHAIN:
        node = data[name]
        assert node["next"][0] == "重启_道具不足_寒境曙光"
        assert node["post_delay"] >= 1500
        assert node["action"]["type"] == "Click"


def test_chain_is_bounded_and_ends_in_give_up():
    data = _load()
    for cur, nxt in zip(CHAIN, CHAIN[1:] + ["重启_点不动_放弃_寒境曙光"]):
        assert data[cur]["next"][1] == nxt
        assert data[cur]["next"][-1] == "空任务"
    assert data["重启_点不动_放弃_寒境曙光"]["next"] == ["重启_放弃_寒境曙光"]
    assert data["重启_道具不足_寒境曙光"]["next"] == ["重启_放弃_寒境曙光"]
    assert "action" not in data["重启_点不动_放弃_寒境曙光"]


def test_give_up_clicks_left_button():
    node = _load()["重启_放弃_寒境曙光"]
    assert node["recognition"]["param"]["expected"] == "放弃"
    assert node["next"] == ["重启_放弃_寒境曙光", "空任务"]
    assert _load()["重启_道具不足_寒境曙光"]["recognition"]["param"]["expected"] == "道具数量不足"
