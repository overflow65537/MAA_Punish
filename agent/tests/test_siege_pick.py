"""Tests for 拟真围剿选人：按 OCR 文本切行 → 跳过被「编队中」覆盖的卡。

这里同时钉三件事，全是 2026-12-06「选人界面卡死」暴露出来的：

1. ``box`` 运行时是 ``list[int]``（maa 5.11+），不是 ``Rect``；
2. ``custom_action_param`` 缺省时框架传的是字符串 ``"null"``；
3. OCR 漏掉某张卡的「编队中」徽标时，动作必须换下一张，不能原地反复点。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np
from maa.custom_action import CustomAction
from maa.define import Rect

from action.basics.SiegePickRole import SiegePickRole
from action.basics.selection.siege_pick import iter_cards, pick_card_by_text
from test_support.fakes import FakeContext


@dataclass
class OcrItem:
    box: Rect | list
    text: str
    score: float = 0.99


def item(text: str, x: int, y: int, w: int = 60, h: int = 20) -> OcrItem:
    return OcrItem(box=Rect(x, y, w, h), text=text)


def roster(*rows: tuple[int, bool]) -> list[OcrItem]:
    """rows: (战斗参数 y, 这张卡是否有编队中徽标)。"""
    out: list[OcrItem] = []
    for y, enrolled in rows:
        out.append(item("战斗参数", 214, y, 51, 17))
        out.append(item("等级", 214, y + 22, 13, 13))
        if enrolled:
            out.append(item("编队中", 120, y - 62, 40, 16))
    return out


# 2026-12-06 用户报告的那一屏（1280x720）真实 OCR 结果，box 是运行时形态 list[int]。
# 卡 1、卡 2 都带「编队中」徽标，但 OCR 只认出卡 1 的；卡 3 的「战斗参数」被
# 浮动提示盖住没认出来；浮动提示「编队中已有相同构造体」落在卡 3 的位置。
REPORTED_SCREEN = [
    OcrItem([246, 129, 52, 17], "战斗参数"),
    OcrItem([154, 142, 54, 18], "编队中"),
    OcrItem([247, 152, 16, 14], "等"),
    OcrItem([283, 152, 15, 14], "级"),
    OcrItem([317, 129, 17, 18], "5"),
    OcrItem([247, 248, 52, 17], "战斗参数"),
    OcrItem([249, 216, 32, 20], "4T"),
    OcrItem([315, 248, 19, 18], "55"),
    OcrItem([247, 272, 14, 12], "等"),
    OcrItem([284, 271, 14, 14], "级"),
    OcrItem([160, 345, 171, 20], "编队中已有相同构造体"),
    OcrItem([246, 487, 51, 15], "战斗参数"),
    OcrItem([317, 486, 17, 19], "6"),
    OcrItem([247, 510, 15, 13], "等"),
    OcrItem([283, 510, 15, 13], "级"),
]


# ---------- 纯逻辑 ----------


def test_picks_first_free_card():
    picked = pick_card_by_text(roster((131, True), (250, False), (369, False)))
    assert picked is not None
    assert picked.card.y == 250
    assert (picked.x, picked.y) == (214 - 74, 250 - 11)


def test_skips_enrolled_card():
    picked = pick_card_by_text(roster((131, True), (250, False)))
    assert picked is not None and picked.card.y == 250


def test_returns_none_when_all_enrolled():
    assert pick_card_by_text(roster((131, True), (250, True))) is None


def test_returns_none_without_rows():
    assert pick_card_by_text([item("返回", 40, 20)]) is None
    assert pick_card_by_text([]) is None


def test_duplicate_toast_blocks_that_card():
    """浮动提示「编队中已有相同构造体」也算这张卡不行。"""
    results = roster((131, False), (250, False))
    results.append(item("编队中已有相同构造体", 120, 178, 200, 24))
    picked = pick_card_by_text(results)
    assert picked is not None
    # 提示落在第 2 行（250-80=170 ~ 250+30=280）范围内 → 跳过第 2 行
    assert picked.card.y == 131


def test_band_bounds_are_respected():
    results = [item("战斗参数", 214, 300)]
    # 标记框 y=220、高 16 → 中心 y=228；band_up=80 时上边界 220，命中
    results.append(item("编队中", 120, 300 - 80, 40, 16))
    assert pick_card_by_text(results) is None
    assert pick_card_by_text(results, band_up=71) is not None


def test_click_offsets_are_configurable():
    picked = pick_card_by_text(roster((131, False)), click_dx=-60, click_dy=-5)
    assert picked is not None and (picked.x, picked.y) == (154, 126)


def test_ignores_non_ocr_items():
    picked = pick_card_by_text([item("战斗参数", 214, 131), object()])
    assert picked is not None


def test_accepts_runtime_list_boxes():
    """运行时 OCRResult.box 是 list[int]，没有 .x/.y/.w/.h（旧实现就炸在这）。"""
    results = [
        OcrItem([214, 131, 51, 17], "战斗参数"),
        OcrItem([120, 69, 40, 16], "编队中"),
        OcrItem([214, 250, 51, 17], "战斗参数"),
    ]
    picked = pick_card_by_text(results)
    assert picked is not None
    assert picked.card.y == 250
    assert (picked.x, picked.y) == (214 - 74, 250 - 11)


def test_reported_screen_candidates():
    """用户那一屏：卡 1 的徽标认出来了，卡 2 的没认出来，卡 3 被提示挡住。

    候选应是卡 2(248) 和卡 4(487)——动作层先点卡 2，发现点不动再换卡 4。
    """
    cards = iter_cards(REPORTED_SCREEN)
    assert [card.card.y for card in cards] == [248, 487]
    assert [(card.x, card.y) for card in cards] == [(173, 237), (172, 476)]


# ---------- CustomAction ----------


class Detail:
    """识别结果替身：动作只关心 filtered/all_results 与 hit。"""

    def __init__(self, results: list | None = None, hit: bool = True):
        self.all_results = results or []
        self.filtered_results = results or []
        self.hit = hit


class OcrContext(FakeContext):
    def __init__(self, cards: list, enlist_hits: tuple[bool, ...] = (True,)):
        super().__init__()
        self.recognition_map["拟真围剿_选人OCR"] = Detail(cards)
        self.result_seq["编入队伍"] = [Detail(hit=hit) for hit in enlist_hits]
        self.calls: list[str] = []

    def run_recognition(self, entry, image=None, pipeline_override=None):
        self.calls.append(entry)
        return super().run_recognition(entry, image, pipeline_override)


def run_action(
    results,
    param=None,
    image=None,
    enlist_hits: tuple[bool, ...] = (True,),
):
    context = OcrContext(results, enlist_hits)
    context.tasker.controller.image = (
        image if image is not None else np.zeros((720, 1280, 3), "uint8")
    )
    if isinstance(param, dict):
        param = json.dumps({**param, "verify_wait": param.get("verify_wait", 0)})
    argv = CustomAction.RunArg(
        task_detail=None,
        node_name="选择其他人物",
        custom_action_name="SiegePickRole",
        custom_action_param=param if param is not None else json.dumps({"verify_wait": 0}),
        reco_detail=None,
        box=Rect(0, 0, 0, 0),
    )
    return SiegePickRole().run(context, argv), context


def test_action_clicks_free_card():
    result, context = run_action(roster((131, True), (250, False)))
    assert result.success is True
    assert context.tasker.controller.clicks == [(140, 239)]
    assert context.calls == ["拟真围剿_选人OCR", "编入队伍"]


def test_action_fails_without_click_when_all_enrolled():
    result, context = run_action(roster((131, True)))
    assert result.success is False
    assert context.tasker.controller.clicks == []


def test_action_never_scrolls():
    """滑动归 Pipeline 的 拟真围剿_滑动选人 节点，动作里一次都不该滑。"""
    result, context = run_action([])
    assert result.success is False
    assert context.tasker.controller.swipes == []


def test_action_fails_on_bad_image():
    result, context = run_action(roster((131, False)), image=b"x")
    assert result.success is False
    assert context.tasker.controller.clicks == []


def test_action_tolerates_missing_param():
    """节点没写 custom_action_param 时框架传的是字符串 "null"。"""
    result, context = run_action(roster((131, False)), param="null")
    assert result.success is True
    assert len(context.tasker.controller.clicks) == 1


def test_action_tolerates_empty_and_garbage_param():
    for raw in ("", "{}", json.dumps([]), "not-json"):
        result, context = run_action(roster((131, False)), param=raw)
        assert result.success is True, raw
        assert len(context.tasker.controller.clicks) == 1, raw


def test_action_tries_next_card_when_badge_missed():
    """卡 1 的「编队中」被 OCR 漏掉 → 点上去没反应 → 换卡 2。"""
    cards = roster((131, False), (250, False))
    result, context = run_action(cards, param={"verify_tries": 1}, enlist_hits=(False, True))
    assert result.success is True
    assert context.tasker.controller.clicks == [
        (214 - 74, 131 - 11),
        (214 - 74, 250 - 11),
    ]
    assert context.calls == [
        "拟真围剿_选人OCR",
        "编入队伍",
        "编入队伍",
    ]


def test_action_returns_failure_when_nothing_sticks():
    cards = roster((131, False), (250, False), (369, False))
    result, context = run_action(cards, param={"verify_tries": 1}, enlist_hits=(False, False, False))
    assert result.success is False
    assert len(context.tasker.controller.clicks) == 3


def test_action_respects_max_tries():
    cards = roster((131, False), (250, False), (369, False))
    result, context = run_action(
        cards,
        param={"verify_tries": 1, "max_tries": 2},
        enlist_hits=(False, False, False),
    )
    assert result.success is False
    assert len(context.tasker.controller.clicks) == 2


def test_action_survives_recognition_exception():
    """复核节点缺失时不能把动作炸掉（否则框架吞异常、界面原地打转）。"""

    class BoomContext(OcrContext):
        def run_recognition(self, entry, image=None, pipeline_override=None):
            self.calls.append(entry)
            if entry == "编入队伍":
                raise RuntimeError("node not found")
            return super().run_recognition(entry, image, pipeline_override)

    context = BoomContext(roster((131, False)))
    context.tasker.controller.image = np.zeros((720, 1280, 3), "uint8")
    argv = CustomAction.RunArg(
        task_detail=None,
        node_name="选择其他人物",
        custom_action_name="SiegePickRole",
        custom_action_param=json.dumps({"verify_wait": 0}),
        reco_detail=None,
        box=Rect(0, 0, 0, 0),
    )
    result = SiegePickRole().run(context, argv)
    assert result.success is False
