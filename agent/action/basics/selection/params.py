"""CustomAction 参数解析：attach 优先，custom_action_param 兜底（D5）。"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


def resolve_params(context: Any, argv: Any) -> dict[str, Any]:
    """读 ``attach`` 并与 ``custom_action_param`` 合并，``attach`` 优先。"""
    node = context.get_node_data(getattr(argv, "node_name", "")) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    raw = getattr(argv, "custom_action_param", "") or ""
    try:
        param = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        logger.warning("custom_action_param 不是合法 JSON: %r", raw)
        param = {}
    merged: dict[str, Any] = dict(param if isinstance(param, dict) else {})
    if isinstance(attach, dict):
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
