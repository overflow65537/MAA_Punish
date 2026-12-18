"""运行时覆盖 pipeline 节点：把一份按节点组织的局部 JSON 合进当前任务。

为什么要它：同一段流程在不同任务/分支下要不同的开关和参数（预先开哪个按钮、换哪份
OCR 名单、把某张卡的识别阈值改掉），而这些差异写不进静态 pipeline——写死一份就得多
复制一份链。这里的做法是「静态拓扑不动，运行时只改字段」：链对着原始节点跑，某一步
执行到补丁节点时先把字段改掉，后续节点读到的就是新值。

## 两个作用域，各自只有一个出路

- **任务级**（默认）：``context.override_pipeline``，patch 随任务一起消失。任务里
  「这次跑要特别处理」的差异都走它。
- **Resource 级**（``"resource": true``）：``tasker.resource.override_pipeline``，
  改的是 Resource 本身，**后续任务都看得见**，只有任务流开始/停止时的 sink 复位才能收回来
  （见 ``agent/sink/uid_module_reset.py``）。只给「一次运行只做一次」这类跨任务状态用。

顺带说清一个容易踩的坑：interface 里的 ``task.pipeline_override`` 是 Resource 级的，
任务结束不回收。需要在任务结束时失效的覆盖，就该写在这里的任务级 patch 上，而不是
写进 ``task.pipeline_override``。

## 参数

节点契约::

    "清零队伍色位": {
        "action": {
            "type": "Custom",
            "param": {
                "custom_action": "Override",
                "custom_action_param": {
                    "patch": {
                        "战斗队伍色位": {
                            "attach": {"R": "", "Y": "", "B": ""}
                        }
                    }
                }
            }
        }
    }

- ``patch``：必填，``{节点名: 该节点的局部覆盖对象}``。语义与 MaaFramework
  ``OverridePipeline`` 一致：同名节点合并、同名字段覆盖、``attach`` 按 key 合并。
  节点对象可以是 v1 写法（``"expected": "x"`` 平铺在节点上）或 v2 写法
  （``"recognition": {"param": {"expected": "x"}}``），**两种不要混在同一个节点对象里**。
- ``resource``：可选，默认 ``false``（任务级）。``true`` 时改 Resource。

## 错配一律硬失败

允许不认识的字段进来的代价是「静默无效」：2026-12 之前的 ``选择预设.expected``
少了 ``recognition.param`` 外壳，16 处编队预设识别其实一直没生效，而 JSON 合法、
schema 也过。所以这里对任何可疑写法直接 ``success=False``（走节点 ``on_error``），
日志点名到具体节点和字段：

- ``custom_action_param`` 的键不在 ``{patch, resource}`` 里（最常见的是把节点名
  直接平铺在参数里，那是旧写法）；
- ``patch`` 的某个键不是节点对象（字符串/数字/数组）；
- 节点对象里有不认识的顶层字段。节点级字段只认 MaaFramework ``PipelineData`` 的顶层
  键（``enabled`` / ``recognition`` / ``action`` / ``next`` / ``roi`` …）。
  单个顶层键是空对象时视为「不过滤」（``Override()`` 那种写法），不做检查。
- **同一个节点里混用 v1 和 v2**。``"expected": "x"`` 平铺在节点上（v1）和
  ``"recognition": {"param": {"expected": "x"}}``（v2）是两套写法，各自单独用都没问题，
  但同一个节点对象里都有时以 v2 为准，平铺的那份就成了死字段。这里直接判错。
- ``resource`` 不是 bool。
- ``patch`` 为空。空的覆盖动作什么也不做，属于死配置（``PPOverride`` 时代有 3 处
  这样的空动作，2026-12 重构时已删除）。

除此以外**不检查节点名是否存在**：同一个 patch 早先可能没有任何链引用它，写死一个
不存在的名字不该让整条任务链断掉（MaaFramework 自己也只是静默接受）。真正的错位用
``tools/ci/check_override_scope.py`` 在 CI 里抓。
"""

from __future__ import annotations

import json
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger

ACTION_NAME = "Override"

PARAM_PATCH = "patch"
PARAM_RESOURCE = "resource"
ALLOWED_PARAM_KEYS = frozenset({PARAM_PATCH, PARAM_RESOURCE})

# v1 平铺写法里属于识别 / 动作的参数：既可以直接写在节点上（v1），也可以放进
# recognition.param / action.param（v2）。同一个节点上两套写法混用时以 v2 为准，
# 平铺的那份会被静默丢掉，所以 ``_check_node`` 单独拦一道。
V1_RECOGNITION_FIELDS = frozenset(
    {
        "roi",
        "roi_offset",
        "template",
        "threshold",
        "method",
        "green_mask",
        "index",
        "order_by",
        "count",
        "connected",
        "lower",
        "upper",
        "expected",
        "replace",
        "only_rec",
        "model",
        "labels",
        "all_of",
        "any_of",
        "box_index",
        "custom_recognition",
        "custom_recognition_param",
    }
)
V1_ACTION_FIELDS = frozenset(
    {
        "target",
        "target_offset",
        "begin",
        "end",
        "duration",
        "starting",
        "contact",
        "pressure",
        "dx",
        "dy",
        "key",
        "input_text",
        "package",
        "exec",
        "args",
        "cmd",
        "swipes",
        "filename",
    }
)

# 只能待在节点根上的字段（开关、流程、延时、数据）。MaaFramework 新增字段时同步这里，
# 否则会被当成错配拦下。
NODE_ONLY_FIELDS = frozenset(
    {
        # 开关与流程
        "enabled",
        "next",
        "on_error",
        "interrupt",
        "is_sub",
        "rate_limit",
        "timeout",
        "max_hit",
        "repeat",
        "repeat_delay",
        "repeat_wait_freezes",
        "max_repeat",
        # 延时与等待
        "pre_delay",
        "post_delay",
        "pre_wait_freezes",
        "post_wait_freezes",
        "focus",
        # 识别 / 动作的容器，以及 v1 写法下直接写在节点上的两个选择子
        "recognition",
        "action",
        "custom_action",
        "custom_action_param",
        "custom_action_code",
        "custom_recognition_code",
        "detour",
        "shell_timeout",
        "format",
        "quality",
        # 数据
        "attach",
        "anchor",
        "data_name",
        "desc",
    }
)

NODE_FIELDS = frozenset(NODE_ONLY_FIELDS | V1_RECOGNITION_FIELDS | V1_ACTION_FIELDS)


def _log():
    return get_logger(__name__)


class OverrideError(Exception):
    """参数错配：就地说明是哪一处，不往上抛。"""


def _parse_param(raw: Any) -> Any:
    """``custom_action_param``：框架给 JSON 字符串；单测里也可能直接给 dict。

    节点没写 ``custom_action_param`` 时框架传进来的是字符串 ``"null"``。
    """
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise OverrideError(f"custom_action_param 不是合法 JSON：{exc}") from exc


def _check_node(node_name: str, patch: Any) -> None:
    """一个 ``patch`` 项必须是节点对象，且只写认识的顶层字段。"""
    if not isinstance(patch, dict):
        raise OverrideError(
            f"patch[{node_name!r}] 必须是节点对象，实际是 {type(patch).__name__}"
        )
    unknown = [key for key in patch if key not in NODE_FIELDS]
    # ``{"Override": {}}`` 是 MaaFramework Override() 的合法写法（不过滤基础节点），放行。
    if unknown and not (len(patch) == 1 and empty_top_level(patch[unknown[0]])):
        raise OverrideError(
            f"patch[{node_name!r}] 有认不出的顶层字段 {unknown}；"
            "识别/动作参数要写在 recognition.param / action.param 里"
        )

    for shell, v1_fields in (
        ("recognition", V1_RECOGNITION_FIELDS),
        ("action", V1_ACTION_FIELDS),
    ):
        if not isinstance(patch.get(shell), dict):
            continue
        mixed = sorted(key for key in patch if key in v1_fields)
        if mixed:
            raise OverrideError(
                f"patch[{node_name!r}] 同一个节点里混用了 v1 和 v2 写法："
                f"既有 {shell} 对象，又有平铺的 {mixed}。二选一。"
            )


def parse_param(raw: Any) -> tuple[dict[str, Any], bool]:
    """解析并校验参数，返回 ``(patch, resource)``；错配抛 ``OverrideError``。"""
    param = _parse_param(raw)
    if param is None:
        param = {}
    if not isinstance(param, dict):
        raise OverrideError(
            f"custom_action_param 必须是对象，实际是 {type(param).__name__}"
        )

    unknown = [key for key in param if key not in ALLOWED_PARAM_KEYS]
    if unknown:
        raise OverrideError(
            f"custom_action_param 有不认识的键 {unknown}（只认 {sorted(ALLOWED_PARAM_KEYS)}）；"
            "旧写法是把节点名直接平铺在 custom_action_param 里，现在要套一层 patch"
        )

    resource = param.get(PARAM_RESOURCE, False)
    if not isinstance(resource, bool):
        raise OverrideError(f"resource 必须是 bool，实际是 {resource!r}")

    patch = param.get(PARAM_PATCH)
    if patch is None:
        patch = {}
    if not isinstance(patch, dict):
        raise OverrideError(
            f"patch 必须是 {{节点名: 节点对象}}，实际是 {type(patch).__name__}"
        )
    if not patch:
        raise OverrideError("patch 为空：空的覆盖动作什么也不做，请删掉这个动作节点")
    for node_name, node_patch in patch.items():
        if not isinstance(node_name, str) or not node_name.strip():
            raise OverrideError(f"patch 的键必须是节点名，实际是 {node_name!r}")
        _check_node(node_name, node_patch)
    return patch, resource


def _apply(context: Context, patch: dict[str, Any], resource: bool) -> bool:
    """两个作用域各自只有一个出路：任务级走 context，resource 级走 Resource。"""
    if resource:
        return bool(context.tasker.resource.override_pipeline(patch))
    return bool(context.override_pipeline(patch))


def empty_top_level(value: Any) -> bool:
    """``{"Override": {}}`` 这种：唯一的顶层键是空对象。"""
    return isinstance(value, dict) and not value


def _describe(patch: dict[str, Any]) -> str:
    """日志里只留节点名和字段名，不打 attach 值（可能很长）。"""
    return ", ".join(
        f"{name}<{','.join(node)}>" if isinstance(node, dict) else f"{name}<invalid>"
        for name, node in patch.items()
    )


class Override(CustomAction):
    """把 ``param.patch`` 合进 pipeline：默认只改本任务，``resource`` 为真改 Resource。"""

    @guarded
    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        try:
            patch, resource = parse_param(getattr(argv, "custom_action_param", None))
        except OverrideError as exc:
            _log().error("%s(%s): %s", ACTION_NAME, argv.node_name, exc)
            return CustomAction.RunResult(success=False)

        scope = "resource" if resource else "task"
        if not _apply(context, patch, resource):
            _log().error(
                "%s(%s): %s 级覆盖失败，patch=%s",
                ACTION_NAME,
                argv.node_name,
                scope,
                _describe(patch),
            )
            return CustomAction.RunResult(success=False)

        _log().debug(
            "%s(%s): %s 级覆盖 %s",
            ACTION_NAME,
            argv.node_name,
            scope,
            _describe(patch),
        )
        return CustomAction.RunResult(success=True)
