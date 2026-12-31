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

"""逆冕战斗程序"""

from __future__ import annotations

import time

from action.combat.core.role import BaseRole

_SPECIAL_BALL_NODE = "检查逆冕特殊球"
_SPECIAL_ATK_TIMEOUT = 5.0
_SKILL_CHARGE_TIMEOUT = 10.0
_SKILL_MISSES_TO_FINISH = 2
_ATTACK_BURST = 3
_ATTACK_INTERVAL_MS = 50
_FARM_MAX_TICKS = 20
_FULL_BALL_THRESHOLD = 16
_SPECIAL_BALL_MIN = 7


class InverseCrown(BaseRole):
    """逆冕：特殊球 → 大招 → 切人。"""

    needs_snapshot = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._special_atk_deadline = 0.0
        self._skill_cast_deadline = 0.0
        self._skill_misses = 0
        self._skill_cage = False
        self._farm_ticks = 0
        self._post_ult_qte_used = False

    def reset_state(self) -> None:
        super().reset_state()
        self._special_atk_deadline = 0.0
        self._skill_cast_deadline = 0.0
        self._skill_misses = 0
        self._skill_cage = False
        self._farm_ticks = 0
        self._post_ult_qte_used = False

    def do_perform(self) -> None:
        if self.combat.context.tasker.stopping:
            return

        if self.phase == "idle":
            self._phase_idle()
        elif self.phase == "ball_dump":
            self._phase_ball_dump()
        elif self.phase == "special_press":
            self._phase_special_press()
        elif self.phase == "special_attack":
            self._phase_special_attack()
        elif self.phase == "skill":
            self._phase_skill()
        elif self.phase == "farm":
            self._phase_farm()
        else:
            self.phase = "idle"
            self._phase_idle()

    def _special_ball_ready(self) -> bool:
        return bool(self.action.check_status(_SPECIAL_BALL_NODE))

    def _attack_burst(self) -> bool:
        # 一组只检查一次闪避，短连打后交还战斗循环检查大招和退战。
        return self.action.attack_burst(_ATTACK_BURST, _ATTACK_INTERVAL_MS)

    def _is_cage_mode(self) -> bool:
        # 囚笼的 cage 开关写在选人节点上（区域节点 Override → 选人_R/Y/B.attach）
        node = self.combat.context.get_node_data("选人_R")
        if node is None:
            return False
        attach = node.get("attach") or {}
        if not isinstance(attach, dict):
            return False
        return bool(attach.get("cage", False))

    def _try_start_skill(self) -> bool:
        if not self.action.is_ultimate_ready():
            return False
        self._skill_cage = self._is_cage_mode()
        self._skill_misses = 0
        self.action.logger.info("逆冕: 大招就绪，囚笼=%s", self._skill_cage)
        if self._skill_cage:
            self.action.long_press_skill(2000)
        else:
            self.action.use_skill()
        self._skill_cast_deadline = time.monotonic() + self.action.SKILL_BURST_TIMEOUT
        self.phase = "skill"
        return True

    def _finish_skill(self) -> None:
        # QTE 已停用（避免意外换人），此 guard 现在只防辅助机重复释放
        if not self._post_ult_qte_used:
            self.action.auxiliary_machine()
            # self.action.use_qte()  # 停用：QTE 可能意外换人
            self._post_ult_qte_used = True
        self.phase = "switch"

    def _phase_idle(self) -> None:
        self.action.lens_lock()
        self._farm_ticks = 0
        self._phase_farm()

    def _phase_farm(self) -> None:
        if self._try_start_skill():
            return
        if not self._attack_burst():
            return

        # 连打后用同一张新截图核对特殊球和球数，避免再绕回开场多打一组。
        self._farm_ticks += 1
        special_ready = self._special_ball_ready()
        if self._farm_ticks == 1 or special_ready:
            ball_count = self.action.count_signal_balls()
            if ball_count >= _FULL_BALL_THRESHOLD:
                self.action.logger.info("球数满足条件，进行球消")
                self.phase = "ball_dump"
                return
            if special_ready and ball_count > _SPECIAL_BALL_MIN:
                self.action.logger.info("特殊球就绪")
                self.phase = "special_press"
                return

        self.phase = "farm" if self._farm_ticks < _FARM_MAX_TICKS else "idle"

    def _phase_ball_dump(self) -> None:
        self.action.ball_elimination_target()
        self.phase = "idle"

    def _phase_special_press(self) -> None:
        # 上一组普攻可能已攒满大招，长按特殊球前再确认一次。
        if self._try_start_skill():
            return
        self.combat.context.run_action(
            "长按1号球",
            pipeline_override={"长按1号球": {"duration": 5500}},
        )
        self.action.logger.info("特殊球按下完成")
        # 普通模式原有的特殊攻击和攒能阶段都只需普攻至按钮亮起。
        self._special_atk_deadline = time.monotonic() + _SPECIAL_ATK_TIMEOUT
        if not self._is_cage_mode():
            self._special_atk_deadline += _SKILL_CHARGE_TIMEOUT
        self.phase = "special_attack"

    def _phase_special_attack(self) -> None:
        if self._try_start_skill():
            return
        if time.monotonic() >= self._special_atk_deadline:
            self.phase = "idle"
            return
        self._attack_burst()

    def _phase_skill(self) -> None:
        # 每轮先看新帧。流光会短暂遮住按钮，连续两轮未亮才确认消耗。
        ready = self.action.is_ultimate_ready()
        if ready is False:
            self._skill_misses += 1
            if self._skill_misses >= _SKILL_MISSES_TO_FINISH:
                self._finish_skill()
            return

        self._skill_misses = 0
        if time.monotonic() >= self._skill_cast_deadline:
            self.action.logger.warning("逆冕: 大招释放未确认，恢复普通循环")
            self.phase = "idle"
            return
        if ready and not self._skill_cage:
            self.action.use_skill()
