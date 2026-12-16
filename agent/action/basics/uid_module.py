"""UID / 等级模块的对外契约：一个数据节点 + 两个入口。

两个模块的出口都只有一个数据节点 ``UID信息.attach``（resource 级，跨任务可见）：

- **UID 模块**：``检查UID`` 在任务入口用 ``[JumpBack]检查UID`` 接入（max_hit 1）。
  OCR 主界面左上角的指挥官 ID（only_rec），Custom ``CheckUID`` 校验、派生前缀，
  写 ``uid`` + ``cache_prefix``。不导航、不进个人主页。
- **等级模块**：只有自动主线入口用 ``[JumpBack]检查等级`` 接入（max_hit 1）。
  走原个人主页导航路径读等级/勋阶，Custom ``CheckLevel`` 写 ``level`` + ``rank``。

两个模块各写各的 attach 字段（attach 按 key merge），互不覆盖。占位符 ``UID信息``
的默认 attach 在 ``UID.jsonc``。谁要用谁自己读：缓存前缀走
``uid_cache.get_cache_prefix``，自动主线资格走 ``MainStoryQualified``。
"""

from __future__ import annotations

from typing import Any

from action.basics.selection.logging_util import get_logger

# 数据节点：两个模块的唯一出口，只存不跑。
UID_DATA_NODE = "UID信息"

# 主界面指挥官 ID（已 normalize 的 6~12 位数字）。
UID_FIELD = "uid"
# 由 uid 派生的缓存前缀（box_cache 文件名用）。
CACHE_PREFIX_FIELD = "cache_prefix"
# 个人主页读到的等级 / 勋阶（只有等级模块写）。
LEVEL_FIELD = "level"
RANK_FIELD = "rank"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def publish_uid(resource: Any, *, uid: str, cache_prefix: str) -> bool:
    """写 UID 模块的字段；只写这两个 key，保留 level/rank。"""
    return bool(
        resource.override_pipeline(
            {
                UID_DATA_NODE: {
                    "attach": {
                        UID_FIELD: str(uid or ""),
                        CACHE_PREFIX_FIELD: str(cache_prefix or ""),
                    }
                }
            }
        )
    )


def publish_level(resource: Any, *, level: int | None, rank: str | None) -> bool:
    """写等级模块的字段；只写这两个 key，保留 uid/cache_prefix。"""
    return bool(
        resource.override_pipeline(
            {
                UID_DATA_NODE: {
                    "attach": {
                        LEVEL_FIELD: level,
                        RANK_FIELD: rank,
                    }
                }
            }
        )
    )


def reset(resource: Any) -> None:
    """手动停止后清空数据，下次运行重新读。"""
    if not publish_uid(resource, uid="", cache_prefix=""):
        _log().warning("UID 模块复位: 清空 %s UID 字段失败", UID_DATA_NODE)
    if not publish_level(resource, level=None, rank=None):
        _log().warning("UID 模块复位: 清空 %s 等级字段失败", UID_DATA_NODE)


def read_attach(context: Any) -> dict[str, Any]:
    """读 ``UID信息`` 节点的 attach；节点不存在 / 不是 dict 时返回空字典。"""
    node = context.get_node_data(UID_DATA_NODE) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    return attach if isinstance(attach, dict) else {}
