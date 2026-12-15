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

"""渡边·尘铭。巡弋时开一段大，强袭时红球三消、普攻转化、消炽能球，最后开二段大。"""

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.roles import _rotation


class Epitaph(_rotation.Rotation):
    def reset_state(self) -> None:
        super().reset_state()
        self._rounds = 0
        self._opening_ticks = 0

    def step(self, frame: BattleSnapshot) -> None:
        balls = frame.ball_sequence
        # 巡弋只出蓝黄球，强袭只出红球和炽能球。空帧不能证明已变身。
        cruising = "blue" in balls or "yellow" in balls
        assault = "red" in balls and not cruising
        if cruising:
            self._rounds = 0
            self.phase = "farm"
        if self.phase == "farm":
            if assault:
                self._farm_ticks = 0
                self.phase = "reload"
            elif not self._opening_ticks and (frame.energy_ready or frame.energy_value >= 15):
                # 一段大只点一次。未看到强袭球色之前不进入二段。
                self.action.use_skill()
                self._opening_ticks = 2
                return
            else:
                self._opening_ticks = max(0, self._opening_ticks - 1)
                slot = _rotation.triple_slot(frame, ("blue", "yellow"))
                if slot:
                    self.ping(slot)
                else:
                    self.farm(frame)
                return

        if self.phase == "convert":
            self.action.attack()
            self.phase = "burn"
        elif self.phase == "burn":
            if balls and balls[0] == "red":
                if self.ping(1):
                    self._rounds += 1
            else:
                self.action.attack()
            self.phase = "reload"
        elif frame.energy_ready and (self._rounds >= 3 or self._farm_ticks >= 8):
            self.finish()
        else:
            slot = _rotation.triple_slot(frame, ("red",))
            if slot:
                if self.ping(slot):
                    self.phase = "convert"
            else:
                self.farm(frame)
