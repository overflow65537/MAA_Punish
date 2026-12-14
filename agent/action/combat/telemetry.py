"""战斗基础遥测（Phase 0）：只累计计数与耗时，不参与任何决策。

后续 Phase 1/2 可在此扩展消球命中率、策略分支次数等字段。
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass


@dataclass
class CombatTelemetry:
    started_at: float = 0.0
    loops: int = 0
    switch_requests: int = 0
    switch_successes: int = 0
    ball_eliminations: int = 0
    exit_reason: str = ""
    # 敌方血条观测（只统计，不参与判定）：可见 tick / 总 tick / 最宽条像素
    enemy_bar_ticks: int = 0
    enemy_bar_ticks_total: int = 0
    enemy_bar_max_count: int = 0
    enemy_bar_red_ticks: int = 0  # 掉血动画（红段）可见的 tick 数＝「刚才还在掉血」的证据

    def reset(self, *, now: float | None = None) -> None:
        """开战时重置；传入 now 便于测试与 session 共用同一个起始时刻。"""
        self.started_at = now if now is not None else time.monotonic()
        self.loops = 0
        self.switch_requests = 0
        self.switch_successes = 0
        self.ball_eliminations = 0
        self.exit_reason = ""
        self.enemy_bar_ticks = 0
        self.enemy_bar_ticks_total = 0
        self.enemy_bar_max_count = 0
        self.enemy_bar_red_ticks = 0

    @property
    def elapsed(self) -> float:
        if self.started_at <= 0:
            return 0.0
        return max(0.0, time.monotonic() - self.started_at)

    def summary(self) -> dict[str, float | int | str]:
        return {
            **asdict(self),
            "elapsed": round(self.elapsed, 2),
        }

    def format_summary(self) -> str:
        data = self.summary()
        return (
            "loops={loops} switches={switch_successes}/{switch_requests} "
            "balls={ball_eliminations} "
            "enemy_bars={enemy_bar_ticks}/{enemy_bar_ticks_total} "
            "max_px={enemy_bar_max_count} elapsed={elapsed:.2f}s "
            "reason={exit_reason}"
        ).format(**data)
