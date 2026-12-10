"""缓存前缀读取：UID 派生，缺失即失败。

多账号缓存隔离改由 UID 自动派生后，缓存 key 不再来自用户手填。取不到前缀
就是**没搞清楚当前是哪个账号**——这时候读写默认 ``box_cache.json`` 会静默串号，
所以这里一律抛错，让任务明确失败，而不是回退。

前缀来源（按顺序读 attach）：

1. ``检查UID`` —— UID 模块写入的权威位置；
2. ``检查box缓存`` / ``扫描角色`` / ``计划队伍`` / ``选人_R`` / ``选人_Y`` / ``选人_B``
   —— 消费节点自己的 attach（与既有 ``first_attach_value`` 兜底顺序一致）。

``CheckUID`` 成功时会把前缀写进上面 7 个节点，所以正常路径第 1 个就能读到；
其余 6 个是"谁先跑谁读自己"的兜底。
"""

from __future__ import annotations

from typing import Any

from action.basics.role_cache_policy import normalize_cache_prefix

# 读前缀的节点顺序：检查UID 优先，其余是消费节点自己的 attach。
PREFIX_NODES = (
    "检查UID",
    "检查box缓存",
    "扫描角色",
    "计划队伍",
    "选人_R",
    "选人_Y",
    "选人_B",
)


class CachePrefixMissing(RuntimeError):
    """取不到缓存前缀——当前账号未知，不能读写缓存。"""


def get_cache_prefix(context: Any) -> str:
    """取当前账号的缓存前缀；取不到就抛 ``CachePrefixMissing``。

    不返回空串：空串会让 ``cache_path`` 落到公共的 ``box_cache.json``，
    多账号下直接串号。
    """
    # 延迟导入，避免模块级循环依赖（selection.params 不依赖本模块）
    from action.basics.selection.params import first_attach_value

    raw = first_attach_value(context, PREFIX_NODES, "cache_prefix", "")
    prefix = normalize_cache_prefix(str(raw or ""))
    if not prefix:
        raise CachePrefixMissing(
            "取不到缓存前缀：UID 尚未识别或识别失败，不能读写默认缓存"
        )
    return prefix
