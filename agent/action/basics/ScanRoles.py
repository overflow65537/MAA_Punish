"""box 扫描入口：把 ``RoleScanner`` 包成 CustomAction，结果写 ``box_cache.json``。

节点契约（``resource/base/pipeline/Scan_Roles.jsonc`` 或任意刷新入口）::

    "扫描角色": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "ScanRoles"}},
        "attach": {"read_cage": false, "max_pages": 20, "cache_prefix": ""}
    }
"""

from __future__ import annotations


from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import resolve_params
from action.basics.selection.scan_roles import RoleScanner, ScanRequest
from action.combat.config.LoadSetting import ROLE_ACTIONS

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)



class ScanRoles(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        # 节点 attach 默认写着 read_cage: false；囚笼靠旧节点上的 cage 兜底
        # （区域节点现在还写在那儿，P6 迁移后删桥）。
        read_cage = bool(params.get("read_cage"))
        if not read_cage:
            legacy = context.get_node_data("选择角色程序") or {}
            legacy_attach = legacy.get("attach") if isinstance(legacy, dict) else None
            if isinstance(legacy_attach, dict):
                read_cage = bool(legacy_attach.get("cage", False))

        request = ScanRequest(
            read_cage=read_cage,
            max_pages=int(params.get("max_pages", 20) or 20),
            cache_prefix=str(params.get("cache_prefix") or ""),
            matrix=bool(params.get("matrix", False)),
        )
        _log().info(
            "ScanRoles: 开始扫描 read_cage=%s max_pages=%d prefix=%r",
            request.read_cage,
            request.max_pages,
            request.cache_prefix,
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
