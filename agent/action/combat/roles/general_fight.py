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

    idle ──► farm（攒球 → 按色消球 ⇄ 穿插普攻 → 大招就绪进 ult）
              ├── 能量满 ──► ult（use_skill_until_empty）──► idle
              └── QTE 开启且允许切人 ──► switch（默认关闭，直接回 idle）

换人开关默认关闭，因此 farm 是这个工具最常用的运行形态；QTE 只作可选增益。
消球和普攻交替（``_FARM_ATTACK_EVERY``）：只点球不普攻的角色不会往前贴脸，
在遥距 Boss 的模式里就变成「站着不动、偶尔削几个球」。
"""

from __future__ import annotations

from action.combat.config.role_profile import RoleProfile
from action.combat.core.role import BaseRole


class GeneralFight(BaseRole):
    """泛用循环：攒球 → 通用球色识别消球（夹杂普攻）→ 能量满开大；切人默认关闭。"""

    # vision 已废弃（识别策略全局统一：HSV 优先、有模板兜底），
    # 泛用角色无 skill_template，HSV 主路径覆盖（评审 N1 修复）
    PROFILE = RoleProfile()
    _FARM_ATTACKS = 2
    _FARM_INTERVAL_MS = 250
    _IDLE_ATTACKS = 3
    _IDLE_INTERVAL_MS = 400
    # 消球穿插普攻：连点这么多拍球之后必插一拍普攻（0 = 不穿插）。
    # 通用作战里只有普攻会让角色往前贴脸，一直点球等于站着不动——历战映射实测
    # 95 秒里 157 次消球 / 16 次普攻，Boss 血条 45 秒没动过、角色原地被磨到残血。
    _FARM_ATTACK_EVERY = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = self.PROFILE
        self._farm_ticks = 0
        self._elim_streak = 0

    def reset_state(self) -> None:
        super().reset_state()
        self._farm_ticks = 0
        self._elim_streak = 0

    def _snapshot(self):
        """本 tick 的感知快照；专属角色尚未接入时返回 None 走旧路径。"""
        return getattr(self.combat, "snapshot", None)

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
            # 球数为 0（球栏空了，点下去也没有球可消）或者连着点了好几拍，这一拍
            # 改成普攻：贴脸、攒能量、把镜头拉回敌人。穿插比例见 _FARM_ATTACK_EVERY。
            if ball_count <= 0 or self._elim_streak >= self._FARM_ATTACK_EVERY:
                self._attack_tick()
            else:
                self.action.logger.info(
                    "通用战斗: 消球目标 %d（球数 %d）", target, ball_count
                )
                self.action.ball_elimination_target(plan)
                self._elim_streak += 1
        else:
            self._attack_tick()
        self._farm_ticks += 1

    def _attack_tick(self) -> None:
        """打一拍普攻，并把「连点了几拍球」清零（消球穿插普攻的复位点）。"""
        self.action.continuous_attack(self._FARM_ATTACKS, self._FARM_INTERVAL_MS)
        self._elim_streak = 0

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
        # 消球先于开大：这版角色的能量条开大后不消失，energy_ready 会长时间
        # 常驻；先判它就 return 的话 _farm_ball() 整场都轮不到（实测 25 tick
        # 里 0 次消球）。同一拍里先过球决策，再把大招排到下一拍——
        # 大招周期不变（仍是「arm 这一拍、开大下一拍」），只是这拍不再空转。
        self._farm_ball()
        if energy_ready:
            self.action.logger.info("通用战斗: 大招就绪")
            self.phase = "ult"
