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
MAA_Punish 战斗内「场上是谁」的追踪
作者:overflow65537

设计（2026-12 重构）：

- **编队账本**（``CombatTask.team / roles``）：战前名单说了算，管换人目标、再上场
  CD、扣次数。它不需要知道场上现在是谁。
- **场上策略**（本模块的 ``role``）：真正在跑手法的那一个。正常情况下就是账本里当前
  色位的策略；意外切到编队外/认不出的角色时，临时是通用作战，账本一点都不动。
- **不每 tick 认人**：每 tick 只读一次「检查血量」OCR 的 ``当前/上限``（复用当帧），
  **上限不变就绝不调模板**。
- **上限就是身份**：上限表是打的过程中学出来的（每个色位一张）。上限一变先查表，
  命中就零成本跟随；只有表里没有时才在存活候选里扫编队内模板。
- **阵亡防抖**：有其他存活队友时，非预期的新上限需在 3 秒内读到两次，再标记旧色位
  阵亡并跟随游戏自动换上的角色。框架自己永远不因为死亡主动换人。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from action.combat.core.role import resolve_cls_label
from action.combat.core.role_detect import (
    attack_templates_for_cls,
    detect_current_role,
)
from action.combat.core.role_factory import create_role
from action.combat.core.switch import search_action_tick
from action.combat.core.team import GENERIC_CLS_NAME, TEAM_COLORS
from logger_component import LoggerComponent

if TYPE_CHECKING:
    from action.combat.core.role import BaseRole
    from action.combat.core.session import CombatTask


class FieldTracker:
    """场上是谁：血量上限表、存活色位、认不出时的通用兜底。"""

    DEATH_CONFIRM_WINDOW = 3.0

    def __init__(self, combat: CombatTask):
        self.combat = combat
        self.logger = LoggerComponent(__name__).logger

        self._role: BaseRole | None = None
        self._display_name = ""
        self._hp_current: int | None = None
        self._hp_max_seen: int | None = None
        self._hp_max: int | None = None
        # 首次读到的非预期上限和采样时间。确认前不改基线，也不扫角色模板。
        self._pending_death: tuple[int, float] | None = None
        # 每个色位学到过的血量上限。只当「相等即同一人」用，不做数值比较。
        self._hp_max_by_color: dict[str, int] = {}
        # 已经确认认不出的上限：同一个上限不重复扫模板。
        self._unknown_hp_max: set[int] = set()
        # 自己发起换人时先记下目标色位：下一次上限变化是预期内的。
        self._expect_color: str | None = None
        # 本场已确认阵亡的色位：不再作为换人目标，也不再参与候选识别。
        self._dead_colors: set[str] = set()

    # ── 对外只读状态 ──────────────────────────────────────────────

    @property
    def role(self) -> BaseRole | None:
        """场上真正在跑的策略。"""
        return self._role

    @role.setter
    def role(self, value: BaseRole | None) -> None:
        self._role = value

    @property
    def display_name(self) -> str:
        return self._display_name

    @display_name.setter
    def display_name(self, value: str) -> None:
        self._display_name = value

    @property
    def hp_current(self) -> int | None:
        """上一次采样读到的当前血量。"""
        return self._hp_current

    @property
    def hp_max_by_color(self) -> dict[str, int]:
        return dict(self._hp_max_by_color)

    @property
    def dead_colors(self) -> set[str]:
        return set(self._dead_colors)

    def is_dead(self, color: str) -> bool:
        return color.upper() in self._dead_colors

    # ── 生命周期 ─────────────────────────────────────────────────

    def reset(self) -> None:
        """进战 / 退战：身份、上限表、阵亡标记全部清空。"""
        self._role = None
        self._display_name = ""
        self._hp_current = None
        self._hp_max_seen = None
        self._hp_max = None
        self._pending_death = None
        self._hp_max_by_color = {}
        self._unknown_hp_max = set()
        self._expect_color = None
        self._dead_colors = set()

    def expect_switch_to(self, color: str) -> None:
        """刚由我们自己切成 color：下一次上限变化是预期内的。"""
        self._pending_death = None
        self._expect_color = color.upper()

    def mark_dead(self, color: str) -> None:
        """把某个色位标记为阵亡（不再切回去）。"""
        key = color.upper()
        if key in TEAM_COLORS:
            self._dead_colors.add(key)

    # ── 每 tick ──────────────────────────────────────────────────

    def sample_hp(self) -> None:
        """一次 OCR 取回（当前, 上限）；读不到就保持 None，不清表。"""
        try:
            self._hp_current, self._hp_max_seen = (
                self.combat.combat_check.read_hp_pair(
                    self.combat.context, self.combat
                )
            )
        except (RuntimeError, OSError):  # 血量读不到不中断战斗
            self._hp_current = None
            self._hp_max_seen = None

    def process(self) -> bool:
        """
        上限变化时对账。返回 True 表示本 tick 已经处理过换人，跳过手法。

        判定顺序（越靠前越省）：
        1. 第一次采样 → 记基线（当前色位 / 认不出集合）；
        2. 上限没变 → 什么都不做（绝大多数 tick）；
        3. 自己发起的换人 → 记到目标色位并做到位校验（已知上限不等 = 切人失败）；
        4. 非预期变化 → 有存活队友且两次有效采样一致时，标死旧色位，认新角色。
        """
        max_hp, self._hp_max_seen = self._hp_max_seen, None
        if max_hp is None:
            return False

        if self._hp_max is None:
            self._hp_max = max_hp
            color = self._known_field_color()
            if color:
                self._remember(color, max_hp)
                self.logger.debug("血量上限基线 %s（%s 位）", max_hp, color)
            else:
                self._unknown_hp_max.add(max_hp)
                self.logger.debug("血量上限基线 %s（不认识的角色）", max_hp)
            return False

        if max_hp == self._hp_max:
            self._pending_death = None
            return False

        previous = self._hp_max
        expected = self._expect_color
        if expected is not None:
            self._hp_max = max_hp
            self._expect_color = None
            if self._expected_switch_ok(expected, previous, max_hp):
                return False
            return self._identify_field_color(max_hp)

        # 非预期变化：游戏只会在角色阵亡时自动换人。
        team = self.combat.team
        previous_color = team.current.upper() if team is not None else ""
        if (
            team is not None
            and previous_color
            and not any(
                c != previous_color and not self.is_dead(c)
                for c in team.filled_colors()
            )
        ):
            # 编队里没有别的存活角色（如单人上场），游戏无人可换：
            # 是同一个人的上限变了（战斗中加上限的增益等），不是阵亡。
            self._pending_death = None
            self._hp_max = max_hp
            self._remember(previous_color, max_hp)
            self.logger.debug(
                "血量上限 %s -> %s：编队里没有别的存活角色，按 %s 位上限变化处理",
                previous,
                max_hp,
                previous_color,
            )
            return False
        if previous_color:
            now = time.monotonic()
            pending = self._pending_death
            if (
                pending is None
                or pending[0] != max_hp
                or now - pending[1] > self.DEATH_CONFIRM_WINDOW
            ):
                self._pending_death = (max_hp, now)
                return False
            self._pending_death = None
            self.mark_dead(previous_color)
            self.logger.debug(
                "角色 %s 阵亡（游戏自动换人）：血量上限 %s -> %s",
                previous_color,
                previous,
                max_hp,
            )
        self._hp_max = max_hp
        return self._identify_field_color(max_hp)

    # ── 绑定场上策略 ─────────────────────────────────────────────

    def adopt_color(self, color: str) -> bool:
        """把场上策略直接切到某个色位（已经知道是谁，不需要再识别）。"""
        team = self.combat.team
        key = (color or "").upper()
        if team is None or key not in TEAM_COLORS:
            return False
        self._pending_death = None
        team.current = key
        # 站场防抖归 CombatTask 管，这里只对齐时间戳
        self.combat.current_field_since = time.monotonic()
        role = self.combat.roles.get(key)
        if role is not None:
            role.reset_state()
        self._role = role
        self._display_name = resolve_cls_label(team.cls_at(key))
        return True

    def use_generic_role(self) -> None:
        """认不出场上角色：临时降级成通用作战，编队账本不动（换人 CD / 扣次数照旧）。"""
        team = self.combat.team
        if team is None:
            return
        color = team.current.upper()
        fallback = create_role(self.combat, color, GENERIC_CLS_NAME)
        fallback.reset_state()
        self._role = fallback
        self._display_name = resolve_cls_label(GENERIC_CLS_NAME)
        self.logger.info("场上改用通用作战（%s 位），专属手法本场不再生效", color)

    # ── 内部：上限表与识别 ───────────────────────────────────────

    def _search_tick(self) -> None:
        """角色搜索里每条模板识别前的盲发：闪避判定 + 两次普攻。"""
        if self.combat.should_stop():
            return
        search_action_tick(self.combat.context)

    def _expected_switch_ok(
        self, color: str, previous: int, max_hp: int
    ) -> bool:
        """自己换人后的到位校验：上限已知且不等 → 视为没切到位。"""
        known = self._hp_max_by_color.get(color)
        if known is None:
            self._remember(color, max_hp)
            return True
        if known == max_hp:
            self.logger.debug("换人到位校验通过: %s 上限 %s", color, max_hp)
            return True
        self.logger.warning(
            "换人到位校验失败: 目标 %s 上限应为 %s，实际 %s（%s -> %s）",
            color,
            known,
            max_hp,
            previous,
            max_hp,
        )
        # 这个色位的旧上限不可信了，作废后按「意外换人」重新认。
        self._hp_max_by_color.pop(color, None)
        return False

    def _identify_field_color(self, max_hp: int) -> bool:
        """上限变了但不知道是谁：查表 → 唯一候选 → 编队内模板 → 通用兜底。"""
        team = self.combat.team
        if team is None:
            return False

        color = self._color_of(max_hp)
        if color is not None and not self.is_dead(color):
            self.logger.info("血量上限 %s 命中已记录的 %s 位，直接跟随", max_hp, color)
            self.adopt_color(color)
            return True

        if max_hp in self._unknown_hp_max:
            self.logger.debug("血量上限 %s 已确认认不出，跳过识别", max_hp)
            return False

        candidates = [
            c for c in team.filled_colors() if not self.is_dead(c)
        ]
        if not candidates:
            self.logger.warning("编队里已经没有存活色位，保持通用作战")
            self.use_generic_role()
            return True
        if len(candidates) == 1:
            only = candidates[0]
            self.logger.info(
                "只剩 %s 位存活，直接跟随（上限 %s）", only, max_hp
            )
            self.adopt_color(only)
            self._remember(only, max_hp)
            return True

        searchable = [
            team.cls_at(c)
            for c in candidates
            if attack_templates_for_cls(team.cls_at(c))
        ]
        if not searchable:
            # 存活候选全是通用角色：没有模板可认，且手法完全一样。
            # 按固定顺序记一个色位，只影响 CD/扣次数记账，不影响打法。
            guess = candidates[0]
            self.logger.info(
                "存活候选 %s 都是通用角色，无法用模板区分，按 %s 位记账（上限 %s）",
                "/".join(candidates),
                guess,
                max_hp,
            )
            self.adopt_color(guess)
            self._remember(guess, max_hp, allow_collision=True)
            return True

        image = self.combat.frame
        if image is None:
            return False

        self._search_tick()
        display_name, detected_cls = detect_current_role(
            self.combat.context,
            image,
            prefer_cls=searchable,
            restrict_cls=searchable,
            on_tick=self._search_tick,
        )
        if display_name == "未知" or not detected_cls:
            self.logger.warning("死亡换人: 编队内没认出场上角色，按通用作战继续")
            self._unknown_hp_max.add(max_hp)
            self.use_generic_role()
            return True

        color = next(
            (c for c in candidates if team.cls_at(c) == detected_cls), None
        )
        if color is None:
            self.logger.warning(
                "死亡换人: 识别到编队外角色 %s (%s)，按通用作战继续",
                display_name,
                detected_cls,
            )
            self._unknown_hp_max.add(max_hp)
            self.use_generic_role()
            return True

        self.adopt_color(color)
        self._display_name = display_name
        self._remember(color, max_hp)
        self.logger.info(
            "死亡换人: 场上为 %s (%s) @%s，策略已跟随",
            display_name,
            detected_cls,
            color,
        )
        return True

    def _known_field_color(self) -> str | None:
        """场上那位是否属于「已知的编队角色」；认不出的兜底角色返回 None。"""
        team = self.combat.team
        if team is None or self._role is None:
            return None
        color = team.current.upper()
        return color if self._role is self.combat.roles.get(color) else None

    def _remember(
        self, color: str, value: int, *, allow_collision: bool = False
    ) -> None:
        """
        记下某色位的血量上限。

        撞值（两个色位同一个上限）默认把另一个作废：宁可后面多扫一次，也不能拿上限
        当身份证据去认错人——认错角色等于用错手法，比通用作战糟得多。通用角色没有
        模板可认时允许「最佳努力记账」（allow_collision），认错只影响 CD 记账。
        """
        color = color.upper()
        for other, known in list(self._hp_max_by_color.items()):
            if other == color or known != value:
                continue
            if allow_collision:
                self._hp_max_by_color[color] = value
                return
            self.logger.debug(
                "血量上限 %s 同时出现在 %s 与 %s，按不可信作废", value, other, color
            )
            self._hp_max_by_color.pop(other, None)
            self._hp_max_by_color.pop(color, None)
            return
        self._hp_max_by_color[color] = value

    def _color_of(self, value: int) -> str | None:
        """上限 → 已记录的色位；没记过返回 None。"""
        for color, known in self._hp_max_by_color.items():
            if known == value:
                return color
        return None
