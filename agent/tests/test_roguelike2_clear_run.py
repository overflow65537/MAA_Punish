"""厄愿潮声「打通关」开关：BOSS 入场流程。

v3.14.1 起「进入战斗_厄愿潮声」点完「确认选择」后，next 只等「确认进入作战界面」（5 秒），
等不到就走 on_error → 返回主菜单 → 放弃整局。BOSS 战在作战开始前先有剧情对话
（面对她 / 继续 / 准备战斗！），终局 BOSS 还先有「遵从柯蕾多尔」选项，所以打通关开着时
要让「进入战斗」的 next 同时能接住这两种画面（2026-12-11 13:04 实测：第三章 BOSS 因此被放弃）。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _yes_override() -> dict:
    task = json.loads((ROOT / "tasks" / "厄愿潮声.json").read_text(encoding="utf-8"))
    cases = task["option"]["厄愿潮声打通关"]["cases"]
    return next(c for c in cases if c["name"] == "Yes")["pipeline_override"]


def test_enter_battle_waits_for_prep_and_handles_boss_dialogue():
    nxt = _yes_override()["进入战斗_厄愿潮声"]["next"]

    # 作者的到位确认保留在第一位，普通战斗不受影响
    assert nxt[0] == "确认进入作战界面"
    # 对话 / 终局选项点完要回来继续等作战开始，所以必须是 JumpBack
    assert "[JumpBack]BOSS对话_厄愿潮声" in nxt
    assert "[JumpBack]终局_遵从_厄愿潮声" in nxt


def test_override_only_touches_next():
    # 只改 next：识别、超时、on_error（到位失败时回主菜单）沿用作者版本
    assert set(_yes_override()["进入战斗_厄愿潮声"]) == {"next"}


def test_boss_failure_goes_back_to_main_flow():
    # 作者意见（#215 12-11）：BOSS 打输就挂「肉鸽失败」回主流程重开，不在 BOSS 那边另写结算流程
    nxt = _yes_override()["BOSS战_厄愿潮声"]["next"]
    assert "肉鸽失败_厄愿潮声" in nxt
    # 排在通用「点击继续」之前：徽记过场由肉鸽失败点掉并回主流程，而不是被点击继续点掉留在 BOSS 流程里
    assert nxt.index("肉鸽失败_厄愿潮声") < nxt.index("[JumpBack]点击继续")
    # 打赢通关（第五章）后结算页是「告别 PUNISHING」，流程还停在 BOSS 战里，主流程的潮噬结算接不到，
    # 要在这里直接认（2026-12-12 12:45 打通关后卡在告别结算页；点「下一步」后由它接回主流程重开）
    assert "潮噬结算_厄愿潮声" in nxt
    assert nxt.index("肉鸽失败_厄愿潮声") < nxt.index("潮噬结算_厄愿潮声") < nxt.index("[JumpBack]点击继续")


def test_referenced_nodes_exist():
    text = (ROOT / "resource" / "base" / "pipeline" / "Roguelike_2" / "Roguelike_2.jsonc").read_text(
        encoding="utf-8"
    )
    for name in _yes_override()["进入战斗_厄愿潮声"]["next"]:
        assert f'"{name.removeprefix("[JumpBack]")}": {{' in text, name


def _r2_nodes() -> dict:
    path = ROOT / "resource" / "base" / "pipeline" / "Roguelike_2" / "Roguelike_2.jsonc"
    return json.loads(path.read_text(encoding="utf-8"))


def test_settlement_page_handled_in_main_flow():
    # BOSS 打输：「肉鸽失败」点掉中部的「潮噬」提示后，还会进一张结算页（顶部大字「潮噬 / 告别
    # PUNISHING」，右下「下一步」）。肉鸽失败的框在画面中部认不到它，主流程要能点「下一步」回去重开
    # （2026-12-10 没有这个节点时卡在结算页；2026-12-12 10:06 实测：肉鸽失败 → 潮噬结算 → 开始旅途）。
    nodes = _r2_nodes()
    assert "[JumpBack]潮噬结算_厄愿潮声" in nodes["厄愿潮声"]["next"]

    node = nodes["潮噬结算_厄愿潮声"]
    reco = node["recognition"]
    assert reco["type"] == "And"
    # 标题和「下一步」都要认到才点，点的是「下一步」那一框
    assert reco["param"]["all_of"] == ["潮噬结算_标题_厄愿潮声", "潮噬结算_下一步_厄愿潮声"]
    assert reco["param"]["box_index"] == 1
    assert node["next"] == ["厄愿潮声"]

    title = nodes["潮噬结算_标题_厄愿潮声"]["recognition"]["param"]["expected"]
    assert "潮噬" in title and any("告" in e for e in title)
