"""厄愿潮声：未知事件给邀约时直接点「招募同伴」，误开的邀约详情能关掉（2026-12-14 17:26 卡死）。"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVENT = ROOT / "resource/base/pipeline/Roguelike_2/Roguelike_2_Event.jsonc"


def _load():
    text = EVENT.read_text(encoding="utf-8")
    text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    return json.loads(text)


def test_nodes_hooked_before_first_option():
    data = _load()
    nxt = [n.replace("[JumpBack]", "") for n in data["未知事件_厄愿潮声"]["next"]]
    close = nxt.index("未知事件_关闭邀约详情_厄愿潮声")
    recruit = nxt.index("未知事件_招募同伴_厄愿潮声")
    assert close < recruit < nxt.index("未知事件_离开选项_厄愿潮声") < nxt.index("未知事件_第一个选项_厄愿潮声")
    assert nxt.index("领取人物_厄愿潮声") < close


def test_recruit_node_only_matches_recruit_button():
    node = _load()["未知事件_招募同伴_厄愿潮声"]
    exp = node["recognition"]["param"]["expected"]
    assert exp == "招募同伴"
    assert node["action"]["type"] == "Click"


def test_close_detail_clicks_top_right_x():
    node = _load()["未知事件_关闭邀约详情_厄愿潮声"]
    items = node["recognition"]["param"]["all_of"]
    exps = [i["recognition"]["param"]["expected"] for i in items]
    assert exps == ["邀约LV", "^拥有"]
    x, y, w, h = node["action"]["param"]["target"]
    assert x > 1100 and y < 120
