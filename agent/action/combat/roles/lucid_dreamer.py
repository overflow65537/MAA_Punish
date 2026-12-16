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

"""万事·明晰梦。蓝黄三消积累校准值，长闪进冷寂，PC 端按住普攻跨越换弹。"""

import time

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.roles import _rotation


class LucidDreamer(_rotation.Rotation):
    def reset_state(self) -> None:
        super().reset_state()
        self._triples = 0
        self._volleys = 0
        self._reload_misses = 0
        self._retry_calibration = False
        self._calibration_until = 0.0

    def step(self, frame: BattleSnapshot) -> None:
        if frame.energy_ready and self._max_stacks(self.combat.frame):
            self.finish()
            return
        if self.phase in ("farm", "check_calibration") and self._in_calibration(self.combat.frame):
            self._sustained_volley()
            return
        if self.phase == "check_calibration":
            # 松开闪避后图标会延迟切换。未确认前不射击，也不计入换弹轮次。
            if time.monotonic() < self._calibration_until:
                return
            if self._retry_calibration or not self.hud_visible(self.combat.frame):
                if frame.energy_ready:
                    self.finish()
                else:
                    self.reset_state()
                return
            self._retry_calibration = True
            self._enter_calibration()
            return
        if self.phase == "farm":
            # 右侧红球留给换弹。一次三消得 80 点，两次到 160 点。
            slot = _rotation.triple_slot(frame, ("blue", "yellow"))
            charged = self._calibrated(self.combat.frame)
            if slot and self._triples < 2 and not charged:
                if self.ping(slot):
                    self._triples += 1
                return
            if not self._triples and not charged:
                if frame.energy_ready and self._farm_ticks >= 8:
                    self.finish()
                else:
                    self.farm(frame, reserve_red=True)
                return
            # 80→160 每秒 40 点，160→200 每秒 80 点，留出起手时间。
            self._enter_calibration()
        elif self.phase == "volley":
            # 触屏沿用分段长按，避免普攻和消球抢占同一触点。
            if not self.hold("长按攻击", (1400, 1300, 1050)[self._volleys]):
                return
            self._volleys += 1
            self.phase = "finisher" if self._volleys == 3 else "reload"
        elif self.phase in ("reload", "reload_again"):
            if frame.ball_sequence and frame.ball_sequence[0] == "red":
                if self.ping(1):
                    self._reload_misses = 0
                    # 第二次换弹需要连点两次红球。
                    if self._volleys == 2 and self.phase == "reload":
                        self.phase = "reload_again"
                    else:
                        self.phase = "volley"
                    return
            self._reload_misses += 1
            self.action.attack()
            if self._reload_misses >= 3:
                self.phase = "finisher"
        elif self.phase == "finisher":
            if frame.energy_ready:
                self.finish()
            else:
                self.action.attack()
                self.reset_state()

    def _calibrated(self, image) -> bool:
        return self.hit("明晰梦_校准就绪", image)

    def _in_calibration(self, image) -> bool:
        return (
            self.hud_visible(image) and self.hit("战斗_球键1", image)
            and self.hit("明晰梦_校准图标", image) and not self.hit("明晰梦_图标过亮", image)
        )

    def _max_stacks(self, image) -> bool:
        return (
            self.hud_visible(image) and self.hit("明晰梦_三十层", image)
            and not self.hit("明晰梦_零字中间有光", image)
        )

    def _enter_calibration(self) -> None:
        short_charge = self._calibrated(self.combat.frame) or self._triples == 2
        if not self.hold("长按闪避", 680 if short_charge else 2650):
            return
        self.phase = "check_calibration" if self.uses_keys() else "volley"
        self._calibration_until = time.monotonic() + 0.35

    def _sustained_volley(self) -> None:
        """PC 校准模式下持续按住普攻，只在空仓时点红球，换弹期间不松开。"""
        last_seen = time.monotonic()
        empty_frames = reloads = 0
        retry_at = 0.0

        def check(image, now):
            nonlocal last_seen, empty_frames, reloads, retry_at
            if self._max_stacks(image):
                return True
            if not self._in_calibration(image):
                empty_frames = 0
                return now - last_seen > 0.55
            last_seen = now
            # 射击时弹仓会短暂偏移，连续两帧空仓才能换弹。
            if not self.hit("明晰梦_主弹仓有弹", image):
                empty_frames += 1
                if empty_frames >= 2 and reloads < 2 and now >= retry_at:
                    self.action.ball_elimination_target(1, auto_dodge=False)
                    reloads += 1
                    retry_at = now + 0.35
            else:
                empty_frames = reloads = 0
            return False

        if self.hold_until("攻击", check, 7.0):
            self.phase = "finisher"
