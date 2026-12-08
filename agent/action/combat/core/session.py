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

import math
import re
import time
from collections import deque

import numpy as np
from typing import TYPE_CHECKING, Any

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.enemy_bar_vision import enemy_bar_levels, enemy_bar_visible
from action.combat.actions.key_prompt_vision import KeyPrompt, find_key_prompt
from action.combat.core.field import FieldTracker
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

    # 按键提示：场景里弹出天蓝色圆形图标 + 按键文字（如 LeftCtrl+Q）时按对应组合键；
    # 按了仍在就换 Ctrl 的左键键码再试，最后直接点图标。
    KEY_PROMPT_ENABLED = True
    KEY_PROMPT_RETRY_S = 0.8
    KEY_PROMPT_DEFAULT = "LeftCtrl+Q"
    # 门的提示打怪途中也会弹：没有活着的敌人 KEY_PROMPT_CLEAR_S 秒，
    # 或 KEY_PROMPT_NOHIT_S 秒没打中（没出现「连击」）才互动
    KEY_PROMPT_CLEAR_S = 1.5
    KEY_PROMPT_NOHIT_S = 4.0  # OCR 读不出时按这个（目前唯一见过的提示）
    KEY_PROMPT_OCR_NODE = "按键提示文字"
    KEY_PROMPT_DOWN_NODE = "按键提示_按下"
    KEY_PROMPT_UP_NODE = "按键提示_松开"
    KEY_PROMPT_CLICK_KEY_NODE = "按键提示_点按"
    KEY_PROMPT_CLICK_NODE = "点击按键提示"
    # 修饰键名 → (VK 通用码, VK 左键码)
    _MODIFIER_VK = {"CTRL": (17, 162), "SHIFT": (16, 160), "ALT": (18, 164)}
    _NAMED_VK = {"SPACE": 32, "TAB": 9, "ENTER": 13, "ESC": 27}

    # 探索走位：顶部敌人血条连续 EXPLORE_AFTER_S 秒不见（清完一波、下一波要走到场地
    # 中间才刷）时，停止原地普攻，先按锁定（远处有敌人会把镜头转过去），再按
    # 「前→右→后→左」方形螺旋走动，每走一段边走边看，血条一出现立刻停下回到战斗。
    EXPLORE_ENABLED = True
    EXPLORE_AFTER_S = 4.0
    EMPTY_BAR_PX = 5  # 白 + 黄低于这个值视为空血条（不算敌人）
    EXPLORE_START_GRACE_S = 8.0  # 刚进战给敌人刷出的时间
    EXPLORE_LEG_BASE_S = 1.2  # 螺旋每段时长 = 基数 × (1,1,2,2,3,3,4,4…)
    EXPLORE_LEG_MAX_S = 5.0
    EXPLORE_POLL_S = 0.25
    # (按下节点, 松开节点)：Win32 为 W/D/S/A 键；ADB 端未定义这些节点时自动停用
    EXPLORE_DIRECTIONS: tuple[tuple[str, str, str], ...] = (
        ("前", "按下前进", "松开前进"),
        ("右", "按下右移", "松开右移"),
        ("后", "按下后退", "松开后退"),
        ("左", "按下左移", "松开左移"),
    )
    # 打不到人（隔墙锁定、只有剑气等远程零星命中）：看最近 UNSTICK_WINDOW_S 秒
    # 敌人血条掉了多少，少于「本场最好 × UNSTICK_REL_LOSS」或 UNSTICK_MIN_LOSS_PX
    # （满条约 475 px）就绕路。每段先锁定（镜头对准目标），按 (方向, 秒) 走。
    UNSTICK_WINDOW_S = 8.0
    UNSTICK_MIN_LOSS_PX = 8
    UNSTICK_REL_LOSS = 0.25
    UNSTICK_CONFIRM_S = 4.0  # 首次绕路前，掉血慢要再持续这么久
    # 回血检测（Boss 脱战 / 没被有效攻击时会把血回满）：白色血量比回看窗口最低点高出
    # UNSTICK_HEAL_PX 即为回血；最低点 ≤ UNSTICK_LAYER_EMPTY_PX 时算打穿一层，不算回血
    UNSTICK_HEAL_PX = 30
    UNSTICK_LAYER_EMPTY_PX = 40
    UNSTICK_HEAL_LOOKBACK_S = 10.0
    UNSTICK_HEAL_MEMORY_S = 20.0
    # 进战后头几秒不判断（敌人刚出现时血条有从空涨满的动画）
    UNSTICK_START_GRACE_S = 8.0
    # 单次读数白条暴涨超过这么多 = 换了目标（打死一个怪、锁定跳到下一个满血的），
    # 清空记录重来；真正的回血是分多次慢慢涨的
    UNSTICK_SWITCH_JUMP_PX = 120
    UNSTICK_SWITCH_SETTLE_S = 1.5
    # 「连击」判断：有血条但这么久没看到左侧「连击」= 一下都没打中（打空气 / 打墙）
    COMBO_NODE = "连击计数"
    COMBO_CHECK_INTERVAL_S = 1.0
    UNSTICK_NOHIT_S = 6.0
    UNSTICK_NOHIT_NEXT_S = 5.0  # 已在绕路时，下一段的等待
    # 血条闪烁：最近 EXPLORE_AFTER_S 秒血条出现比例低于该值就去找怪；
    # 血条连续消失超过 BAR_LOST_CLEAR_S 才清空掉血记录
    EXPLORE_VIS_RATIO = 0.25
    # 「找门关卡」：刚进副本时中部会闪一下「靠近传送门，交互传送」，之后不再出现。
    # 识别到就记下（类级，跨战斗保留），清怪后的探索每段走得更远、覆盖整个场地；
    # 右上角计时 < LEVEL_START_MAX_S 视为刚进新副本，先清掉上一个副本的标记。
    LEVEL_TIMER_NODE = "关卡计时"
    DOOR_HINT_NODE = "找门关卡提示"
    DOOR_HINT_WINDOW_S = 15.0
    LEVEL_START_MAX_S = 10
    DOOR_EXPLORE_LEG_BASE_S = 2.0
    DOOR_EXPLORE_LEG_MAX_S = 8.0
    door_level = False  # 类级：当前副本是否为找门关卡
    # 脚底圆圈外侧的白色箭头指向（未锁定 / 画面外的）敌人。没有顶部血条时每秒最多找一次，
    # 看到就朝箭头方向走、不再螺旋乱走。箭头会隔墙指向门另一边的怪，所以：
    # 不用它拦进门；朝它连续走超过 ARROW_MAX_CHASE_S 仍没锁到敌人，就不再跟、改回螺旋探索。
    ARROW_NODE = "敌人方向箭头"
    ARROW_CHECK_INTERVAL_S = 1.0
    ARROW_MEMORY_S = 2.0
    ARROW_FOOT = (640, 630)  # 角色脚下参考点（管线坐标）
    ARROW_RX, ARROW_RY = 123, 64  # 脚底椭圆半轴，用来把箭头位置换算成角度
    ARROW_STEP_S = 1.0
    ARROW_MAX_CHASE_S = 4.0
    # 「前往目标点」：左上角出现该提示时，找场景里的 NOTICE 标记朝它走（找不到再螺旋探索）
    GOAL_TEXT_NODE = "前往目标点"
    GOAL_MARKER_NODE = "目标点标记"
    GOAL_CHECK_INTERVAL_S = 1.0
    GOAL_CENTER_X = 640
    GOAL_ALIGN_PX = 120  # 标记偏离画面中线超过这么多就先左右平移
    # 平移小步微调：离标记越近同样时长在画面上移得越多，0.3 s 起步会来回摆
    GOAL_STRAFE_MAX_S = 0.4
    GOAL_STRAFE_MIN_S = 0.12
    GOAL_STRAFE_PX_PER_S = 900.0
    # 偶尔识别不到标记时先沿刚才的方向继续走，连续这么多次找不到才退回螺旋探索
    GOAL_MISS_TOLERANCE = 3
    GOAL_FORWARD_S = 2.0
    # 全屏模板匹配 18 档要 3~5 s：只搜地面以上；找到后下次只在上次位置附近找
    GOAL_SEARCH_ROI = (0, 40, 1280, 480)
    GOAL_TRACK_RADIUS = 160
    # 模板命中后的颜色校验：框内白色边框、橙色图案至少占这么多
    GOAL_MIN_WHITE = 0.08
    GOAL_MIN_ORANGE = 0.015  # 远处小标记橙色只占 0.02~0.03；纯色背景误判为 0
    BAR_LOST_CLEAR_S = 1.5
    # 排查用：战斗中每 FRAME_DUMP_INTERVAL_S 秒存一张小图到 debug/combat_frames（保留最近 N 张）
    FRAME_DUMP_ENABLED = False  # 排查时改为 True
    FRAME_DUMP_INTERVAL_S = 2.0
    FRAME_DUMP_KEEP = 150
    UNSTICK_PATTERN: tuple[tuple[str, float], ...] = (
        ("左", 1.5),
        ("前", 1.5),
        ("右", 3.0),
        ("前", 1.5),
        ("左", 4.5),
        ("前", 2.0),
        ("右", 6.0),
        ("后", 2.0),
    )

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
        self._key_prompt_attempts = 0
        self._key_prompt_next_at = 0.0
        self._key_prompt_deferred = False
        self._bar_hist: deque[tuple[float, int, int]] = deque()
        self._good_losses: deque[int] = deque(maxlen=15)
        self._unstick_log_at = 0.0
        self._low_loss_since: float | None = None
        self._last_heal_at = -1e9
        self._vis_hist: deque[tuple[float, bool]] = deque()
        self._target_since = 0.0
        self._last_combo_seen = 0.0
        self._combo_checked_at = 0.0
        self._unstick_walk_end = 0.0
        self._frame_dump_at = 0.0
        self._goal_checked_at = 0.0
        self._goal_visible = False
        self._goal_last_pos: tuple[int, int] | None = None
        self._goal_misses = 0
        self._goal_last_move: tuple[str, float] | None = None
        self._level_hint_until = 0.0
        self._arrow_checked_at = 0.0
        self._last_arrow_seen = -1e9
        self._arrow_angle: float | None = None
        self._arrow_chase_s = 0.0
        self._level_hint_checked_at = 0.0
        self._level_timer_read = False
        self._combo_ever_seen = False
        self._unstick_leg = 0
        self._walk_found_enemy = False
        self._walk_found_prompt = False
        self._explore_disabled = False
        self._explore_leg = 0
        self._last_enemy_seen = 0.0
        self._exploring = False

        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger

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
        self._explore_leg = 0
        self._last_enemy_seen = 0.0
        self._exploring = False
        self._key_prompt_attempts = 0
        self._key_prompt_next_at = 0.0
        self._level_hint_until = self._combat_started_at + self.DOOR_HINT_WINDOW_S
        self._level_timer_read = False
        self._bar_hist.clear()
        self._low_loss_since = None
        self._good_losses: deque[int] = deque(maxlen=15)
        self._unstick_log_at = 0.0
        self._last_heal_at = -1e9
        self._vis_hist.clear()
        self._target_since = 0.0
        self._last_combo_seen = 0.0
        self._combo_checked_at = 0.0
        self._unstick_walk_end = 0.0
        self._unstick_leg = 0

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
                self._dump_frame()
                self._update_level_hints()
                self._update_retreat()
                exit_reason = self._check_combat_presence()
                if exit_reason:
                    self.out_of_combat_reason = exit_reason
                    break

                # 每 tick 只采样一次血量（当前/上限），上限没变就绝不认人；
                # 上限变了（自己换人 / 角色阵亡后游戏自动换人）才对一次身份。
                self.field.sample_hp()
                if self._handle_key_prompt():
                    pass  # 本 tick 用于处理按键提示
                elif not self.field.process() and not self._maybe_explore():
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

    # ── 按键提示：识别天蓝色圆形图标，读按键文字并按下（动作在低代码里按平台定义） ──

    def _handle_key_prompt(self) -> bool:
        """有按键提示就处理；True 表示本 tick 已用于处理提示（调用方跳过 perform）。"""
        if not self.KEY_PROMPT_ENABLED or self.frame is None:
            return False
        if not self.combat_ui_visible:
            return False
        try:
            prompt = find_key_prompt(self.frame)
        except Exception:  # noqa: BLE001 - 感知失败不影响战斗
            self.logger.exception("按键提示检测失败")
            return False
        if prompt is None:
            if self._key_prompt_attempts:
                self.logger.info(
                    "按键提示已消失（共尝试 %d 次）", self._key_prompt_attempts
                )
            self._key_prompt_attempts = 0
            self._key_prompt_next_at = 0.0
            self._key_prompt_deferred = False
            return False

        now = time.monotonic()
        if not self._key_prompt_allowed(now, self.frame):
            if not self._key_prompt_deferred:
                self._key_prompt_deferred = True
                self.logger.info("出现按键提示（门 / 机关），但还在打怪，先打完再互动")
            return False  # 正常战斗
        if self._key_prompt_deferred:
            self._key_prompt_deferred = False
            self.logger.info("附近没有在打的敌人了，处理按键提示")
        if now < self._key_prompt_next_at:
            return True  # 刚按过，等游戏反应，不普攻打断
        self._key_prompt_next_at = now + self.KEY_PROMPT_RETRY_S
        attempt = self._key_prompt_attempts
        self._key_prompt_attempts += 1

        text = self._read_key_prompt_text(prompt)
        # 小字 OCR 不总可靠：解析不出就按默认组合键（目前见过的都是 LeftCtrl+Q）
        combo = self._parse_key_combo(text) if text else None
        if combo is None:
            combo = self._parse_key_combo(self.KEY_PROMPT_DEFAULT)
        self.logger.info(
            "识别到按键提示 @(%d,%d) 文字=%r → 第 %d 次处理",
            prompt.cx,
            prompt.cy,
            text,
            attempt + 1,
        )

        # 第 1、2 次用通用 VK（Ctrl=17），第 3、4 次用左键 VK（LCtrl=162），
        # 之后每次先按键再点图标
        use_left_vk = attempt in (2, 3)
        pressed = combo is not None and self._press_combo(combo, use_left_vk)
        if not pressed or attempt >= 4:
            self._click_key_prompt(prompt)
        return True

    def _key_prompt_allowed(self, now: float, frame: Any) -> bool:
        """
        门的互动提示在打怪途中靠近门也会弹出，提前按会把没打完的怪丢下直接传送。
        只有「附近没有活着的敌人」或「最近 KEY_PROMPT_NOHIT_S 秒一下都没打中」
        （如 Boss 躲到门后打不到）时才互动。
        """
        if self._recently_hit(now, self.KEY_PROMPT_NOHIT_S):
            # 最近还在打中东西：附近有怪（可能只是没被锁定，顶部没有血条）
            return False
        if frame is not None and not self._enemy_visible(frame):
            if now - self._last_enemy_seen >= self.KEY_PROMPT_CLEAR_S:
                return True  # 没有活着的敌人（或只剩空血槽），也没在打中东西
        if self._combo_ever_seen:
            return True  # 有血条但 KEY_PROMPT_NOHIT_S 秒没打中（如 Boss 躲到门后）
        # 从没见过「连击」（无法判断有没有打中）：已经在绕路说明打不到，允许互动
        return self._unstick_leg > 0

    def _recently_hit(self, now: float, within: float) -> bool:
        """最近 within 秒内看到过「连击」= 正在打中东西，附近肯定有怪。"""
        return self._combo_ever_seen and now - self._last_combo_seen < within

    def _read_key_prompt_text(self, prompt: KeyPrompt) -> str:
        """OCR 读图标正下方的按键文字（如 LeftCtrl+Q）；读不出返回空串。"""
        # 实测标签紧贴圆盘下沿：y 从 cy+radius-2 起、高 22 时识别最稳
        roi = [
            max(prompt.cx - 48, 0),
            min(prompt.cy + prompt.radius - 2, 698),
            96,
            22,
        ]
        try:
            detail = self.context.run_recognition(
                self.KEY_PROMPT_OCR_NODE,
                self.frame,
                {self.KEY_PROMPT_OCR_NODE: {"recognition": {"param": {"roi": roi}}}},
            )
        except Exception:  # noqa: BLE001
            self.logger.exception("按键提示 OCR 失败")
            return ""
        if not detail or not detail.hit or detail.best_result is None:
            return ""
        return str(getattr(detail.best_result, "text", "") or "")

    @classmethod
    def _parse_key_combo(cls, text: str) -> tuple[list[str], int] | None:
        """
        「LeftCtrl+Q」→ (["CTRL"], 81)。OCR 常把 l 认成 I / 1，先规整再解析；
        解析不出主键（如鼠标提示）返回 None。
        """
        norm = (
            text.upper()
            .replace(" ", "")
            .replace("CTRI", "CTRL")
            .replace("CTR1", "CTRL")
            .replace("CTRL|", "CTRL")
            .replace("＋", "+")
        )
        modifiers: list[str] = []
        main_vk: int | None = None
        for token in filter(None, norm.split("+")):
            matched = next((m for m in cls._MODIFIER_VK if m in token), None)
            if matched:
                modifiers.append(matched)
                continue
            named = next((v for k, v in cls._NAMED_VK.items() if k in token), None)
            if named is not None:
                main_vk = named
            elif len(token) == 1 and token.isalnum():
                # 实测 OCR 偶尔把 Q 认成 O / 0
                main_vk = ord("Q") if token in ("O", "0") else ord(token)
        if main_vk is None:
            return None
        return modifiers, main_vk

    def _press_combo(self, combo: tuple[list[str], int], use_left_vk: bool) -> bool:
        modifiers, main_vk = combo
        held: list[int] = []
        ok = True
        try:
            for mod in modifiers:
                vk = self._MODIFIER_VK[mod][1 if use_left_vk else 0]
                self.context.override_pipeline(
                    {self.KEY_PROMPT_DOWN_NODE: {"action": {"param": {"key": vk}}}}
                )
                if not self._run_move_node(self.KEY_PROMPT_DOWN_NODE):
                    ok = False
                    break
                held.append(vk)
            if ok:
                time.sleep(0.05)
                self.context.override_pipeline(
                    {self.KEY_PROMPT_CLICK_KEY_NODE: {"action": {"param": {"key": main_vk}}}}
                )
                ok = self._run_move_node(self.KEY_PROMPT_CLICK_KEY_NODE)
                time.sleep(0.05)
        finally:
            for vk in reversed(held):
                self.context.override_pipeline(
                    {self.KEY_PROMPT_UP_NODE: {"action": {"param": {"key": vk}}}}
                )
                self._run_move_node(self.KEY_PROMPT_UP_NODE)
        self.frame = None
        if ok:
            self.logger.info(
                "按下组合键: %s+%s",
                "+".join(modifiers) or "-",
                chr(main_vk) if 48 <= main_vk <= 90 else main_vk,
            )
        return ok

    def _click_key_prompt(self, prompt: KeyPrompt) -> None:
        self.context.override_pipeline(
            {
                self.KEY_PROMPT_CLICK_NODE: {
                    "action": {"param": {"target": [prompt.cx, prompt.cy, 1, 1]}}
                }
            }
        )
        if self._run_move_node(self.KEY_PROMPT_CLICK_NODE):
            self.logger.info("点击按键提示图标 @(%d,%d)", prompt.cx, prompt.cy)
        self.frame = None

    # ── 探索走位：附近没敌人时走动找怪 / 触发下一波（动作在低代码里按平台定义） ──

    def _enemy_visible(self, image: Any) -> bool:
        """有「活着的」敌人血条。只剩空血槽（白 + 黄 < EMPTY_BAR_PX，如 Boss 躲进门里
        无敌时）不算敌人，否则会一直推迟找门 / 找怪、原地打空气。"""
        try:
            levels = enemy_bar_levels(image)
            return levels is not None and levels[0] + levels[1] >= self.EMPTY_BAR_PX
        except Exception:  # noqa: BLE001 - 感知失败按「有敌人」处理，不乱走
            self.logger.exception("敌人血条检测失败")
            return True

    def _run_move_node(self, node: str) -> bool:
        """运行移动节点；节点缺失或执行失败返回 False。"""
        try:
            detail = self.context.run_action(node)
        except Exception:  # noqa: BLE001
            self.logger.exception("走位动作失败: %s", node)
            return False
        if detail is None or getattr(detail, "success", True) is False:
            return False
        return True

    def _update_level_hints(self) -> None:
        """进战后 DOOR_HINT_WINDOW_S 秒内每秒看一次：右上角计时（判断是否刚进新副本）
        和中部「靠近传送门」提示（判断找门关卡）。"""
        now = time.monotonic()
        if self.frame is None or now >= self._level_hint_until:
            return
        if now - self._level_hint_checked_at < 1.0:
            return
        self._level_hint_checked_at = now
        if not self._level_timer_read:
            secs = self._read_level_timer()
            if secs is not None:
                self._level_timer_read = True
                if secs < self.LEVEL_START_MAX_S and CombatTask.door_level:
                    self.logger.info("右上角计时 %ds，进入新副本，清除找门关卡标记", secs)
                    CombatTask.door_level = False
        if CombatTask.door_level:
            return
        try:
            detail = self.context.run_recognition(self.DOOR_HINT_NODE, self.frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("找门关卡提示 OCR 失败")
            return
        if detail and detail.hit:
            CombatTask.door_level = True
            self.logger.info("识别到「靠近传送门」：本副本为找门关卡，清怪后扩大探索范围")

    def _read_level_timer(self) -> int | None:
        """读右上角计时（mm:ss）→ 秒；读不出返回 None。OCR 偶尔拆成「02:」「:04」两段。"""
        try:
            detail = self.context.run_recognition(self.LEVEL_TIMER_NODE, self.frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("关卡计时 OCR 失败")
            return None
        if not detail or not detail.hit:
            return None
        results = getattr(detail, "filtered_results", None) or getattr(detail, "all_results", None) or []
        parts = sorted(results, key=lambda r: r.box[0])
        text = "".join(str(getattr(r, "text", "")) for r in parts).replace("::", ":")
        m = re.search(r"(\d{1,2}):(\d{2})", text)
        if not m:
            return None
        return int(m.group(1)) * 60 + int(m.group(2))

    def _update_arrow(self, now: float) -> None:
        """每 ARROW_CHECK_INTERVAL_S 秒找一次脚底的敌人方向箭头，记下时间和角度。"""
        if now - self._arrow_checked_at < self.ARROW_CHECK_INTERVAL_S or self.frame is None:
            return
        self._arrow_checked_at = now
        try:
            detail = self.context.run_recognition(self.ARROW_NODE, self.frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("敌人方向箭头识别失败")
            return
        if not detail or not detail.hit or detail.best_result is None:
            return
        try:
            x, y, w, h = (int(v) for v in detail.best_result.box)
        except (TypeError, ValueError):
            return
        fx, fy = self.ARROW_FOOT
        cx, cy = x + w / 2.0, y + h / 2.0
        # 地面椭圆：上 = 前方，下 = 身后，左右 = 左右；角度 0° 为右，逆时针
        angle = math.degrees(
            math.atan2(-(cy - fy) / self.ARROW_RY, (cx - fx) / self.ARROW_RX)
        ) % 360.0
        if now - self._last_arrow_seen >= self.ARROW_MEMORY_S:
            # 已放弃跟随（多半在墙 / 门另一边）后不再刷 info 日志
            log = self.logger.info if self._arrow_chase_s < self.ARROW_MAX_CHASE_S else self.logger.debug
            log("脚底出现敌人方向箭头（约 %.0f°），朝该方向找怪", angle)
        self._last_arrow_seen = now
        self._arrow_angle = angle

    def _arrow_recent(self, now: float) -> bool:
        return now - self._last_arrow_seen < self.ARROW_MEMORY_S

    @staticmethod
    def _arrow_direction(angle: float) -> str:
        if angle >= 315 or angle < 45:
            return "右"
        if angle < 135:
            return "前"
        if angle < 225:
            return "左"
        return "后"

    def _goal_arrow_step(self) -> bool:
        """前往目标点、但画面里看不到 NOTICE 标记时，朝脚底箭头走一小段。
        不按锁定（会重置镜头），也不受 ARROW_MAX_CHASE_S 限制（这时箭头指的是目标点）。"""
        angle = self._arrow_angle if self._arrow_angle is not None else 90.0
        label = self._arrow_direction(angle)
        self.logger.debug(
            "前往目标点: 画面里没有标记，朝脚底箭头（%.0f°）向%s走 %.1fs",
            angle,
            label,
            self.ARROW_STEP_S,
        )
        press_node, release_node = self._direction_nodes(label)
        self._walk_found_enemy = False
        if not self._walk(
            press_node,
            release_node,
            self.ARROW_STEP_S,
            stop_on_enemy=True,
            stop_on_goal_gone=True,
        ):
            return False
        if self._walk_found_enemy:
            self.logger.info("前往目标点途中发现敌人，停下战斗")
            self._last_enemy_seen = time.monotonic()
        return True

    def _arrow_step(self) -> bool:
        """朝箭头指的方向走一小段（先锁定：敌人在范围内会直接锁上）。"""
        self._run_move_node("锁定视角")
        time.sleep(0.15)
        if self._enemy_visible(self._capture_frame()):
            self._last_enemy_seen = time.monotonic()
            return True
        angle = self._arrow_angle if self._arrow_angle is not None else 90.0
        label = self._arrow_direction(angle)
        self._arrow_chase_s += self.ARROW_STEP_S
        if self._arrow_chase_s >= self.ARROW_MAX_CHASE_S:
            self.logger.info(
                "朝箭头走了 %.0fs 仍没锁到敌人（可能在墙 / 门另一边），改回螺旋探索",
                self._arrow_chase_s,
            )
        self.logger.debug("朝敌人方向箭头（%.0f°）向%s走 %.1fs", angle, label, self.ARROW_STEP_S)
        press_node, release_node = self._direction_nodes(label)
        self._walk_found_enemy = False
        if not self._walk(press_node, release_node, self.ARROW_STEP_S, stop_on_enemy=True):
            return False
        if self._walk_found_enemy:
            self._last_enemy_seen = time.monotonic()
        return True

    def _goal_text_on(self, frame: Any) -> bool:
        """这一帧左上角是否显示「前往目标点」；OCR 出错按「还在」处理（不误停）。"""
        try:
            detail = self.context.run_recognition(self.GOAL_TEXT_NODE, frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("「前往目标点」OCR 失败")
            return True
        return bool(detail and detail.hit)

    def _goal_arrived(self, now: float) -> None:
        if self._goal_visible:
            self.logger.info("「前往目标点」提示消失，已到达目标点，停止前往")
        self._goal_visible = False
        self._goal_checked_at = now
        self._goal_last_move = None
        self._goal_last_pos = None
        self._goal_misses = 0

    def _goal_text_visible(self, now: float) -> bool:
        """左上角是否显示「前往目标点」（每 GOAL_CHECK_INTERVAL_S 秒 OCR 一次）。"""
        if now - self._goal_checked_at < self.GOAL_CHECK_INTERVAL_S or self.frame is None:
            return self._goal_visible
        self._goal_checked_at = now
        try:
            detail = self.context.run_recognition(self.GOAL_TEXT_NODE, self.frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("「前往目标点」OCR 失败")
            return False
        visible = bool(detail and detail.hit)
        if not visible and self._goal_visible:
            self._goal_arrived(now)
            return False
        if visible and not self._goal_visible:
            self.logger.info("出现「前往目标点」，找 NOTICE 标记前往")
            self._goal_misses = 0
            self._goal_last_move = None
            self._goal_last_pos = None
        self._goal_visible = visible
        return visible

    def _find_goal_marker(self, frame: Any) -> tuple[int, int] | None:
        """模板匹配 NOTICE 标记 + 颜色校验，返回标记中心（管线坐标）。"""
        last = self._goal_last_pos
        rois = []
        if last is not None:  # 先在上次位置附近找（小范围，快）
            r = self.GOAL_TRACK_RADIUS
            x0, y0 = max(0, last[0] - r), max(0, last[1] - r)
            rois.append([x0, y0, min(1280, last[0] + r) - x0, min(720, last[1] + r) - y0])
        rois.append(list(self.GOAL_SEARCH_ROI))
        detail = None
        for roi in rois:
            try:
                detail = self.context.run_recognition(
                    self.GOAL_MARKER_NODE,
                    frame,
                    {self.GOAL_MARKER_NODE: {"recognition": {"param": {"roi": roi}}}},
                )
            except Exception:  # noqa: BLE001
                self.logger.exception("目标点标记识别失败")
                return None
            if detail and detail.hit and detail.best_result is not None:
                break
        if not detail or not detail.hit or detail.best_result is None:
            self._goal_last_pos = None
            return None
        try:
            x, y, w, h = (int(v) for v in detail.best_result.box)
        except (TypeError, ValueError):  # 识别结果异常：当作没找到，不中断战斗
            self._goal_last_pos = None
            return None
        roi = np.asarray(frame)[y : y + h, x : x + w, :3].astype(np.int16)
        if roi.size == 0:
            return None
        b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
        mn, mx = roi.min(axis=2), roi.max(axis=2)
        white = float(((mn > 185) & ((mx - mn) < 50)).mean())
        orange = float(((r > 165) & (g < 155) & (b < 135) & ((r - g) > 55)).mean())
        if white < self.GOAL_MIN_WHITE or orange < self.GOAL_MIN_ORANGE:
            self.logger.debug(
                "目标点模板命中但颜色不符（白 %.2f 橙 %.2f），忽略", white, orange
            )
            self._goal_last_pos = None
            return None
        self._goal_last_pos = (x + w // 2, y + h // 2)
        return self._goal_last_pos

    def _goal_step(self) -> bool | None:
        """朝 NOTICE 标记走一步：偏左 / 右先平移对正，再往前走。
        找不到标记返回 None（调用方退回螺旋探索）。"""
        target = self._find_goal_marker(self.frame)
        if target is None:
            self._goal_misses += 1
            last = self._goal_last_move
            if last is None or self._goal_misses > self.GOAL_MISS_TOLERANCE:
                # 标记不在画面里（如在身后）或连续丢失：退回螺旋探索
                self._goal_last_move = None
                return None
            # 刚刚还看得到（可能走近后标记出了画面 / 单帧没认出）：沿刚才的方向再走一步
            label, duration = last
            self.logger.debug(
                "前往目标点: 暂时没认出标记（第 %d 次），沿刚才方向向%s走 %.1fs",
                self._goal_misses,
                label,
                duration,
            )
        else:
            self._goal_misses = 0
            cx, cy = target
            dx = cx - self.GOAL_CENTER_X
            if abs(dx) > self.GOAL_ALIGN_PX:
                label = "左" if dx < 0 else "右"
                duration = min(
                    self.GOAL_STRAFE_MAX_S,
                    max(self.GOAL_STRAFE_MIN_S, abs(dx) / self.GOAL_STRAFE_PX_PER_S),
                )
            else:
                label, duration = "前", self.GOAL_FORWARD_S
            self._goal_last_move = (label, duration if label == "前" else 0.6)
            self.logger.debug(
                "前往目标点: 标记在 (%d,%d)，向%s走 %.2fs", cx, cy, label, duration
            )
        press_node, release_node = self._direction_nodes(label)
        self._walk_found_enemy = False
        if not self._walk(
            press_node, release_node, duration, stop_on_enemy=True, stop_on_goal_gone=True
        ):
            return False
        if self._walk_found_enemy:
            self.logger.info("前往目标点途中发现敌人，停下战斗")
            self._last_enemy_seen = time.monotonic()
        return True

    def _maybe_unstick(self, now: float) -> bool:
        """
        有血条但打不到 / 打不动（隔墙锁到对面的怪、只有剑气零星命中、Boss 脱战回血）：
        1. 回血：白色血量从中间位置涨回去（不是打穿一层后从 0 回满）→ 说明没在有效输出，
           立即绕路（不等确认）。
        2. 掉血慢：最近 UNSTICK_WINDOW_S 秒（白 + 黄）掉得少于「本场正常输出基准
           × UNSTICK_REL_LOSS」或 UNSTICK_MIN_LOSS_PX，再持续 UNSTICK_CONFIRM_S 就绕路。
        绕路：锁定后按 UNSTICK_PATTERN 走一段，走完清空记录重新判断；最近
        UNSTICK_HEAL_MEMORY_S 秒内回过血就不把段数归零，让绕路幅度逐段加大。
        True 表示本 tick 已用于走位。
        """
        try:
            levels = enemy_bar_levels(self.frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("敌人血条长度读取失败")
            return False
        if levels is None:
            return False
        hist = self._bar_hist
        if now - self._combat_started_at < self.UNSTICK_START_GRACE_S:
            # 进战缓冲期：血条有从空涨满的动画，读数不进记录（否则缓冲一结束就被当成回血）
            self._update_combo(now)
            return False
        if hist and levels[0] - hist[-1][1] >= self.UNSTICK_SWITCH_JUMP_PX:
            # 白条一次暴涨 = 换了目标 / 打穿一层，不是回血：清空重来
            self.logger.debug(
                "敌人血条 %d→%d px 暴涨，视为换目标，重新计算", hist[-1][1], levels[0]
            )
            hist.clear()
            self._target_since = now
            self._low_loss_since = None
        hist.append((now, levels[0], levels[1]))
        while hist and now - hist[0][0] > self.UNSTICK_HEAL_LOOKBACK_S:
            hist.popleft()
        self._update_combo(now)
        if not self.combat_ui_visible:
            return False
        if now - self._combat_started_at < self.UNSTICK_START_GRACE_S:
            return False
        if now - self._target_since < self.UNSTICK_SWITCH_SETTLE_S:
            return False

        # 一下都没打中：有血条但 UNSTICK_NOHIT_S 秒没看到「连击」
        nohit_wait = self.UNSTICK_NOHIT_NEXT_S if self._unstick_leg else self.UNSTICK_NOHIT_S
        nohit_ref = max(
            self._last_combo_seen,
            self._combat_started_at + self.UNSTICK_START_GRACE_S,
            self._unstick_walk_end,
        )
        # 本次运行至少见过一次「连击」才启用（游戏隐藏了连击计数 / OCR 认不出时不乱走）
        if self._combo_ever_seen and now - nohit_ref >= nohit_wait:
            if self._unstick_leg == 0:
                self.logger.info(
                    "有敌人血条但 %.0fs 没看到「连击」（一下都没打中），可能在打空气 / 打墙，开始绕路",
                    now - nohit_ref,
                )
            return self._unstick_step()

        healed = self._detect_heal(hist)
        if healed is not None:
            low, cur = healed
            self._last_heal_at = now
            self.logger.info(
                "敌人回血 %d→%d px（不是打穿一层），可能隔墙 / 离太远没打到，开始绕路",
                low,
                cur,
            )
            return self._unstick_step()

        window = [x for x in hist if now - x[0] <= self.UNSTICK_WINDOW_S + 0.5]
        if now - hist[0][0] < self.UNSTICK_WINDOW_S or len(window) < 6:
            return False  # 窗口还没攒满
        loss = self._window_loss(window)
        recently_healed = now - self._last_heal_at < self.UNSTICK_HEAL_MEMORY_S
        if loss is None:  # 打穿了一层血，肯定打得到
            if not recently_healed:
                self._unstick_leg = 0
            self._low_loss_since = None
            return False
        # 基准 = 本场正常输出窗口掉血量的中位数（不用最大值，避免大招爆发把门槛抬太高）
        good = self._good_losses
        baseline = sorted(good)[len(good) // 2] if len(good) >= 3 else 0
        need = max(self.UNSTICK_MIN_LOSS_PX, self.UNSTICK_REL_LOSS * baseline)
        # 窗口每 tick 滑动、相邻读数高度重复：日志和基准样本都每 2 秒最多记一次
        sample = now - self._unstick_log_at >= 2.0
        if sample:
            self._unstick_log_at = now
            self.logger.debug(
                "近 %.0fs 敌人血条掉了 %d px（正常输出基准 %d px，低于 %.0f px 判为打不到）",
                self.UNSTICK_WINDOW_S,
                loss,
                baseline,
                need,
            )
        if loss >= need:
            self._low_loss_since = None
            if sample and loss >= self.UNSTICK_MIN_LOSS_PX and not recently_healed:
                good.append(loss)
            if self._unstick_leg and not recently_healed:
                self.logger.info(
                    "近 %.0fs 掉血 %s px 且没再回血，打得到了，结束绕路",
                    self.UNSTICK_WINDOW_S,
                    loss,
                )
                self._unstick_leg = 0
            return False
        if self._unstick_leg == 0:
            # 首次绕路前再确认 UNSTICK_CONFIRM_S：大招动画、Boss 短暂无敌等会停几秒掉血
            if self._low_loss_since is None:
                self._low_loss_since = now
            if now - self._low_loss_since < self.UNSTICK_CONFIRM_S:
                return False
            self.logger.info(
                "近 %.0fs 敌人血条只掉了 %s px（需 ≥%.0f），可能隔墙打不到，开始绕路",
                self.UNSTICK_WINDOW_S,
                loss,
                need,
            )
        return self._unstick_step()

    def _unstick_step(self) -> bool:
        """锁定后按 UNSTICK_PATTERN 走下一段；走完清空记录重新判断。"""
        leg = self._unstick_leg
        label, duration = self.UNSTICK_PATTERN[leg % len(self.UNSTICK_PATTERN)]
        press_node, release_node = self._direction_nodes(label)
        # 锁定让镜头对准目标，「前」就是朝它走，「左 / 右」是绕着它走
        self._run_move_node("锁定视角")
        time.sleep(0.15)
        self.logger.debug("绕路: 向%s走 %.1fs (第 %d 段)", label, duration, leg + 1)
        if not self._walk(press_node, release_node, duration, stop_on_enemy=False):
            return False
        if self._walk_found_prompt:
            self.logger.info("绕路途中出现按键提示（门 / 机关），停下处理")
        self._unstick_leg = leg + 1
        self._bar_hist.clear()
        self._low_loss_since = None
        self._unstick_walk_end = time.monotonic()
        return True

    def _update_combo(self, now: float) -> None:
        """每 COMBO_CHECK_INTERVAL_S 秒 OCR 一次左侧「连击」，看到就记下时间。"""
        if now - self._combo_checked_at < self.COMBO_CHECK_INTERVAL_S or self.frame is None:
            return
        self._combo_checked_at = now
        try:
            detail = self.context.run_recognition(self.COMBO_NODE, self.frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("连击 OCR 失败")
            return
        if detail and detail.hit:
            if not self._combo_ever_seen:
                self.logger.info("识别到「连击」计数，启用「一直没打中就绕路」判断")
            self._combo_ever_seen = True
            if self._unstick_leg and now - self._last_heal_at >= self.UNSTICK_HEAL_MEMORY_S:
                self.logger.info("看到「连击」，打中了，结束绕路")
                self._unstick_leg = 0
            self._last_combo_seen = now

    def _dump_frame(self) -> None:
        """排查用：每 FRAME_DUMP_INTERVAL_S 秒存一张 640×360 小图到 debug/combat_frames。"""
        if not self.FRAME_DUMP_ENABLED or self.frame is None:
            return
        now = time.monotonic()
        if now - self._frame_dump_at < self.FRAME_DUMP_INTERVAL_S:
            return
        self._frame_dump_at = now
        try:
            import os
            from PIL import Image

            folder = os.path.join("debug", "combat_frames")
            os.makedirs(folder, exist_ok=True)
            name = time.strftime("%H%M%S") + f"_{int(now * 1000) % 1000:03d}.jpg"
            import numpy as np

            rgb = np.ascontiguousarray(np.asarray(self.frame)[:, :, 2::-1])
            Image.fromarray(rgb).resize((640, 360)).save(
                os.path.join(folder, name), quality=70
            )
            files = sorted(f for f in os.listdir(folder) if f.endswith(".jpg"))
            for old in files[: -self.FRAME_DUMP_KEEP]:
                os.remove(os.path.join(folder, old))
        except Exception:  # noqa: BLE001 - 排查功能失败不影响战斗
            self.FRAME_DUMP_ENABLED = False
            self.logger.exception("战斗截图记录失败，已停用")

    @classmethod
    def _smoothed_hp(cls, hist) -> list[int]:
        """白色血量做 3 点中位数平滑，抗单帧误读。"""
        hps = [h for _, h, _ in hist]
        if len(hps) < 3:
            return hps
        return [sorted(hps[i - 1 : i + 2])[1] for i in range(1, len(hps) - 1)]

    @classmethod
    def _detect_heal(cls, hist) -> tuple[int, int] | None:
        """
        回血：平滑后的白色血量比回看窗口内最低点高出 UNSTICK_HEAL_PX，且最低点
        不接近 0（接近 0 再回满是打穿一层）。只看白色血量，黄条可能是会自动恢复的护甲条。
        返回 (最低点, 当前)；没回血返回 None。
        """
        sm = cls._smoothed_hp(hist)
        if len(sm) < 4:
            return None
        cur = sm[-1]
        low = min(sm[:-1])
        if low <= cls.UNSTICK_LAYER_EMPTY_PX:
            return None
        if cur - low >= cls.UNSTICK_HEAL_PX:
            return low, cur
        return None

    @classmethod
    def _window_loss(cls, hist) -> int | None:
        """
        窗口内掉了多少 px（白色血量回血为负；黄条只算减少）：首尾各取 3 次读数的
        中位数相减。白条从接近 0 一下回满（打穿一层血）返回 None。
        """
        hps = [h for _, h, _ in hist]
        if any(
            a <= cls.UNSTICK_LAYER_EMPTY_PX and b - a > 60 for a, b in zip(hps, hps[1:])
        ):
            return None
        def med(vals):
            return sorted(vals)[len(vals) // 2]

        hp_loss = med(hps[:3]) - med(hps[-3:])
        shs = [s for _, _, s in hist]
        # 黄条可能是会自动恢复的护甲条：只算它减少的部分，恢复不抵扣白色血量的掉血
        sh_loss = max(0, med(shs[:3]) - med(shs[-3:]))
        return hp_loss + sh_loss

    def _direction_nodes(self, label: str) -> tuple[str, str]:
        for name, press_node, release_node in self.EXPLORE_DIRECTIONS:
            if name == label:
                return press_node, release_node
        raise KeyError(label)

    def _walk(
        self,
        press_node: str,
        release_node: str,
        duration: float,
        *,
        stop_on_enemy: bool,
        stop_on_goal_gone: bool = False,
    ) -> bool:
        """按住方向键走 duration 秒；stop_on_enemy 时看到敌人血条就提前停。
        方向节点不可用（如 ADB）时停用走位并返回 False。"""
        self._walk_found_prompt = False
        self._exploring = True
        try:
            if not self._run_move_node(press_node):
                self._explore_disabled = True
                self.logger.warning(
                    "走位动作「%s」不可用（当前控制器未定义），本次运行停用走位",
                    press_node,
                )
                return False
            deadline = time.monotonic() + duration
            while time.monotonic() < deadline:
                if self._should_stop():
                    break
                # 最后一段只睡剩余时间，短步（如 0.12 s 微调）不会被拉长到轮询间隔
                time.sleep(min(self.EXPLORE_POLL_S, max(0.0, deadline - time.monotonic())))
                frame = self._capture_frame()
                if (
                    self.KEY_PROMPT_ENABLED
                    and find_key_prompt(frame) is not None
                    and self._key_prompt_allowed(time.monotonic(), frame)
                ):
                    # 走到门 / 机关旁出现按键提示：立刻停下，下一 tick 由 _handle_key_prompt 处理
                    self._walk_found_prompt = True
                    break
                if stop_on_enemy and self._enemy_visible(frame):
                    self._walk_found_enemy = True
                    break
                if stop_on_goal_gone and not self._goal_text_on(frame):
                    # 到达目标点：左侧「前往目标点」消失，立刻停下，不再往前冲
                    self._goal_arrived(time.monotonic())
                    break
            return True
        finally:
            self._run_move_node(release_node)
            self._exploring = False
            self.frame = None

    def _maybe_explore(self) -> bool:
        """
        顶部敌人血条连续消失超过阈值时走一段路；True 表示本 tick 已用于走位
        （调用方跳过 perform，不再对空气普攻）。
        """
        if not self.EXPLORE_ENABLED or self._explore_disabled:
            return False
        now = time.monotonic()
        visible = self.frame is not None and self._enemy_visible(self.frame)
        vis = self._vis_hist
        vis.append((now, visible))
        # 多留几秒：每 tick 耗时长的角色（1~2 s 一轮）只留 EXPLORE_AFTER_S 的话，
        # 最早一条永远凑不够窗口长度，探索就永远不会触发
        while len(vis) > 1 and now - vis[1][0] >= self.EXPLORE_AFTER_S:
            vis.popleft()
        if visible:
            if self._explore_leg:
                self.logger.info("发现敌人，结束探索走位")
            self._last_enemy_seen = now
            self._arrow_chase_s = 0.0
            self._explore_leg = 0
            return self._maybe_unstick(now)
        if now - self._last_enemy_seen >= self.BAR_LOST_CLEAR_S:
            # 血条连续消失一段时间才清空（残血小怪的短血条会时有时无）
            self._bar_hist.clear()
            self._low_loss_since = None
            self._unstick_leg = 0
        if not self.combat_ui_visible or self._combat_started_at == 0.0:
            return False
        if now - self._last_enemy_seen >= 0.5 and self._goal_text_visible(now):
            # 游戏已提示「前往目标点」= 这波清完了：不用等连击消失和观察窗口，直接出发
            step = self._goal_step()
            if step is not None:
                return step
            # 标记不在画面里（在身后 / 侧面）：脚底箭头这时指向目标点，朝它走
            self._update_arrow(now)
            if self._arrow_recent(now):
                return self._goal_arrow_step()
        self._update_combo(now)  # 没有顶部血条时也看「连击」（旁边的怪可能只是没被锁定）
        if self._recently_hit(now, self.EXPLORE_AFTER_S):
            return False  # 还在打中东西：附近有怪，继续正常战斗
        if now - self._combat_started_at < self.EXPLORE_START_GRACE_S:
            return False
        if now - self._last_enemy_seen < 1.0:
            return False  # 刚刚还看得到，等等看
        if not self._goal_visible:
            self._update_arrow(now)
            if self._arrow_recent(now) and self._arrow_chase_s < self.ARROW_MAX_CHASE_S:
                return self._arrow_step()
        # 血条最近 EXPLORE_AFTER_S 秒出现比例太低（没有 / 时有时无）→ 去找怪
        if not vis or now - vis[0][0] < self.EXPLORE_AFTER_S:
            return False
        ratio = sum(1 for _, v in vis if v) / len(vis)
        if ratio >= self.EXPLORE_VIS_RATIO:
            return False

        if self._explore_leg == 0:
            self.logger.info(
                "最近 %.0fs 顶部敌人血条只出现 %.0f%%，开始探索走位",
                self.EXPLORE_AFTER_S,
                ratio * 100,
            )

        # 先锁定：远处还有敌人时镜头会转过去，接下来「前进」就是朝敌人走。
        # 「前往目标点」期间不锁定：没敌人时按锁定会重置镜头，导致标记在画面上整体跳动
        if not self._goal_visible:
            self._run_move_node("锁定视角")
            time.sleep(0.2)
        if self._enemy_visible(self._capture_frame()):
            self.logger.info("锁定后发现敌人，结束探索走位")
            self._last_enemy_seen = time.monotonic()
            self._explore_leg = 0
            return True

        leg = self._explore_leg
        label, press_node, release_node = self.EXPLORE_DIRECTIONS[
            leg % len(self.EXPLORE_DIRECTIONS)
        ]
        if CombatTask.door_level:  # 找门关卡：门可能在场地另一头，每段走得更远
            base, cap = self.DOOR_EXPLORE_LEG_BASE_S, self.DOOR_EXPLORE_LEG_MAX_S
        else:
            base, cap = self.EXPLORE_LEG_BASE_S, self.EXPLORE_LEG_MAX_S
        duration = min(base * (leg // 2 + 1), cap)
        # 螺旋走到上限后从头再来，避免一直贴着墙走
        if base * (leg // 2 + 1) > cap * 1.5:
            self._explore_leg = 0
            leg = 0
            label, press_node, release_node = self.EXPLORE_DIRECTIONS[0]
            duration = base

        self.logger.debug("探索走位: 向%s走 %.1fs (第 %d 段)", label, duration, leg + 1)
        self._walk_found_enemy = False
        if not self._walk(press_node, release_node, duration, stop_on_enemy=True):
            return False
        if self._walk_found_prompt:
            self.logger.info("走位途中出现按键提示（门 / 机关），停下处理")
            return True
        if self._walk_found_enemy:
            self.logger.info("走位途中发现敌人，结束探索走位")
            self._last_enemy_seen = time.monotonic()
            self._explore_leg = 0
            return True
        self._explore_leg = leg + 1
        return True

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
        if self._combat_started_at == 0.0 or self._exploring:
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
