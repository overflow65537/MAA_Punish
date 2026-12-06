"""MAA_Punish 编入成功后落账（P4 记账层）。

只做一件事：把刚编入的角色 cls_name 写进 ``战斗队伍色位.attach``（§7.3，R15 记账只记
实际编入）。

囚笼的次数消耗**也不在这里**：真机确认次数只在**战斗结束/保存分数**那一刻才由游戏
扣除，所以扣次挂在同一屏上（``ConsumeCage`` + ``战斗结束_扣次数``）。这里再扣一次既
重复又容易和"编入是否成功"纠缠。

不播报、不收场、不点界面：编入是否真的成功由 pipeline 的识别节点判定（R14，
``写色位_X`` 的识别是"已经回到编队页"），CustomAction 只在成功后调用；找不到角色库
映射时宁可失败，绝不写假账。

参数（attach 优先，其次 ``custom_action_param``，与旧 RoleSelection.run 一致）::

    {
        "slot": "R",              # 必填，R / Y / B
        "name": "露西亚·逆冕",      # 可选；给了就优先用它
        "source": "选人_R"        # 可选；name 为空时从该节点的 picked / pick 取名
    }
"""

from __future__ import annotations

import json
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.roster import merge_slot
from action.basics.selection.types import TEAM_COLORS
from action.combat.core.team import (
    TEAM_ROSTER_NODE,
    publish_team_roster,
    role_display_name_to_cls,
)

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _parse_param(raw: str | None) -> dict[str, Any]:
    """解析 ``custom_action_param``；空/非法都按空字典处理（attach 仍可生效）。"""
    if not raw:
        return {}
    try:
        param = json.loads(raw)
    except (TypeError, ValueError):
        _log().error("custom_action_param 不是合法 JSON，已忽略: %r", raw)
        return {}
    if not isinstance(param, dict):
        _log().error("custom_action_param 必须是 JSON 对象，已忽略: %r", param)
        return {}
    return param


def _resolve(
    attach: dict[str, Any],
    param: dict[str, Any],
    key: str,
    default: Any = None,
) -> Any:
    """参数取值：attach 优先，其次 ``custom_action_param``（D5）。"""
    if key in attach:
        return attach[key]
    return param.get(key, default)


def _as_name(value: Any) -> str:
    """名字允许写成字符串或单元素数组（旧配置里是数组）。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""


def _source_attach(context: Context, source: str) -> dict[str, Any]:
    """读 ``source`` 节点（选人_X）的 attach，取 SelectRole 写回的 ``picked``。"""
    if not source:
        return {}
    node = context.get_node_data(source) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    return attach if isinstance(attach, dict) else {}


class WriteTeamSlot(CustomAction):
    """把一次成功编入落到 ``战斗队伍色位``。"""

    @guarded
    def run(
        self,
        context: Context,
        argv: CustomAction.RunArg,
    ) -> CustomAction.RunResult:
        node_data = context.get_node_data(argv.node_name) or {}
        attach = node_data.get("attach")
        if not isinstance(attach, dict):
            attach = {}
        param = _parse_param(getattr(argv, "custom_action_param", None))

        slot = str(_resolve(attach, param, "slot", "") or "").strip().upper()
        source = str(_resolve(attach, param, "source", "") or "").strip()
        source_attach = _source_attach(context, source)

        name = _as_name(_resolve(attach, param, "name", ""))
        if not name:
            # 单一事实来源：SelectRole 选中后写回的 picked，其次才是配置里的 pick
            name = _as_name(source_attach.get("picked")) or _as_name(
                source_attach.get("pick")
            )

        if not slot:
            _log().error("缺少必填参数 slot（R/Y/B）")
            return CustomAction.RunResult(success=False)
        if not name:
            _log().error("缺少必填参数 name（角色全名）")
            return CustomAction.RunResult(success=False)

        cls_name = role_display_name_to_cls(name)
        if not cls_name:
            _log().error(
                "角色 %s 在角色库中找不到 cls_name，记账失败（拒绝写假账）", name
            )
            return CustomAction.RunResult(success=False)

        roster_node = context.get_node_data(TEAM_ROSTER_NODE) or {}
        old_attach = roster_node.get("attach")
        if not isinstance(old_attach, dict):
            old_attach = {}
        try:
            roster = merge_slot(old_attach, slot, cls_name)
        except KeyError:
            _log().error("非法色位: %r（只接受 R/Y/B）", slot)
            return CustomAction.RunResult(success=False)

        # cls_name 不唯一（「GeneralFight」是 17 个泛用手法角色共用的），光靠它反查不出
        # 上场的是谁。这里把角色名一并记下来，囚笼扣次数时直接按名字扣，不猜。
        names = old_attach.get("names")
        names = dict(names) if isinstance(names, dict) else {}
        names[slot] = name
        merged_names = {
            color: str(names.get(color) or "") for color in TEAM_COLORS
        }

        # 选人链是编队名单的第一来源：写进去的同时标 source=select、consumed=False，
        # 战斗入口读到后才会置失效（防止跨场复用）。
        publish_team_roster(
            context, roster, names=merged_names, source="select", consumed=False
        )

        _log().info("色位 %s 记为 %s（%s）", slot, cls_name, name)
        return CustomAction.RunResult(success=True)
