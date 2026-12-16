"""MainStoryUnfinishedChapter：自动主线选章 + 4 种卡面进度 ROI。

坐标来自实机 Maa OCR（22:17 祈旅页、13:15 洄洋页、13:09 命途页、13:20 日志）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from recognition.exclusives.MainStoryUnfinishedChapter import (
    PERCENT_EXPECTED,
    PERCENT_OCR_NODE,
    MainStoryUnfinishedChapter,
    parse_percent,
    progress_roi,
    progress_side,
)
from test_support.fakes import (
    FakeBestResult,
    FakeContext,
    FakeRecognitionResult,
)

IMAGE_SIZE = (1280, 720)


@pytest.mark.parametrize(
    ("chapter", "side"),
    [
        ("09_黑星坠落", "right"),
        ("40_更美好的明天", "right"),
        ("41_长路归航", "left"),
        ("44_流光抛诸寰宇", "left"),
        ("ER00_游云鲸梦", "right"),
        ("ER15_烈日将烬", "right"),
        ("ER16_孑念空行", "left"),
        ("ER17_未来", "left"),
    ],
)
def test_progress_side(chapter, side):
    assert progress_side(chapter) == side


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("0%", 0),
        ("8%", 8),
        ("100%", 100),
        (" 4％ ", 4),
        ("00%", None),
        ("101%", None),
        ("%", None),
        ("0", None),
    ],
)
def test_parse_percent(text, value):
    assert parse_percent(text) == value


def _contains(roi, box):
    rx, ry, rw, rh = roi
    x, y, w, h = box
    return rx <= x and ry <= y and x + w <= rx + rw and y + h <= ry + rh


@pytest.mark.parametrize(
    ("title_box", "side", "expected_roi", "progress_box"),
    [
        # 祈旅：36 大卡 / ER13 小卡 / ER14 小卡，进度都在右上角
        ((218, 419, 132, 25), "right", (420, 119, 150, 280), (448, 210, 33, 22)),
        ((662, 226, 138, 26), "right", (870, 0, 150, 206), (893, 160, 28, 18)),
        ((936, 443, 122, 25), "right", (1128, 143, 150, 280), (1146, 374, 51, 24)),
        # 洄洋：43 / 44 进度在左上角
        ((534, 283, 132, 28), "left", (384, 0, 140, 123), (450, 46, 37, 23)),
        ((1170, 408, 109, 28), "left", (1020, 108, 140, 140), (1065, 174, 53, 20)),
        # 命途：20 的 ROI 从 263 开始，顶部分组 0% [200..252] 不在里面
        ((60, 400, 133, 29), "right", (263, 100, 150, 280), (290, 193, 34, 24)),
        ((725, 296, 141, 22), "right", (936, 0, 150, 276), (950, 225, 36, 26)),
    ],
)
def test_progress_roi_covers_card_badge(title_box, side, expected_roi, progress_box):
    roi = progress_roi(title_box, side, IMAGE_SIZE)

    assert roi == expected_roi
    assert _contains(roi, progress_box)


def test_progress_roi_excludes_group_header_for_20():
    roi = progress_roi((60, 400, 133, 29), "right", IMAGE_SIZE)

    assert roi is not None
    assert not _contains(roi, (200, 96, 52, 33))  # 左上角 "命途 0%"


def _base_context() -> FakeContext:
    context = FakeContext()
    context.node_data["自动主线"] = {
        "attach": {"20_烬海异途": True, "ER03_未语庭言": True}
    }
    context.node_data["检查需要进入的关卡"] = {
        "next": [
            {"name": "09_黑星坠落", "jump_back": False, "anchor": False},
            {"name": "10_永久列车", "jump_back": False, "anchor": False},
            {"name": "20_烬海异途", "jump_back": False, "anchor": False},
            {"name": "ER03_未语庭言", "jump_back": False, "anchor": False},
            {"name": "继续打开", "jump_back": True, "anchor": False},
            {"name": "检查需要进入的关卡", "jump_back": False, "anchor": False},
        ]
    }
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=True,
        filtered_results=[
            FakeBestResult(box=(460, 385, 132, 29), text="09 黑星坠落", score=0.99),
            FakeBestResult(box=(961, 473, 135, 34), text="10永久列车", score=0.99),
            FakeBestResult(box=(60, 400, 133, 29), text="20 烬海异途", score=0.99),
            FakeBestResult(
                box=(725, 296, 141, 22), text="ER03未语庭言", score=0.99
            ),
        ],
    )
    return context


def _percent_result(*items) -> FakeRecognitionResult:
    return FakeRecognitionResult(hit=True, filtered_results=list(items))


def test_analyze_picks_20_and_reads_badge_in_card_roi():
    context = _base_context()
    context.result_seq[PERCENT_OCR_NODE] = [
        _percent_result(
            FakeBestResult(box=(290, 193, 34, 24), text="0%", score=0.99)
        )
    ]

    result = MainStoryUnfinishedChapter().analyze(
        context, SimpleNamespace(image=None)
    )

    assert result is not None
    assert result.box == (60, 400, 133, 29)
    assert result.detail == {
        "chapter": "20_烬海异途",
        "progress": 0,
        "side": "right",
    }
    calls = [call["entry"] for call in context.recognition_calls]
    assert calls == ["检查需要进入的关卡_章节名", PERCENT_OCR_NODE]
    param = context.recognition_calls[1]["pipeline_override"][PERCENT_OCR_NODE][
        "recognition"
    ]["param"]
    assert param == {
        "roi": [263, 100, 150, 280],
        "expected": PERCENT_EXPECTED,
    }


def test_analyze_skips_100_percent_and_picks_next_card():
    context = _base_context()
    context.node_data["自动主线"] = {
        "attach": {"09_黑星坠落": True, "10_永久列车": True}
    }
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=True,
        filtered_results=[
            FakeBestResult(box=(460, 385, 132, 29), text="09 黑星坠落", score=0.99),
            FakeBestResult(box=(961, 473, 135, 34), text="10永久列车", score=0.99),
        ],
    )
    context.result_seq[PERCENT_OCR_NODE] = [
        _percent_result(
            FakeBestResult(box=(696, 182, 28, 19), text="100%", score=0.99)
        ),
        _percent_result(
            FakeBestResult(box=(1196, 270, 32, 22), text="0%", score=0.99)
        ),
    ]

    result = MainStoryUnfinishedChapter().analyze(
        context, SimpleNamespace(image=None)
    )

    assert result is not None
    assert result.box == (961, 473, 135, 34)
    assert result.detail["chapter"] == "10_永久列车"
    assert result.detail["progress"] == 0
    percent_calls = [
        call for call in context.recognition_calls if call["entry"] == PERCENT_OCR_NODE
    ]
    assert len(percent_calls) == 2
    assert percent_calls[0]["pipeline_override"][PERCENT_OCR_NODE]["recognition"][
        "param"
    ]["roi"] == [662, 85, 150, 280]


def test_analyze_left_top_progress_43():
    context = FakeContext()
    context.node_data["自动主线"] = {"attach": {"43_远信回响": True}}
    context.node_data["检查需要进入的关卡"] = {
        "next": [{"name": "43_远信回响", "jump_back": False, "anchor": False}]
    }
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=True,
        filtered_results=[
            FakeBestResult(box=(534, 283, 132, 28), text="43远信回响", score=0.99)
        ],
    )
    context.result_seq[PERCENT_OCR_NODE] = [
        _percent_result(
            FakeBestResult(box=(450, 46, 37, 23), text="4%", score=0.99)
        )
    ]

    result = MainStoryUnfinishedChapter().analyze(
        context, SimpleNamespace(image=None)
    )

    assert result is not None
    assert result.box == (534, 283, 132, 28)
    assert result.detail == {
        "chapter": "43_远信回响",
        "progress": 4,
        "side": "left",
    }
    param = context.recognition_calls[1]["pipeline_override"][PERCENT_OCR_NODE][
        "recognition"
    ]["param"]
    assert param["roi"] == [384, 0, 140, 123]


def test_analyze_returns_none_when_only_complete_chapter():
    context = FakeContext()
    context.node_data["自动主线"] = {"attach": {"ER14_理想笼": True}}
    context.node_data["检查需要进入的关卡"] = {
        "next": [{"name": "ER14_理想笼", "jump_back": False, "anchor": False}]
    }
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=True,
        filtered_results=[
            FakeBestResult(box=(936, 443, 122, 25), text="ER14 理想笼", score=0.99)
        ],
    )
    context.result_seq[PERCENT_OCR_NODE] = [
        _percent_result(
            FakeBestResult(box=(1146, 374, 51, 24), text="100%", score=0.99)
        )
    ]

    result = MainStoryUnfinishedChapter().analyze(
        context, SimpleNamespace(image=None)
    )

    assert result is None


def test_analyze_skips_left_card_when_its_progress_is_offscreen():
    """22:18 洄洋页：42 卡露出一半，标题可见但左上角进度在画面外；选 43。"""
    context = FakeContext()
    context.node_data["自动主线"] = {
        "attach": {"42_歧海循光": True, "43_远信回响": True}
    }
    context.node_data["检查需要进入的关卡"] = {
        "next": [
            {"name": "42_歧海循光", "jump_back": False, "anchor": False},
            {"name": "43_远信回响", "jump_back": False, "anchor": False},
        ]
    }
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=True,
        filtered_results=[
            FakeBestResult(box=(46, 407, 135, 32), text="42 歧海循光", score=0.97),
            FakeBestResult(box=(682, 283, 131, 28), text="43 远信回响", score=0.96),
        ],
    )
    context.result_seq[PERCENT_OCR_NODE] = [
        FakeRecognitionResult(hit=False),
        _percent_result(
            FakeBestResult(box=(601, 47, 32, 21), text="0%", score=0.99)
        ),
    ]

    result = MainStoryUnfinishedChapter().analyze(
        context, SimpleNamespace(image=None)
    )

    assert result is not None
    assert result.box == (682, 283, 131, 28)
    assert result.detail == {
        "chapter": "43_远信回响",
        "progress": 0,
        "side": "left",
    }
    percent_calls = [
        call for call in context.recognition_calls if call["entry"] == PERCENT_OCR_NODE
    ]
    assert len(percent_calls) == 2
    assert percent_calls[0]["pipeline_override"][PERCENT_OCR_NODE]["recognition"][
        "param"
    ]["roi"] == [0, 107, 36, 140]
    assert percent_calls[1]["pipeline_override"][PERCENT_OCR_NODE]["recognition"][
        "param"
    ]["roi"] == [532, 0, 140, 123]


def test_analyze_skips_percent_ocr_when_no_chapter_name_visible():
    context = _base_context()
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=False
    )

    result = MainStoryUnfinishedChapter().analyze(
        context, SimpleNamespace(image=None)
    )

    assert result is None
    assert [call["entry"] for call in context.recognition_calls] == [
        "检查需要进入的关卡_章节名"
    ]
