"""队伍预设按名字整名匹配，并在打开预设页后等画面稳定。

OCR 的 expected 是正则「包含」匹配：填「编队1」会命中「编队10」「编队11」「编队12」。
2026-12-11 自动主线 10-2：预设页没加载完就开始找，「滑动预设」先往下翻到 编队7~12，
「编队1」命中了空的「编队10」，点「使用」后进不了战斗，超时返回主菜单。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(path: Path) -> dict:
    return json.loads(re.sub(r"^\s*//.*$", "", path.read_text(encoding="utf-8"), flags=re.M))


def _preset_expected(obj) -> list[str]:
    """递归找出所有覆盖「选择预设」的 expected。"""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "选择预设" and isinstance(v, dict) and "expected" in v:
                found.append(v["expected"])
            found += _preset_expected(v)
    elif isinstance(obj, list):
        for v in obj:
            found += _preset_expected(v)
    return found


@pytest.mark.parametrize("task", ["自动主线.json", "幻痛囚笼.json", "纷争战区.json"])
def test_preset_name_is_matched_whole(task):
    expected = _preset_expected(_load(ROOT / "tasks" / task))
    assert expected, f"{task} 里没有找到选择预设"
    for exp in expected:
        assert exp == "^{编队名}$"


@pytest.mark.parametrize(
    "name, text, hit",
    [
        ("编队1", "编队1", True),
        ("编队1", "编队10", False),
        ("编队1", "编队11", False),
        ("编队10", "编队10", True),
        ("主线队", "主线队", True),
    ],
)
def test_whole_name_pattern(name, text, hit):
    pattern = "^{编队名}$".replace("{编队名}", name)
    assert bool(re.search(pattern, text)) is hit


def test_switch_preset_waits_for_page():
    node = _load(ROOT / "resource/base/pipeline/Role_Selection.jsonc")["切换预设"]
    assert node["post_wait_freezes"]["time"] >= 500
    assert node["next"][0] == "选择预设"
