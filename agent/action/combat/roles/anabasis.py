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
from action.combat.roles import _rotation


# 蓝球切换模式时会吞掉过早的点按，回响动画也晚于点按生效。
_MODE_CHANGE_S = 1.05
_ECHO_WAIT_S = 0.65


class Anabasis(_rotation.Rotation):
    """执炬单大：蓝球开超算，点按攒回响、长按耗尽，必杀后切人。"""

    def reset_state(self) -> None:
        super().reset_state()
        self._wait_until = 0.0

    def step(self, frame: BattleSnapshot) -> None:
        if frame.energy_ready:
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

        if self.phase == "charge":
            if not self.uses_keys() and not state:
                self._charge()
                return
            if state is None:
                self.reset_state()
                return

        self.phase = "tap"
        if (
            self.uses_keys() and state is not None and self._farm_ticks < 8
            and not self.hit("破渊_三颗白球", self.combat.frame)
        ):
            self.farm(frame)
            return
        if self.ping(3):
            self.phase = "charge"
            self._wait_until = time.monotonic() + _ECHO_WAIT_S

    def _echoes(self, image):
        if self.uses_keys() and not self.hit("破渊_三号键帽", image):
            return None
        for i in range(1, 4):
            if not self.hit(f"破渊_回响{i}", image):
                return i - 1
        return 3

    def _charge(self) -> None:
        empty_frames = 0
        seen = self.uses_keys() or self.hit("破渊_回响1", self.combat.frame)

        def spent(image, _now):
            nonlocal empty_frames, seen
            echoes = self._echoes(image)
            # 触屏回响可能晚于点按出现，尚未亮起时不能将空槽判为蓄力结束。
            if echoes:
                seen = True
            empty_frames = empty_frames + 1 if seen and echoes == 0 else 0
            return empty_frames >= 2

        if self.hold_until("3号球", spent, 3.5 if self.uses_keys() else 2.95):
            self.phase = "recover"
            self._wait_until = time.monotonic() + 0.12
