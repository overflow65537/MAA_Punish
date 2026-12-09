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

"""
MAA_Punish
MAA_Punish 战斗循环
作者:overflow65537
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.core.field import FieldTracker
from action.combat.core.goal_nav import GoalNavigator
from action.combat.core.provider import BaseCombatCheck
from action.combat.core.role import (
    BaseRole,
    SwitchPriority,
    resolve_cls_label,
    resolve_role_name,
)
from action.combat.core.role_detect import is_dodge_button_visible
from action.combat.core.role_factory import create_role
from action.combat.core.switch import attempt_switch_to_color
from action.combat.core.team import TEAM_COLORS, TeamSnapshot
from action.combat.telemetry import CombatTelemetry
from action.combat.timing import active_delay
from action.combat.config.LoadSetting import ROLE_ACTIONS
from logger_component import LoggerComponent

if TYPE_CHECKING:
    from maa.context import Context


def _role_type_for_cls(cls_name: str) -> str:
    for role_info in ROLE_ACTIONS.values():
        if role_info.get("cls_name") == cls_name:
            return str(role_info.get("type", ""))
    return ""


class CombatTask:
    """战斗任务：进战 → 循环 perform → 退战。"""

    WAIT_COMBAT_TIME = 6.0
    SLEEP_CHECK_INTERVAL = 0.0
    WAIT_POLL_INTERVAL = 0.2
    COMBAT_UI_LOST_TIMEOUT = 8.0
    # idle 状态用闪避键确认战斗 UI 还在：从「最后一次看到」算起超过该时长即判丢失
    COMBAT_IDLE_DODGE_TIMEOUT = 20.0
    SWITCH_COOLDOWN = 15.0  # 离场后再上场 CD（每色位独立）
    FIELD_MIN_STAY = 5.0  # 上场后最少站场才可再切走（防抖）
    SWITCH_FAIL_COOLDOWN = 2.0
    SWITCH_VERIFY_TIMEOUT = 12.0
    SWITCH_VERIFY_POLL = 0.05
    SWITCH_STUB = False
    SWITCH_DISABLED = False
    SWITCH_GATE_NODE = "换人开关"  # 全局选项「战斗换人」通过 enabled 控制是否允许换人

    # 防卡死：单次战斗超过 RETREAT_AFTER_S 后按脉冲后退（按住 RETREAT_HOLD_S 就松开），
    # 每 RETREAT_REPRESS_S 一次。不能整场按住：Win32 上那是按住 S，近战会一直后撤打不到人。
    RETREAT_AFTER_S = 120.0
    RETREAT_REPRESS_S = 10.0
    RETREAT_HOLD_S = 1.0
    RETREAT_PRESS_NODE = "按下后退"  # 低代码动作：ADB 为 TouchDown / Win32 为 KeyDown S
    RETREAT_RELEASE_NODE = "松开后退"  # 低代码动作：ADB 为 TouchUp / Win32 为 KeyUp S

    def __init__(
        self,
        context: Context,
        combat_check: BaseCombatCheck,
        *,
        wait_combat_time: float | None = None,
        sleep_check_interval: float | None = None,
        combat_ui_lost_timeout: float | None = None,
        idle_dodge_timeout: float | None = None,
        switch_cooldown: float | None = None,
        switch_fail_cooldown: float | None = None,
        field_min_stay: float | None = None,
    ):
        self.context = context
        self.combat_check = combat_check
        self.wait_combat_time = (
            wait_combat_time if wait_combat_time is not None else self.WAIT_COMBAT_TIME
        )
        self.sleep_check_interval = (
            sleep_check_interval
            if sleep_check_interval is not None
            else self.SLEEP_CHECK_INTERVAL
        )
        self.combat_ui_lost_timeout = (
            combat_ui_lost_timeout
            if combat_ui_lost_timeout is not None
            else self.COMBAT_UI_LOST_TIMEOUT
        )
        self.idle_dodge_timeout = (
            idle_dodge_timeout
            if idle_dodge_timeout is not None
            else self.COMBAT_IDLE_DODGE_TIMEOUT
        )
        self.switch_cooldown = (
            switch_cooldown if switch_cooldown is not None else self.SWITCH_COOLDOWN
        )
        self.switch_fail_cooldown = (
            switch_fail_cooldown
            if switch_fail_cooldown is not None
            else self.SWITCH_FAIL_COOLDOWN
        )
        self.field_min_stay = (
            field_min_stay if field_min_stay is not None else self.FIELD_MIN_STAY
        )

        self._in_combat = False
        self.combat_ui_visible = False
        self.battle_state = "unknown"
        self.out_of_combat_reason = ""
        self.loop_count = 0
        self._last_in_combat_time = 0.0
        self._last_dodge_seen_time: float | None = None
        self.frame: Any | None = None
        self.snapshot: BattleSnapshot | None = None

        self.team: TeamSnapshot | None = None
        self.roles: dict[str, BaseRole] = {}
        # 场上是谁（策略、血量上限表、阵亡色位）全部交给 FieldTracker；
        # 编队账本 team/roles 只描述「谁可以上场」，进战不再识别场上角色。
        self.field = FieldTracker(self)
        self.last_switch_attempt_time: float = 0.0
        self._switch_attempt_cooldown: float = 0.0
        self._role_swap_cd_until: dict[str, float] = {}
        self.current_field_since: float = 0.0

        self._combat_started_at = 0.0
        self.telemetry = CombatTelemetry()
        self._retreat_active = False
        self._retreat_pressing = False
        self._retreat_release_at = 0.0
        self._retreat_next_press_at = 0.0

        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger
        # 「前往目标点」导航（本地补丁 5，见 goal_nav.py）
        self.goal_nav = GoalNavigator(self)

    @property
    def combat_ui_lost_elapsed(self) -> float:
        """自上次识别到战斗 UI 以来经过的秒数。"""
        if not self._in_combat or self.combat_ui_visible:
            return 0.0
        return max(0.0, time.monotonic() - self._last_in_combat_time)

    def combat_once(self) -> None:
        """执行一次完整战斗流程。"""
        self.logger.info("战斗会话启动，等待进入战斗...")
        self._wait_in_combat()
        if not self._in_combat:
            return

        self._last_in_combat_time = time.monotonic()
        self.combat_ui_visible = True
        self.logger.info("进入战斗")
        self._combat_started_at = time.monotonic()
        self.telemetry.reset(now=self._combat_started_at)

        if not self.load_team():
            self.out_of_combat_reason = "team_detect_failed"
            self.combat_end()
            return

        try:
            while self._in_combat:
                if self._should_stop():
                    self.out_of_combat_reason = "stopped"
                    break

                self._capture_frame()
                if self.goal_nav.active:
                    # 导航会自己按 S 后退找标记：暂停防卡死脉冲后退，免得两边抢同一个键
                    if self._retreat_pressing:
                        self._retreat_send(False)
                else:
                    self._update_retreat()
                exit_reason = self._check_combat_presence()
                if exit_reason:
                    self.out_of_combat_reason = exit_reason
                    break

                # 「前往目标点」：停止攻击，走到 NOTICE 标记处（本地补丁 5）
                if self.combat_ui_visible:
                    nav = self.goal_nav.tick()
                    if nav == "timeout":
                        self.out_of_combat_reason = "goal_timeout"
                        break
                    if nav == "handled":
                        # 导航一轮要好几秒：从现在重新计「战斗 UI 丢失」，
                        # 免得走完一轮后单帧没认出战斗 UI 就被判退战
                        self._last_in_combat_time = time.monotonic()
                        if self._last_dodge_seen_time is not None:
                            self._last_dodge_seen_time = time.monotonic()
                        continue

                # 每 tick 只采样一次血量（当前/上限），上限没变就绝不认人；
                # 上限变了（自己换人 / 角色阵亡后游戏自动换人）才对一次身份。
                self.field.sample_hp()
                if not self.field.process():
                    self._refresh_snapshot()
                    self.perform()
                    self.snapshot = None  # 快照只在当前 tick 有效
                self._update_retreat()

                if self.combat_check.combat_end_condition(self.context, self):
                    self.out_of_combat_reason = "combat_end_condition"
                    break
                if not self.combat_check.on_combat_check(self.context, self):
                    self.out_of_combat_reason = "on_combat_check_failed"
                    break

                self.battle_state = self.combat_check.check_battle_state(
                    self.context, self
                )
                self._sleep_check()
        finally:
            self.combat_end()

    def perform(self) -> None:
        """dispatch 当前角色 do_perform。"""
        self.loop_count += 1
        self.telemetry.loops += 1
        role = self.get_current_role()
        if role is None:
            return
        if not self.combat_ui_visible:
            return
        if self._should_stop():
            return

        #self.logger.debug(
        #    "dispatch loop=%s cls=%s color=%s phase=%s switch=%s cd=%.1fs",
        #    self.loop_count,
        #    role.cls_name,
        #    role.color,
        #    role.phase,
        #    self.can_switch(),
        #    self.switch_cooldown_remaining(),
        #)
        role.perform()

    def _refresh_snapshot(self) -> None:
        """用本 tick 已截的帧组装感知快照；策略只读快照，不重复截屏。"""
        role = self.get_current_role()
        if role is None or self.frame is None:
            self.snapshot = None
            return
        snapshot = role.action.build_snapshot(self.frame)
        try:
            qte_colors = self.combat_check.detect_qte_colors(self.context, self)
        except Exception:  # noqa: BLE001 - QTE 感知失败不应中断战斗
            qte_colors = []
        self.snapshot = snapshot.with_qte(tuple(qte_colors))

    # ── 场上是谁（认人交给 FieldTracker，见 core/field.py） ──────────

    @property
    def current_role_name(self) -> str:
        """场上角色的展示名（战前名单里的全名优先）。"""
        return self.field.display_name

    @current_role_name.setter
    def current_role_name(self, value: str) -> None:
        self.field.display_name = value

    def should_stop(self) -> bool:
        """任务是否已被要求停止（FieldTracker 的盲发节奏要用）。"""
        return self._should_stop()

    def load_team(self) -> bool:
        """进战组队：只认战前名单，零截屏零模板匹配。"""
        snapshot = self.combat_check.detect_team(self.context, self)
        if snapshot is None:
            self.logger.warning("队伍信息缺失")
            return False

        self.team = snapshot
        self.roles = {}
        for color in TEAM_COLORS:
            cls_name = snapshot.cls_at(color)
            if cls_name:
                self.roles[color] = create_role(self, color, cls_name)
        for role in self.roles.values():
            role.reset_state()

        cur = self.team.current.upper()
        self.field.reset()
        if self.roles.get(cur) is None:
            self.logger.warning("当前色位 %s 没有角色策略，按通用作战", cur)
            self.field.use_generic_role()
        else:
            self.field.adopt_color(cur)

        self.current_field_since = time.monotonic()
        filled = " / ".join(
            f"{color}={resolve_cls_label(self.team.cls_at(color))}"
            for color in self.team.filled_colors()
        )
        # 内部排查信息，不进用户通知区
        self.logger.debug("进战队伍: %s", filled or "空")
        return True

    def get_current_role(self) -> BaseRole | None:
        """场上真正在跑的策略；认不出时是临时通用作战，`+`不一定是账本里的那位。"""
        return self.field.role

    def choose_switch_color(self, requester: BaseRole) -> str | None:
        """选切人目标色位；仅考虑当前可见 QTE 的 roster 色位。"""
        if self.team is None or self.team.is_solo():
            return None

        if self.SWITCH_STUB:
            others = self.team.other_filled_colors()
            return others[0] if others else None

        qte_colors = set(
            self.combat_check.detect_qte_colors(self.context, self)
        )
        now = time.monotonic()
        candidates: list[str] = []
        for color in self.team.other_filled_colors():
            if color not in qte_colors:
                continue
            if self.field.is_dead(color):
                self.logger.debug("切人目标 %s 已阵亡，跳过", color)
                continue
            cd_until = self._role_swap_cd_until.get(color, 0.0)
            if cd_until > now:
                role = self.roles.get(color)
                name = resolve_role_name(role.cls_name) if role else color
                self.logger.debug(
                    "切人目标 %s (%s) 再上场 CD 中剩余 %.1fs",
                    name,
                    color,
                    cd_until - now,
                )
                continue
            candidates.append(color)
        if not candidates:
            return None

        allowed: list[tuple[str, SwitchPriority, BaseRole]] = []
        for color in candidates:
            role = self.roles.get(color)
            if role is None:
                continue
            priority = role.get_switch_priority(requester)
            if priority != SwitchPriority.NO:
                allowed.append((color, priority, role))

        if not allowed:
            return None

        must_targets = [c for c, pri, _ in allowed if pri == SwitchPriority.MUST]
        if must_targets:
            return must_targets[0]

        requester_type = _role_type_for_cls(requester.cls_name)
        if requester_type == "Attacker":
            for prefer_type in ("Support", "Tank"):
                for color, _, role in allowed:
                    if _role_type_for_cls(role.cls_name) == prefer_type:
                        return color

        return allowed[self.loop_count % len(allowed)][0]

    def request_role_switch(self, requester: BaseRole) -> bool:
        """切人统一入口：由 BaseRole.perform(switch) 或 switch_next() 调用。"""
        self.telemetry.switch_requests += 1
        from_name = resolve_role_name(requester.cls_name)
        if self.is_switch_disabled():
            self.logger.info("切人跳过 [%s]: 换人已关闭（全局选项「战斗换人」）", from_name)
            requester.on_switch_failed()
            return False
        if not self.can_switch():
            retry = self.switch_retry_cooldown_remaining()
            stay = self.field_stay_cooldown_remaining()
            if retry > 0:
                self.logger.info(
                    "切人跳过 [%s @%s]: 重试 CD 中剩余 %.1fs",
                    from_name,
                    requester.color,
                    retry,
                )
            elif stay > 0:
                self.logger.info(
                    "切人跳过 [%s @%s]: 站场 CD 中剩余 %.1fs",
                    from_name,
                    requester.color,
                    stay,
                )
            requester.on_switch_failed()
            return False

        target_color = self.choose_switch_color(requester)
        if not target_color:
            self.logger.info(
                "切人跳过 [%s @%s]: 无可用 QTE 目标",
                from_name,
                requester.color,
            )
            self.last_switch_attempt_time = time.monotonic()
            self._switch_attempt_cooldown = self.switch_fail_cooldown
            requester.on_switch_failed()
            return False

        target_cls = self.team.cls_at(target_color) if self.team else ""
        self.logger.info(
            "切人执行 [%s @%s] -> [%s @%s]",
            from_name,
            requester.color,
            resolve_role_name(target_cls),
            target_color,
        )
        if self.switch_to_color(target_color, attacker=requester):
            requester.reset_state()
            requester.on_switch_succeeded()
            return True

        requester.on_switch_failed()
        return False

    def is_switch_disabled(self) -> bool:
        """切人总开关：类常量硬开关 + 低代码节点「换人开关」的 enabled。"""
        if self.SWITCH_DISABLED:
            return True
        node = self.context.get_node_data(self.SWITCH_GATE_NODE) or {}
        return not bool(node.get("enabled", True))

    def get_current_cls(self) -> str | None:
        role = self.field.role
        return role.cls_name if role is not None else None

    def can_switch(self) -> bool:
        """当前是否允许发起切人（换人总开关 + 站场最短时长 + 失败重试 CD）。"""
        if self.is_switch_disabled():
            return False
        if self.SWITCH_STUB:
            return True
        if self.switch_retry_cooldown_remaining() > 0:
            return False
        return self.field_stay_cooldown_remaining() <= 0.0

    def switch_retry_cooldown_remaining(self) -> float:
        """切人失败后的重试 CD 剩余秒数。"""
        if self.last_switch_attempt_time <= 0 or self._switch_attempt_cooldown <= 0:
            return 0.0
        return max(
            0.0,
            self._switch_attempt_cooldown
            - (time.monotonic() - self.last_switch_attempt_time),
        )

    def field_stay_cooldown_remaining(self) -> float:
        """当前主站距可再切走剩余秒数（上场防抖）。"""
        if self.current_field_since <= 0:
            return 0.0
        elapsed = time.monotonic() - self.current_field_since
        return max(0.0, self.field_min_stay - elapsed)

    def role_reentry_cooldown_remaining(self, color: str) -> float:
        """指定色位离场后再切入的 CD 剩余秒数。"""
        cd_until = self._role_swap_cd_until.get(color.upper(), 0.0)
        return max(0.0, cd_until - time.monotonic())

    def role_swap_cooldown_remaining(self, color: str) -> float:
        """兼容旧名。"""
        return self.role_reentry_cooldown_remaining(color)

    def switch_cooldown_remaining(self) -> float:
        """当前主站发起切人的最大阻塞剩余秒数（站场 / 重试取较大）。"""
        return max(
            self.switch_retry_cooldown_remaining(),
            self.field_stay_cooldown_remaining(),
        )

    def switch_to_color(self, color: str, *, attacker: BaseRole | None = None) -> bool:
        """
        按色位切人：须先识别到目标 QTE，再盲发「攻击 + 换人」直到切换成功或超时。

        战前 roster 已写入 team；验证用 attack_template 比对目标色位 cls。
        CD 未好或 QTE 不可见 / 验证超时 → False，保持当前角色流程。
        """
        if self.is_switch_disabled():
            self.logger.debug("切人已关闭")
            return False

        if self.team is None:
            return False

        target = color.upper()
        if target not in TEAM_COLORS:
            self.logger.warning("无效切人色位: %s", color)
            return False

        if target == self.team.current.upper():
            return False

        target_cls = self.team.cls_at(target)
        if not target_cls:
            self.logger.debug("色位 %s 无人，跳过切人", target)
            return False

        if self.SWITCH_STUB:
            self.team.current = target
            now = time.monotonic()
            if attacker is not None:
                self._role_swap_cd_until[attacker.color.upper()] = (
                    now + self.switch_cooldown
                )
            self.current_field_since = now
            target_role = self.roles.get(target)
            if target_role is not None:
                target_role.reset_state()
            self.logger.info(
                "切人 stub -> %s (%s)",
                target,
                self.team.current_cls(),
            )
            return True

        if not self.can_switch():
            stay = self.field_stay_cooldown_remaining()
            retry = self.switch_retry_cooldown_remaining()
            if retry > 0:
                self.logger.info(
                    "切人重试 CD 中，剩余 %.1fs（当前 %s）",
                    retry,
                    self.team.current_cls(),
                )
            elif stay > 0:
                self.logger.info(
                    "站场 CD 中，剩余 %.1fs（当前 %s）",
                    stay,
                    self.team.current_cls(),
                )
            return False

        attacker_cb = (lambda: attacker.action.attack()) if attacker else None
        verify_timeout = self.SWITCH_VERIFY_TIMEOUT
        if attacker is not None and attacker.switch_verify_timeout is not None:
            verify_timeout = attacker.switch_verify_timeout
        switch_started = time.monotonic()
        if not attempt_switch_to_color(
            self.context,
            target,
            target_cls,
            attacker_callback=attacker_cb,
            verify_timeout=verify_timeout,
            poll_interval=self.SWITCH_VERIFY_POLL,
            should_stop=self._should_stop,
        ):
            elapsed = time.monotonic() - switch_started
            self.last_switch_attempt_time = time.monotonic()
            self._switch_attempt_cooldown = self.switch_fail_cooldown
            self.logger.info(
                "切人失败: %.1fs/%.1fs 内未切到 %s (%s)，继续当前角色（重试 CD %.0fs）",
                elapsed,
                verify_timeout,
                target,
                target_cls,
                self.switch_fail_cooldown,
            )
            return False

        now = time.monotonic()
        self.telemetry.switch_successes += 1
        if attacker is not None:
            outgoing = attacker.color.upper()
            self._role_swap_cd_until[outgoing] = now + self.switch_cooldown
            self.logger.info(
                "再上场 CD: %s @%s %.0fs",
                resolve_role_name(attacker.cls_name),
                outgoing,
                self.switch_cooldown,
            )
        self.team.current = target
        self.current_field_since = now
        self.field.adopt_color(target)
        # 换人后血量上限一定会变：这次变化是预期内的（别当死亡换人再搜一遍），
        # 同时拿它做「换人到位校验」——该色位学过上限就必须相等。
        self.field.expect_switch_to(target)
        target_role = self.roles.get(target)
        if target_role is not None:
            target_role.reset_state()
        self.logger.info(
            "切人成功 -> %s (%s)",
            target,
            self.team.current_cls(),
        )
        return True

    def combat_end(self) -> None:
        """战斗结束清理。"""
        self.goal_nav.reset()
        self._release_retreat()
        self._in_combat = False
        self.combat_ui_visible = False
        self.frame = None
        self.team = None
        self.roles = {}
        self.field.reset()
        self.last_switch_attempt_time = 0.0
        self._switch_attempt_cooldown = 0.0
        self._role_swap_cd_until = {}
        self.current_field_since = 0.0
        self._last_dodge_seen_time = None
        reason = self.out_of_combat_reason or "unknown"
        self.telemetry.exit_reason = reason
        self.logger.info("战斗结束: %s", reason)
        self.logger.info("战斗遥测: %s", self.telemetry.format_summary())

    # ── 后退保底：战斗超时后按脉冲后退防卡死（动作在低代码里按平台定义） ──

    def _retreat_send(self, press: bool) -> bool:
        """运行动作节点「按下后退 / 松开后退」（低代码按 ADB / Win32 分别实现）。"""
        node = self.RETREAT_PRESS_NODE if press else self.RETREAT_RELEASE_NODE
        try:
            self.context.run_action(node)
        except Exception:
            self.logger.exception("后退动作失败: %s", node)
            return False
        self._retreat_pressing = press
        self.logger.debug("后退%s (%s)", "按下" if press else "抬起", node)
        return True

    def _update_retreat(self) -> None:
        """超时后按脉冲后退：到点先松开，再按 RETREAT_REPRESS_S 的节奏按一次。"""
        now = time.monotonic()
        # 0.0 是「未进战 / 已退战」的哨兵值；不能用 <= 0 判断——monotonic 在刚启动的
        # 容器上只有几十秒，此刻回推进战时刻会得到负值，会被误当成没进战。
        if self._combat_started_at == 0.0:
            return

        if self._retreat_pressing and now >= self._retreat_release_at:
            self._retreat_send(False)

        if not self._retreat_active:
            if now - self._combat_started_at < self.RETREAT_AFTER_S:
                return
            self._retreat_active = True
            self._retreat_next_press_at = now
            self.logger.info(
                "战斗已持续 %.0fs，开始脉冲后退防卡死（每次按住 %.1fs，间隔 %.1fs）",
                now - self._combat_started_at,
                self.RETREAT_HOLD_S,
                self.RETREAT_REPRESS_S,
            )
        if now < self._retreat_next_press_at:
            return
        self._retreat_send(True)
        self._retreat_release_at = now + self.RETREAT_HOLD_S
        self._retreat_next_press_at = now + self.RETREAT_REPRESS_S

    def on_goal_arrived(self) -> None:
        """到达目标点、下一波开始：防卡死后退从现在重新计时。"""
        if self._combat_started_at == 0.0:
            return
        if self._retreat_pressing:
            self._retreat_send(False)
        self._retreat_active = False
        self._combat_started_at = time.monotonic()

    def _release_retreat(self) -> None:
        """战斗结束：抬起后退（若仍按住）。"""
        if self._retreat_pressing:
            self._retreat_send(False)
            self.logger.debug("战斗结束，抬起后退")
        self._retreat_active = False
        self._retreat_pressing = False
        self._retreat_release_at = 0.0
        self._retreat_next_press_at = 0.0
        self._combat_started_at = 0.0

    def _capture_frame(self) -> Any:
        """每轮循环截屏一次，供 in_combat / in_outer_interface 等复用。"""
        self.frame = self.context.tasker.controller.post_screencap().wait().get()
        return self.frame

    def _check_combat_presence(self) -> str:
        """
        更新战斗 UI 可见状态并判断是否应退战。

        角色阵亡由游戏自动换人/自动退出；框架不把「瞬时归零」当阵亡，血量
        持续归零的兜底在 ``CombatCheck.on_combat_check``（provider.py）。
        这里只看 in_combat（含 idle 闪避键超时）→ in_outer_interface → 8 秒丢失超时。
        """
        if self.combat_check.in_combat(self.context, self):
            self.combat_ui_visible = True
            self._last_in_combat_time = time.monotonic()
            return self._check_idle_combat_ui()

        self.combat_ui_visible = False

        if self.combat_check.in_outer_interface(self.context, self):
            return "outer_interface"

        lost_elapsed = time.monotonic() - self._last_in_combat_time
        if lost_elapsed >= self.combat_ui_lost_timeout:
            self.logger.info(
                "战斗 UI 未命中超时 (%.1f/%.1fs)",
                lost_elapsed,
                self.combat_ui_lost_timeout,
            )
            return "combat_ui_lost"
        return ""

    def _check_idle_combat_ui(self) -> str:
        """
        idle 时用闪避键确认战斗 UI 是否还在。

        只在该角色空闲时取样：看到闪避键就记下时间；之后某次空闲看不到，
        用「距离上次看到」的时长判断。超过阈值说明画面只剩右上角「战斗中」
        模板、底部按钮已经不在（剧情对话/弹窗盖住战斗界面），判为 UI 丢失。
        """
        role = self.get_current_role()
        if role is not None and role.phase != "idle":
            return ""

        now = time.monotonic()
        if is_dodge_button_visible(self.context, self.frame):
            self._last_dodge_seen_time = now
            return ""

        if self._last_dodge_seen_time is None:
            # 整场都没见过闪避键（资源模板不匹配等），不据此退战
            return ""

        elapsed = now - self._last_dodge_seen_time
        if elapsed < self.idle_dodge_timeout:
            return ""

        self.logger.info(
            "闪避键连续 %.1fs 未识别 (阈值 %.1fs)，判定战斗 UI 丢失",
            elapsed,
            self.idle_dodge_timeout,
        )
        return "combat_ui_lost"

    def _wait_in_combat(self) -> None:
        deadline = time.monotonic() + self.wait_combat_time
        while time.monotonic() < deadline:
            if self._should_stop():
                self.out_of_combat_reason = "stopped"
                return
            self._capture_frame()
            if self.combat_check.in_combat(self.context, self):
                self._in_combat = True
                return
            time.sleep(self.WAIT_POLL_INTERVAL)

        self.logger.info("等待进入战斗超时")
        self.out_of_combat_reason = "enter_timeout"

    def _should_stop(self) -> bool:
        return bool(self.context.tasker.stopping)

    def _sleep_check(self) -> None:
        if self._should_stop() or self.sleep_check_interval <= 0:
            return
        role = self.get_current_role()
        on_tick = role.action.attack if role is not None else None
        active_delay(
            self.sleep_check_interval,
            on_tick=on_tick,
            should_stop=self._should_stop,
        )
