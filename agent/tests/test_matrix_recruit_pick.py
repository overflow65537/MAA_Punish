"""矩阵循生「物归新主」开局选人：跳过精通低但没练过的弱卡。"""

from __future__ import annotations

import pytest

import action.basics.MatrixRecruitPick as module
from action.basics.MatrixRecruitPick import (
    RecruitCard,
    _Picker,
    first_qualified,
    parse_cards,
)
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult


def _row(y: int, mastery: str, power: str, *, joined: bool = True) -> list[FakeBestResult]:
    """一张卡的 OCR 文字，坐标取自 2026-12-15 14:39 的真机日志。"""
    items = [
        FakeBestResult(box=(196, y, 62, 18), text="精通等级"),
        FakeBestResult(box=(295, y - 1, 15, 20), text=mastery),
    ]
    if joined:
        items.append(FakeBestResult(box=(196, y + 20, 114, 20), text=f"战斗参数 {power}"))
    else:
        items.append(FakeBestResult(box=(196, y + 20, 60, 20), text="战斗参数"))
        items.append(FakeBestResult(box=(262, y + 20, 48, 20), text=power))
    return items


class TestParseCards:
    def test_reads_mastery_and_power_per_card(self):
        items = (
            [FakeBestResult(box=(96, 85, 33, 19), text="试玩")]
            + _row(109, "3", "5859")
            + _row(212, "1", "5813", joined=False)
            + [FakeBestResult(box=(283, 314, 27, 20), text="12")]
            + [FakeBestResult(box=(196, 315, 61, 17), text="精通等级")]
            + [FakeBestResult(box=(196, 334, 114, 20), text="战斗参数953")]
        )

        cards = parse_cards(items)

        assert [(c.mastery, c.power) for c in cards] == [(3, 5859), (1, 5813), (12, 953)]
        assert cards[0].box == (196, 109, 62, 18)

    def test_card_without_power_keeps_none(self):
        cards = parse_cards([FakeBestResult(box=(196, 109, 62, 18), text="精通等级")])

        assert cards == [RecruitCard((196, 109, 62, 18), None, None)]


class TestFirstQualified:
    def test_skips_weak_card_with_low_mastery(self):
        cards = [
            RecruitCard((0, 100, 1, 1), 0, 953),
            RecruitCard((0, 200, 1, 1), 3, 5859),
            RecruitCard((0, 300, 1, 1), 1, 5813),
        ]

        assert first_qualified(cards, 3, 3000) == cards[2]

    def test_unreadable_power_is_not_qualified(self):
        assert first_qualified([RecruitCard((0, 0, 1, 1), 0, None)], 3, 3000) is None


class _PagesContext(FakeContext):
    """每页一份 OCR 结果；滑动_选人 翻到下一页，反向滑动_选人 退一页。"""

    def __init__(self, pages: list[list[FakeBestResult]]) -> None:
        super().__init__()
        self.pages = pages
        self.page = 0

    def run_recognition(self, entry, image=None, pipeline_override=None):
        items = self.pages[self.page]
        return FakeRecognitionResult(
            hit=bool(items), best_result=items[0] if items else None, all_results=items
        )

    def run_action(self, entry, pipeline_override=None):
        self.actions.append(entry)
        if entry == "滑动_选人":
            self.page = min(self.page + 1, len(self.pages) - 1)
        elif entry == "反向滑动_选人":
            self.page = max(self.page - 1, 0)
        return True


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    class _Time:
        @staticmethod
        def sleep(_seconds):
            return None

    monkeypatch.setattr(module, "time", _Time)


class TestPicker:
    def test_clicks_strong_low_mastery_card_on_later_page(self):
        context = _PagesContext(
            [
                _row(109, "3", "5859") + _row(212, "0", "953"),
                _row(109, "1", "5813") + _row(212, "0", "5776"),
            ]
        )

        assert _Picker(context).pick(3, 3000, 6) is True
        assert context.tasker.controller.clicks == [(227, 118)]
        assert context.page == 1

    def test_falls_back_to_highest_power_when_none_qualifies(self):
        context = _PagesContext(
            [
                _row(109, "3", "5859") + _row(212, "3", "6107"),
                _row(109, "0", "953") + _row(212, "1", "948"),
            ]
        )

        assert _Picker(context).pick(3, 3000, 2) is True
        # 回到第一页，点 6107 那张
        assert context.page == 0
        assert context.tasker.controller.clicks == [(227, 221)]

    def test_nothing_read_returns_false(self):
        context = _PagesContext([[]])

        assert _Picker(context).pick(3, 3000, 1) is False
        assert context.tasker.controller.clicks == []
