"""矩阵循生「物归新主」开局选人：点精通 0~2 的那张卡，而不是列表第一张。

2026-12-15 日志：第 1 张卡（露娜·银冕）精通已是 3，「_数字」正确找到第 2 张卡的 0，
但 And 没写 box_index，点击落在第一项「精通等级」字样的第一个框（第 1 张卡）上。
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P = ROOT / "resource/base/pipeline/Roguelike_3/Roguelike_3.jsonc"


def _load():
    return json.loads(re.sub(r"^\s*//.*$", "", P.read_text(encoding="utf-8"), flags=re.M))


def test_click_lands_on_mastery_digit():
    param = _load()["点击精通等级低于3的人物"]["recognition"]["param"]
    assert param["all_of"][param["box_index"]] == "点击精通等级低于3的人物_数字"
