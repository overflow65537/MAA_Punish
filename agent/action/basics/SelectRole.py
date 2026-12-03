"""选人界面入口：把界面层 ``RolePicker`` 包成一个 CustomAction。

节点契约（见 ``resource/base/pipeline/Select_Role.jsonc``）：::

    "选人_R": {
        "recognition": {"type": "OCR", "param": {"expected": "队伍"}},
        "action": {"type": "Custom", "param": {"custom_action": "SelectRole"}},
        "attach": {"pick": "露西亚·逆冕", "element": "ice", "allow_trial": true, "max_pages": 16}
    }

参数取值 **attach 优先、custom_action_param 兜底**（与旧 RoleSelection 一致）。
``element`` 不给时按角色 metadata 的元素分自动推导，选人时先切到该属性的 tab。

成功后把实际点中的名字写回本节点的 ``attach.picked``，供 ``WriteTeamSlot`` 落账时读取，
这样"点中的是谁"只有一处事实来源。

``cage: true``（囚笼）时，**点中即把该角色在 box 缓存里的剩余次数写 0**（R9）。
放在这里而不是编入之后：点完之后流程就回到低代码，等"编入成功"再回来扣次数要额外
跨节点通信；点中即清与需求口径一致，且编入失败也不回滚（一次挑战机会已经用掉）。
"""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import normalize_pick, resolve_params
from action.basics.selection.pick_role import (
    MASTERY_UNFINISHED,
    MAX_POWER,
    PickRequest,
    PickResult,
    RolePicker,
)
from action.basics.selection.types import ELEMENTS, base_name
from action.combat.config.LoadSetting import ROLE_ACTIONS

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


__all__ = ["SelectRole", "derive_element", "normalize_pick", "resolve_params"]


def derive_element(role_info: dict[str, Any] | None) -> str:
    """从角色 metadata 的元素分推出主属性（和旧 ``_get_role_element_task`` 同源）。

    选人时按这张卡所属元素切 tab，网格只显示该属性的角色，翻页次数大幅减少。
    """
    metadata = (role_info or {}).get("metadata")
    if not isinstance(metadata, dict):
        return ""
    best = ""
    best_score = 0.0
    for element in ELEMENTS:
        score = metadata.get(element)
        if isinstance(score, (int, float)) and score > best_score:
            best, best_score = element, float(score)
    return best


class SelectRole(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        target = normalize_pick(params.get("pick"))
        if not target:
            _log().error("SelectRole: pick 为空（节点 %s）", getattr(argv, "node_name", "?"))
            return CustomAction.RunResult(success=False)

        element = str(params.get("element") or "").strip()
        # 只有"按名字找卡"才切元素 tab；@max_power / @mastery_unfinished 是扫全表挑一张，
        # 切 tab 会把候选筛掉（肉鸽/矩阵的池子本来就该在"全部"里挑）。
        if not element and target not in (MAX_POWER, MASTERY_UNFINISHED):
            element = derive_element(ROLE_ACTIONS.get(base_name(target)))

        request = PickRequest(
            target=target,
            element=element,
            allow_trial=bool(params.get("allow_trial", True)),
            max_pages=int(params.get("max_pages", 16) or 16),
            matrix=bool(params.get("matrix", False)),
            matrix_fallback=bool(params.get("matrix_fallback", False)),
            cage=bool(params.get("cage", False)),
        )
        _log().info(
            "SelectRole: 开始选人 node=%s target=%r element=%r allow_trial=%s max_pages=%d",
            getattr(argv, "node_name", "?"),
            request.target,
            request.element,
            request.allow_trial,
            request.max_pages,
        )
        result = RolePicker(context, ROLE_ACTIONS, _log()).pick(request)
        if result.ok:
            context.override_pipeline(
                {argv.node_name: {"attach": {"picked": result.name}}}
            )
            _log().info("SelectRole: 选中 %s", result.name)
            self._consume_cage(params, result)
        else:
            _log().error("SelectRole: 未找到 %s", request.target)
        return CustomAction.RunResult(success=result.ok)

    @staticmethod
    def _consume_cage(params: dict[str, Any], result: PickResult) -> None:
        """囚笼：点中即把该角色的剩余次数写 0（R9，本体/试用视为同一张卡）。

        同时把预检**顺带读到的**次数回写缓存（``PickResult.observed``）：预检跳过的
        卡读到的通常是 0，这一步正好把"缓存说还有、游戏里已经用完"的漂移纠正回来。
        缓存里没有这个角色（还没扫过 / 前缀不对）只警告，不影响选人结果。
        """
        if not bool(params.get("cage")):
            return
        observed = dict(result.observed or {})
        picked = base_name(result.name)
        if not observed and not picked:
            _log().warning("SelectRole: cage 模式但没读到角色名，跳过扣次数")
            return

        prefix = str(params.get("cache_prefix") or "").strip()
        path = box_cache.cache_path(prefix or None)
        cached = box_cache.load(path)
        changed = False

        for name, count in observed.items():
            if cached.set_cage(name, int(count)):
                _log().info("角色 %s 次数读数为 %d，回写缓存（%s）", name, count, path.name)
                changed = True

        if not picked:
            if changed:
                box_cache.save(path, cached)
            return
        if cached.set_cage(picked, 0):
            _log().info("角色 %s 囚笼次数已清零（%s）", picked, path.name)
            changed = True
        else:
            _log().warning("角色 %s 不在 box 缓存 %s 中，跳过扣次数", picked, path.name)

        if changed:
            box_cache.save(path, cached)
