"""厄愿潮声「地图选卡顺序」下拉框：优先战斗（默认）/ 优先困难 / 优先事件。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPT = "厄愿潮声优先事件"
J = "[JumpBack]"


def _task() -> dict:
    return json.loads((ROOT / "tasks" / "厄愿潮声.json").read_text(encoding="utf-8"))


def _cases() -> dict:
    return {c["name"]: c["pipeline_override"] for c in _task()["option"][OPT]["cases"]}


def _order(nxt: list[str]) -> list[str]:
    cards = ("困难战斗事件", "战斗事件", "对话事件", "特殊事件", "商店事件")
    return [n.replace(J, "").replace("_厄愿潮声", "") for n in nxt
            if n.replace(J, "").replace("_厄愿潮声", "") in cards]


def test_dropdown_replaces_old_switches():
    task = _task()
    opts = task["task"][0]["option"]
    assert OPT in opts
    assert "厄愿潮声优先战斗" not in opts and "厄愿潮声优先困难关卡" not in opts
    opt = task["option"][OPT]
    assert opt["type"] == "select"
    assert opt["default_case"] == "优先战斗"
    assert [c["name"] for c in opt["cases"]] == ["优先战斗", "优先困难", "优先事件"]


def test_card_order_per_case():
    cases = _cases()
    assert _order(cases["优先事件"]["肉鸽内部_厄愿潮声"]["next"]) == ["对话事件", "特殊事件", "商店事件", "战斗事件"]
    assert _order(cases["优先战斗"]["肉鸽内部_厄愿潮声"]["next"]) == ["战斗事件", "对话事件", "特殊事件", "商店事件"]
    assert _order(cases["优先困难"]["肉鸽内部_厄愿潮声"]["next"]) == ["困难战斗事件", "战斗事件", "对话事件", "特殊事件", "商店事件"]


def test_hard_battle_only_enabled_for_hard_case():
    cases = _cases()
    assert cases["优先困难"]["困难战斗事件_厄愿潮声"] == {"enabled": True}
    assert cases["优先战斗"]["困难战斗事件_厄愿潮声"] == {"enabled": False}
    assert cases["优先事件"]["困难战斗事件_厄愿潮声"] == {"enabled": False}


def test_every_case_keeps_failure_and_boss_handling():
    for name, ov in _cases().items():
        nxt = ov["肉鸽内部_厄愿潮声"]["next"]
        assert nxt[0] == "结局_潮噬_厄愿潮声", name
        assert J + "BOSS战_厄愿潮声" in nxt and J + "战斗完成_厄愿潮声" in nxt, name


def test_i18n_for_dropdown():
    for lang in ("zh_cn", "zh_tw", "en_us", "ja_jp"):
        d = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        for key in (f"option.{OPT}.label", f"option.{OPT}.description",
                    f"case.{OPT}.优先事件", f"case.{OPT}.优先战斗", f"case.{OPT}.优先困难"):
            assert d.get(key), (lang, key)
        assert not any(k.startswith("option.厄愿潮声优先战斗.") or k.startswith("option.厄愿潮声优先困难关卡.") for k in d)
