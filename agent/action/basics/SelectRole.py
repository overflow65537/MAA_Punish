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

``cage: true``（囚笼）时只做一件事：把预检**顺带读到的**次数回写缓存（实测值），
成功和失败都回写——选人失败时读到的 0 同样要纠正缓存。
真正扣次数在「战斗结束/保存分数」那一刻（``ConsumeCage``），因为真机确认游戏只在战斗
完成后才 -1——选中、编入、开战都不扣。
"""

from __future__ import annotations

from typing import Any

from action.basics.selection import cache as box_cache
from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger
from action.basics.selection.params import attach_of, normalize_pick, resolve_params
from action.basics.selection.pick_role import (
    MASTERY_UNFINISHED,
    MAX_POWER,
    WEIGHT_PICK,
    PickRequest,
    PickResult,
    RolePicker,
)
from action.basics.selection.types import ELEMENTS, base_name
from action.basics.uid_cache import CachePrefixMissing, get_cache_prefix
from action.combat.config.LoadSetting import ROLE_ACTIONS
from maa.context import Context
from maa.custom_action import CustomAction


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


__all__ = ["SelectRole", "derive_element", "normalize_pick", "resolve_params"]


def _target_power(context: Any, params: dict[str, Any], target: str) -> int | None:
    """目标角色的战力（缓存里扫描时读到的），给"目标在上还是在下"做判据。

    什么时候要读缓存：按名字找具体角色时（要查战力），且不是矩阵卡面。
    ``@weight`` / ``@max_power`` / ``@mastery_unfinished`` 扫全表挑卡，不查单卡战力。

    取不到前缀就抛 ``CachePrefixMissing``——当前账号未知时不能装作没战力，
    由调用方把本节点判失败（见 issue §3.3）。
    """
    if target in (WEIGHT_PICK, MAX_POWER, MASTERY_UNFINISHED):
        return None
    if base_name(target) not in ROLE_ACTIONS:
        return None
    if bool(params.get("matrix", False)):
        return None  # 矩阵卡面没有「战斗参数」

    # 前缀只认 UID 模块写的数据节点：取不到就失败，不回退公共缓存。
    prefix = get_cache_prefix(context)
    path = box_cache.cache_path(prefix)
    card = box_cache.load(path).find(base_name(target))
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



class SelectRole(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        if params.get("skip"):
            return CustomAction.RunResult(success=self._skip_picked(context, params))
        target = normalize_pick(params.get("pick"))
        if not target:
            _log().error("SelectRole: pick 为空（节点 %s）", getattr(argv, "node_name", "?"))
            return CustomAction.RunResult(success=False)

        element = str(params.get("element") or "").strip()
        # 只有"按名字找卡"才切元素 tab；@weight / @max_power / @mastery_unfinished 是
        # 扫全表挑一张，切 tab 会把候选筛掉（肉鸽/矩阵的池子本来就该在"全部"里挑）。
        if not element and target not in (WEIGHT_PICK, MAX_POWER, MASTERY_UNFINISHED):
            element = derive_element(ROLE_ACTIONS.get(base_name(target)))

        try:
            power = _target_power(context, params, target)
        except CachePrefixMissing as exc:
            # 当前账号未知：不能拿"没战力"去选人（会选错），明确失败本节点。
            _log().error("SelectRole: %s", exc)
            return CustomAction.RunResult(success=False)

        # 本轮已经因「挑战角色耐力不足」被打回的角色：@weight 重选时跳过它们
        tried = params.get("tried")
        if isinstance(tried, str):
            tried = [tried]
        excluded = tuple(
            name
            for name in (
                base_name(str(item)) if isinstance(item, str) else ""
                for item in (tried or [])
            )
            if name
        )
        request = PickRequest(
            target=target,
            element=element,
            power=power,
            allow_trial=bool(params.get("allow_trial", True)),
            max_pages=int(params.get("max_pages", 16) or 16),
            matrix=bool(params.get("matrix", False)),
            matrix_fallback=bool(params.get("matrix_fallback", False)),
            rogue4=bool(params.get("rogue4", False)),
            cage=bool(params.get("cage", False)),
            excluded=excluded,
        )
        _log().info(
            "SelectRole: 开始选人 node=%s target=%r element=%r allow_trial=%s max_pages=%d excluded=%s",
            getattr(argv, "node_name", "?"),
            request.target,
            request.element,
            request.allow_trial,
            request.max_pages,
            "、".join(excluded) or "-",
        )
        result = RolePicker(context, ROLE_ACTIONS, _log()).pick(request)
        if result.ok:
            context.override_pipeline(
                {argv.node_name: {"attach": {"picked": result.name}}}
            )
            _log().info("SelectRole: 选中 %s", result.name)
        else:
            # 区分"没这张卡"和"有卡但次数不够"：手动模式（排他单选）两者都直接失败，
            # 但日志要能一眼看出是哪一种，否则会当成"角色不在这页"去查模板。
            reason = ""
            if request.cage:
                left = (result.observed or {}).get(base_name(target))
                if left == 0:
                    reason = "（次数已用尽）"
            _log().error("SelectRole: 未找到 %s%s", request.target, reason)
        # 失败时也要回写：预检读到的 0 正是把"缓存说还有、实际已用完"纠回来的实测值。
        self._writeback_cage(context, params, result)
        return CustomAction.RunResult(success=result.ok)

    @staticmethod
    def _skip_picked(context: Any, params: dict[str, Any]) -> bool:
        """放弃刚选中的角色：记为已试过，让下一次 @weight 选别人。

        ``max_tries`` 兜底，换到头仍不行就返回 False，由 pipeline 的 on_error 收场。
        """
        source = str(params.get("source") or "选择角色程序").strip()
        source_attach = attach_of(context, source)
        picked = base_name(str(source_attach.get("picked") or ""))
        if not picked:
            _log().warning("SelectRole: %s 没有记录刚选中的角色，无法放弃", source)
            return False

        raw = source_attach.get("tried")
        tried = [
            base_name(item)
            for item in (raw if isinstance(raw, (list, tuple)) else [])
            if isinstance(item, str) and base_name(item)
        ]
        tries = int(source_attach.get("tries") or 0)
        max_tries = int(params.get("max_tries", 2) or 2)
        if tries >= max_tries:
            _log().warning(
                "SelectRole: 已放弃过 %d 个角色，不再重选（tried=%s）",
                tries,
                "、".join(tried) or "-",
            )
            return False

        if picked not in tried:
            tried.append(picked)
        context.override_pipeline(
            {
                source: {
                    "attach": {
                        "picked": "",
                        "tried": tried,
                        "tries": tries + 1,
                    }
                }
            }
        )
        _log().info(
            "SelectRole: 放弃当前角色 %s（耐力不足），第 %d 次重选（tried=%s）",
            picked,
            tries + 1,
            "、".join(tried),
        )
        return True

    @staticmethod
    def _writeback_cage(context: Any, params: dict[str, Any], result: PickResult) -> None:
        """把预检读到的次数写回缓存（实测值，不做预测）。

        预检跳过的卡读到的通常是 0，正好把"缓存说还有、游戏里已经用完"的漂移纠正回来。
        缓存里没有这个角色（还没扫过）只警告，不影响选人结果。
        """
        if not bool(params.get("cage")):
            return
        observed = dict(result.observed or {})
        if not observed:
            return

        # 回写必须定位到当前账号的缓存：前缀取不到就直接失败，不能写进公共缓存。
        prefix = get_cache_prefix(context)
        path = box_cache.cache_path(prefix)
        cached = box_cache.load(path)
        changed = False
        for name, count in observed.items():
            if cached.set_cage(name, int(count)):
                _log().info("角色 %s 次数读数为 %d，回写缓存（%s）", name, count, path.name)
                changed = True
        if changed:
            box_cache.save(path, cached)
