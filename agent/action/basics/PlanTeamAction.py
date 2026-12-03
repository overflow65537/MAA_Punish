"""把 ``plan_team`` 的纯函数接到 pipeline 上：算出三人 → 写进各段 attach → 改链。

节点契约（``Select_Role.jsonc`` 里的 ``计划队伍``）::

    "计划队伍": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "PlanTeam"}},
        "attach": {"element": "", "need_cage": false, "size": 3, "cache_prefix": ""},
        "next": ["选人_R"]
    }

做四件事：

1. 读 ``box_cache.json``，按关卡条件算出 R/Y/B；
2. 把三个名字写进 ``选人_R/Y/B.attach.pick``（只写非空位）；
3. 按"实际有几个人"改链：空位直接跳过，最后一位指向 ``作战开始``；
4. B 位为空时，把 Y 段的两处失败出口改成"直接收场"——否则会去点一个本来就不存在的
   空蓝位。

参数取值 attach 优先；``need_cage`` 缺省时跟随 ``选人_R/Y/B.attach.cage``（囚笼的区域
节点写在那里），``cache_prefix`` 缺省时按"选人_R → 扫描角色 → 检查box缓存"兜底，避免
多账号选项漏配某个节点就整条链读错缓存。
"""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import (
    first_attach_value,
    resolve_params,
    slot_attach_flag,
)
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
SKIP_Y, FINISH = "返回_为下一位", "返回_收尾"
PLAN_NODE = "计划队伍"
CACHE_PREFIX_NODES = (NODE_R, "扫描角色", "检查box缓存")


def next_after(plan: TeamPlan) -> dict[str, str]:
    """按"实际有几个人"算每个写色位节点该跳去哪。"""
    after_r = OPEN_Y if plan.Y else (OPEN_B if plan.B else BATTLE)
    after_y = OPEN_B if plan.B else BATTLE
    return {"写色位_R": after_r, "写色位_Y": after_y, "写色位_B": BATTLE}


def on_error_after(plan: TeamPlan) -> dict[str, list[str]]:
    """Y 段的终局出口：B 有人就去蓝位接着选；B 是空的就直接收场。

    ``选人_Y`` 失败现在先进 ``换人_Y``（预检读到 0 也算失败），换到没候选了才走
    ``换人_Y.on_error``；``编入_Y`` 失败仍然直接跳过该位（可能已经编入了一半，
    不再换人来叠人）。``返回_为下一位`` 的 next 写死 ``打开蓝位_选人``，B 空时那个
    位置本来就不存在，所以 B 空时要改走 ``返回_收尾``。
    """
    exit_node = SKIP_Y if plan.B else FINISH
    return {"换人_Y": [exit_node], "编入_Y": [exit_node]}


def build_patch(plan: TeamPlan) -> dict[str, Any]:
    """组装一次 override_pipeline 的内容：三个名字 + 三个跳转 + Y 段失败出口。"""
    patch: dict[str, Any] = {}
    for color, node in (("R", NODE_R), ("Y", NODE_Y), ("B", NODE_B)):
        name = plan.slot(color)
        if name:
            patch[node] = {"attach": {"pick": name}}
    for node, target in next_after(plan).items():
        patch.setdefault(node, {}).setdefault("next", [target])
    for node, targets in on_error_after(plan).items():
        patch.setdefault(node, {})["on_error"] = list(targets)
    return patch


def _slot_cage(context: Context) -> bool:
    """囚笼把 ``cage`` 写在选人节点上（区域节点 PPOverride），计划阶段跟随它。"""
    return slot_attach_flag(context, "cage")


class PlanTeam(CustomAction):
    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        params = resolve_params(context, argv)

        element = str(params.get("element") or "").strip()
        # 节点 attach 里默认写着 need_cage: false，用 or 让它只在显式 true 时压过囚笼
        # 写在选人节点上的 cage；否则默认值会把过滤关掉。
        need_cage = bool(params.get("need_cage")) or _slot_cage(context)
        size = int(params.get("size", len(("R", "Y", "B"))) or 3)
        prefix = str(
            params.get("cache_prefix")
            or first_attach_value(context, CACHE_PREFIX_NODES, "cache_prefix", "")
            or ""
        ).strip()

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
        # 「这一局是自动规划出来的」标记：换人只在自动模式下允许，手动指定角色时
        # （计划队伍压根没跑）不许被换成别人。
        patch[PLAN_NODE] = {"attach": {"planned": True}}
        context.override_pipeline(patch)
        _log().debug(
            "PlanTeam: 写链 %s",
            {
                node: (value.get("next") or value.get("on_error"))
                for node, value in patch.items()
                if "next" in value or "on_error" in value
            },
        )
        _log().info("选人：%s", " / ".join(n for n in (plan.R, plan.Y, plan.B) if n))
        return CustomAction.RunResult(success=True)
