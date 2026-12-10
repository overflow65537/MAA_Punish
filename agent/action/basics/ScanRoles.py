"""box 扫描入口：把 ``RoleScanner`` 包成 CustomAction，结果写 ``box_cache.json``。

节点契约（``Select_Role.jsonc`` 里的 ``扫描角色``）::

    "扫描角色": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "ScanRoles"}},
        "attach": {"read_cage": false, "max_pages": 20, "cache_prefix": "",
                   "restore_top": true}
    }

``read_cage`` 缺省时跟随 ``选人_R/Y/B.attach.cage``：囚笼的区域节点把 ``cage: true``
写在那里，这里只认这一个来源（旧的 ``选择角色程序`` 桥已拆）。
"""

from __future__ import annotations

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import (
    first_attach_value,
    resolve_params,
    slot_attach_flag,
)
from action.basics.selection.scan_roles import RoleScanner, ScanRequest
from action.combat.config.LoadSetting import ROLE_ACTIONS

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


CACHE_PREFIX_NODES = ("检查box缓存", "选人_R")


class ScanRoles(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        read_cage = bool(params.get("read_cage")) or slot_attach_flag(context, "cage")
        prefix = str(
            params.get("cache_prefix")
            or first_attach_value(context, CACHE_PREFIX_NODES, "cache_prefix", "")
            or ""
        ).strip()

        request = ScanRequest(
            read_cage=read_cage,
            max_pages=int(params.get("max_pages", 20) or 20),
            cache_prefix=prefix,
            matrix=bool(params.get("matrix", False)),
            rogue4=bool(params.get("rogue4", False)),
            # 矩阵（肉鸽 3）的卡面没有「战斗参数」，读战力只会浪费识别
            read_power=not bool(params.get("matrix", False)),
            restore_top=bool(params.get("restore_top", True)),
        )
        _log().info(
            "ScanRoles: 开始扫描 read_cage=%s max_pages=%d prefix=%r restore_top=%s",
            request.read_cage,
            request.max_pages,
            request.cache_prefix,
            request.restore_top,
        )
        result = RoleScanner(context, ROLE_ACTIONS, _log()).scan(request)
        if not result.ok:
            _log().error("ScanRoles: 一张卡都没认出来，不写缓存")
            return CustomAction.RunResult(success=False)

        path = box_cache.cache_path(request.cache_prefix or None)
        box_cache.save(path, result.cache)
        _log().info(
            "ScanRoles: 写入 %s（%d 页 / %d 张卡）",
            path.name,
            result.pages,
            result.cards,
        )
        return CustomAction.RunResult(success=True)
