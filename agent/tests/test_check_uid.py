"""CheckUID：读三块 OCR → 校验/派生前缀 → 写 UID信息（导航由 pipeline 负责）。

必须钉死的行为：
- **不编排导航**：不 run_task、不判断主界面、不点返回；
- **只写一个节点**：``UID信息.attach``，不往任何消费节点推数据；
- **失败只失败当前任务**：success=False，由链上的 ``检查UID_失败`` 兜底；
- 等级 / 勋阶读不到只告警，不影响 UID。
"""

from __future__ import annotations

from dataclasses import dataclass

from action.basics.CheckUID import LEVEL_NODE, RANK_NODE, UID_NODE, CheckUID
from action.basics.uid_module import UID_DATA_NODE
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult


@dataclass
class _Arg:
    node_name: str = "检查UID_读取"
    custom_action_param: str = ""


def _hit(text: str) -> FakeRecognitionResult:
    return FakeRecognitionResult(
        hit=True, best_result=FakeBestResult(box=(0, 0, 10, 10), text=text)
    )


def _context(uid_text: str = "123456789", **kwargs) -> FakeContext:
    """造一个能读到 UID 的上下文（人已在个人主页）。"""
    ctx = FakeContext(**kwargs)
    ctx.recognition_map[UID_NODE] = _hit(uid_text)
    ctx.recognition_map[LEVEL_NODE] = _hit("70")
    ctx.recognition_map[RANK_NODE] = _hit("S")
    return ctx


def _run(ctx: FakeContext) -> object:
    return CheckUID().run(ctx, _Arg())


class TestSuccess:
    def test_writes_only_the_data_node(self):
        ctx = _context()

        result = _run(ctx)

        assert result.success is True
        patch = ctx.tasker.resource.overrides[-1]
        assert set(patch) == {UID_DATA_NODE}
        attach = patch[UID_DATA_NODE]["attach"]
        assert attach["cache_prefix"].startswith("u_")
        assert attach["level"] == 70
        assert attach["rank"] == "S"

    def test_reads_three_nodes_with_one_screencap(self):
        """三个识别节点共用同一次截图；不调 run_task。"""
        ctx = _context()

        _run(ctx)

        entries = [call["entry"] for call in ctx.recognition_calls]
        assert entries == [UID_NODE, LEVEL_NODE, RANK_NODE]
        assert ctx.tasker.controller.screencap_count == 1
        assert ctx.tasks == []

    def test_publish_merges_existing_attach(self):
        ctx = _context()
        ctx.node_data[UID_DATA_NODE] = {"attach": {"note": "keep"}}

        _run(ctx)

        attach = ctx.node_data[UID_DATA_NODE]["attach"]
        assert attach["note"] == "keep"
        assert attach["cache_prefix"].startswith("u_")


class TestPartialFailure:
    def test_level_and_rank_missing_only_warns(self):
        ctx = _context()
        ctx.recognition_map[LEVEL_NODE] = FakeRecognitionResult(hit=False)
        ctx.recognition_map[RANK_NODE] = FakeRecognitionResult(hit=False)

        result = _run(ctx)

        assert result.success is True
        attach = ctx.tasker.resource.overrides[-1][UID_DATA_NODE]["attach"]
        assert attach["level"] is None
        assert attach["rank"] is None


class TestFailure:
    def test_bad_uid_fails_without_publishing(self):
        ctx = _context(uid_text="not-a-number")

        result = _run(ctx)

        assert result.success is False
        assert ctx.tasker.resource.overrides == []

    def test_empty_uid_is_failure(self):
        ctx = _context(uid_text="")

        assert _run(ctx).success is False
