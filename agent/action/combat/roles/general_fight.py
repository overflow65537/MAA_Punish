# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""通用战斗程序（Phase 2：感知驱动的标准循环）。

状态机::

    idle ──► farm（攒球 → 按色消球 → 大招就绪进 ult）
              ├── 能量满 ──► ult（use_skill_until_empty）──► idle
              ├── 低血 ──► 长按闪避应急 ──► farm
              └── QTE 开启且允许切人 ──► switch（默认关闭，直接回 idle）

换人开关默认关闭，因此 farm 是这个工具最常用的运行形态；QTE 只作可选增益。
"""

from __future__ import annotations

from action.combat.config.role_profile import RoleProfile
from action.combat.core.role import BaseRole


class GeneralFight(BaseRole):
    """泛用循环：攒球 → 通用球色识别消球 → 能量满开大；切人默认关闭。"""

    # 泛用角色没有 skill_template，纯模板路径得不到球色（评审 N1）：
    # auto = HSV 优先、模板兜底（_observations 里模板未配置时仍会退 HSV）
    PROFILE = RoleProfile(vision="auto")
    _FARM_ATTACKS = 2
    _FARM_INTERVAL_MS = 250
    _IDLE_ATTACKS = 3
    _IDLE_INTERVAL_MS = 400
    _LOW_HP_DODGE_MS = 600

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = self.PROFILE
        self._farm_ticks = 0

    def reset_state(self) -> None:
        super().reset_state()
        self._farm_ticks = 0

    def _snapshot(self):
        """本 tick 的感知快照；专属角色尚未接入时返回 None 走旧路径。"""
        return getattr(self.combat, "snapshot", None)

    def _low_hp_recover(self) -> bool:
        snapshot = self._snapshot()
        hp = snapshot.hp_percent if snapshot is not None else self.action.get_hp_percent()
        if 0 < hp <= self.profile.low_hp_percent:
            self.action.logger.info("通用战斗: 低血 %d%%，长按闪避应急", hp)
            self.action.long_press_dodge(self._LOW_HP_DODGE_MS)
            return True
        return False

    def _farm_ball(self) -> None:
        """按当前球色序列决策；无三消且球未堆满时继续节奏普攻。"""
        snapshot = self._snapshot()
        style = self.profile.ball_strategy
        transform = self.profile.ball_transform or None
        if snapshot is None:
            ball_count = self.action.count_signal_balls()
            plan = self.action.plan_signal_ball_elimination(
                self.profile.ball_target, style=style, ball_transform=transform
            )
        else:
            ball_count = snapshot.ball_count
            plan = self.action.plan_from_snapshot(
                snapshot,
                self.profile.ball_target,
                style=style,
                ball_transform=transform,
            )
        target = plan.target

        if target != 0 and (target > 0 or ball_count >= self.profile.ball_threshold):
            self.action.logger.info(
                "通用战斗: 消球目标 %d（球数 %d）", target, ball_count
            )
            self.action.ball_elimination_target(plan)
        else:
            self.action.continuous_attack(self._FARM_ATTACKS, self._FARM_INTERVAL_MS)
        self._farm_ticks += 1

    def do_perform(self) -> None:
        if self.combat.context.tasker.stopping:
            return

        if self.phase == "idle":
            self.action.lens_lock()
            self.action.continuous_attack(self._IDLE_ATTACKS, self._IDLE_INTERVAL_MS)
            self.phase = "farm"
            return

        if self.phase == "ult":
            self.action.use_skill_until_empty()
            self.phase = "idle"
            return

        if self.phase == "switch":
            if self.profile.qte_enabled:
                self.combat.request_role_switch(self)
            self.phase = "idle"
            return

        snapshot = self._snapshot()
        energy_ready = (
            snapshot.energy_ready
            if snapshot is not None
            else self.action.check_Skill_energy_bar()
        )
        if energy_ready:
            self.action.logger.info("通用战斗: 大招就绪")
            self.phase = "ult"
            return

        if self._low_hp_recover():
            return

        self._farm_ball()
