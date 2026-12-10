"""检查新 box 缓存（``box_cache.json``）是否该重新扫描。

节点用法（``Select_Role.jsonc``）::

    "检查box缓存": {
        "max_hit": 1,
        "recognition": {"type": "Custom", "param": {"custom_recognition": "BoxCacheFresh"}},
        "next": ["扫描角色"]
    }

语义与旧的 ``CacheRole`` 一致：**命中 = 需要扫描**，不命中 = 缓存还新鲜。

刷新口径（``update_frequency``）：

- ``weekly``（默认）：游戏周（按 ``refresh_hour`` 切日）不同就重扫；
- ``monthly``：月份不同就重扫；
- ``never``：只有缓存为空时才扫，之后再不主动扫（另留手动刷新任务）。

``update_frequency`` / ``refresh_hour`` / ``cache_prefix`` 只读本节点 attach；旧节点
``选择角色程序`` 的兼容桥在 P6 之后已删除。
"""

from __future__ import annotations

import datetime
import json
from typing import Any

from action.basics import role_cache_policy as cache_policy
from action.basics.selection import cache as box_cache
from action.basics.selection.logging_util import get_logger
from action.basics.uid_cache import CachePrefixMissing, get_cache_prefix
from maa.context import Context
from maa.custom_recognition import CustomRecognition


def _parse_param(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _node_attach(context: Context, node_name: str) -> dict[str, Any]:
    node = context.get_node_data(node_name) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    return attach if isinstance(attach, dict) else {}


def _game_date(moment: datetime.datetime, refresh_hour: int) -> datetime.date:
    """按日切时刻把时间归到"游戏日"。"""
    return (moment - datetime.timedelta(hours=refresh_hour)).date()


def is_stale(
    scanned_at: str,
    *,
    update_frequency: str,
    refresh_hour: int,
    now: datetime.datetime | None = None,
) -> bool:
    """缓存是否过期：``scanned_at`` 为空按过期处理。"""
    now = now or datetime.datetime.now()
    try:
        scanned = datetime.datetime.fromisoformat(scanned_at)
    except (TypeError, ValueError):
        return True
    freq = cache_policy.normalize_frequency(update_frequency)
    if freq == "never":
        return False
    scanned_day = _game_date(scanned, refresh_hour)
    today = _game_date(now, refresh_hour)
    if freq == "monthly":
        return (scanned_day.year, scanned_day.month) != (today.year, today.month)
    return scanned_day.isocalendar()[:2] != today.isocalendar()[:2]


class BoxCacheFresh(CustomRecognition):
    """缓存过期 → 命中（需要扫描）；新鲜 → 不命中。"""

    def analyze(
        self,
        context: Context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult:
        log = get_logger(__name__)
        param = _parse_param(getattr(argv, "custom_recognition_param", ""))
        attach = dict(_node_attach(context, getattr(argv, "node_name", "")))

        # 前缀来自 UID 模块；取不到说明当前账号未知——Custom Recognition 没有
        # "失败"语义，只能记 error 后返回不命中，让下游（计划队伍 / 选人）明确失败，
        # 绝不读公共的 box_cache.json。
        try:
            prefix = str(param.get("cache_prefix") or "").strip() or get_cache_prefix(context)
            path = box_cache.cache_path(prefix)
        except CachePrefixMissing as exc:
            log.error("[BoxCacheFresh] %s", exc)
            return None
        cache = box_cache.load(path)

        if cache.is_empty:
            log.info("[BoxCacheFresh] 缓存为空，需要扫描: %s", path.name)
            return CustomRecognition.AnalyzeResult(
                box=(0, 0, 100, 100), detail={"reason": "empty", "path": path.name}
            )

        frequency = cache_policy.resolve_update_frequency(attach, param, {})
        refresh_hour = cache_policy.resolve_refresh_hour(attach, param, {})
        stale = is_stale(
            cache.scanned_at,
            update_frequency=frequency,
            refresh_hour=refresh_hour,
        )
        log.info(
            "[BoxCacheFresh] %s 扫描于 %s，频率=%s，%s",
            path.name,
            cache.scanned_at or "?",
            frequency,
            "需要重扫" if stale else "仍然新鲜",
        )
        if not stale:
            return None
        return CustomRecognition.AnalyzeResult(
            box=(0, 0, 100, 100),
            detail={"reason": "stale", "frequency": frequency},
        )
