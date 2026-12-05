"""战斗感知快照（归一化 Step 2）。

session 每 tick 组装一次，策略只读快照，不再自行重复截屏/识别。
球色序列按 0-based 槽号（0 = 屏幕最右），与 signal_ball_strategy 一致。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Mapping

from action.combat.actions.signal_ball_strategy import (
    EliminationPlan,
    find_elimination_target,
    resolve_ball_colors,
)

BallColor = str | None


@dataclass(frozen=True)
class BattleSnapshot:
    ball_sequence: tuple[BallColor, ...] = ()
    ball_centers: Mapping[int, tuple[int, int]] = field(default_factory=dict)
    ball_count: int = 0
    energy_ready: bool = False
    energy_value: int = 0
    hp_percent: int = 100
    qte_colors: tuple[str, ...] = ()
    current_color: str = "R"
    current_cls: str = ""

    def with_qte(self, colors: tuple[str, ...]) -> BattleSnapshot:
        return replace(self, qte_colors=colors)

    def to_plan(
        self,
        target_ball: str = "any",
        *,
        style: str = "balanced",
        ball_transform: Mapping[str, str] | None = None,
    ) -> EliminationPlan:
        """从快照生成消球计划；支持策略样式与形态球色转换（Step 3）。"""
        sequence = resolve_ball_colors(list(self.ball_sequence), ball_transform)
        target = find_elimination_target(sequence, target_ball, style=style)
        return EliminationPlan(target, dict(self.ball_centers))
