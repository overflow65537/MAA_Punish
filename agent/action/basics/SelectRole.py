"""选人界面入口：把界面层 ``RolePicker`` 包成一个 CustomAction。

节点契约（见 ``resource/base/pipeline/Select_Role.jsonc``）：::

    "选人_R": {
        "recognition": {"type": "OCR", "param": {"expected": "队伍"}},
        "action": {"type": "Custom", "param": {"custom_action": "SelectRole"}},
        "attach": {"pick": "露西亚·逆冕", "element": "ice", "allow_trial": true, "max_pages": 16}
    }

参数取值 **attach 优先、custom_action_param 兜底**（与旧 RoleSelection 一致）。
``element`` 不给时按角色 metadata 的元素分自动推导，选人时先切到该属性的 tab。

成功后把实际点中的名字写回本节点的 ``attach.picked``，供计划队伍等环节读取，
这样"点中的是谁"只有一处事实来源。

``cage: true``（囚笼）时只做一件事：把预检**顺带读到的**次数回写缓存（实测值）。
真正扣次数在「战斗结束/保存分数」那一刻（``ConsumeCage``），因为真机确认游戏只在战斗
完成后才 -1——选中、编入、开战都不扣。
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
    WEIGHT_PICK,
    PickRequest,
    PickResult,
    RolePicker,
)
from action.basics.selection.types import ELEMENTS, base_name
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.team import publish_team_roster, role_display_name_to_cls

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


__all__ = ["SelectRole", "derive_element", "normalize_pick", "resolve_params"]


def _target_power(params: dict[str, Any], target: str) -> int | None:
    """目标角色的战力（缓存里扫描时读到的），给"目标在上还是在下"做判据。"""
    if target in (MAX_POWER, MASTERY_UNFINISHED) or base_name(target) not in ROLE_ACTIONS:
        return None
    if bool(params.get("matrix", False)):
        return None  # 矩阵卡面没有「战斗参数」
    prefix = str(params.get("cache_prefix") or "").strip()
    card = box_cache.load(box_cache.cache_path(prefix or None)).find(base_name(target))
    return card.power if card else None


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


def publish_roster_from_pick(context: Context, picked: str) -> None:
    """矩阵（肉鸽 3）：选人链的身份直接落账到 ``战斗队伍色位``。

    矩阵卡面识别是 0.99 那一份，是本流程里最可信的身份来源；队伍调整页那头像和
    卡面模板不是同一幅画（实测同角色 0.50~0.56，低于 0.7 的真命中口径），拿它认人
    只会用差数据覆盖好数据。矩阵是单人队，只写 R。
    """
    cls_name = role_display_name_to_cls(picked)
    if not cls_name:
        _log().warning("SelectRole: %s 在角色表里查不到 cls_name，战斗色位不写", picked)
        return
    publish_team_roster(
        context,
        {"R": cls_name, "B": "", "Y": ""},
        names={"R": picked, "B": "", "Y": ""},
        source="select",
    )
    _log().info("SelectRole: 战斗色位已按选人结果写入 R=%s（%s）", cls_name, picked)


class SelectRole(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        target = normalize_pick(params.get("pick"))
        if not target:
            _log().error("SelectRole: pick 为空（节点 %s）", getattr(argv, "node_name", "?"))
            return CustomAction.RunResult(success=False)

        element = str(params.get("element") or "").strip()
        # 只有"按名字找卡"才切元素 tab；@weight / @max_power / @mastery_unfinished 是
        # 扫全表挑一张，切 tab 会把候选筛掉（肉鸽/矩阵的池子本来就该在"全部"里挑）。
        if not element and target not in (WEIGHT_PICK, MAX_POWER, MASTERY_UNFINISHED):
            element = derive_element(ROLE_ACTIONS.get(base_name(target)))

        request = PickRequest(
            target=target,
            element=element,
            power=_target_power(params, target),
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
            if request.matrix and result.name:
                publish_roster_from_pick(context, result.name)
            self._writeback_cage(params, result)
        else:
            # 区分"没这张卡"和"有卡但次数不够"：手动模式（排他单选）两者都直接失败，
            # 但日志要能一眼看出是哪一种，否则会当成"角色不在这页"去查模板。
            reason = ""
            if request.cage:
                left = (result.observed or {}).get(base_name(target))
                if left == 0:
                    reason = "（次数已用尽）"
            _log().error("SelectRole: 未找到 %s%s", request.target, reason)
        return CustomAction.RunResult(success=result.ok)

    @staticmethod
    def _writeback_cage(params: dict[str, Any], result: PickResult) -> None:
        """把预检读到的次数写回缓存（实测值，不做预测）。

        预检跳过的卡读到的通常是 0，正好把"缓存说还有、游戏里已经用完"的漂移纠正回来。
        缓存里没有这个角色（还没扫过 / 前缀不对）只警告，不影响选人结果。
        """
        if not bool(params.get("cage")):
            return
        observed = dict(result.observed or {})
        if not observed:
            return

        prefix = str(params.get("cache_prefix") or "").strip()
        path = box_cache.cache_path(prefix or None)
        cached = box_cache.load(path)
        changed = False
        for name, count in observed.items():
            if cached.set_cage(name, int(count)):
                _log().info("角色 %s 次数读数为 %d，回写缓存（%s）", name, count, path.name)
                changed = True
        if changed:
            box_cache.save(path, cached)
