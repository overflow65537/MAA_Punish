"""厄愿潮声补队友：按战力挑卡、跳过编队中、流水线接线。"""

from __future__ import annotations

import json
from pathlib import Path

from action.basics import Roguelike2FillTeam as F
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult

ROOT = Path(__file__).resolve().parents[2]
R2 = ROOT / "resource/base/pipeline/Roguelike_2"


def _hit(*items: FakeBestResult) -> FakeRecognitionResult:
    return FakeRecognitionResult(hit=True, best_result=items[0], filtered_results=list(items))


def _label(y: int) -> FakeBestResult:
    return FakeBestResult(box=(217, y, 48, 14), text="战斗参数")


def _ctx(labels, in_team_y, powers) -> FakeContext:
    ctx = FakeContext()
    ctx.recognition_map[F.LABEL_NODE] = _hit(*[_label(y) for y in labels])
    if in_team_y:
        ctx.recognition_map[F.IN_TEAM_NODE] = _hit(
            *[FakeBestResult(box=(160, y - 8, 90, 16), text="编队中") for y in in_team_y]
        )
    ctx.result_seq[F.POWER_NODE] = [
        _hit(FakeBestResult(box=(283, 0, 40, 16), text=p)) if p else FakeRecognitionResult()
        for p in powers
    ]
    return ctx


def test_candidates_sorted_by_power_and_skip_low_level():
    # 59 号截图：5436（试玩游麟）/ 262 / 251 / 5694（试玩戏炎）/ 244；只收 4~5 位
    ctx = _ctx([132, 251, 370, 489, 607], [], ["5436", None, None, "5694", None])
    got = F.page_candidates(ctx, None)
    assert [p for p, _x, _y in got] == [5694, 5436]
    assert got[0][2] == 489 - 15  # 点卡片头像，在标签上方


def test_candidates_skip_rows_marked_in_team():
    # 89 号截图：第 1、4 行头像上「编队中」，第 2、3 行「编队中已有相同构造体」遮罩
    ctx = _ctx([132, 251, 370, 489], [154, 237, 356, 511], ["5436", "9999", "9999", "5694"])
    assert F.page_candidates(ctx, None) == []
    # 被跳过的行不读战力
    assert sum(c["entry"] == F.POWER_NODE for c in ctx.recognition_calls) == 0


def test_power_roi_follows_label():
    ctx = _ctx([132], [], ["5436"])
    F.page_candidates(ctx, None)
    call = next(c for c in ctx.recognition_calls if c["entry"] == F.POWER_NODE)
    roi = call["pipeline_override"][F.POWER_NODE]["recognition"]["param"]["roi"]
    assert roi[0] == 217 + 48 and roi[1] == 132 - 10


def test_rearm_only_when_option_on():
    ctx = FakeContext()
    F.rearm(ctx)
    assert ctx.pipeline_overrides == []
    ctx.node_data[F.ENTRY_NODE] = {"attach": {"want": True}}
    F.rearm(ctx)
    assert ctx.pipeline_overrides[-1] == {F.ENTRY_NODE: {"enabled": True}}


def _jl(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def test_pipeline_nodes_and_hooks():
    team = _jl(R2 / "Roguelike_2_Team.jsonc")
    entry = team[F.ENTRY_NODE]
    assert entry["enabled"] is False and entry["attach"] == {"want": False}
    assert entry["action"]["param"]["custom_action"] == "Roguelike2FillTeam"
    for node in (F.LIST_NODE, F.LABEL_NODE, F.POWER_NODE, F.IN_TEAM_NODE, F.JOIN_NODE, F.RED_FIRST_NODE):
        assert node in team
    for _c, plus, first in F.SLOTS:
        assert plus in team and first in team
    # 入口挂在每一处 [JumpBack]作战开始 之前
    lists = []
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Event.jsonc"):
        lists += [n["next"] for n in _jl(R2 / name).values() if isinstance(n, dict) and "next" in n]
    task = _jl(ROOT / "tasks" / "厄愿潮声.json")
    lists.append(task["option"]["厄愿潮声打通关"]["cases"][0]["pipeline_override"]["BOSS战_厄愿潮声"]["next"])
    hooked = [nx for nx in lists if "[JumpBack]作战开始" in nx]
    assert len(hooked) == 4
    for nx in hooked:
        assert nx.index("[JumpBack]补队友_厄愿潮声") == nx.index("[JumpBack]作战开始") - 1
    yes = next(c for c in task["option"]["厄愿潮声队友首发"]["cases"] if c["name"] == "Yes")
    assert yes["pipeline_override"][F.ENTRY_NODE] == {"enabled": True, "attach": {"want": True}}
