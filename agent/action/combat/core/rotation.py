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

"""共用轮切流程。角色负责本轮手法，选人、冷却和到位确认交给 CombatTask。"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core.role import BaseRole


class Rotation(BaseRole):
    """共用开场锁定、长按期间的状态检查和必杀收尾。"""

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

    def hit(self, node: str, image: Any) -> bool:
        return image is not None and bool(self.action.check_status(node, image=image))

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
            team = self.combat.team
            will_switch = (
                team is not None and not team.is_solo() and not self.combat.is_switch_disabled()
            )
            if time.monotonic() < self._wait_hud_until:
                # 演出可能保留暂停键。继续站场时等闪避键恢复，切人仍按原时机尝试。
                if not will_switch and self.combat.dodge_button_missing:
                    return
                if not self.hit("轮切_操作栏可见", self.combat.frame):
                    return
            if not self.skill_ready():
                if will_switch:
                    self.switch_next()
                else:
                    self.reset_state()
            elif self._ult_attempts < 3:
                self.finish()
            else:
                self.reset_state()
                self.action.attack()
            return
        self.step(frame)

    def step(self, frame: BattleSnapshot) -> None:
        raise NotImplementedError

    def skill_ready(self) -> bool:
        return self.hit("轮切_必杀就绪", self.combat.frame)

    def finish(self) -> None:
        if not self._ult_attempts:
            self._wait_hud_until = time.monotonic() + 7.0
        self.action.use_skill()
        self._ult_attempts += 1
        self.phase = "confirm"

    def ping(self, slot: int) -> bool:
        if not self.action.ball_elimination_target(slot):
            self.action.attack()
            return False
        self._farm_ticks = 0
        return True

    def hold_until(
        self, key: str, done: Callable[[Any, float], bool], timeout: float
    ) -> bool:
        """持续按住动作，结束、停止或丢失画面时都松开。"""
        ctx = self.combat.context
        try:
            result = ctx.run_action(f"按下{key}")
            if result is None or not result.success:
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
                if not self.hit("轮切_操作栏可见", image):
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
