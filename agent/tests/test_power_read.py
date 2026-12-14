"""读战力：只认过阈值的 OCR 结果，``all_results`` 里的低置信候选不能当数字用。"""

from __future__ import annotations

from action.basics.selection.power import read_power

from test_support.fakes import (
    FakeBestResult,
    FakeContext,
    FakeRecognitionResult,
)

BOX = (100, 200, 60, 80)
LABEL_NODE = "识别战斗参数"
VALUE_NODE = "识别战力"


def _hit(*texts: str) -> FakeRecognitionResult:
    items = [FakeBestResult(box=BOX, text=text, score=0.9) for text in texts]
    return FakeRecognitionResult(
        hit=True, best_result=items[0], filtered_results=items
    )


def _miss() -> FakeRecognitionResult:
    return FakeRecognitionResult(hit=False)


def _context(results: dict[str, FakeRecognitionResult]) -> FakeContext:
    context = FakeContext()
    context.recognition_map = dict(results)
    return context


class TestReadPower:
    def test_reads_value_from_filtered_results(self):
        context = _context({LABEL_NODE: _hit("战斗参数"), VALUE_NODE: _hit("5594")})

        assert read_power(context, None, BOX) == 5594

    def test_below_threshold_candidates_are_ignored(self):
        """all_results 按横向排序，左边那张卡的 1794 会排在真值前面。"""
        value = _hit("5594")
        value.all_results = [
            FakeBestResult(box=(9, 190, 60, 80), text="1794", score=0.41),
            FakeBestResult(box=BOX, text="5594", score=0.93),
        ]
        context = _context({LABEL_NODE: _hit("战斗参数"), VALUE_NODE: value})

        assert read_power(context, None, BOX) == 5594

    def test_label_miss_returns_none(self):
        context = _context({LABEL_NODE: _miss()})

        assert read_power(context, None, BOX) is None

    def test_falls_back_to_label_text(self):
        """战力节点没命中时，标签那一步读到的文本仍可兜底（历史行为）。"""
        context = _context(
            {LABEL_NODE: _hit("战斗参数 5594"), VALUE_NODE: _miss()}
        )

        assert read_power(context, None, BOX) == 5594
