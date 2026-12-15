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

"""按战斗帧推进的角色共用动作。球槽从最右侧开始编号，空槽不参与三消。"""

from __future__ import annotations

import time

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.rotation_vision import pc_layout
from action.combat.core.role import BaseRole


def triple_slot(frame: BattleSnapshot, colors=("red", "blue", "yellow")) -> int:
    balls = frame.ball_sequence
    for i, color in enumerate(balls[:6]):
        if color in colors and balls[i:i + 3] == (color,) * 3:
            return i + 1
    return 0


def single_slot(frame: BattleSnapshot, *, reserve_red: bool = False) -> int:
    """优先消孤立球，保留能连消的球组。"""
    balls = frame.ball_sequence
    first = 0
    for i, color in enumerate(balls):
        if not color or (reserve_red and color == "red"):
            continue
        first = first or i + 1
        if i and balls[i - 1] == color:
            continue
        if i + 1 == len(balls) or balls[i + 1] != color:
            return i + 1
    return first


def bridge_slot(frame: BattleSnapshot) -> int:
    """保住三颗目标球，按需要消掉的杂色组数选择最短路径。"""
    balls = frame.ball_sequence
    best = (3, 0)
    for start, color in enumerate(balls):
        if not color:
            continue
        count = groups = first = 0
        for i in range(start, len(balls)):
            if not balls[i]:
                break
            if balls[i] == color:
                count += 1
                if count == 3:
                    if groups:
                        best = min(best, (groups, first))
                    break
            elif balls[i] != balls[i - 1]:
                groups += 1
                first = first or i + 1
    return best[1]


class Rotation(BaseRole):
    """复用当帧快照。只在收尾大招消耗能量后请求切人。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reset_state()

    def reset_state(self) -> None:
        super().reset_state()
        self._ult_attempts = 0
        self._wait_hud_until = 0.0
        self._farm_ticks = 0

    def on_switch_failed(self) -> None:
        self.reset_state()

    def do_perform(self) -> None:
        if self.combat.context.tasker.stopping:
            return
        if self.phase == "idle":
            self.action.lens_lock()
            self.phase = "farm"
            return
        frame = self.combat.snapshot
        if frame is None:
            self.action.attack()
            return
        if self.phase == "confirm":
            # 动画特效会被通用能量识别误判为满能量，先等按键栏恢复。
            if time.monotonic() < self._wait_hud_until and not pc_layout(self.combat.frame):
                return
            if not frame.energy_ready:
                team = self.combat.team
                if team and not team.is_solo() and not self.combat.is_switch_disabled():
                    # 复用确认必杀结束的这一帧，由 CombatTask 选人和校验到位。
                    self.combat.request_role_switch(self)
                else:
                    self.reset_state()
            elif self._ult_attempts < 3:
                self.finish()
            else:
                # 能量条常亮时回到消球循环，不反复空按必杀。
                self.reset_state()
                self.action.attack()
            return
        self.step(frame)

    def step(self, frame: BattleSnapshot) -> None:
        raise NotImplementedError

    def ping(self, slot: int) -> bool:
        result = self.action.ball_elimination_target(slot)
        if not getattr(result, "success", result):
            self.action.attack()
            return False
        self._farm_ticks = 0
        return True

    def hold(self, node: str, duration_ms: int) -> bool:
        # 只覆盖本次动作，避免后续角色继承上一个角色的长按时长。
        result = self.combat.context.run_action(
            node,
            pipeline_override={node: {"action": {"param": {"duration": duration_ms}}}},
        )
        if not getattr(result, "success", result):
            self.reset_state()
            return False
        return True

    def hold_until(self, key: str, done, timeout: float) -> bool:
        """PC 按住按键时逐帧检查角色状态，停止任务或丢失界面也要松键。"""
        ctx = self.combat.context
        try:
            result = ctx.run_action(f"按下{key}")
            if not getattr(result, "success", result):
                self.reset_state()
                return False
            last_seen = time.monotonic()
            deadline = last_seen + timeout
            while not ctx.tasker.stopping and time.monotonic() < deadline:
                time.sleep(0.04)
                image = self.action.vision_frame(fresh=True)
                if image is None or ctx.tasker.stopping:
                    self.reset_state()
                    return False
                now = time.monotonic()
                if not pc_layout(image):
                    if now - last_seen > 0.55:
                        self.reset_state()
                        return False
                    continue
                last_seen = now
                if done(image, now):
                    break
            return not ctx.tasker.stopping
        finally:
            ctx.run_action(f"松开{key}")

    def finish(self) -> None:
        if self._ult_attempts == 0 and pc_layout(self.combat.frame):
            self._wait_hud_until = time.monotonic() + 7.0
        self.action.use_skill()
        self._ult_attempts += 1
        self.phase = "confirm"

    def farm(self, frame: BattleSnapshot, *, reserve_red: bool = False) -> None:
        """缺三消先普攻。球栏拥挤时打散杂色，不能把一次移球记成三消。"""
        self._farm_ticks += 1
        slot = single_slot(frame, reserve_red=reserve_red)
        count = max(frame.ball_count, sum(bool(c) for c in frame.ball_sequence))
        if slot and self._farm_ticks % 2 == 0 and count >= 6:
            self.action.ball_elimination_target(slot)
        else:
            self.action.attack_burst(3, 90)
