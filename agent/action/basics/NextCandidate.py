"""耐力不足换人：「换人_X」节点背后的 CustomAction。

囚笼里编入时命中「挑战角色耐力不足」说明这张卡本次已经用不了（游戏侧次数=0，
缓存也在点中那一刻写成了 0）。此时不再整体失败，而是把候选池里的**下一个**角色
写成 ``选人_X.attach.pick``，回到 ``选人_X`` 重新选。

约束：

- ``max_tries`` 兜底，防止 #185 那种无界重选（默认 2 次，即最多试 3 个角色）；
- 已试过的名字记在 ``选人_X.attach.tried``，别的色位已经用掉的角色也排除；
- 类型规则与 ``plan_team`` 一致（R 先进攻、Y 装甲、B 辅助）；
- 找不到下一个 / 超过上限 → 节点失败，交给 pipeline 的 ``on_error``
  （R 整体失败、Y 跳过、B 收场）。
"""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import (
    attach_of,
    first_attach_value,
    resolve_params,
    slot_attach_flag,
)
from action.basics.selection.plan_team import next_for_slot
from action.basics.selection.types import TEAM_COLORS, LevelCondition, base_name
from action.combat.config.LoadSetting import ROLE_ACTIONS

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger

DEFAULT_MAX_TRIES = 2
PLAN_NODE = "计划队伍"
CACHE_PREFIX_NODES = ("选人_R", "选人_Y", "选人_B", "扫描角色", "检查box缓存")


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _as_name_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [base_name(item) for item in value if isinstance(item, str) and base_name(item)]


def already_tried(source_attach: dict[str, Any]) -> list[str]:
    """已经试过的角色（含刚被耐力不足打回来的那个）。"""
    tried = _as_name_list(source_attach.get("tried"))
    picked = base_name(str(source_attach.get("picked") or ""))
    if picked and picked not in tried:
        tried.append(picked)
    return tried


class NextCandidate(CustomAction):
    """把一个色位换成候选池里的下一个角色。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        slot = str(params.get("slot") or "").strip().upper()
        source = str(params.get("source") or "").strip()
        max_tries = int(params.get("max_tries", DEFAULT_MAX_TRIES) or DEFAULT_MAX_TRIES)

        if slot not in TEAM_COLORS:
            _log().error("NextCandidate: 非法色位 %r（只接受 R/Y/B）", slot)
            return CustomAction.RunResult(success=False)
        if not source:
            _log().error("NextCandidate: 缺少 source（选人_X）")
            return CustomAction.RunResult(success=False)

        source_attach = attach_of(context, source)
        tried = already_tried(source_attach)
        tries = int(source_attach.get("tries") or 0)
        if tries >= max_tries:
            _log().warning(
                "NextCandidate: %s 位已换过 %d 次，不再重试（tried=%s）",
                slot,
                tries,
                "、".join(tried) or "-",
            )
            return CustomAction.RunResult(success=False)

        excluded = set(tried)
        for other in ("选人_R", "选人_Y", "选人_B"):
            if other == source:
                continue
            name = base_name(str(attach_of(context, other).get("picked") or ""))
            if name:
                excluded.add(name)

        plan_attach = attach_of(context, PLAN_NODE)
        if not plan_attach.get("planned"):
            # 手动「选择人物」模式：玩家明确指定了角色，不能悄悄换成别人。
            _log().warning(
                "NextCandidate: %s 位是手动指定的角色（计划队伍没跑过），不自动换人", slot
            )
            return CustomAction.RunResult(success=False)

        element = str(plan_attach.get("element") or "").strip()
        need_cage = bool(plan_attach.get("need_cage")) or slot_attach_flag(context, "cage")
        size = int(plan_attach.get("size", len(TEAM_COLORS)) or len(TEAM_COLORS))
        prefix = str(
            params.get("cache_prefix")
            or first_attach_value(context, CACHE_PREFIX_NODES, "cache_prefix", "")
            or ""
        ).strip()

        path = box_cache.cache_path(prefix or None)
        cache = box_cache.load(path)
        if cache.is_empty:
            _log().error("NextCandidate: box 缓存为空（%s），无法换人", path.name)
            return CustomAction.RunResult(success=False)

        condition = LevelCondition(element=element, need_cage=need_cage, size=size)
        name = next_for_slot(cache, condition, slot, excluded, ROLE_ACTIONS)
        if not name:
            _log().warning(
                "NextCandidate: %s 位没有下一个候选（element=%r need_cage=%s 已排除 %d 人）",
                slot,
                element,
                need_cage,
                len(excluded),
            )
            return CustomAction.RunResult(success=False)

        tried.append(base_name(name))
        context.override_pipeline(
            {
                source: {
                    "attach": {
                        "pick": name,
                        "tried": tried,
                        "tries": tries + 1,
                    }
                }
            }
        )
        _log().info("换人：%s 位由下一个候选 %s 顶上（第 %d 次）", slot, name, tries + 1)
        return CustomAction.RunResult(success=True)
