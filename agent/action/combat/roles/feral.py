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
from action.combat.core import rotation


class Feral(rotation.Rotation):
    def reset_state(self) -> None:
        super().reset_state()
        self._pursuits = 0
        self._need_pursuit = False
        self._released = False

    def step(self, frame: BattleSnapshot) -> None:
        # 轮切回来时可能已满，不要求先在本轮打出追击。
        charge = self._charge_state(self.combat.frame)
        if self.phase == "finisher":
            if self.skill_ready():
                self.finish()
                return
            # 超束没有消耗时可能未接敌。先用信号球突进，不能原地反复长按。
            self._need_pursuit = charge is not False
            self._pursuits = 0 if self._need_pursuit else 2
            self.phase = "farm"
            if not self._need_pursuit:
                self.action.attack_burst(2, 65)
                return

        if self.phase == "farm" and self._released and self.skill_ready():
            self.finish()
            return

        if self.phase in ("release", "farm") and not self._need_pursuit and charge:
            if self._discharge():
                self._released = True
                self._pursuits = 2
                self.phase = "finisher"
            return
        if self.phase == "release":
            self._pursuits = 1
            self.phase = "farm"

        if self.phase == "field":
            self.phase = "pursuit"
            # 开领域只需补一球，尽量把现成的三消留给下一次追击。
            triple = frame.to_plan().target
            for slot, color in enumerate(frame.ball_sequence, 1):
                if color and not (triple > 0 and triple <= slot < triple + 3):
                    self.ping(slot)
                    return

        if self.phase == "pursuit":
            self.action.attack_burst(4, 75)
            self._need_pursuit = False
            self._pursuits += 1
            self.phase = "release" if self._pursuits >= 2 else "farm"
            return

        if self._farm_ticks >= 8 and self.skill_ready():
            self.finish()
            return

        plan = frame.to_plan()
        slot = plan.target
        # 三消后才进追击。移球、空槽和普攻都留在攒球阶段。
        if slot > 0 and frame.ball_sequence[slot - 1] and slot + 2 <= frame.ball_count:
            if self.ping(slot):
                self.phase = "pursuit" if self._pursuits else "field"
            return

        self._farm_ticks += 1
        if slot < 0 and (self._need_pursuit or frame.ball_count >= 4) and self._farm_ticks % 2:
            self.action.ball_elimination_target(plan)
        else:
            self.action.attack_burst(3, 90)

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
