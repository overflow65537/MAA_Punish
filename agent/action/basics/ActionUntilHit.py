"""通用 Custom 动作：对当前节点识别到的 target 执行动作，并轮询验证节点。

流程：
1. 用 ``action`` 指定的 MaaFramework 内置动作对当前节点的 target（``argv.box``）执行一次；
2. 在 ``timeout`` 毫秒内反复截图并识别 ``node``；命中即返回成功；
3. 超时仍未命中则再次对同一 target 执行同一个动作，最多重试 ``max_retries`` 次。

节点契约::

    "点击进入采购": {
        "recognition": {
            "type": "OCR",
            "param": {"roi": [910, 410, 230, 60], "expected": "采购"}
        },
        "action": {
            "type": "Custom",
            "param": {
                "custom_action": "ActionUntilHit",
                "custom_action_param": {
                    "action": "Click",
                    "node": "采购页面已打开",
                    "timeout": 3000,
                    "max_retries": 2
                }
            }
        }
    }

参数（``custom_action_param``）::

    action        必填，MaaFramework 内置动作类型名（如 Click / LongPress / Swipe）
    node          必填，验证用的 Pipeline 识别节点名
    timeout       可选，每次动作后等待命中的毫秒数，默认 3000
    max_retries   可选，首次失败后最多重试几次，默认 2（最多执行 1 + max_retries 次）
    interval      可选，识别轮询间隔秒数，默认 0.2
    action_param  可选，传给动作的参数对象，默认 {}

说明：
- target 固定取当前节点识别结果的 ``argv.box``，不另设 target 参数；
- 验证只调用 ``run_recognition``，命中后不执行 ``node`` 的动作或 next；
- 任一次动作执行失败立即返回失败；全部等待超时返回失败，交给节点 ``on_error``。
"""

from __future__ import annotations

import dataclasses
import json
import math
import time
from dataclasses import dataclass
from typing import Any

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger
from maa.context import Context
from maa.custom_action import CustomAction
from maa.pipeline import (
    JActionType,
    JClick,
    JClickKey,
    JCommand,
    JDoNothing,
    JInputText,
    JKey,
    JLongPress,
    JLongPressKey,
    JMultiSwipe,
    JScreencap,
    JScroll,
    JShell,
    JStartApp,
    JStopApp,
    JStopTask,
    JSwipe,
    JTouch,
    JTouchUp,
)

ACTION_NAME = "ActionUntilHit"
DEFAULT_TIMEOUT_MS = 3000
DEFAULT_MAX_RETRIES = 2
DEFAULT_INTERVAL = 0.2

# action 名 -> MaaFramework 动作参数 dataclass。Custom 不在此列：
# 需要组合自定义动作时，应直接编排 Pipeline 或另写一个点上层的 Custom 动作。
ACTION_PARAM_TYPES: dict[str, type[Any]] = {
    "DoNothing": JDoNothing,
    "Click": JClick,
    "LongPress": JLongPress,
    "Swipe": JSwipe,
    "MultiSwipe": JMultiSwipe,
    "TouchDown": JTouch,
    "TouchMove": JTouch,
    "TouchUp": JTouchUp,
    "ClickKey": JClickKey,
    "LongPressKey": JLongPressKey,
    "KeyDown": JKey,
    "KeyUp": JKey,
    "InputText": JInputText,
    "StartApp": JStartApp,
    "StopApp": JStopApp,
    "StopTask": JStopTask,
    "Scroll": JScroll,
    "Command": JCommand,
    "Shell": JShell,
    "Screencap": JScreencap,
}


class ParamError(ValueError):
    """custom_action_param 配置错误。"""


@dataclass(frozen=True)
class ActionSpec:
    action: str
    node: str
    timeout_ms: float
    max_retries: int
    interval: float
    action_param: dict[str, Any]


def _log():
    return get_logger(__name__)


def _parse_raw_param(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        raise ParamError(
            f"custom_action_param 必须是对象或 JSON 对象字符串，实际是 {type(raw).__name__}"
        )
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise ParamError(f"custom_action_param 不是合法 JSON：{exc}") from exc
    if parsed is None:
        return {}
    if not isinstance(parsed, dict):
        raise ParamError(
            f"custom_action_param 必须是 JSON 对象，实际是 {type(parsed).__name__}"
        )
    return parsed


def _number(
    param: dict[str, Any], key: str, default: float, *, minimum: float, exclusive: bool
) -> float:
    value = param.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParamError(f"{key} 必须是数字，实际是 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ParamError(f"{key} 必须是有限数字，实际是 {value!r}")
    if number < minimum or (exclusive and number == minimum):
        relation = ">" if exclusive else ">="
        raise ParamError(f"{key} 必须 {relation} {minimum}，实际是 {value!r}")
    return number


def parse_params(raw: Any) -> ActionSpec:
    """解析并校验 custom_action_param。"""
    param = _parse_raw_param(raw)
    allowed_keys = {"action", "node", "timeout", "max_retries", "interval", "action_param"}
    unknown = sorted(set(param) - allowed_keys)
    if unknown:
        raise ParamError(f"不认识的参数 {unknown}")

    action = param.get("action")
    if not isinstance(action, str) or not action.strip():
        raise ParamError("缺少必填参数 action（MaaFramework 内置动作类型名）")
    action = action.strip()
    if action not in ACTION_PARAM_TYPES:
        supported = "、".join(ACTION_PARAM_TYPES)
        raise ParamError(f"不支持的动作 {action!r}；可选：{supported}")

    node = param.get("node")
    if not isinstance(node, str) or not node.strip():
        raise ParamError("缺少必填参数 node（验证用的识别节点名）")
    node = node.strip()

    timeout_ms = _number(
        param, "timeout", DEFAULT_TIMEOUT_MS, minimum=0.0, exclusive=False
    )
    interval = _number(param, "interval", DEFAULT_INTERVAL, minimum=0.0, exclusive=True)

    max_retries = param.get("max_retries", DEFAULT_MAX_RETRIES)
    if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
        raise ParamError(f"max_retries 必须是 >= 0 的整数，实际是 {max_retries!r}")

    action_param = param.get("action_param", {})
    if action_param is None:
        action_param = {}
    if not isinstance(action_param, dict):
        raise ParamError(
            f"action_param 必须是对象，实际是 {type(action_param).__name__}"
        )
    param_cls = ACTION_PARAM_TYPES[action]
    allowed_fields = {field.name for field in dataclasses.fields(param_cls)}
    unknown_fields = sorted(set(action_param) - allowed_fields)
    if unknown_fields:
        raise ParamError(f"动作 {action} 不支持 action_param 字段 {unknown_fields}")
    try:
        # 先实例化一次，提前暴露缺必填字段 / 类型构造错误（真正执行时还会再构造）。
        param_cls(**action_param)
    except TypeError as exc:
        raise ParamError(f"动作 {action} 的 action_param 不合法：{exc}") from exc

    return ActionSpec(
        action=action,
        node=node,
        timeout_ms=timeout_ms,
        max_retries=max_retries,
        interval=interval,
        action_param=action_param,
    )


def _wait_for_node(
    context: Context, node: str, timeout_ms: float, interval: float
) -> bool:
    """在 timeout_ms 毫秒内轮询识别 node，命中返回 True（超时后至少仍检查一次）。"""
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        if context.tasker.stopping:
            return False
        image = context.tasker.controller.post_screencap().wait().get()
        if image is not None:
            result = context.run_recognition(node, image)
            if result is not None and result.hit:
                return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(interval, remaining))


class ActionUntilHit(CustomAction):
    """对当前识别目标执行内置动作，等待验证节点命中，超时重试。"""

    @guarded
    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        log = _log()
        try:
            spec = parse_params(argv.custom_action_param)
        except ParamError as exc:
            log.error("%s(%s): %s", ACTION_NAME, getattr(argv, "node_name", "?"), exc)
            return CustomAction.RunResult(success=False)

        action_type = JActionType(spec.action)
        param_cls = ACTION_PARAM_TYPES[spec.action]
        action_param = param_cls(**spec.action_param)
        total_attempts = 1 + spec.max_retries

        for attempt in range(1, total_attempts + 1):
            if context.tasker.stopping:
                log.warning(
                    "%s(%s): 任务正在停止，剩余重试不再执行",
                    ACTION_NAME,
                    argv.node_name,
                )
                return CustomAction.RunResult(success=False)

            action_detail = context.run_action_direct(
                action_type, action_param, box=argv.box
            )
            if action_detail is None or not action_detail.success:
                log.error(
                    "%s(%s): 第 %d/%d 次执行 %s 失败",
                    ACTION_NAME,
                    argv.node_name,
                    attempt,
                    total_attempts,
                    spec.action,
                )
                return CustomAction.RunResult(success=False)

            log.debug(
                "%s(%s): 第 %d/%d 次执行 %s，target=%r，开始等待节点 %s（%sms）",
                ACTION_NAME,
                argv.node_name,
                attempt,
                total_attempts,
                spec.action,
                tuple(argv.box),
                spec.node,
                spec.timeout_ms,
            )
            if _wait_for_node(context, spec.node, spec.timeout_ms, spec.interval):
                log.info(
                    "%s(%s): 第 %d/%d 次动作后命中节点 %s",
                    ACTION_NAME,
                    argv.node_name,
                    attempt,
                    total_attempts,
                    spec.node,
                )
                return CustomAction.RunResult(success=True)

            if attempt < total_attempts:
                log.warning(
                    "%s(%s): %s 后 %sms 内未命中 %s，重试 %s（%d/%d）",
                    ACTION_NAME,
                    argv.node_name,
                    spec.action,
                    spec.timeout_ms,
                    spec.node,
                    spec.action,
                    attempt,
                    spec.max_retries,
                )

        log.warning(
            "%s(%s): 已执行 %s 共 %d 次，仍未在 %sms 内命中节点 %s",
            ACTION_NAME,
            argv.node_name,
            spec.action,
            total_attempts,
            spec.timeout_ms,
            spec.node,
        )
        return CustomAction.RunResult(success=False)
