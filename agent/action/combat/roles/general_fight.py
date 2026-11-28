# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""通用战斗程序

状态机::

    idle ──► farm（5 连普攻 + 5 连消球2，直至大招条满）──► ult（技能 + 5 连普攻 + 5 连消球2）──► switch
              ├── 信号球 > 7 ──► clear（5 消球 + 1 攻击，≤10s 或球数归零）──► farm
              └── 长时间未出大 ──► switch
"""

from __future__ import annotations

import time

from action.combat.core.role import BaseRole

_FARM_MAX = 100
_BALL_SLOT = 2
_ATTACK_BURST = 5
_BALL_BURST = 5
# 连打间隔（毫秒）：0 太快（实测输入易被吞），先用 25ms
_BURST_INTERVAL_MS = 25
_ULT_POLL_INTERVAL = 0.05
# 强制消球：信号球 > 7 触发；5 次消球 + 1 次攻击为一轮，最长 10s，球数归零提前结束
_CLEAR_BALL_THRESHOLD = 7
_CLEAR_TIMEOUT_S = 10.0
_CLEAR_BALL_BURST = 5


class GeneralFight(BaseRole):
    """通用兜底：盲按 2 号球攒大（球>7 时强制消球）→ 大招连段 → 切人。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._farm_ticks = 0
        self._clear_deadline = 0.0

    def reset_state(self) -> None:
        super().reset_state()
        self._farm_ticks = 0
        self._clear_deadline = 0.0

    def _burst(self) -> None:
        """一轮：连续 5 次普攻 → 连续 5 次消球，每下间隔 25ms（每段开头各做一次自动闪避判定）。"""
        self.action.attack_burst(_ATTACK_BURST, _BURST_INTERVAL_MS)
        self.action.ball_elimination_burst(_BALL_SLOT, _BALL_BURST, _BURST_INTERVAL_MS)

    def _maybe_enter_clear(self) -> bool:
        """信号球 > 7 时进入强制消球阶段；返回 True 表示本 tick 已切换阶段。"""
        ball_count = self.action.count_signal_balls()
        if ball_count <= _CLEAR_BALL_THRESHOLD:
            return False
        self._clear_deadline = time.monotonic() + _CLEAR_TIMEOUT_S
        self.action.logger.info(
            "通用战斗: 信号球 %d > %d，强制消球（5 消球 + 1 攻击，≤%.0fs）",
            ball_count,
            _CLEAR_BALL_THRESHOLD,
            _CLEAR_TIMEOUT_S,
        )
        self.phase = "clear"
        return True

    def do_perform(self) -> None:
        if self.combat.context.tasker.stopping:
            return

        if self.phase == "idle":
            self._phase_idle()
        elif self.phase == "farm":
            self._phase_farm()
        elif self.phase == "clear":
            self._phase_clear()
        elif self.phase == "ult":
            self._phase_ult()
        else:
            self.phase = "idle"
            self._phase_idle()

    def _phase_idle(self) -> None:
        self.action.logger.info("通用战斗: 开始")
        self.action.lens_lock()
        self._burst()
        self._farm_ticks = 0
        self.phase = "farm"

    def _phase_farm(self) -> None:
        if self.action.check_Skill_energy_bar():
            self.action.logger.info("通用战斗: 大招就绪")
            self.phase = "ult"
            return

        if self._farm_ticks >= _FARM_MAX:
            self.action.logger.info("通用战斗: 未攒出大招，直接切人")
            self.phase = "switch"
            return

        if self._maybe_enter_clear():
            return

        self._burst()
        self._farm_ticks += 1

    def _phase_clear(self) -> None:
        """强制消球：5 次消球 + 1 次攻击循环，直至 10s 超时或球数归零。"""
        ball_count = self.action.count_signal_balls()
        expired = time.monotonic() >= self._clear_deadline
        if ball_count <= 0 or expired:
            if expired and ball_count > 0:
                self.action.logger.warning(
                    "通用战斗: 强制消球超时 %.0fs，剩余球数 %d",
                    _CLEAR_TIMEOUT_S,
                    ball_count,
                )
            else:
                self.action.logger.info("通用战斗: 强制消球结束，球数 %d", ball_count)
            self.phase = "farm"
            return

        self.action.logger.debug("通用战斗: 强制消球 球数=%d", ball_count)
        self.action.ball_elimination_burst(
            _BALL_SLOT, _CLEAR_BALL_BURST, _BURST_INTERVAL_MS
        )
        self.action.attack()

    def _phase_ult(self) -> None:
        timeout = self.action.SKILL_BURST_TIMEOUT
        deadline = time.monotonic() + timeout
        presses = 0
        self.action.logger.info("通用战斗: 大招循环（技能 + 5 连普攻 + 5 连消球）")

        while time.monotonic() < deadline:
            if self.combat.context.tasker.stopping:
                self.action.logger.info("通用战斗: 大招中止 presses=%d", presses)
                break
            self.action.use_skill()
            presses += 1
            if not self.action.check_Skill_energy_bar(fresh=True):
                self.action.logger.info("通用战斗: 大招结束 presses=%d", presses)
                break
            self._burst()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(_ULT_POLL_INTERVAL, remaining))
        else:
            self.action.logger.warning(
                "通用战斗: 大招超时 %.0fs presses=%d", timeout, presses
            )

        self.phase = "switch"

