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

"""阿德莱德·破渊。执炬者形态用蓝球开超算，点按接长按消耗回响。"""

import time

from action.combat.actions import rotation_vision as hud
from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.roles import _rotation


# 蓝球切换模式时会吞掉过早的点按，回响动画也晚于点按生效。
_MODE_CHANGE_S = 1.05
_ECHO_WAIT_S = 0.65


class Adelaide(_rotation.Rotation):
    """执炬单大：蓝球开超算，点按攒回响、长按耗尽，必杀后切人。"""

    read_pc_snapshot = hud.read_snapshot

    def reset_state(self) -> None:
        super().reset_state()
        self._wait_until = 0.0
        self._pc_hud_seen = False

    def step(self, frame: BattleSnapshot) -> None:
        if frame.energy_ready:
            self.finish()
            return

        self._pc_hud_seen |= hud.pc_layout(self.combat.frame)
        state = hud.torch_state(self.combat.frame)
        if self.phase != "recover" and state and state[0] == 3:
            self._charge()
            return
        if time.monotonic() < self._wait_until:
            return

        if self.phase == "farm":
            if self.ping(2):
                self.phase = "tap"
                self._wait_until = time.monotonic() + _MODE_CHANGE_S
            return

        if self.phase == "charge":
            # 触屏没有 PC 键帽，按原有长按节点执行。
            if not self._pc_hud_seen:
                self._charge()
                return
            if not state:
                self.reset_state()
                return

        self.phase = "tap"
        if state and state[1] < 3 and self._farm_ticks < 8:
            self.farm(frame)
            return
        if self.ping(3):
            self.phase = "charge"
            self._wait_until = time.monotonic() + _ECHO_WAIT_S

    def _charge(self) -> None:
        if hud.pc_layout(self.combat.frame):
            empty_frames = 0

            def spent(image, _now):
                nonlocal empty_frames
                state = hud.torch_state(image)
                empty_frames = empty_frames + 1 if state and state[0] == 0 else 0
                return empty_frames >= 2

            released = self.hold_until("3号球", spent, 3.5)
        else:
            released = self.hold("长按3号球", 2950)
        if released:
            self.phase = "recover"
            self._wait_until = time.monotonic() + 0.12
