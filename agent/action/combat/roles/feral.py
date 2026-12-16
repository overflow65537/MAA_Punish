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

"""21号·森息。三消接追击积攒超束，满槽时直接长按普攻。"""

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.roles import _rotation


class Feral(_rotation.Rotation):
    def reset_state(self) -> None:
        super().reset_state()
        self._pursuits = 0
        self._need_pursuit = False
        self._released = False

    def step(self, frame: BattleSnapshot) -> None:
        # 轮切回来时可能已满，不要求先在本轮打出追击。
        charge = self._charge_state(self.combat.frame)
        if self.phase == "finisher":
            if frame.energy_ready:
                self.finish()
                return
            # 超束没有消耗时可能未接敌。先用信号球突进，不能原地反复长按。
            self._need_pursuit = charge is not False
            self._pursuits = 0 if self._need_pursuit else 2
            self.phase = "farm"
            if not self._need_pursuit:
                self.action.attack_burst(2, 65)
                return

        if self.phase == "farm" and frame.energy_ready and self._released:
            self.finish()
            return

        fallback = self.phase == "release" and not self.uses_keys() and charge is None
        if self.phase in ("release", "farm") and not self._need_pursuit and (charge or fallback):
            if fallback:
                released = self.hold("长按攻击", 2750 if self._pursuits else 2200)
            else:
                released = self._discharge()
            if released:
                self._released = True
                self._pursuits = 2
                self.phase = "finisher"
            return
        if self.phase == "release":
            self._pursuits = 1
            self.phase = "farm"

        if self.phase == "field":
            slot = _rotation.single_slot(frame)
            self.phase = "pursuit"
            if slot:
                self.ping(slot)
                return

        if self.phase == "pursuit":
            self.action.attack_burst(4, 75)
            self._need_pursuit = False
            self._pursuits += 1
            self.phase = "release" if self._pursuits >= 2 else "farm"
            return

        slot = _rotation.triple_slot(frame)
        if frame.energy_ready and self._farm_ticks >= 8:
            self.finish()
        elif slot:
            if self.ping(slot):
                self.phase = "pursuit" if self._pursuits else "field"
        elif (bridge := _rotation.bridge_slot(frame)):
            self.ping(bridge)
        elif self._need_pursuit and not self._farm_ticks and (single := _rotation.single_slot(frame)):
            # 球不够三消时，用单球位移接敌，再用普攻补球。
            self.ping(single)
            self._farm_ticks += 1
        else:
            self.farm(frame)

    def _charge_state(self, image):
        if self.hit("森息_超束光效", image) or not self.hit("森息_超束过半", image):
            return None
        return self.hit("森息_超束满", image)

    def _discharge(self) -> bool:
        drained_at = None

        def check(image, now):
            nonlocal drained_at
            if self.hit("森息_超束剩余", image):
                drained_at = None
                return False
            # 让耗尽超束后自动触发的残痕收割打出，再接必杀。
            if drained_at is None:
                drained_at = now
            return now - drained_at >= 0.35

        return self.hold_until("攻击", check, 5.5)
