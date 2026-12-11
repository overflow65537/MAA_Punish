"""MainStoryLatestLevel：定位关卡时的编号过滤语义。"""

from __future__ import annotations

import json
import logging

import pytest
from maa.define import OCRResult

import recognition.exclusives.MainStoryLatestLevel as module
from recognition.exclusives.MainStoryLatestLevel import MainStoryLatestLevel


class _DummyLoggerComponent:
    """避免单测真的去 debug/ 下建日志文件。"""

    def __init__(self, name: str) -> None:
        self.logger = logging.getLogger(name)


@pytest.fixture(autouse=True)
def _no_log_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "LoggerComponent", _DummyLoggerComponent)


class _FakeRecognized:
    def __init__(self, texts: list[str]) -> None:
        self.filtered_results = [
            OCRResult(box=(0, 0, 10, 10), score=0.95, text=text) for text in texts
        ]
        self.all_results = self.filtered_results


class _FakeContext:
    def __init__(self, texts: list[str]) -> None:
        self._texts = texts
        self.overrides: list[tuple[str, list[str]]] = []

    def run_recognition(self, node, image, override):
        return _FakeRecognized(self._texts)

    def override_next(self, node_name: str, next_list: list[str]) -> bool:
        self.overrides.append((node_name, list(next_list)))
        return True


class _FakeArgv:
    def __init__(self, param: dict) -> None:
        self.custom_recognition_param = json.dumps(param)
        self.image = b""
        self.node_name = "16_定位隐藏关卡"


def _locate(param: dict, texts: list[str]):
    context = _FakeContext(texts)
    result = MainStoryLatestLevel().analyze(context, _FakeArgv(param))
    return result, context.overrides


def _override_next(overrides: list[tuple[str, list[str]]]) -> str:
    assert overrides, "识别成功却没有调用 override_next"
    return overrides[-1][1][0]


def test_hidden_locator_takes_max_visible_level() -> None:
    param = {"prefix": "16", "target_prefix": "16_隐藏关卡_16-", "max_level": 10}

    result, overrides = _locate(param, ["16-1", "16-7", "16-10"])

    assert result is not None
    assert _override_next(overrides) == "16_隐藏关卡_16-10"


def test_hidden_locator_filters_levels_above_max_level() -> None:
    param = {"prefix": "16", "target_prefix": "16_隐藏关卡_16-", "max_level": 10}

    _, overrides = _locate(param, ["16-1", "16-10", "16-15"])

    assert _override_next(overrides) == "16_隐藏关卡_16-10"


def test_min_level_zero_accepts_level_zero() -> None:
    # 11 章隐藏关卡从 11-0 起，min_level=0 不能被 `or 1` 之类的兜底吞掉
    param = {
        "prefix": "11",
        "target_prefix": "11_隐藏关卡_11-",
        "min_level": 0,
        "max_level": 5,
    }

    result, overrides = _locate(param, ["11-0"])

    assert result is not None
    assert _override_next(overrides) == "11_隐藏关卡_11-0"


def test_min_level_zero_still_picks_larger_level() -> None:
    param = {
        "prefix": "11",
        "target_prefix": "11_隐藏关卡_11-",
        "min_level": 0,
        "max_level": 5,
    }

    _, overrides = _locate(param, ["11-0", "11-3"])

    assert _override_next(overrides) == "11_隐藏关卡_11-3"


def test_default_min_level_keeps_regular_level_semantics() -> None:
    param = {"prefix": "11", "target_prefix": "11_关卡_11-", "max_level": 12}

    _, overrides = _locate(param, ["11-0", "11-2"])

    assert _override_next(overrides) == "11_关卡_11-2"


def test_no_level_label_returns_none() -> None:
    param = {"prefix": "16", "target_prefix": "16_隐藏关卡_16-", "max_level": 10}

    result, overrides = _locate(param, ["普通剧情", "16-"])

    assert result is None
    assert overrides == []
