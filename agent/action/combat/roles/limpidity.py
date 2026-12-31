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

"""霁梦战斗程序。

常态三消接普攻，攒满飞刃长闪，必杀就绪后进入潜梦。
潜梦普攻接消球 2，看到四颗白球后连点 1 号球直到清空，再长按 1 号球。
潜梦中左上能量条被权杖条替代，二段大以按钮连续两帧亮起为准。
"""

from __future__ import annotations

import time

from action.combat.actions.limpidity_vision import (
    FORM_P1,
    FORM_P2,
    detect_form,
)
from action.combat.actions.signal_ball_strategy import find_elimination_target
from action.combat.core.role import BaseRole

_CORE_BAR_NODE = "检查核心条_霁梦"
_WHITE_NODE = "检查核心球_霁梦"
_P2_ATTACK_NODE = "检查普攻2_霁梦"
_FEATHER_PER_TRIPLE = 2
_FEATHER_MAX = 4
_LONG_DODGE_MS = 1800
_DODGE_PROBE_PERIOD = 3
_DODGE_ENERGY_JUMP = 30
_ULT1_ENERGY = 80
_ULT1_SETTLE_SEC = 4.0
_ULT2_SETTLE_SEC = 8.0

_WHITE_FULL = 4
_MIRROR_TAPS_PER_TICK = 4
_HOLD_BALL_MS = 3000

_CONTINUOUS_ATTACK_COUNT = 6
_CONTINUOUS_ATTACK_INTERVAL_MS = 80
_EMPTY_BALL_WARN = 3


class Limpidity(BaseRole):
    """霁梦：按阶段读取球色、核心条和必杀按钮，消球后接普攻。"""

    needs_snapshot = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reset_state()

    def reset_state(self) -> None:
        super().reset_state()
        self._p1_triples = 0
        self._p1_dodge_count = 0
        self._probe_ticks = 0
        self._empty_ball_ticks = 0
        self._settle_deadline = 0.0
        self._check_ult_input = False
        self._ult2_count = 0
        self._recycle_count = 0

    def do_perform(self) -> None:
        if self.combat.context.tasker.stopping:
            return

        if self.phase == "p1_dodge":
            self._phase_p1_dodge()
        elif self.phase in ("p1_settle", "p2_settle"):
            self._phase_settle()
        elif self.phase in ("p2_white", "p2_mirror"):
            self._phase_p2_balls()
        elif self.phase == "p2_energy":
            self._phase_p2_energy()
        else:
            self.phase = "idle"
            self._phase_idle()

    def _eliminate_and_attack(self, target: int) -> bool:
        """锁定时已检查闪避，消球和补普攻之间不再截屏。"""
        if self.combat.context.tasker.stopping:
            return False
        if not self.action.ball_elimination_target(target, auto_dodge=False):
            return False
        if self.combat.context.tasker.stopping:
            return False
        self.action.context.run_action("攻击")
        return True

    # ---------- P1 ----------

    def _read_form(self) -> tuple[str | None, tuple[str | None, ...]]:
        # 潜梦的白球独立于普通球栏，普通球为 0/16 时仍可通过普攻图标认出潜梦。
        if self.action.check_status(_P2_ATTACK_NODE):
            return FORM_P2, ()
        balls = self.action.signal_ball_sequence()
        return detect_form(balls), balls

    def _phase_idle(self) -> None:
        form, balls = self._read_form()
        if form == FORM_P2:
            self._enter_p2()
            return

        # 天闪后能量可能晚一拍到账。够 80 时优先补大，不再攒一轮飞刃。
        need_energy = (
            self._p1_dodge_count > 0 or self._probe_ticks + 1 >= _DODGE_PROBE_PERIOD
        )
        energy = self.action.read_energy_value() if need_energy else 0
        if self._p1_dodge_count and energy >= _ULT1_ENERGY and self._try_cast_ult1():
            return

        self.action.lens_lock()
        target = find_elimination_target(list(balls)) if any(balls) else 0
        if target:
            self._empty_ball_ticks = 0
            if not self._eliminate_and_attack(target):
                return
            if target > 0 and balls[target - 1] in ("red", "yellow"):
                self._p1_triples += 1
                if self._p1_triples * _FEATHER_PER_TRIPLE >= _FEATHER_MAX:
                    self.phase = "p1_dodge"
                    return
        else:
            self._empty_ball_ticks += 1
            if self._empty_ball_ticks == _EMPTY_BALL_WARN:
                self.action.logger.warning(
                    "霁梦: 连续 %d 次无球可消", self._empty_ball_ticks
                )
            if not self.action.attack_burst(
                _CONTINUOUS_ATTACK_COUNT, _CONTINUOUS_ATTACK_INTERVAL_MS
            ):
                return

        if self.action.check_status(_CORE_BAR_NODE):
            self.phase = "p1_dodge"
            return
        self._probe_ticks += 1
        if self._probe_ticks >= _DODGE_PROBE_PERIOD:
            self._phase_p1_dodge(probe_energy=energy)

    def _phase_p1_dodge(self, *, probe_energy: int | None = None) -> None:
        """天闪和试探都在松手后立即看新帧，试探成功也只长按一次。"""
        self._probe_ticks = 0
        if self.combat.context.tasker.stopping:
            return
        result = self.action.long_press_dodge(_LONG_DODGE_MS)
        if self.combat.context.tasker.stopping or not result or not result.success:
            return

        self.phase = "idle"
        cast = self._try_cast_ult1(fresh=True)
        if (
            not cast
            and probe_energy is not None
            and self.action.read_energy_value() - probe_energy < _DODGE_ENERGY_JUMP
        ):
            return
        self._p1_triples = 0
        self._p1_dodge_count += 1
        self.action.logger.info(
            "霁梦: 直面天闪（本轮第 %d 次长按）", self._p1_dodge_count
        )

    def _try_cast_ult1(self, *, fresh: bool = False) -> bool:
        if not self.action.is_ultimate_ready(fresh=fresh):
            return False
        if self.combat.context.tasker.stopping:
            return False
        self._cast_and_wait("p1_settle", _ULT1_SETTLE_SEC)
        return True

    def _cast_and_wait(self, phase: str, timeout: float) -> None:
        self.action.use_skill()
        self._settle_deadline = time.monotonic() + timeout
        self._check_ult_input = True
        self.phase = phase

    def _phase_settle(self) -> None:
        """只在放招后首个战斗帧仍是原形态且按钮仍亮时补按一次。"""
        form, _ = self._read_form()
        first = self.phase == "p1_settle"
        if first and form == FORM_P2:
            self._enter_p2()
        elif not first and form == FORM_P1:
            self.action.logger.info("霁梦: 形态已回常态")
            self.phase = "idle"
        elif time.monotonic() >= self._settle_deadline:
            self.action.logger.warning("霁梦: %s 等待形态变化超时", self.phase)
            self.phase = "idle"
        elif self._check_ult_input:
            # 球栏消失通常表示演出已开始，不能再补按或按常态消球。
            self._check_ult_input = False
            if (
                form is not None
                and self.action.is_ultimate_ready()
                and not self.combat.context.tasker.stopping
            ):
                self.action.use_skill()

    # ---------- P2 ----------

    def _enter_p2(self) -> None:
        self.action.logger.info("霁梦: 进入潜梦")
        self._p1_dodge_count = 0
        self._p1_triples = 0
        self._probe_ticks = 0
        self.phase = "p2_white"
        self._phase_p2_balls()

    def _attack_then_ball2(self) -> None:
        """每轮普攻一次接消球 2，复用普攻的闪避检查。"""
        if self.combat.context.tasker.stopping:
            return
        result = self.action.attack()
        if result and result.success and not self.combat.context.tasker.stopping:
            self.action.ball_elimination_target(2, auto_dodge=False)

    def _phase_p2_balls(self) -> None:
        white = self.action.count_template_matches(_WHITE_NODE)
        if white is None:
            return
        if self.phase == "p2_white":
            if white < _WHITE_FULL:
                if white == 0 and self.action.check_status("检查普攻1_霁梦"):
                    self.phase = "idle"
                    return
                self._attack_then_ball2()
                return
            self.action.logger.info("霁梦: 白球已满，连点 1 号球")
            self.phase = "p2_mirror"

        # 每次消球会使缓存帧失效。分批交还战斗主循环检查退战，跨轮仍连点至清空。
        for _ in range(_MIRROR_TAPS_PER_TICK):
            if not white or self.combat.context.tasker.stopping:
                break
            if not self.action.ball_elimination_target(1, auto_dodge=False):
                return
            if self.combat.context.tasker.stopping:
                return
            white = self.action.count_template_matches(_WHITE_NODE)
        if white != 0 or self.combat.context.tasker.stopping:
            return

        # HUD 暂时消失时也会得到零个匹配，先用同帧确认仍在潜梦。
        form, _ = self._read_form()
        if form == FORM_P1:
            self.phase = "idle"
        elif form == FORM_P2:
            self._hold_ball_and_finish()

    def _hold_ball_and_finish(self) -> None:
        if self.combat.context.tasker.stopping:
            return
        self.action.logger.info("霁梦: 白球已清空，长按 1 号球")
        result = self.action.context.run_action(
            "长按1号球",
            pipeline_override={
                "长按1号球": {"action": {"param": {"duration": _HOLD_BALL_MS}}}
            },
        )
        if self.combat.context.tasker.stopping or not result or not result.success:
            return

        # 只有四白耗尽并成功长按后才进入收尾，等能量期间不重复长按。
        self.phase = "p2_energy"
        if not self._try_cast_ult2():
            self._recycle_count += 1
            self.action.logger.info("霁梦: 等待二段大就绪")

    def _ult2_ready(self, *, fresh: bool = True) -> bool:
        """潜梦中能量条失效。命中必杀按钮后，隔 150 毫秒复核。"""
        if not self.action.is_ultimate_ready(fresh=fresh):
            return False
        time.sleep(0.15)
        if self.combat.context.tasker.stopping:
            return False
        return bool(self.action.is_ultimate_ready(fresh=True))

    def _try_cast_ult2(self, *, fresh: bool = True) -> bool:
        if self.phase != "p2_energy":
            return False
        if not self._ult2_ready(fresh=fresh) or self.combat.context.tasker.stopping:
            return False
        self._cast_and_wait("p2_settle", _ULT2_SETTLE_SEC)
        self._ult2_count += 1
        self.action.logger.info(
            "霁梦: 映天地渡你新生（遥测: 二段大%d 资源回退%d）",
            self._ult2_count,
            self._recycle_count,
        )
        return True

    def _phase_p2_energy(self) -> None:
        """长按后优先收尾，未就绪才补普攻和消球 2。"""
        form, _ = self._read_form()
        if form == FORM_P1:
            self.phase = "idle"
            return
        if not self._try_cast_ult2(fresh=False):
            self._attack_then_ball2()
