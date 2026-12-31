"""卡俄斯。人子长普接一段大，圣胤开六翼，消完四颗白球后长普接二段大。"""

import time

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.signal_ball_strategy import find_elimination_target
from action.combat.core import rotation


class Chaos(rotation.Rotation):
    def reset_state(self) -> None:
        super().reset_state()
        self._opening_attempts = 0
        self._final_hold_attempts = 0
        self._last_hold = None
        self._white_presses = 0
        self._wing_start = 0.0
        self._saw_stock = False

    def step(self, frame: BattleSnapshot) -> None:
        image = self.combat.frame
        if not self.hit("轮切_操作栏可见", image):
            return
        if self.phase in ("wings", "charged"):
            self._wings(frame)
            return
        if self.phase != "saint":
            # 受击特效可能短暂点亮能量条，必杀没放出来时仍要消人子的 1 号球。
            if self.hit("卡俄斯_圣胤", image):
                self.action.logger.info("卡俄斯: 确认进入圣胤")
                self.phase = "saint"
                self._last_hold = None
            elif self.phase == "opening" and self._opening_attempts >= 3:
                self.reset_state()
                self.action.attack()
                return

        saint = self.phase == "saint"
        if saint:
            if self.hit("卡俄斯_颂荣就绪", image) and self.hit("卡俄斯_兆示球亮起", image):
                if self.action.ball_elimination_target(1, auto_dodge=False):
                    self.action.logger.info("卡俄斯: 兆示球开六翼")
                    self.phase = "wings"
                    self._wing_start = time.monotonic()
                return
        else:
            # 长普可能直接回满能量，必杀优先于消球和再次长按。
            if self._last_hold is not None and self.skill_ready():
                self.action.logger.info("卡俄斯: 众愿归空")
                self.action.use_skill()
                self._opening_attempts += 1
                self.phase = "opening"
                return
            if self.hit("卡俄斯_祈言就绪", image) and self._can_hold():
                self._hold(580, "人子")
                return

        # 圣胤的 1 号位是兆示球，不计入普通信号球数量。
        offset = 1 if saint else 0
        colors = ("red", "yellow") if saint else ("blue", "yellow")
        visible = frame.ball_sequence[offset : offset + frame.ball_count]
        balls = [c if c in colors else None for c in visible]
        slot = find_elimination_target(balls, style="hypercompute") if any(balls) else 0
        if slot > 0:
            self.action.logger.debug("卡俄斯: %s 消球%d (%s)", self.phase, slot + offset, balls)
            self.ping(slot + offset)
            return
        self.action.attack_burst(3, 50)

    def _can_hold(self) -> bool:
        return self._last_hold is None or time.monotonic() - self._last_hold >= 2.0

    def _hold(self, duration: int, form: str) -> None:
        # 时长只覆盖本次长按，避免影响下一名角色。
        result = self.combat.context.run_action(
            "长按攻击",
            pipeline_override={"长按攻击": {"action": {"param": {"duration": duration}}}},
        )
        if result and result.success:
            self._last_hold = time.monotonic()
            self.action.logger.info("卡俄斯: %s 长普", form)

    def _wings(self, frame: BattleSnapshot) -> None:
        if self.phase == "wings":
            image = self.combat.frame
            lit = self.hit("卡俄斯_兆示球亮起", image)
            stock = self.hit("卡俄斯_白球库存", image)
            if lit and stock:
                self._saw_stock = True
            # 开翼演出会吞键。按库存确认消耗，不能只按发送的按键次数判断。
            if self._saw_stock and self._white_presses >= 4 and not stock and not lit:
                self.phase = "charged"
            elif self._white_presses >= 16 or time.monotonic() - self._wing_start > 12:
                self.action.logger.info("卡俄斯: 白球未消完，重新识别形态")
                self.reset_state()
                return
            else:
                if lit and self._saw_stock and self.action.ball_elimination_target(1, auto_dodge=False):
                    self._white_presses += 1
                    self.action.logger.debug("卡俄斯: 白球按键 %d", self._white_presses)
                return
        # 六翼中必杀键会提前出现，长普打满能量后才能放满大。
        if self._last_hold is not None and frame.energy_ready and self.skill_ready():
            self.action.logger.info("卡俄斯: 六翼二段大")
            self.finish()
        elif self._can_hold():
            # 消完白球后兆示球已熄灭，不能靠重新开翼恢复。长普被打断时原地补按。
            if self._final_hold_attempts >= 3:
                self.action.logger.info("卡俄斯: 长普重试后仍未就绪，重新识别形态")
                self.reset_state()
                return
            self._final_hold_attempts += 1
            self._hold(1100, "六翼")
