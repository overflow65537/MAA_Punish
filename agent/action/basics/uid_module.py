"""UID 模块的对外契约：一个数据节点 + 一个入口开关。

UID 是**基础能力**，不是某个任务的私有流程：

- **出口**：模块只把结果写进 ``UID信息.attach``（resource 级，跨任务可见）；
  不往任何业务节点推 attach。谁需要谁自己 ``get_cache_prefix(context)`` 来读
  （见 ``uid_cache.py``）。加一个消费方不需要改这个模块。
- **入口**：``检查UID`` 由消费任务自己在入口节点的 ``next`` 首位用
  ``[JumpBack]检查UID`` 接入，跑完自动退回原任务继续。开关由 pipeline 里的
  ``Override``（``"resource": true``）打在 Resource 上，不在 Python 里判断。
- **一次运行只读一次**：命中后入口节点 ``enabled: false``，本次运行后续任务的
  next 扫描会跳过它；队列结束（``MaaTaskerPostStop``）由
  ``sink/uid_module_reset.py`` 复位（清数据 + 重开入口）。
"""

from __future__ import annotations

from typing import Any

from action.basics.selection.logging_util import get_logger

# 数据节点：UID 模块唯一出口，只存不跑。
UID_DATA_NODE = "UID信息"
# 模块入口：被任务 entry.next 首位以 [JumpBack] 引用，命中后关掉自己。
UID_GATE_NODE = "检查UID"

CACHE_PREFIX_FIELD = "cache_prefix"
LEVEL_FIELD = "level"
RANK_FIELD = "rank"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def publish(
    resource: Any,
    *,
    cache_prefix: str,
    level: int | None,
    rank: str | None,
) -> bool:
    """把识别结果写进数据节点（resource 级，跨任务可见）。

    三个键每次都写满：attach 是 dict merge，缺键会留下上一轮的值。
    """
    return bool(
        resource.override_pipeline(
            {
                UID_DATA_NODE: {
                    "attach": {
                        CACHE_PREFIX_FIELD: str(cache_prefix or ""),
                        LEVEL_FIELD: level,
                        RANK_FIELD: rank,
                    }
                }
            }
        )
    )


def reset(resource: Any) -> None:
    """队列结束复位：清空数据 + 重新打开入口，下次运行重新读。"""
    if not publish(resource, cache_prefix="", level=None, rank=None):
        _log().warning("UID 模块复位: 清空 %s 失败", UID_DATA_NODE)
    if not resource.override_pipeline({UID_GATE_NODE: {"enabled": True}}):
        _log().warning("UID 模块复位: 重新打开入口失败")


def read_attach(context: Any) -> dict[str, Any]:
    """读 ``UID信息`` 节点的 attach；节点不存在 / 不是 dict 时返回空字典。"""
    node = context.get_node_data(UID_DATA_NODE) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    return attach if isinstance(attach, dict) else {}
