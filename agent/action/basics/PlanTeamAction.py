"""把 ``plan_team`` 的纯函数接到 pipeline 上：算出三人 → 写进各段 attach → 改链。

节点契约（``Select_Role.jsonc`` 里的 ``计划队伍``）::

    "计划队伍": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "PlanTeam"}},
        "attach": {"element": "", "need_cage": false, "size": 3, "cache_prefix": ""},
        "next": ["选人_R"]
    }

做三件事：

1. 读 ``box_cache.json``，按关卡条件算出 R/Y/B；
2. 把三个名字写进 ``选人_R/Y/B.attach.pick``（只写非空位）；
3. 按"实际有几个人"改链：空位直接跳过，最后一位指向 ``作战开始``。

参数取值 attach 优先；``element`` / ``need_cage`` 缺失时回落到旧节点
``选择角色程序.attach``（区域节点现在还写在那儿，P6 迁移后删除）。
"""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import resolve_params
from action.basics.selection.plan_team import plan_team
from action.basics.selection.types import LevelCondition, TeamPlan
from action.combat.config.LoadSetting import ROLE_ACTIONS

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


NODE_R, NODE_Y, NODE_B = "选人_R", "选人_Y", "选人_B"
OPEN_Y, OPEN_B, BATTLE = "打开黄位_选人", "打开蓝位_选人", "作战开始"
LEGACY_NODE = "选择角色程序"


def next_after(plan: TeamPlan) -> dict[str, str]:
    """按"实际有几个人"算每个写色位节点该跳去哪。"""
    after_r = OPEN_Y if plan.Y else (OPEN_B if plan.B else BATTLE)
    after_y = OPEN_B if plan.B else BATTLE
    return {"写色位_R": after_r, "写色位_Y": after_y, "写色位_B": BATTLE}


def build_patch(plan: TeamPlan) -> dict[str, Any]:
    """组装一次 override_pipeline 的内容：三个名字 + 三个跳转。"""
    patch: dict[str, Any] = {}
    for color, node in (("R", NODE_R), ("Y", NODE_Y), ("B", NODE_B)):
        name = plan.slot(color)
        if name:
            patch[node] = {"attach": {"pick": name}}
    for node, target in next_after(plan).items():
        patch.setdefault(node, {}).setdefault("next", [target])
    return patch


class PlanTeam(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)
        legacy = context.get_node_data(LEGACY_NODE) or {}
        legacy_attach = legacy.get("attach") if isinstance(legacy, dict) else {}
        if not isinstance(legacy_attach, dict):
            legacy_attach = {}

        element = str(params.get("element") or legacy_attach.get("need_element") or "")
        # 注意用 or 不用 get(default)：节点 attach 里默认写着 need_cage: false，
        # 用 get(key, default) 会让默认值把旧节点上的 cage 挡住。
        need_cage = bool(params.get("need_cage") or legacy_attach.get("cage", False))
        size = int(params.get("size", len(("R", "Y", "B"))) or 3)
        prefix = str(params.get("cache_prefix") or "").strip()

        condition = LevelCondition(element=element, need_cage=need_cage, size=size)
        path = box_cache.cache_path(prefix or None)
        cache = box_cache.load(path)
        if cache.is_empty:
            _log().error("PlanTeam: box 缓存为空（%s），先跑一次扫描", path.name)
            return CustomAction.RunResult(success=False)

        plan = plan_team(cache, condition, ROLE_ACTIONS)
        if not plan.is_valid():
            _log().error(
                "PlanTeam: 没有可用的 R 位（element=%r need_cage=%s 缓存 %d 张卡）",
                element,
                need_cage,
                len(cache.all_cards()),
            )
            return CustomAction.RunResult(success=False)

        patch = build_patch(plan)
        context.override_pipeline(patch)
        _log().debug(
            "PlanTeam: 写链 %s",
            {node: value["next"] for node, value in patch.items() if "next" in value},
        )
        _log().info("选人：%s", " / ".join(n for n in (plan.R, plan.Y, plan.B) if n))
        return CustomAction.RunResult(success=True)
