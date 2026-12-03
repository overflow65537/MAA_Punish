"""囚笼次数在"战斗结束/保存分数"那一刻扣一次。

为什么挂在这里：真机确认**次数只在战斗完成后才 -1**（选中、编入、开战都不扣），
而我们检测不到"战斗完成"之后的一瞬间——唯一能看到的信号就是战斗结束/保存分数
弹窗。所以：

    战斗结束_扣次数（识别保存/退出战斗）──动作：扣次数──▶ next: 战斗结束（点击）

缓存从此只写**实测值**（扫描读条、选人前预检、战斗结束 -1），不再有"点中即清"那种
预测写入，也就没有"编入失败却把次数清零"的误扣。

幂等：``战斗结束_扣次数.attach.charged`` 是每轮的开关，``清零队伍色位`` 在每轮开头
置 false。点击重试时弹窗还在，这个节点会被再次命中，charged 挡住重复扣减。
"""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection import cache as box_cache
from action.basics.selection.params import (
    attach_of,
    first_attach_value,
    slot_attach_flag,
)
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.team import GENERIC_CLS_NAME

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger

ROSTER_NODE = "战斗队伍色位"
PLAN_NODE = "计划队伍"
TEAM_COLORS = ("R", "Y", "B")
CACHE_PREFIX_NODES = ("选人_R", "选人_Y", "选人_B", "扫描角色", "检查box缓存")


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _cls_to_display() -> dict[str, str]:
    """cls_name → 角色全名（缓存里存的是全名）。"""
    index: dict[str, str] = {}
    for name, info in ROLE_ACTIONS.items():
        cls_name = str((info or {}).get("cls_name") or "").strip()
        if cls_name:
            index.setdefault(cls_name, name)
    return index


def roster_names(roster: dict[str, Any]) -> list[str]:
    """把 ``战斗队伍色位`` 里的 cls_name 换成缓存里的角色全名（无效/占位跳过）。"""
    index = _cls_to_display()
    names: list[str] = []
    for color in TEAM_COLORS:
        cls_name = str(roster.get(color) or "").strip()
        if not cls_name:
            continue
        # 预设编队路径写的是占位 cls（而且 GeneralFight 正好撞上「亚里莎·回音」的 cls），
        # 那种情况下我们根本不知道上场的是谁，不能瞎扣。
        if cls_name == GENERIC_CLS_NAME:
            _log().debug("ConsumeCage: 色位 %s 是通用占位，跳过", color)
            continue
        name = index.get(cls_name)
        if not name:
            _log().debug("ConsumeCage: 色位 %s 的 %s 不在角色表里，跳过", color, cls_name)
            continue
        if name not in names:
            names.append(name)
    return names


def is_cage_mode(context: Context) -> bool:
    """当前这一局是不是囚笼（只有囚笼有次数）。

    ``战斗结束`` 这一屏战区/主线也会遇到，所以节点即使被误接到别处，也必须先过这道
    闸，否则会拿别的模式的阵容去扣囚笼次数。
    """
    return bool(attach_of(context, PLAN_NODE).get("need_cage")) or slot_attach_flag(
        context, "cage"
    )


class ConsumeCage(CustomAction):
    """战斗结束：把本场上场角色的剩余次数各 -1（只写实测，不做预测）。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        node = getattr(argv, "node_name", "")
        attach = attach_of(context, node)
        if bool(attach.get("charged")):
            _log().info("ConsumeCage: 本轮已经扣过次数，跳过重复扣减")
            return CustomAction.RunResult(success=True)

        if not is_cage_mode(context):
            _log().info("ConsumeCage: 当前不是囚笼（没有 cage 标记），不扣次数")
            self._mark_charged(context, node)
            return CustomAction.RunResult(success=True)

        roster = attach_of(context, ROSTER_NODE)
        names = roster_names(roster)
        if not names:
            _log().warning(
                "ConsumeCage: 战斗队伍色位 里没有可识别的角色（%r），本次不扣次数", roster
            )
            self._mark_charged(context, node)
            return CustomAction.RunResult(success=True)

        prefix = str(
            first_attach_value(context, CACHE_PREFIX_NODES, "cache_prefix", "") or ""
        ).strip()
        path = box_cache.cache_path(prefix or None)
        cached = box_cache.load(path)
        changed = False
        for name in names:
            card = cached.find(name)
            if card is None:
                _log().warning("ConsumeCage: 角色 %s 不在 box 缓存 %s 中，跳过", name, path.name)
                continue
            left = max(0, int(card.cage) - 1)
            if cached.set_cage(name, left):
                _log().info("战斗结束：%s 剩余次数 %d → %d", name, card.cage, left)
                changed = True
        if changed:
            box_cache.save(path, cached)

        self._mark_charged(context, node)
        return CustomAction.RunResult(success=True)

    @staticmethod
    def _mark_charged(context: Context, node: str) -> None:
        if node:
            context.override_pipeline({node: {"attach": {"charged": True}}})
