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

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core import rotation


# 蓝球切换模式时会吞掉过早的点按，回响动画也晚于点按生效。
_MODE_CHANGE_S = 1.05
_ECHO_WAIT_S = 0.65


class Anabasis(rotation.Rotation):
    """执炬单大：蓝球开超算，点按攒回响、长按耗尽，必杀后切人。"""

    def reset_state(self) -> None:
        super().reset_state()
        self._wait_until = 0.0

    def step(self, frame: BattleSnapshot) -> None:
        if self.skill_ready():
            self.finish()
            return

        state = self._echoes(self.combat.frame)
        if self.phase != "recover" and state == 3:
            self._charge()
            return
        if time.monotonic() < self._wait_until:
            return

        if self.phase == "farm":
            if self.ping(2):
                self.phase = "tap"
                self._wait_until = time.monotonic() + _MODE_CHANGE_S
            return

        self.phase = "tap"
        if self._farm_ticks < 8 and not self.hit("破渊_三颗白球", self.combat.frame):
            self._farm_ticks += 1
            self.action.attack_burst(3, 90)
            return
        if self.ping(3):
            self.phase = "charge"
            self._wait_until = time.monotonic() + _ECHO_WAIT_S

    def _echoes(self, image):
        for i in range(1, 4):
            if not self.hit(f"破渊_回响{i}", image):
                return i - 1
        return 3

    def _charge(self) -> None:
        empty_frames = 0

        def spent(image, _now):
            nonlocal empty_frames
            empty_frames = 0 if self._echoes(image) else empty_frames + 1
            return empty_frames >= 2

        if self.hold_until("3号球", spent, 3.5):
            self.phase = "recover"
            self._wait_until = time.monotonic() + 0.12
