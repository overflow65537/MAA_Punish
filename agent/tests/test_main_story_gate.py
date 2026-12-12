"""自动主线资格：在主界面上，且等级 > 80 或已转生（读到勋阶）。

数据来自 UID 模块写进 ``UID信息`` 的 level / rank，不再看主界面那串数字。
"""

from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path

from recognition.exclusives.MainStoryQualified import SCENE_NODE, MainStoryQualified
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_ROOT = REPO_ROOT / "resource" / "base" / "pipeline"


@dataclass
class _Arg:
    image: object = b"fake"


def _hit_scene() -> FakeRecognitionResult:
    return FakeRecognitionResult(
        hit=True, best_result=FakeBestResult(box=(0, 0, 10, 10))
    )


def _context(*, level=None, rank=None, on_main_screen: bool = True) -> FakeContext:
    attach: dict = {}
    if level is not None:
        attach["level"] = level
    if rank is not None:
        attach["rank"] = rank
    ctx = FakeContext(uid_prefix="", node_data={"UID信息": {"attach": attach}})
    if on_main_screen:
        ctx.recognition_map[SCENE_NODE] = _hit_scene()
    return ctx


def _hit(ctx: FakeContext) -> bool:
    return MainStoryQualified().analyze(ctx, _Arg()) is not None


class TestQualified:
    def test_level_above_80(self):
        assert _hit(_context(level=81)) is True

    def test_level_120(self):
        assert _hit(_context(level=120)) is True

    def test_level_80_is_not_enough(self):
        assert _hit(_context(level=80)) is False

    def test_low_level(self):
        assert _hit(_context(level=65)) is False

    def test_rank_counts_as_qualified(self):
        """勋阶是 120 级后转生才有的；读到就直接算够资格，不看等级。"""
        assert _hit(_context(level=None, rank="上校")) is True
        assert _hit(_context(level=65, rank="上校")) is True

    def test_not_on_main_screen(self):
        """不在主界面不命中：让 [JumpBack]返回主菜单 先把界面带回来。"""
        assert _hit(_context(level=81, on_main_screen=False)) is False

    def test_no_uid_data_is_not_qualified(self):
        assert _hit(_context()) is False

    def test_blank_rank_is_not_qualified(self):
        assert _hit(_context(level=65, rank="  ")) is False

    def test_non_int_level_is_ignored(self):
        assert _hit(_context(level="81")) is False
        assert _hit(_context(level=True)) is False


def _strip_jsonc(text: str) -> str:
    """复用仓库自带的 JSONC 去注释实现。"""
    path = REPO_ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.strip_jsonc(text)


def _nodes(relative: str) -> dict:
    return json.loads(
        _strip_jsonc((PIPELINE_ROOT / relative).read_text(encoding="utf-8"))
    )


class TestWiring:
    def test_gate_uses_custom_recognition(self):
        nodes = _nodes("Auto_Main_Story/Main.json")
        reco = nodes["你够资格吗"]["recognition"]

        assert reco["type"] == "Custom"
        assert reco["param"]["custom_recognition"] == "MainStoryQualified"

    def test_old_level_ocr_nodes_are_gone(self):
        nodes = _nodes("Auto_Main_Story/Main.json")

        assert "再看看吧" not in nodes
        assert "检查通过" not in nodes
        assert "再看看吧" not in nodes["自动主线"]["next"]

    def test_not_qualified_path_kept(self):
        """不够资格时的播报还在：也许不够 + 它依赖的颜色/OCR 节点。"""
        nodes = _nodes("Auto_Main_Story/Main.json")

        assert "也许不够" in nodes["自动主线"]["next"]
        assert "检查不通过" in nodes
        assert "等级检查颜色" in nodes
