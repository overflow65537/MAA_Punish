"""MainStoryUnfinishedChapter：自动主线选章 + 卡面进度 ROI。

坐标来自实机 Maa OCR（22:17 祈旅页、13:15 洄洋页、13:09 命途页、13:20 日志、
2026-12-19 洄洋页 37/40/41 宽标题章节日志）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from action.basics.MainStoryChapterSelect import RECOVERY_NODE, MainStoryChapterSelect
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
IMAGE = SimpleNamespace(shape=(720, 1280))


@pytest.mark.parametrize(
    ("chapter", "side"),
    [
        ("09_黑星坠落", "right"),
        ("40_更美好的明天", "right"),
        ("41_长路归航", "right"),
        ("42_歧海循光", "left"),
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
        ((218, 419, 132, 25), "right", (354, 149, 160, 250), (448, 210, 33, 22)),
        ((662, 226, 138, 26), "right", (801, 0, 160, 206), (893, 160, 28, 18)),
        ((936, 443, 122, 25), "right", (1067, 173, 160, 250), (1146, 374, 51, 24)),
        # 洄洋：43 / 44 进度在左上角
        ((534, 283, 132, 28), "left", (370, 13, 160, 120), (450, 46, 37, 23)),
        ((1170, 408, 109, 28), "left", (994, 138, 160, 120), (1065, 174, 53, 20)),
        # 命途：20 的 ROI 从 y=130 开始，顶部分组 0% [200..252, 96..129] 不在里面
        ((60, 400, 133, 29), "right", (196, 130, 160, 250), (290, 193, 34, 24)),
        ((725, 296, 141, 22), "right", (865, 26, 160, 250), (950, 225, 36, 26)),
        # 2026-12-19 洄洋页：37/41 进度在右上角，41 仍在右上角
        ((480, 423, 178, 27), "right", (639, 153, 160, 250), (672, 223, 30, 22)),
        ((992, 426, 130, 29), "right", (1127, 156, 153, 250), (1184, 226, 32, 23)),
        # 42/43/44/45 进度在左上角
        ((1108, 408, 132, 29), "left", (944, 138, 160, 120), (1009, 170, 51, 25)),
        ((244, 284, 129, 24), "left", (78, 14, 160, 120), (150, 47, 40, 22)),
        ((877, 408, 177, 29), "left", (735, 138, 160, 120), (796, 173, 32, 20)),
        ((409, 278, 176, 29), "left", (267, 8, 160, 120), (329, 41, 28, 22)),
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


def test_progress_roi_covers_wide_title_right_badge_40():
    """40 这类长标题章：进度徽标紧贴标题右缘，旧的标题右缘外 70 起会裁掉。"""
    roi = progress_roi((541, 426, 180, 29), "right", IMAGE_SIZE)

    assert roi == (701, 156, 160, 250)
    assert _contains(roi, (736, 226, 32, 23))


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


def test_recovery_resets_only_current_chapter_and_keeps_selection():
    context = _base_context()
    context.result_seq[PERCENT_OCR_NODE] = [
        _percent_result(FakeBestResult(box=(290, 193, 34, 24), text="8%", score=0.99))
    ]
    MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))
    selected = context.node_data["自动主线"]["attach"].copy()
    context.tasker.resource.node_list = [
        "20_关卡_20-1",
        "20_隐藏关卡_20-2",
        "20_关卡_20-1_哨兵",
        "ER03_关卡_ER03-1",
        "记录初始黑卡",
    ]
    cleared = []
    context.clear_hit_count = cleared.append
    context.get_hit_count = lambda name: int(name == RECOVERY_NODE)
    result = MainStoryChapterSelect().run(context, SimpleNamespace())
    assert result.success
    assert cleared == ["滑动_自动主线", "20_关卡_20-1", "20_隐藏关卡_20-2"]
    assert context.node_data["自动主线"]["attach"] == selected


def test_repeated_recovery_at_same_progress_reopens_current_chapter():
    context = _base_context()
    context.tasker.resource.node_list = ["20_关卡_20-1", "09_关卡_9-1"]
    cleared = []
    context.clear_hit_count = cleared.append
    for attempt in range(1, 6):
        context.result_seq[PERCENT_OCR_NODE] = [
            _percent_result(
                FakeBestResult(box=(290, 193, 34, 24), text="8%", score=0.99)
            )
        ]
        MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))
        context.get_hit_count = lambda name, n=attempt: (
            n if name == RECOVERY_NODE else 0
        )
        assert MainStoryChapterSelect().run(context, SimpleNamespace()).success
    assert cleared == ["滑动_自动主线", "20_关卡_20-1"] * 5


def test_analyze_picks_20_and_reads_badge_in_card_roi():
    context = _base_context()
    context.result_seq[PERCENT_OCR_NODE] = [
        _percent_result(
            FakeBestResult(box=(290, 193, 34, 24), text="0%", score=0.99)
        )
    ]

    result = MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))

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
        "roi": [196, 130, 160, 250],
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

    result = MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))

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
    ]["roi"] == [596, 115, 160, 250]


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

    result = MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))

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
    assert param["roi"] == [370, 13, 160, 120]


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

    result = MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))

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

    result = MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))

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
    ]["roi"] == [0, 137, 43, 120]
    assert percent_calls[1]["pipeline_override"][PERCENT_OCR_NODE]["recognition"][
        "param"
    ]["roi"] == [517, 13, 160, 120]


def test_analyze_skips_percent_ocr_when_no_chapter_name_visible():
    context = _base_context()
    context.recognition_map["检查需要进入的关卡_章节名"] = FakeRecognitionResult(
        hit=False
    )

    result = MainStoryUnfinishedChapter().analyze(context, SimpleNamespace(image=IMAGE))

    assert result is None
    assert [call["entry"] for call in context.recognition_calls] == [
        "检查需要进入的关卡_章节名"
    ]
