"""选人重构 · 数据契约（P1）。

放的全是无状态数据类，不碰 context、不碰 IO。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

TEAM_COLORS = ("R", "Y", "B")
ELEMENTS = ("physical", "fire", "ice", "lightning", "dark", "nihil")
TRIAL_SUFFIX = "[试用]"


def element_of(role_info: Mapping[str, Any] | None) -> str:
    """角色主属性：metadata 里分最高的那个元素；没有就当未知。"""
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


def base_name(name: str | None) -> str:
    """去掉试用后缀，返回正式角色名。"""
    return (name or "").replace(TRIAL_SUFFIX, "").strip()


def templates_for(
    role_info: Mapping[str, Any], matrix: bool = False, rogue4: bool = False
) -> list[str]:
    """按界面取模板子集。

    角色表里带 ``矩阵_`` 前缀的模板是**肉鸽 3（矩阵循生）卡面**专用，
    带 ``矩阵队伍_`` 前缀的是**读编队**（队伍调整页头像）专用，两种都不是
    普通界面能用的：两个界面把同一张立绘画成不同大小，混用会互相拖低分。

    ``matrix=True`` 时**只返回矩阵卡面模板**、不回落：矩阵里没有矩阵模板的角色
    就是"认不出来"，宁可跳过也不要拿普通模板去误配。
    """
    paths = [p for p in (role_info or {}).get("template", []) if isinstance(p, str)]
    if rogue4:
        # 肉鸽4（寒境曙光）选人页的卡面另有一版渲染，也要独立模板
        return [p for p in paths if "肉鸽4_" in p]
    if matrix:
        return [p for p in paths if "矩阵_" in p]
    return [
        p
        for p in paths
        if "矩阵_" not in p and "矩阵队伍_" not in p and "肉鸽4_" not in p
    ]


@dataclass(frozen=True)
class Card:
    """缓存里的一张卡：身份 + 剩余次数 + 战力。

    ``power`` 是选人列表里读到的「战斗参数」。列表按战力降序，所以它既能当排序键，
    也能当导航判据（拿页底卡跟目标比大小，见 issue #186）。读不到就是 ``None``。
    """

    name: str
    cage: int = 3
    power: int | None = None
    """扫描时读到的战力；读不到就是 None（选人导航用它判断"目标在上还是在下"）。"""

    def __post_init__(self) -> None:
        if not base_name(self.name):
            raise ValueError("Card.name 不能为空")
        if self.cage < 0:
            raise ValueError(f"Card.cage 不能为负: {self.cage}")
        if self.power is not None and self.power <= 0:
            raise ValueError(f"Card.power 必须为正或 None: {self.power}")

    @property
    def base_name(self) -> str:
        return base_name(self.name)

    @property
    def is_trial(self) -> bool:
        return TRIAL_SUFFIX in self.name


@dataclass(frozen=True)
class TeamPlan:
    """一次选人的结果：三个色位的角色名，空字符串 = 该位无人。

    不变量：同一角色不能占两个色位（含本体 / 试用视为同一角色）。
    """

    R: str = ""
    Y: str = ""
    B: str = ""

    def __post_init__(self) -> None:
        names = [n for n in (self.R, self.Y, self.B) if n]
        bases = [base_name(n) for n in names]
        if len(bases) != len(set(bases)):
            raise ValueError(f"同一角色不能占两个色位: {names}")

    def slot(self, color: str) -> str:
        key = (color or "").upper()
        if key not in TEAM_COLORS:
            raise KeyError(f"无效色位: {color}")
        return getattr(self, key)

    def filled(self) -> tuple[str, ...]:
        return tuple(c for c in TEAM_COLORS if self.slot(c))

    @property
    def count(self) -> int:
        return len(self.filled())

    def names(self) -> list[str]:
        """按 R/Y/B 顺序返回非空名字。"""
        return [self.slot(c) for c in self.filled()]

    def is_valid(self) -> bool:
        """R 位有人才算有效计划（R1）。"""
        return bool(self.R)


@dataclass(frozen=True)
class LevelCondition:
    """关卡条件（来自区域节点 attach）。"""

    element: str = ""
    need_cage: bool = False
    size: int = 3

    def __post_init__(self) -> None:
        if self.element and self.element not in ELEMENTS:
            raise ValueError(f"未知属性: {self.element}")
        if not 1 <= self.size <= len(TEAM_COLORS):
            raise ValueError(f"人数必须在 1~3: {self.size}")
