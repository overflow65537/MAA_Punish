"""Tests for 拟真围剿选人：按 OCR 文本切行 → 跳过被「编队中」覆盖的卡。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from maa.custom_action import CustomAction
from maa.define import Rect

from action.basics.SiegePickRole import SiegePickRole
from action.basics.selection.siege_pick import pick_card_by_text
from test_support.fakes import FakeContext


@dataclass
class OcrItem:
    box: Rect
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


# ---------- CustomAction ----------


class Detail:
    def __init__(self, results):
        self.all_results = results
        self.filtered_results = results


class OcrContext(FakeContext):
    def __init__(self, results):
        super().__init__()
        self._results = results
        self.calls = []

    def run_recognition(self, entry, image=None, pipeline_override=None):
        self.calls.append(entry)
        return Detail(self._results)


def run_action(results, param=None, image=None):
    context = OcrContext(results)
    context.tasker.controller.image = (
        image if image is not None else __import__("numpy").zeros((720, 1280, 3), "uint8")
    )
    argv = CustomAction.RunArg(
        task_detail=None,
        node_name="选择其他人物",
        custom_action_name="SiegePickRole",
        custom_action_param=json.dumps(param or {}),
        reco_detail=None,
        box=Rect(0, 0, 0, 0),
    )
    return SiegePickRole().run(context, argv), context


def test_action_clicks_free_card():
    result, context = run_action(roster((131, True), (250, False)))
    assert result.success is True
    assert context.tasker.controller.clicks == [(140, 239)]
    assert context.calls == ["拟真围剿_选人OCR"]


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
