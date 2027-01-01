"""自动主线：把章节多选框的结果收窄到 ``检查需要进入的关卡_章节名``。

通道（只走 attach，不动别的字段）：

1. 选项 ``章节选择_自动主线``（checkbox）的每个 case 往 ``自动主线.attach`` 写
   ``{<章节 key>: true}``。框架对 attach 是「按 key merge」，所以每个 case 写
   自己的键，选几个就有几个键，互不覆盖。
2. 本动作读 ``自动主线.attach``，把选中的章节写回
   ``检查需要进入的关卡_章节名.recognition.param.expected``；没选的章节从识别
   列表里去掉——那一章就不会再被 ``检查需要进入的关卡`` 认出来并进入。

为什么基线取 ``检查需要进入的关卡.next`` 而不是当前 ``expected``：
``override_pipeline`` 改的是 resource 里的节点，同一进程里再跑一次任务时
``expected`` 已经被上一次收窄过，拿它当基线会「越跑越少」，取消勾选的章节再也
回不来。``next`` 里的章节节点列表不会被本动作改动，永远是全量，每次运行都从它
重建，所以反复跑、改选都稳定。

没走选项（attach 里一个章节都没有）时保持全量，行为与加选项前一致。

节点契约::

    "自动主线": {
        "action": {
            "type": "Custom",
            "param": {"custom_action": "MainStoryChapterSelect"}
        }
    }
"""

from __future__ import annotations

import re

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger
from maa.context import Context
from maa.custom_action import CustomAction

SOURCE_NODE = "自动主线"
TARGET_NODE = "检查需要进入的关卡_章节名"
LIST_NODE = "检查需要进入的关卡"
RECOVERY_NODE = "循环任务_尝试返回主界面"


def record_chapter_progress(context: Context, chapter: str, percent: int) -> None:
    """在任务内记录选中的章节。重复进入同一进度不能刷新恢复次数。"""
    state = (context.get_node_data(LIST_NODE) or {}).get("attach") or {}
    best = state.get("best_progress", {})
    previous = best.get(chapter)
    if percent == 100 and previous is None:
        return
    advanced = previous is not None and percent > previous
    if not advanced and (percent == 100 or state.get("chapter") == chapter):
        return
    patch: dict[str, object] = {
        "best_progress": {**best, chapter: max(previous or 0, percent)}
    }
    if percent < 100:
        patch["chapter"] = chapter
    if context.override_pipeline({LIST_NODE: {"attach": patch}}) and advanced:
        context.clear_hit_count(RECOVERY_NODE)


def reset_chapter_hits(context: Context) -> None:
    """异常重进时只复位当前章节，保留其他章节和任务流的一次性计数。"""
    context.clear_hit_count("滑动_自动主线")
    state = (context.get_node_data(LIST_NODE) or {}).get("attach") or {}
    chapter = state.get("chapter")
    if not chapter:
        return
    code = re.escape(chapter.split("_", 1)[0])
    # 旧版第 12 章直接用 12-1 等编号，其他章节以 09_关卡_9-1 等命名。
    level = re.compile(rf"(?:{code}_(?:隐藏)?关卡_[^_]+|{code}-\d+)")
    for name in context.tasker.resource.node_list:
        if level.fullmatch(name):
            context.clear_hit_count(name)


def chapter_pattern(key: str) -> str:
    """章节 key -> 章节名识别正则（``09_黑星坠落`` -> ``09\\s*黑星坠落``）。"""
    return key.replace("_", r"\s*")


def chapter_key(pattern: str) -> str:
    """章节名识别正则 -> 章节 key（``09\\s*黑星坠落`` -> ``09_黑星坠落``）。"""
    return pattern.replace(r"\s*", "_")


def enabled_chapters(attach: object) -> list[str]:
    """attach 里取值为真的章节 key，保持 attach 的写入顺序。"""
    if not isinstance(attach, dict):
        return []
    return [str(key) for key, value in attach.items() if value]


def next_node_name(item: object) -> str | None:
    """从 ``get_node_data()`` 的 ``next`` 里取节点名，非章节节点返回 None。

    框架的 ``get_node_data()`` 返回的是 PipelineDumper 的结果，``next`` 是
    ``[{"name": ..., "jump_back": ..., "anchor": ...}]`` 而不是原始字符串列表；
    这里同时兼容两种形态，并跳过 JumpBack / Anchor 引用。
    """
    if isinstance(item, dict):
        if item.get("jump_back") or item.get("anchor"):
            return None
        name = item.get("name")
    else:
        name = item
        if isinstance(name, str) and name.startswith("["):
            return None
    if not name:
        return None
    return str(name)


class MainStoryChapterSelect(CustomAction):
    """按 attach 里勾选的章节重写章节识别列表。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = get_logger(__name__)

        if context.get_hit_count(RECOVERY_NODE):
            reset_chapter_hits(context)
        attach = (context.get_node_data(SOURCE_NODE) or {}).get("attach") or {}
        enabled = enabled_chapters(attach)
        if not enabled:
            log.info("ChapterSelect: attach 里没有章节（没走选项），保持全量")
            return CustomAction.RunResult(success=True)

        order = self._chapter_order(context)
        if not order:
            log.warning("ChapterSelect: 取不到章节列表，保持全量")
            return CustomAction.RunResult(success=True)

        picked = [key for key in order if key in set(enabled)]
        if not picked:
            log.warning(
                "ChapterSelect: 勾选的章节都不在章节列表里 %r，保持全量", enabled
            )
            return CustomAction.RunResult(success=True)
        if len(picked) == len(order):
            log.info("ChapterSelect: 全部 %d 章都勾选，无需改写", len(order))
            return CustomAction.RunResult(success=True)

        expected = [chapter_pattern(key) for key in picked]
        target = context.get_node_data(TARGET_NODE) or {}
        recognition = dict(target.get("recognition") or {})
        param = dict(recognition.get("param") or {})
        if param.get("expected") == expected:
            log.info("ChapterSelect: 识别列表已经是勾选的 %d 章", len(expected))
            return CustomAction.RunResult(success=True)

        param["expected"] = expected
        recognition["param"] = param
        ok = context.override_pipeline({TARGET_NODE: {"recognition": recognition}})
        log.info(
            "ChapterSelect: 勾选 %d/%d 章 -> %s，改写识别列表=%s",
            len(expected),
            len(order),
            picked,
            ok,
        )
        # 假 context（单测）的 override_pipeline 不返回值，只有明确的 False 才算失败
        return CustomAction.RunResult(success=ok is not False)

    @staticmethod
    def _chapter_order(context: Context) -> list[str]:
        """全量的章节 key（按 ``检查需要进入的关卡.next`` 的顺序）。"""
        node = context.get_node_data(LIST_NODE) or {}
        keys = [
            name
            for item in (node.get("next") or [])
            if (name := next_node_name(item)) is not None
        ]
        if keys:
            return keys
        # 兜底：next 拿不到时用当前识别列表反推
        target = context.get_node_data(TARGET_NODE) or {}
        param = (target.get("recognition") or {}).get("param") or {}
        return [chapter_key(str(item)) for item in (param.get("expected") or [])]
