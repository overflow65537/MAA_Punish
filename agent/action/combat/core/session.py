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
from typing import TYPE_CHECKING, Any, cast

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.field import FieldTracker
from action.combat.core.notify import notify
from action.combat.core.opening_switch import keep_main_only, opening_switch_to_red
from action.combat.core.provider import COMBAT_ENEMY_BAR_NODE, BaseCombatCheck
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
from action.combat.qte import QteFrame
from action.combat.search import EnemySearcher
from action.combat.telemetry import CombatTelemetry
from action.combat.timing import active_delay
from logger_component import LoggerComponent
from maa.define import CustomRecognitionResult

if TYPE_CHECKING:
    from maa.context import Context


# 退战原因分类：正常结束 = 低代码去点结算；异常退出 = 去点重启/放弃。
# 目前只落日志——低代码还没有消费通道，要分派时得先给 Pipeline 一个写回字段。
_NORMAL_REASONS = frozenset(
    {"outer_interface", "combat_ui_lost", "enemy_gone", "combat_end_condition"}
)


def classify_reason(reason: str) -> str:
    """把 out_of_combat_reason 归成「正常 / 异常」两类（只用于日志与后续分派）。"""
    return "正常" if reason in _NORMAL_REASONS else "异常"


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
    # 闪避键看护：连续这么多个 tick 看不到底部闪避键即判战斗 UI 丢失（不看角色 phase）。
    # 30 个 tick 实测约 11~12s（通用作战 0.38~0.41s/tick）：太短会误伤过场/结算动画。
    COMBAT_DODGE_LOST_TICKS = 30
    # idle 状态用闪避键确认战斗 UI 还在：从「最后一次看到」算起超过该时长即判丢失
    COMBAT_IDLE_DODGE_TIMEOUT = 20.0
    # 敌方轴：本场见过敌方血条 → 连续这么久没再见就判「敌人没了」。
    # 清完一波到下一波刷新之间没有血条，所以必须留确认窗口（波次间隔待真机实测）。
    ENEMY_GONE_CONFIRM_S = 10.0
    # 敌方血条参与退战：血条的填充色/掉血色都已按真机帧标定（白、浅蓝、紫红渐变；
    # 深红、粉红），两处生效——① 见过血条后连续 ENEMY_GONE_CONFIRM_S 没再见 → 退战；
    # ② 界面轴断掉但血条还在时压住误退。若某天遇到没标定的新配色，把它改回 False
    # 即可退回「只观察」，轴会静默失效而不是误退。
    ENEMY_AXIS_ENABLED = True
    # 血条颜色自检：战斗界面在、但白/红一个都没认出来，持续这么久后把 ROI 里
    # 占比最高的几种颜色吐一次日志。遇到还没标定过的配色（蓝/粉）时，
    # 日志直接给出真实色值，不用再等截图。
    ENEMY_BAR_SNIFF_AFTER_S = 20.0
    # 进战后的索敌分支（点索敌 + 前进，见 search.py）：先照常打，打不着才搜。
    SEARCH_ENABLED = True
    # 搜索门槛：本场**一直没见到**敌方血条、且进战后已经过这么久，才停手去搜。
    # 进战先照常战斗、攒满窗口再搜——干等窗口等于每场罚站（2026-12-13 实测进战
    # 10 秒才开打）。见过血条之后的空窗归 ENEMY_GONE_CONFIRM_S 管（换波），这条不再触发。
    SEARCH_GRACE_S = 10.0
    # 硬上限看门狗：单场超过这么久直接异常退战交回低代码。
    # 这是「盲按后退」删除后的替代品——卡死的正确处理是退出，不是乱按键。
    COMBAT_HARD_LIMIT_S = 480.0
    AXIS_LOG_INTERVAL_S = 10.0
    SWITCH_COOLDOWN = 15.0  # 离场后再上场 CD（每色位独立）
    FIELD_MIN_STAY = 5.0  # 上场后最少站场才可再切走（防抖）
    SWITCH_FAIL_COOLDOWN = 2.0
    SWITCH_VERIFY_TIMEOUT = 12.0
    SWITCH_VERIFY_POLL = 0.05
    SWITCH_STUB = False
    SWITCH_DISABLED = False
    SWITCH_GATE_NODE = "换人开关"  # 全局选项「战斗换人」通过 enabled 控制是否允许换人

    def __init__(
        self,
        context: Context,
        combat_check: BaseCombatCheck,
        *,
        wait_combat_time: float | None = None,
        sleep_check_interval: float | None = None,
        combat_ui_lost_timeout: float | None = None,
        idle_dodge_timeout: float | None = None,
        dodge_lost_ticks: int | None = None,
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
        self.dodge_lost_ticks = (
            dodge_lost_ticks
            if dodge_lost_ticks is not None
            else self.COMBAT_DODGE_LOST_TICKS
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
        # 闪避键连续丢失了几个 tick（看到就清零）
        self._dodge_missing_ticks = 0
        # 敌方轴：本场最后一次看到敌方血条的时刻（None = 整场没见过 → 不据此判）
        self._enemy_last_seen: float | None = None
        self._enemy_bar_visible = False
        # 血条识别本身在抛异常（模板/分辨率不符）→ 这条轴不可信，别再据此停手搜敌
        self._enemy_bar_read_broken = False
        # 白＝当前血量、红＝掉血动画；两个数都来自「检查敌方血条*」两个 ColorMatch 节点
        self._enemy_bar_white = 0
        self._enemy_bar_red = 0
        self._enemy_bar_seen_ticks = 0
        self._enemy_bar_red_ticks = 0
        self._enemy_bar_total_ticks = 0
        self._enemy_bar_max_white = 0
        # 界面轴判失但被敌方轴压住的日志只打一次，避免每 tick 刷屏
        self._ui_suppressed = False
        self._axis_log_at = 0.0
        self.enemy_gone_confirm_s = self.ENEMY_GONE_CONFIRM_S
        self.combat_hard_limit_s = self.COMBAT_HARD_LIMIT_S
        self.enemy_axis_enabled = self.ENEMY_AXIS_ENABLED
        self._enemy_bar_sniffed = False
        self._searching = False
        self._opening_switched: bool | None = None
        self.frame: Any | None = None
        self.qte_frame: QteFrame | None = None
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

        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger
        # 进战前的索敌搜索（独立状态机，见 action/combat/search.py）
        self.searcher: EnemySearcher | None = (
            EnemySearcher(self) if self.SEARCH_ENABLED else None
        )


    @property
    def combat_ui_lost_elapsed(self) -> float:
        """自上次识别到战斗 UI 以来经过的秒数。"""
        if not self._in_combat or self.combat_ui_visible:
            return 0.0
        return max(0.0, time.monotonic() - self._last_in_combat_time)

    @property
    def dodge_button_missing(self) -> bool:
        """本场见过闪避键，但主循环最近一帧未见。"""
        return self._dodge_missing_ticks > 0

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
        if not self.enemy_axis_enabled:
            self.logger.info(
                "敌方血条本场只观察、不参与退战判定（ENEMY_AXIS_ENABLED=False）"
            )
        else:
            self.logger.debug("敌方血条参与退战判定（ENEMY_AXIS_ENABLED=True）")

        # 队友首发时先切到红位（主角色），之后照旧单人作战；开关见 core/opening_switch.py
        self._opening_switched = opening_switch_to_red(self.context, self.logger)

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
                self._observe_enemy_bars()
                self._log_axes()
                exit_reason = self._check_combat_presence() or self._check_hard_limit()
                if exit_reason:
                    self.out_of_combat_reason = exit_reason
                    break

                if self._handle_clash():
                    continue

                # 进战先照常打；本场一直没见血条且攒满窗口 → 停手搜敌，搜到接着打。
                if self._should_search_enemy():
                    if not self._run_enemy_search():
                        self.out_of_combat_reason = "search_failed"
                        break
                    continue

                # 每 tick 只采样一次血量（当前/上限），上限没变就绝不认人；
                # 上限变了（自己换人 / 角色阵亡后游戏自动换人）才对一次身份。
                self.field.sample_hp()
                if not self.field.process():
                    self._refresh_snapshot()
                    self.perform()
                    self.snapshot = None  # 快照只在当前 tick 有效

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
        if role is None or self.frame is None or not role.needs_snapshot:
            self.snapshot = None
            return
        snapshot = role.action.build_snapshot(self.frame)
        try:
            qte_colors = self.combat_check.detect_qte_colors(self.context, self)
        except (RuntimeError, OSError):  # QTE 感知失败不应中断战斗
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
        # 队友首发：名单只留红位，队友不进战斗名单（见 opening_switch.keep_main_only）
        snapshot = keep_main_only(
            self.context, snapshot, self._opening_switched, self.logger
        )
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
        if self.switch_to_color(target_color, attacker=requester, selection_frame=self.frame):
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

    def switch_to_color(
        self, color: str, *, attacker: BaseRole | None = None, selection_frame: Any = None
    ) -> bool:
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
            selection_frame=selection_frame,
            selection_qte=self.qte_frame if selection_frame is not None else None,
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
        self._in_combat = False
        self.combat_ui_visible = False
        self.frame = None
        self.qte_frame = None
        self.team = None
        self.roles = {}
        self.field.reset()
        self.last_switch_attempt_time = 0.0
        self._switch_attempt_cooldown = 0.0
        self._role_swap_cd_until = {}
        self.current_field_since = 0.0
        self._last_dodge_seen_time = None
        self._dodge_missing_ticks = 0
        self._enemy_last_seen = None
        self._ui_suppressed = False
        self._axis_log_at = 0.0
        self.telemetry.enemy_bar_ticks = self._enemy_bar_seen_ticks
        self.telemetry.enemy_bar_ticks_total = self._enemy_bar_total_ticks
        self.telemetry.enemy_bar_max_count = self._enemy_bar_max_white
        self.telemetry.enemy_bar_red_ticks = self._enemy_bar_red_ticks
        self._enemy_bar_visible = False
        self._enemy_bar_white = 0
        self._enemy_bar_red = 0
        self._enemy_bar_seen_ticks = 0
        self._enemy_bar_red_ticks = 0
        self._enemy_bar_total_ticks = 0
        self._enemy_bar_max_white = 0
        self._enemy_bar_sniffed = False
        self._searching = False
        reason = self.out_of_combat_reason or "unknown"
        self.telemetry.exit_reason = reason
        self.logger.info("战斗结束: %s (%s)", reason, classify_reason(reason))
        self.logger.info("战斗遥测: %s", self.telemetry.format_summary())

    # ── 敌方血条：低代码节点「检查敌方血条」（白＝当前血量 / 红＝掉血动画） ──

    def _observe_enemy_bars(self) -> None:
        """每 tick 读一次敌方血条：只记账与日志，识别失败不中断战斗。"""
        try:
            bar = self.combat_check.read_enemy_bar(self.context, self)
        except (RuntimeError, OSError):
            self._enemy_bar_read_broken = True
            self.logger.exception("敌方血条识别失败")
            return

        was_visible = self._enemy_bar_visible
        visible = bar.visible
        self._enemy_bar_total_ticks += 1
        self._enemy_bar_visible = visible
        self._enemy_bar_white = bar.white_px
        self._enemy_bar_red = bar.red_px
        if visible:
            self._enemy_bar_seen_ticks += 1
            self._enemy_bar_max_white = max(self._enemy_bar_max_white, bar.white_px)
            if bar.red_px:
                self._enemy_bar_red_ticks += 1
            self._enemy_last_seen = time.monotonic()
            if not was_visible:
                self.logger.info(
                    "敌方血条: 出现（血量像素 %d / 掉血像素 %d）",
                    bar.white_px,
                    bar.red_px,
                )
        elif was_visible:
            self.logger.info(
                "敌方血条: 消失（本场 %d/%d tick 可见）",
                self._enemy_bar_seen_ticks,
                self._enemy_bar_total_ticks,
            )
        if not visible and self.combat_ui_visible:
            self._sniff_enemy_bar_colors()

    def _enemy_bar_roi(self) -> tuple[int, int, int, int] | None:
        """诊断采样复用「检查敌方血条」节点的 ROI（含校准偏移），不另存坐标。"""
        node = self.context.get_node_data(COMBAT_ENEMY_BAR_NODE) or {}
        param = (node.get("recognition") or {}).get("param") or {}
        roi = param.get("roi")
        offset = param.get("roi_offset") or (0, 0, 0, 0)
        if not isinstance(roi, (list, tuple)) or len(roi) != 4:
            return None
        try:
            x, y, w, h = (int(roi[i]) + int(offset[i]) for i in range(4))
        except (TypeError, ValueError, IndexError):
            return None
        return (x, y, w, h) if w > 0 and h > 0 else None

    def _sniff_enemy_bar_colors(self) -> str:
        """血条一个色都没认出来时，吐一次 ROI 主色——用来发现还没标定的配色。

        只在本场战斗里跑一次，避免刷屏；异常一律吞掉，不中断战斗。
        返回采样串（没采样返回空串），便于测试与日志共用同一份结果。
        """
        if self._enemy_bar_sniffed or self.frame is None:
            return ""
        now = time.monotonic()
        if now - self._combat_started_at < self.ENEMY_BAR_SNIFF_AFTER_S:
            return ""
        roi = self._enemy_bar_roi()
        if roi is None:
            return ""
        self._enemy_bar_sniffed = True
        try:
            import numpy as np

            frame = np.asarray(self.frame)
            x, y, w, h = roi
            pixels = frame[y : y + h, x : x + w, :3].reshape(-1, 3)
            colors, counts = np.unique(pixels, axis=0, return_counts=True)
            top = np.argsort(-counts)[:6]
            samples = ", ".join(
                f"({int(colors[i][2])},{int(colors[i][1])},{int(colors[i][0])})"
                f"x{int(counts[i])}"
                for i in top
            )
        except Exception:  # 诊断输出失败不该影响战斗
            self.logger.exception("敌方血条颜色采样失败")
            return ""
        self.logger.info(
            "敌方血条未命中，ROI 主要颜色(RGB): %s —— 若是蓝/粉等未标定配色，把这些值补进节点区间",
            samples,
        )
        return samples

    def _capture_frame(self) -> Any:
        """每轮循环截屏一次，供 in_combat / in_outer_interface 等复用。"""
        self.frame = self.context.tasker.controller.post_screencap().wait().get()
        return self.frame

    def _check_combat_presence(self) -> str:
        """
        三轴合并判定，返回非空即退战。顺序即优先级：

        1. `outer_interface`：认到「返回主菜单」= 已经回到战斗外界面，先走；
        2. 界面轴（暂停键 / 闪避键）：快、便宜，但会被遮挡；
        3. 敌方轴（敌方血条）：语义最直接（还有没有敌人），但有波次空窗。

        **界面轴与敌方轴的合并规则**：界面轴判丢失、但屏幕上敌方血条还在时**不退战**——
        那多半是大招全屏特效/过场把 HUD 压住了，而不是战斗结束。此时以敌方轴为准，
        再由硬上限看门狗兜底。两条同时断时以界面轴为准（结算/死亡面板能解释「敌人也没了」，
        反过来不成立）。

        角色阵亡由游戏自动换人/自动退出；框架不把「瞬时归零」当阵亡，血量持续
        归零的兜底在 ``CombatCheck.on_combat_check``（provider.py）。
        """
        if self.combat_check.in_combat(self.context, self):
            self.combat_ui_visible = True
            self._last_in_combat_time = time.monotonic()
            self._ui_suppressed = False
            ui_reason = self._check_dodge_watchdog()
        else:
            self.combat_ui_visible = False
            if self.combat_check.in_outer_interface(self.context, self):
                return "outer_interface"
            ui_reason = ""
            lost_elapsed = time.monotonic() - self._last_in_combat_time
            if lost_elapsed >= self.combat_ui_lost_timeout:
                self.logger.debug(
                    "战斗中模板 %.1fs 未命中 ≥ 阈值 %.1fs",
                    lost_elapsed,
                    self.combat_ui_lost_timeout,
                )
                self.logger.info("战斗界面已消失，退出战斗")
                ui_reason = "combat_ui_lost"

        enemy_reason = self._check_enemy_axis()
        if not ui_reason:
            return enemy_reason
        if enemy_reason:
            return ui_reason
        if self.enemy_axis_enabled and self._enemy_bar_visible:
            if not self._ui_suppressed:
                self._ui_suppressed = True
                self.logger.info(
                    "界面轴判丢失(%s)，但敌方血条仍在（血量 %d / 掉血 %d），判定为遮挡/过场，继续战斗",
                    ui_reason,
                    self._enemy_bar_white,
                    self._enemy_bar_red,
                )
            return ""
        return ui_reason

    def _handle_clash(self) -> bool:
        """对刀期间只按当前帧的提示点击，下一帧重新判断。"""
        # 对刀时暂停图标仍可能可见，不能用战斗界面是否消失来判断。
        if self.frame is None:
            return False
        node = "历战_对刀"
        if not (self.context.get_node_data(node) or {}).get("enabled"):
            return False
        result = self.context.run_recognition(node, self.frame)
        if not result or not result.hit or self._should_stop():
            return False
        action = self.context.run_action(
            node, box=cast(CustomRecognitionResult, result.best_result).box
        )
        if not action or not action.success:
            return False
        now = time.monotonic()
        self._last_in_combat_time = now
        if self._enemy_last_seen is not None:
            self._enemy_last_seen = now
        return True

    def _should_search_enemy(self) -> bool:
        """本场一直没见到敌方血条、且攒满确认窗口 → 该停手搜敌了。

        只在"整场没见过血条"时触发：见过一次之后，"敌人没了"归 `_check_enemy_axis`
        （`ENEMY_GONE_CONFIRM_S`）管，两条口径不能抢同一段空窗（清完一波到下一波
        刷新之间本来就没有血条）。

        进战先照常战斗、攒满窗口再停手搜——干等窗口等于每场罚站（2026-12-12 实测
        进战站满 10 秒才开始打）。
        """
        if (
            self.searcher is None
            or self._enemy_last_seen is not None
            or self._enemy_bar_read_broken
        ):
            return False
        return time.monotonic() - self._combat_started_at >= self.SEARCH_GRACE_S

    def _run_enemy_search(self) -> bool:
        """停手搜敌：点索敌 → 前进 → 再索敌，直到血条出现或超时（见 search.py）。"""
        self.logger.info(
            "进战后连续 %.0fs 未见敌方血条，开始索敌搜索", self.SEARCH_GRACE_S
        )
        searcher = self.searcher
        assert searcher is not None
        self._searching = True
        try:
            found = searcher.search()
        finally:
            self._searching = False
        if not found:
            # 搜不到敌人＝这场没法打，播一条让用户知道；成功属于正常进战，不打扰
            notify(
                self.context,
                f"索敌搜索失败：{searcher.MAX_TOTAL_S:.0f}s 内没找到敌人",
            )
            return False
        # 搜索期间不在主循环里，界面轴时钟停着；不补这一步，回到循环的第一个 tick 就会
        # 按"UI 已丢失整个搜索时长"直接退战（8s 阈值）。
        self._last_in_combat_time = time.monotonic()
        self.combat_ui_visible = True
        return True

    def _check_enemy_axis(self) -> str:
        """
        敌方轴：本场见过敌方血条、之后连续 `enemy_gone_confirm_s` 没再见 → 敌人没了。

        没见过就不判（模板/分辨率不符时这条轴整场失效，与闪避键同一套保守口径），
        确认窗口用来吃掉「清完一波 → 下一波刷新」的空窗。
        `ENEMY_AXIS_ENABLED` 打开时按上面规则判；关掉时这条轴既不退战、也不会去压
        界面轴（只观察、只落日志）。
        """
        if not self.enemy_axis_enabled or self._searching:
            return ""
        if self._enemy_last_seen is None:
            return ""
        elapsed = time.monotonic() - self._enemy_last_seen
        if elapsed < self.enemy_gone_confirm_s:
            return ""
        self.logger.debug(
            "敌方血条 %.1fs 没再出现 ≥ 确认窗口 %.1fs",
            elapsed,
            self.enemy_gone_confirm_s,
        )
        self.logger.info("敌人已清空，退出战斗")
        return "enemy_gone"

    def _check_hard_limit(self) -> str:
        """硬上限看门狗：单场超过 combat_hard_limit_s 就异常退战，交回低代码。"""
        if self._combat_started_at == 0.0:
            return ""
        elapsed = time.monotonic() - self._combat_started_at
        if elapsed < self.combat_hard_limit_s:
            return ""
        self.logger.warning(
            "战斗已持续 %.0fs 超过硬上限 %.0fs，异常退战（不播报，交回低代码）",
            elapsed,
            self.combat_hard_limit_s,
        )
        return "watchdog"

    def _log_axes(self) -> None:
        """每 AXIS_LOG_INTERVAL_S 打一行三轴状态，排障时一眼看出是哪条轴断的。"""
        now = time.monotonic()
        if now - self._axis_log_at < self.AXIS_LOG_INTERVAL_S:
            return
        self._axis_log_at = now
        enemy = (
            "未见过"
            if self._enemy_last_seen is None
            else (
                f"W={self._enemy_bar_white}/R={self._enemy_bar_red}"
                f"@{now - self._enemy_last_seen:.0f}s前"
            )
        )
        dodge = (
            "未见过"
            if self._last_dodge_seen_time is None
            else f"{now - self._last_dodge_seen_time:.0f}s前"
        )
        self.logger.debug(
            "战斗轴: ui=%s(丢失 %.0fs) 闪避键=%s 敌方=%s 我方hp=%s 时长=%.0fs",
            "T" if self.combat_ui_visible else "F",
            now - self._last_in_combat_time,
            dodge,
            enemy,
            self.field.hp_current,
            now - self._combat_started_at if self._combat_started_at else 0.0,
        )

    def _check_dodge_watchdog(self) -> str:
        """
        闪避键看护：每个 tick 看一次底部闪避键，两条判据共用这一次识别。

        为什么用闪避键：它和战斗 HUD 同生共死。战斗结束后死亡/重启/结算面板常常压不住
        右上角「战斗中」模板（`in_combat` 仍然命中），但底部按钮一定会消失；这就是
        框架在已经结束的战斗上一直空打的根因（厄愿潮声单人死亡实测空转 82 秒）。

        两条判据：
        - **连续 COMBAT_DODGE_LOST_TICKS（默认 30）个 tick 看不到**：不看角色 `phase`。
          角色卡在某个非 idle 阶段（大招/核心循环）时永远不会回到 idle，只按 idle 取样的
          老判据在那种卡死场景里一发都不触发，所以计数只看 tick，不看 phase。
        - **idle 下的秒级兜底**：从「最后一次看到闪避键」算起超过 COMBAT_IDLE_DODGE_TIMEOUT
          （默认 20s）。tick 长度随手法在几十毫秒到一秒间浮动，30 个 tick 可能只覆盖十秒，
          这条保证「无论如何 20 秒内一定会再判一次」。

        读不到 ≠ 战斗结束：整场都没见过闪避键（模板不匹配、分辨率/UI 布局不符）时两条判据
        都不触发，宁可少退一次也不在那个模式下误伤。
        """
        if self.frame is None:
            return ""

        now = time.monotonic()
        if is_dodge_button_visible(self.context, self.frame):
            self._last_dodge_seen_time = now
            self._dodge_missing_ticks = 0
            return ""

        if self._last_dodge_seen_time is None:
            # 整场都没见过闪避键（资源模板不匹配等），不据此退战
            return ""

        self._dodge_missing_ticks += 1
        if self._dodge_missing_ticks >= self.dodge_lost_ticks:
            self.logger.debug(
                "闪避键连续 %d 个 tick 未命中 ≥ 阈值 %d",
                self._dodge_missing_ticks,
                self.dodge_lost_ticks,
            )
            self.logger.info("战斗界面已消失，退出战斗")
            return "combat_ui_lost"

        role = self.get_current_role()
        if role is not None and role.phase != "idle":
            return ""

        elapsed = now - self._last_dodge_seen_time
        if elapsed < self.idle_dodge_timeout:
            return ""

        self.logger.debug(
            "闪避键 %.1fs 未命中 ≥ 阈值 %.1fs",
            elapsed,
            self.idle_dodge_timeout,
        )
        self.logger.info("战斗界面已消失，退出战斗")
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
