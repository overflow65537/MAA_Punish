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

"""万事·明晰梦。蓝黄三消积累校准值，长闪进冷寂，换弹期间持续按住普攻。"""

import time

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core import rotation


class LucidDreamer(rotation.Rotation):
    def reset_state(self) -> None:
        super().reset_state()
        self._triples = 0
        self._retry_calibration = False
        self._calibration_until = 0.0

    def step(self, frame: BattleSnapshot) -> None:
        if self._max_stacks(self.combat.frame) and self.skill_ready():
            self.finish()
            return
        if self.phase in ("farm", "check_calibration") and self._in_calibration(self.combat.frame):
            self._sustained_volley()
            return
        if self.phase == "check_calibration":
            # 松开闪避后图标会延迟切换。未确认前不射击，也不计入换弹轮次。
            if time.monotonic() < self._calibration_until:
                return
            if self._retry_calibration or not self.hit("轮切_操作栏可见", self.combat.frame):
                if self.skill_ready():
                    self.finish()
                else:
                    self.reset_state()
                return
            self._retry_calibration = True
            self._enter_calibration()
            return
        if self.phase == "farm":
            # 右侧红球留给换弹。一次三消得 80 点，两次到 160 点。
            charged = self._calibrated(self.combat.frame)
            if not charged and self._triples < 2:
                for color in ("blue", "yellow"):
                    plan = frame.to_plan(color, style="target_first")
                    if 0 < plan.target <= frame.ball_count - 2:
                        if self.ping(plan.target):
                            self._triples += 1
                        return
            if not self._triples and not charged:
                if self._farm_ticks >= 8 and self.skill_ready():
                    self.finish()
                    return
                self._farm_ticks += 1
                plan = frame.to_plan()
                if (
                    plan.target < 0
                    and frame.ball_count >= 6
                    and self._farm_ticks % 2 == 0
                    and frame.ball_sequence[abs(plan.target) - 1] in ("blue", "yellow")
                ):
                    self.action.ball_elimination_target(plan)
                else:
                    self.action.attack_burst(3, 90)
                return
            # 80→160 每秒 40 点，160→200 每秒 80 点，留出起手时间。
            self._enter_calibration()
        elif self.phase == "finisher":
            if self.skill_ready():
                self.finish()
            else:
                self.action.attack()
                self.reset_state()

    def _calibrated(self, image) -> bool:
        return self.hit("明晰梦_校准就绪", image)

    def _in_calibration(self, image) -> bool:
        return (
            self.hit("轮切_操作栏可见", image)
            and self.hit("明晰梦_校准图标", image) and not self.hit("明晰梦_图标过亮", image)
        )

    def _max_stacks(self, image) -> bool:
        return (
            self.hit("明晰梦_三十层", image)
            and not self.hit("明晰梦_零字中间有光", image)
        )

    def _enter_calibration(self) -> None:
        short_charge = self._calibrated(self.combat.frame) or self._triples == 2
        # 只覆盖这次长闪时长，避免后续角色沿用。
        duration = 680 if short_charge else 2650
        result = self.combat.context.run_action(
            "长按闪避",
            pipeline_override={"长按闪避": {"action": {"param": {"duration": duration}}}},
        )
        if not getattr(result, "success", result):
            self.reset_state()
            return
        self.phase = "check_calibration"
        self._calibration_until = time.monotonic() + 0.35

    def _sustained_volley(self) -> None:
        """校准模式下持续按住普攻，只在空仓时点红球，换弹期间不松开。"""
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

        if self.hold_until("持续射击", check, 7.0):
            self.phase = "finisher"
