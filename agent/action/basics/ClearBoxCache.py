"""手动清空 box 缓存：下次自动组队会重新扫描。

为什么要手动清：新缓存 `box_cache.json` 只在**选人列表**里扫才有意义——那里才有
试用角标和囚笼次数点。手动任务如果自己去找个界面扫（比如成员列表），会写出
`cage` 全默认的假数据，污染囚笼的按次数筛选。所以手动入口只负责"删掉，让下次重扫"。

节点契约::

    "缓存角色": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "ClearBoxCache"}}
    }
"""

from __future__ import annotations

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.action_guard import guarded
from action.basics.selection.cache import cache_path
from action.basics.selection.logging_util import get_logger


class ClearBoxCache(CustomAction):
    """删掉 `box_cache.json`；文件不存在也算成功（幂等）。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = get_logger(__name__)
        path = cache_path()
        if path.exists():
            path.unlink()
            log.info("ClearBoxCache: 已删除 %s，下次自动组队会重新扫描", path)
        else:
            log.info("ClearBoxCache: %s 不存在，无需删除", path)
        return CustomAction.RunResult(success=True)
