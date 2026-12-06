# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 战斗队伍色位快照
作者:overflow65537
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from action.combat.config.LoadSetting import ROLE_ACTIONS

if TYPE_CHECKING:
    from maa.context import Context

logger = logging.getLogger(__name__)

TEAM_COLORS = ("R", "B", "Y")
TEAM_ROSTER_NODE = "战斗队伍色位"
GENERIC_CLS_NAME = "GeneralFight"

# attach 里除 R/B/Y 三个色位外的契约字段：
#   names    —— 每个色位的角色全名（cls 不唯一时靠它认人/扣次数）
#   source   —— 谁写的这份名单（select/read/preset/generic，排查用）
#   consumed —— 本场战斗是否已经消费过；消费后没被重新写就视为「没读到」，
#               防止上一场（甚至上一个模式）的名单被下一场当成本场数据
ROSTER_NAMES_FIELD = "names"
ROSTER_SOURCE_FIELD = "source"
ROSTER_CONSUMED_FIELD = "consumed"

# 节点缺省值：战前没有任何流程写名单时，只认 R 位是通用作战（其余空位）。
DEFAULT_ROSTER: dict[str, str] = {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}


def empty_names() -> dict[str, str]:
    """三色位空名字表；attach 是 dict merge，写 names 时要把三键写满。"""
    return {color: "" for color in TEAM_COLORS}


def is_placeholder_cls(cls_name: str | None) -> bool:
    """空串或通用占位：都没有「专属战斗逻辑」，也都没有可识别的攻击模板。"""
    return str(cls_name or "").strip() in ("", GENERIC_CLS_NAME)


def default_team_snapshot() -> TeamSnapshot:
    """节点没写名单时的缺省队伍：只有 R 位是通用作战，其余空位。"""
    return TeamSnapshot(
        R=DEFAULT_ROSTER["R"],
        B=DEFAULT_ROSTER["B"],
        Y=DEFAULT_ROSTER["Y"],
        current="R",
    )


ENTRY_QTE_BENCH_COLORS = ("B", "Y")


def generic_team_roster() -> dict[str, str]:
    """预设编队未走选人程序时：三色位占位 GeneralFight，进战后由 attack_template 纠正。"""
    return {color: GENERIC_CLS_NAME for color in TEAM_COLORS}


def is_generic_team_roster(roster: dict[str, str]) -> bool:
    filled = [roster.get(c, "").strip() for c in TEAM_COLORS if roster.get(c, "").strip()]
    return bool(filled) and all(cls_name == GENERIC_CLS_NAME for cls_name in filled)


def should_infer_team_size_from_qte(roster: dict[str, str] | None) -> bool:
    """
    选人名单全是通用作战（或没有名单）才做进战 QTE 人数判断。
    但凡有一个专属 cls，直接采用选人结果。
    """
    if not roster:
        return True
    filled = [roster.get(c, "").strip() for c in TEAM_COLORS if roster.get(c, "").strip()]
    if not filled:
        return True
    return all(cls_name == GENERIC_CLS_NAME for cls_name in filled)


def entry_qte_bench_colors(visible_qte: list[str]) -> tuple[str, ...]:
    """进战只认黄/蓝 QTE：场上固定为红，R QTE 忽略。"""
    visible = {color.upper() for color in visible_qte}
    return tuple(color for color in ENTRY_QTE_BENCH_COLORS if color in visible)


def roster_from_entry_qte(
    field_cls: str,
    visible_qte: list[str],
    published: dict[str, str] | None = None,
) -> dict[str, str]:
    """
    场上角色识别完成后再按黄/蓝 QTE 定人数，红位为当前主站。

    - 可见 Y+B → 三人队
    - 可见 Y 或 B → 两人队
    - 均不可见 → 单人队
    色位 cls：此路径仅用于选人全是通用占位；红位用当场识别，黄/蓝仍占位 GeneralFight。
    """
    published = published or {}
    field_cls = (field_cls or "").strip() or GENERIC_CLS_NAME
    bench = entry_qte_bench_colors(visible_qte)

    def slot_cls(color: str) -> str:
        name = str(published.get(color, "")).strip()
        return name or GENERIC_CLS_NAME

    return {
        "R": field_cls,
        "B": slot_cls("B") if "B" in bench else "",
        "Y": slot_cls("Y") if "Y" in bench else "",
    }


_KNOWN_CLS_NAMES = {
    role_info.get("cls_name")
    for role_info in ROLE_ACTIONS.values()
    if role_info.get("cls_name")
}


def role_display_name_to_cls(role_name: str | None) -> str:
    """RoleSelection 角色名 → cls_name；空位返回空字符串。"""
    if not role_name:
        return ""
    base_name = role_name.replace("[试用]", "").strip()
    if not base_name:
        return ""
    role_info = ROLE_ACTIONS.get(base_name, {})
    return str(role_info.get("cls_name", "")).strip()


def load_team_attach(context: Context) -> dict[str, Any]:
    """读 ``战斗队伍色位`` 节点的 attach；缺失/非 dict 返回空字典。"""
    node = context.get_node_data(TEAM_ROSTER_NODE) or {}
    attach = node.get("attach") if isinstance(node, dict) else None
    return attach if isinstance(attach, dict) else {}


def load_team_names_from_context(context: Context) -> dict[str, str]:
    """读战前写入的角色全名（attach.names）；没写就返回三键空串。"""
    attached = load_team_attach(context).get(ROSTER_NAMES_FIELD)
    if not isinstance(attached, dict):
        return empty_names()
    return {color: str(attached.get(color, "")).strip() for color in TEAM_COLORS}


def is_team_roster_consumed(context: Context) -> bool:
    """本场是否已经消费过这份名单（消费后没重写 → 视为「没读到」）。"""
    return bool(load_team_attach(context).get(ROSTER_CONSUMED_FIELD, False))


def mark_team_roster_consumed(context: Context) -> None:
    """战斗入口读走名单后置失效，下一位消费者必须重新写。"""
    context.override_pipeline(
        {TEAM_ROSTER_NODE: {"attach": {ROSTER_CONSUMED_FIELD: True}}}
    )


def publish_team_roster(
    context: Context,
    roster: dict[str, str],
    *,
    names: dict[str, str] | None = None,
    source: str = "",
    consumed: bool = False,
) -> None:
    """
    战前写入 Pipeline attach，供战斗内读取（选人链 / 编队读取链的唯一写入口）。

    - ``roster`` 只记 cls_name；``names`` 记角色全名（cls 不唯一时靠名字），给了就一起写；
    - ``source`` 标记来源，排查「这场为什么是通用作战」时用；
    - ``consumed`` 默认 False（刚写好、还没人读过）。
    attach 是 dict merge，缺键会保留上一轮的旧值，所以 R/B/Y 三个键每次写满。
    """
    attach: dict[str, Any] = {
        color: str(roster.get(color, "")).strip() for color in TEAM_COLORS
    }
    if names is not None:
        attach[ROSTER_NAMES_FIELD] = {
            color: str(names.get(color, "")).strip() for color in TEAM_COLORS
        }
    attach[ROSTER_SOURCE_FIELD] = str(source or "").strip()
    attach[ROSTER_CONSUMED_FIELD] = bool(consumed)
    context.override_pipeline({TEAM_ROSTER_NODE: {"attach": attach}})


def load_team_roster_from_context(context: Context) -> dict[str, str] | None:
    """
    从 Pipeline 节点读取战前色位。

    attach 缺失或 R/B/Y 全空 → None（视为单人队、无轮切）。
    是否已被消费过由 ``is_team_roster_consumed`` 判断，不在这里吞掉。
    """
    attach = load_team_attach(context)

    roster = {
        color: str(attach.get(color, "")).strip() for color in TEAM_COLORS
    }
    if not any(roster.values()):
        return None
    return roster


@dataclass
class TeamSnapshot:
    """进战结果：R/B/Y 色位 cls_name（空字符串表示该位无人），current 为当前主站色位。"""

    R: str
    B: str
    Y: str
    current: str

    def cls_at(self, color: str) -> str:
        key = color.upper()
        if key not in TEAM_COLORS:
            raise KeyError(f"无效色位: {color}")
        return getattr(self, key).strip()

    def current_cls(self) -> str:
        return self.cls_at(self.current)

    def filled_colors(self) -> tuple[str, ...]:
        return tuple(c for c in TEAM_COLORS if self.cls_at(c))

    def other_colors(self) -> tuple[str, ...]:
        cur = self.current.upper()
        return tuple(c for c in TEAM_COLORS if c != cur)

    def other_filled_colors(self) -> tuple[str, ...]:
        cur = self.current.upper()
        return tuple(c for c in TEAM_COLORS if c != cur and self.cls_at(c))

    def is_solo(self) -> bool:
        """仅一个有效色位 → 单人队，不轮切。"""
        return len(self.filled_colors()) <= 1

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TeamSnapshot | None:
        if not isinstance(data, dict):
            return None

        missing = [k for k in (*TEAM_COLORS, "current") if k not in data]
        if missing:
            logger.warning("TeamSnapshot 缺少字段: %s", missing)
            return None

        current = str(data["current"]).upper()
        if current not in TEAM_COLORS:
            logger.warning("TeamSnapshot current 无效: %s", data["current"])
            return None

        r = str(data["R"]).strip()
        b = str(data["B"]).strip()
        y = str(data["Y"]).strip()

        for label, cls_name in (("R", r), ("B", b), ("Y", y)):
            if cls_name and cls_name not in _KNOWN_CLS_NAMES:
                logger.warning(
                    "TeamSnapshot %s=%s 未在 ROLE_ACTIONS.cls_name 中找到",
                    label,
                    cls_name,
                )

        current_cls = (r, b, y)[TEAM_COLORS.index(current)]
        if not current_cls:
            logger.warning(
                "TeamSnapshot current=%s 对应色位 cls 为空", current
            )
            return None

        return cls(R=r, B=b, Y=y, current=current)

    @classmethod
    def solo(cls, cls_name: str, *, current: str = "R") -> TeamSnapshot:
        """无战前 roster 或仅主站识别时使用。"""
        current = current.upper()
        roster = {c: "" for c in TEAM_COLORS}
        roster[current] = cls_name
        return cls(R=roster["R"], B=roster["B"], Y=roster["Y"], current=current)
