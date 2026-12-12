"""缓存前缀读取：UID 模块派生，缺失即失败。

多账号缓存隔离改由 UID 自动派生后，缓存 key 不再来自用户手填。取不到前缀
就是**没搞清楚当前是哪个账号**——这时候读写默认 ``box_cache.json`` 会静默串号，
所以这里一律抛错，让任务明确失败，而不是回退。

前缀只有一个来源：``UID信息.attach.cache_prefix``。UID 模块是基础能力，它只
负责把结果写到这个节点；消费方自己来读，别处（``检查box缓存`` / ``选人_R`` 之类
的节点 attach）写着同名字段也一律不认——那两个地方装的是各自业务配置
（``update_frequency`` / ``refresh_hour`` / ``cage`` / ``pick``），不是 UID。
"""

from __future__ import annotations

from typing import Any

from action.basics.role_cache_policy import normalize_cache_prefix
from action.basics.uid_module import CACHE_PREFIX_FIELD, read_attach


class CachePrefixMissing(RuntimeError):
    """取不到缓存前缀——当前账号未知，不能读写缓存。"""


def get_cache_prefix(context: Any) -> str:
    """取当前账号的缓存前缀；取不到就抛 ``CachePrefixMissing``。

    不返回空串：空串会让 ``cache_path`` 落到公共的 ``box_cache.json``，
    多账号下直接串号。
    """
    raw = read_attach(context).get(CACHE_PREFIX_FIELD)
    prefix = normalize_cache_prefix(str(raw or ""))
    if not prefix:
        raise CachePrefixMissing(
            "取不到缓存前缀：UID 尚未识别或识别失败，不能读写默认缓存"
        )
    return prefix
