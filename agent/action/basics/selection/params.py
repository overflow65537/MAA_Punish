"""CustomAction 参数解析：attach 优先，custom_action_param 兜底（D5）。"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from typing import Any

logger = logging.getLogger(__name__)


def attach_of(context: Any, node_name: str) -> dict[str, Any]:
    """读某个节点的 ``attach``；节点不存在或结构不对都返回空字典。"""
    node = context.get_node_data(node_name) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    return attach if isinstance(attach, dict) else {}


def first_attach_value(
    context: Any,
    node_names: Iterable[str],
    key: str,
    default: Any = None,
) -> Any:
    """按顺序在若干节点的 attach 里找 ``key``，返回第一个非空值。

    用于"全局选项只写到一个节点、但多个动作都要读"的共享参数（例如
    ``cache_prefix``）：任何一个节点上有值就够，避免选项漏配某个节点时静默失效。
    """
    for name in node_names:
        value = attach_of(context, name).get(key)
        if value not in (None, ""):
            return value
    return default


SELECTION_NODES = ("选人_R", "选人_Y", "选人_B")


def slot_attach_flag(
    context: Any,
    key: str,
    node_names: Iterable[str] = SELECTION_NODES,
) -> bool:
    """任一选人节点的 attach 里该开关是否为真。

    囚笼把 ``cage: true`` 通过区域节点的 PPOverride 写在 ``选人_R/Y/B`` 上（而不是写
    在自己的动作参数里），扫描 / 计划 / 战斗侧都靠它判断"这局计次数"。
    """
    return any(bool(attach_of(context, node).get(key)) for node in node_names)


def resolve_params(context: Any, argv: Any) -> dict[str, Any]:
    """读 ``attach`` 并与 ``custom_action_param`` 合并，``attach`` 优先。"""
    attach = attach_of(context, getattr(argv, "node_name", ""))
    raw = getattr(argv, "custom_action_param", "") or ""
    try:
        param = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        logger.warning("custom_action_param 不是合法 JSON: %r", raw)
        param = {}
    merged: dict[str, Any] = dict(param if isinstance(param, dict) else {})
    merged.update(attach)
    return merged


def normalize_pick(value: Any) -> str:
    """pick 允许写成字符串或单元素数组；多元素视为配置错误（只取第一个并告警）。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        names = [str(v).strip() for v in value if isinstance(v, str) and str(v).strip()]
        if len(names) > 1:
            logger.warning("pick 有 %d 个名字，只取第一个: %s", len(names), names)
        return names[0] if names else ""
    return ""
