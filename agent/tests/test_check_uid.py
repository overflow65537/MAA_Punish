"""CheckUID：读 UID → 派生前缀 → 注入消费节点。

几条必须钉死的行为：
- **失败只失败当前任务**：不调 post_stop（那会停掉整个 tasker 实例）；
- **预热模式**失败也返回 success=True（不阻断「进入游戏」）；
- **会话命中**不再打开个人主页；
- **注入**要写全「检查UID」+ 6 个消费节点，且 attach 是 merge（不清掉旧键）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from action.basics.CheckUID import (
    CACHE_CONSUMER_NODES,
    LEVEL_NODE,
    MAIN_SCREEN_NODE,
    RANK_NODE,
    UID_NODE,
    CheckUID,
)
from action.basics.uid_session import clear_session
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult


@dataclass
class _Arg:
    node_name: str = "检查UID"
    custom_action_param: str = ""


def _hit(text: str) -> FakeRecognitionResult:
    return FakeRecognitionResult(
        hit=True, best_result=FakeBestResult(box=(0, 0, 10, 10), text=text)
    )


def _context(uid_text: str = "123456789", **kwargs) -> FakeContext:
    """造一个能读到 UID 的上下文。"""
    ctx = FakeContext(**kwargs)
    ctx.recognition_map[UID_NODE] = _hit(uid_text)
    ctx.recognition_map[LEVEL_NODE] = _hit("70")
    ctx.recognition_map[RANK_NODE] = _hit("S")
    # 默认已在主界面（否则 CheckUID 会先去调「返回主菜单」）
    ctx.recognition_map.setdefault(MAIN_SCREEN_NODE, _hit(""))
    return ctx


def _run(ctx: FakeContext, param: str = "") -> object:
    return CheckUID().run(ctx, _Arg(custom_action_param=param))


class TestSuccess:
    def test_injects_prefix_to_all_nodes(self):
        clear_session()
        ctx = _context()

        result = _run(ctx)

        assert result.success is True
        # 进主页 → 读 → 退出
        assert ctx.tasks == ["进入个人主页", "个人主页_退出"]
        patch = ctx.pipeline_overrides[-1]
        assert set(patch) == {"检查UID", *CACHE_CONSUMER_NODES}
        prefix = patch["检查UID"]["attach"]["cache_prefix"]
        assert prefix.startswith("u_")
        for node in CACHE_CONSUMER_NODES:
            assert patch[node]["attach"]["cache_prefix"] == prefix

    def test_records_level_and_rank(self):
        clear_session()
        ctx = _context()

        _run(ctx)

        attach = ctx.pipeline_overrides[-1]["检查UID"]["attach"]
        assert attach["level"] == 70
        assert attach["rank"] == "S"

    def test_attach_merge_keeps_existing_keys(self):
        """注入只写 cache_prefix/level/rank，不清掉节点上已有的键。"""
        clear_session()
        ctx = _context()
        ctx.node_data["检查UID"] = {"attach": {"update_frequency": "weekly"}}

        _run(ctx)

        # FakeContext 的 override_pipeline 模拟真框架的 merge
        assert ctx.node_data["检查UID"]["attach"]["update_frequency"] == "weekly"
        assert "cache_prefix" in ctx.node_data["检查UID"]["attach"]


class TestFailure:
    def test_uid_failure_fails_current_task_without_post_stop(self):
        clear_session()
        ctx = _context(uid_text="not-a-number")

        result = _run(ctx)

        assert result.success is False
        # 不该调 post_stop：FakeTasker 没有这个方法，调了会炸
        assert "个人主页_退出" in ctx.tasks  # 失败也要把界面带回来

    def test_empty_uid_is_failure(self):
        clear_session()
        ctx = _context(uid_text="")

        assert _run(ctx).success is False

    def test_level_failure_does_not_fail_task(self):
        """等级读不到只告警，UID 有效就照常成功。"""
        clear_session()
        ctx = _context()
        ctx.recognition_map[LEVEL_NODE] = FakeRecognitionResult(hit=False)

        result = _run(ctx)

        assert result.success is True
        assert ctx.pipeline_overrides[-1]["检查UID"]["attach"]["level"] is None


class TestWarmup:
    def test_warmup_failure_returns_success(self):
        """预热失败不阻断「进入游戏」。"""
        clear_session()
        ctx = _context(uid_text="bad")

        result = _run(ctx, json.dumps({"warmup": True}))

        assert result.success is True
        assert ctx.pipeline_overrides == []  # 失败不写会话也不注入


class TestMainScreen:
    def test_not_on_main_screen_calls_back_to_menu(self):
        """不在主界面时先调「返回主菜单」，最多 2 次。"""
        clear_session()
        ctx = _context()
        ctx.recognition_map[MAIN_SCREEN_NODE] = FakeRecognitionResult(hit=False)
        # 第一次回主菜单后就在主界面了
        ctx.result_seq[MAIN_SCREEN_NODE] = [FakeRecognitionResult(hit=False), _hit("")]

        result = _run(ctx)

        assert result.success is True
        assert "返回主菜单" in ctx.tasks

    def test_stuck_off_main_screen_fails(self):
        """回主菜单也没用 → 当前任务失败。"""
        clear_session()
        ctx = _context()
        ctx.recognition_map[MAIN_SCREEN_NODE] = FakeRecognitionResult(hit=False)

        result = _run(ctx)

        assert result.success is False


class TestSessionReuse:
    def test_session_hit_skips_navigation(self):
        """同一轮队列里已经读过 UID → 直接注入，不再打开个人主页。"""
        clear_session()
        ctx = _context()

        first = _run(ctx)
        assert first.success is True
        assert ctx.tasks == ["进入个人主页", "个人主页_退出"]

        # 第二个任务：会话命中
        ctx2 = _context()
        second = _run(ctx2)

        assert second.success is True
        assert ctx2.tasks == []  # 没导航
        assert "cache_prefix" in ctx2.pipeline_overrides[-1]["检查UID"]["attach"]
