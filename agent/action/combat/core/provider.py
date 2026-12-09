# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, distribute, sublicense, and/or sell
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
MAA_Punish 战斗识别
作者:overflow65537
"""

from __future__ import annotations

import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from action.combat.core.notify import notify
from action.combat.core.role import resolve_cls_label
from action.combat.core.switch import detect_visible_team_colors
from action.combat.core.team import (
    ROSTER_SOURCE_FIELD,
    TEAM_COLORS,
    TeamSnapshot,
    default_team_snapshot,
    is_placeholder_cls,
    load_team_attach,
    load_team_names_from_context,
    load_team_roster_from_context,
)

if TYPE_CHECKING:
    from action.combat.core.session import CombatTask
    from maa.context import Context

logger = logging.getLogger(__name__)

COMBAT_HP_NODE = "检查血量"
COMBAT_ENEMY_BAR_NODE = "检查敌方血条"
COMBAT_ENEMY_BAR_RED_NODE = "检查敌方血条_掉血"


@dataclass(frozen=True)
class EnemyBarReading:
    """敌方血条一次读数（顶部固定条，全场只有一条）。

    - `white_px`：血量填充的像素数（白色或浅蓝色，颜色随敌人不同），
      就是**当前血量**（单调，可与满血基准比）；
    - `red_px`：红色段的像素数，是**掉血动画**（刚损失的血挂在条上，会自己缩回去）；
    - `visible`：白或红有一个就算血条还在——低血量时白只剩几十像素，
      靠红/白任一都能认出敌人还在。
    """

    white_px: int = 0
    red_px: int = 0

    @property
    def visible(self) -> bool:
        return self.white_px > 0 or self.red_px > 0
# 血量上限的经验上界：正常玩法（含高难/肉鸽）几乎不会超过 2 万，超过就是串读。
# 这条同时挡住两个分支里的伪造上限（「0/568455」「0568455」这类），代价是
# 万一某个模式真的超过 2 万，读数会被当成「读不到」——需要时调大这里即可。
HP_MAX_PLAUSIBLE = 20000
_HP_FRACTION_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
# 阵亡后血量显示成 0/8455，OCR 经常把斜杠吞掉读成「08455」。节点自身的
# expected 只放行 N/M，这种读数会被过滤成「未识别」，血量归零退战（见
# CombatCheck.on_combat_check）就永远触发不了（实测战斗卡死 9 分 48 秒），
# 所以这里单独认一下斜杠丢失的归零读数。
# 尾巴按 3~5 位收口：6 位以上连上限的位数都不对，直接不认。
_HP_ZERO_NO_SLASH_RE = re.compile(r"^\s*0\s*[/|]?\s*(\d{3,5})\s*$")
# 严格节点没命中时，去掉 expected 再看一次 OCR 原文（用宽松 expected 覆盖节点）
_HP_LOOSE_OVERRIDE: dict[str, Any] = {
    COMBAT_HP_NODE: {"recognition": {"param": {"expected": r"\d+"}}},
}


def parse_hp_pair(text: str) -> tuple[int | None, int | None]:
    """
    从「当前/上限」OCR 文本解析 (当前, 上限)；无法解析或读数不可信时返回 (None, None)。

    不可信的读法都按「读不到」处理（调用方据此保持上一次状态，而不是当成活着）：
    - 当前值 > 上限：血量不可能超过上限，必是串读（如「85455/8455」）；
    - 上限 ≤ 0 或 > HP_MAX_PLAUSIBLE：真实血量上限不会落在区间外
      （如「0/568455」，这种伪造上限会触发一次假的「场上换人了」）；
    - 当前值带前导 0（如「05/8455」）：HUD 不会这么显示，是「0/xxxx」被吞掉/串了
      一位，真实值到底是 0 还是 5 说不清，不猜。
    """
    raw = str(text or "")
    match = _HP_FRACTION_RE.search(raw)
    if match is not None:
        current_raw, max_raw = match.group(1), match.group(2)
        if len(current_raw) > 1 and current_raw.startswith("0"):
            return None, None
        current, max_hp = int(current_raw), int(max_raw)
        if max_hp <= 0 or max_hp > HP_MAX_PLAUSIBLE or current > max_hp:
            return None, None
        return current, max_hp
    # 斜杠丢失的归零读数：0/8455 读成 "08455" / "0 8455" / "0|8455"
    match = _HP_ZERO_NO_SLASH_RE.match(raw)
    if match is not None:
        max_hp = int(match.group(1))
        if max_hp <= 0 or max_hp > HP_MAX_PLAUSIBLE:
            return None, None
        return 0, max_hp
    return None, None


def parse_hp_current(text: str) -> int | None:
    """从「当前/上限」OCR 文本解析当前血量；无法解析时返回 None。"""
    return parse_hp_pair(text)[0]


def parse_hp_max(text: str) -> int | None:
    """从「当前/上限」OCR 文本解析血量上限；无法解析时返回 None。"""
    return parse_hp_pair(text)[1]


def _match_count(context: Context, node: str, image: Any) -> int:
    """ColorMatch 命中的像素数；未命中或结果不带 count 时返回 0。"""
    result = context.run_recognition(node, image)
    if not (result and result.hit):
        return 0
    best = getattr(result, "best_result", None)
    return int(getattr(best, "count", 0) or 0)


def _hp_text(result: Any) -> str | None:
    """取识别结果里的 OCR 文本；未命中或没有文本时返回 None。"""
    if not (result and getattr(result, "hit", False)):
        return None
    best = getattr(result, "best_result", None)
    text = getattr(best, "text", None) if best is not None else None
    if not text:
        return None
    return str(text)


class BaseCombatCheck(ABC):
    """战斗识别基类。"""

    def _get_frame(self, context: Context, combat: CombatTask) -> Any:
        """优先复用 combat.frame，避免同轮循环重复截屏。"""
        if combat.frame is not None:
            return combat.frame
        combat.frame = context.tasker.controller.post_screencap().wait().get()
        return combat.frame

    @abstractmethod
    def in_combat(self, context: Context, combat: CombatTask) -> bool:
        """是否识别到战斗 UI（如闪避键）。动画遮挡导致短暂未命中时，框架不会立刻退战。"""

    def read_hp_pair(
        self, context: Context, combat: CombatTask
    ) -> tuple[int | None, int | None]:
        """
        一次 OCR 读回（当前血量, 血量上限）；识别不到时对应位置为 None。

        血量上限换人就会变，框架用它当「场上换人了」的唯一信号，所以两个数一起取，
        不要再为上限多截一帧、多跑一次识别。
        """
        image = self._get_frame(context, combat)
        result = context.run_recognition(COMBAT_HP_NODE, image)
        text = _hp_text(result)
        if text is None:
            # 严格节点可能把「0/8455 读成 08455」过滤掉了，用宽松 expected 再看一眼
            text = _hp_text(
                context.run_recognition(COMBAT_HP_NODE, image, _HP_LOOSE_OVERRIDE)
            )
        if text is None:
            return None, None
        return parse_hp_pair(text)

    def read_current_hp(self, context: Context, combat: CombatTask) -> int | None:
        """读取节点「检查血量」的当前值；未识别或无法解析时返回 None。"""
        current, _ = self.read_hp_pair(context, combat)
        return current

    def read_enemy_bar(self, context: Context, combat: CombatTask) -> EnemyBarReading:
        """
        读敌方血条：白＝当前血量、红＝掉血动画。

        两个节点都是 ColorMatch（顶部固定条，真机标定见 pipeline 注释）：
        `检查敌方血条` 认白与浅蓝（填充色随敌人不同）、`检查敌方血条_掉血` 认深红与粉红。
        读 `best_result.count`（命中像素数）而不是只看 hit——像素数与填充宽度成正比，
        所以它同时能回答「敌人还在不在」和「刚才有没有掉血」。
        """
        image = self._get_frame(context, combat)
        return EnemyBarReading(
            white_px=_match_count(context, COMBAT_ENEMY_BAR_NODE, image),
            red_px=_match_count(context, COMBAT_ENEMY_BAR_RED_NODE, image),
        )

    def in_outer_interface(self, context: Context, combat: CombatTask) -> bool:
        """是否处于战斗外界面（结算、菜单、大地图等）。仅在 in_combat 未命中时调用。"""
        return False

    def detect_team(self, context: Context, combat: CombatTask) -> TeamSnapshot | None:
        """进战组队：读战前写入的队伍色位，不做场上识别。默认无队伍。"""
        return None

    def detect_qte_colors(self, context: Context, combat: CombatTask) -> list[str]:
        """当前 QTE 换人区可见且有色位配置的色位（不含 current）。"""
        if combat.team is None or combat.team.is_solo():
            return []
        image = self._get_frame(context, combat)
        visible = set(detect_visible_team_colors(context, image))
        filled = set(combat.team.filled_colors())
        cur = combat.team.current.upper()
        return [
            c
            for c in TEAM_COLORS
            if c != cur and c in filled and c in visible
        ]

    def combat_end_condition(self, context: Context, combat: CombatTask) -> bool:
        """额外结束条件（如 Boss 死亡、任务完成）。默认不主动结束。"""
        return False

    def check_battle_state(self, context: Context, combat: CombatTask) -> str:
        """战斗状态识别（阶段、大招、切人等）。Phase 1 仅写入 combat，不参与分支。"""
        return "unknown"

    def on_combat_check(self, context: Context, combat: CombatTask) -> bool:
        """每轮循环前置校验。返回 False 则强制退战。"""
        return True


class CombatCheck(BaseCombatCheck):
    """战斗识别实现。在此类中编写/调整识别逻辑。"""

    # 血量归零兜底：血量连续读到 0 超过该秒数就退战，把控制权交回低代码。
    # 死亡/重启面板常盖不住右上角「战斗中」和底部闪避键，两条 combat_ui_lost
    # 判据都不会触发，框架会在已经结束的战斗上一直空打（厄愿潮声单人死亡实测
    # 空转 82 秒）。正常阵亡换人只有 1~3 秒，这个阈值不会误伤。
    ZERO_HP_RETREAT_AFTER_S = 8.0

    def __init__(self) -> None:
        self._zero_hp_since: float | None = None

    def in_combat(self, context: Context, combat: CombatTask) -> bool:
        """
        是否识别到战斗 UI。

        默认复用 Pipeline 节点「战斗中」（闪避键模板）。
        部分角色攻击动画会短暂遮挡该 UI，框架侧会容忍连续未命中 8 秒。
        """
        image = self._get_frame(context, combat)
        result = context.run_recognition("战斗中", image)
        return bool(result and result.hit)

    def in_outer_interface(self, context: Context, combat: CombatTask) -> bool:
        """
        是否处于战斗外界面。命中后立即退战。

        仅在 in_combat 未命中时由框架调用；可复用 combat.frame。
        """
        image = self._get_frame(context, combat)
        result = context.run_recognition("返回主菜单", image)
        return bool(result and result.hit)

    def on_combat_check(self, context: Context, combat: CombatTask) -> bool:
        """
        血量归零守卫：血量连续读到 0 超过 ZERO_HP_RETREAT_AFTER_S 就退战。

        为什么需要它：阵亡后游戏只会在还有存活角色时自动换人；单人队（肉鸽）
        或最后一人阵亡时，死亡/重启面板往往压不住「战斗中」模板和闪避键，两条
        combat_ui_lost 判据都不触发，框架会在一个已经结束的战斗上一直空打。
        退战把控制权交回低代码，由「重启」「放弃战斗」等节点收尾。

        读数语义（读不到 ≠ 还活着）：
        - 读到 > 0：清零计时；
        - 读不到（None）：既不推进也不清零——阵亡后面板常压住血量区，偶发
          读失败不该让倒计时重新开始；
        - 读到 0：开始/继续计时，超时返回 False（reason 落
          on_combat_check_failed）。
        """
        hp = combat.field.hp_current
        if hp is None:
            return True
        if hp > 0:
            self._zero_hp_since = None
            return True

        now = time.monotonic()
        if self._zero_hp_since is None:
            self._zero_hp_since = now
            return True
        elapsed = now - self._zero_hp_since
        if elapsed < self.ZERO_HP_RETREAT_AFTER_S:
            return True

        logger.info(
            "血量归零持续 %.1fs (阈值 %.1fs)，判定无法复活，退战",
            elapsed,
            self.ZERO_HP_RETREAT_AFTER_S,
        )
        self._zero_hp_since = None
        return False

    def detect_team(self, context: Context, combat: CombatTask) -> TeamSnapshot | None:
        """
        进战组队：只认战前写进 ``战斗队伍色位`` 的名单，不做任何场上识别。

        选人链 / 编队读取链会在「点击作战开始」之前把 R/B/Y 的 cls_name 与角色全名
        落进节点，这里直接采用——进战阶段零截屏、零模板匹配。

        名单**不在这里消费**：同一区连续挑战（囚笼一个区最多 3 次）复用同一份名单；
        换队/换区时由「清零队伍色位」（选人开头）把名单清空、再由选人/读取重写。
        红位为空视为没有名单 → 播报 + 缺省通用作战。
        """
        roster = load_team_roster_from_context(context)
        if roster and roster.get("R"):
            snapshot = TeamSnapshot.from_dict({**roster, "current": "R"})
            if snapshot is not None:
                names = load_team_names_from_context(context)
                combat.current_role_name = names.get("R") or resolve_cls_label(
                    snapshot.R
                )
                # 内部排查信息，不进用户通知区
                logger.debug(
                    "进战采用战前名单: R=%s B=%s Y=%s",
                    snapshot.R or "空",
                    snapshot.B or "空",
                    snapshot.Y or "空",
                )
                # 节点还停在缺省值（source=generic 且没有名字）= 本轮没人写过名单
                if (
                    is_placeholder_cls(snapshot.R)
                    and not names.get("R")
                    and str(load_team_attach(context).get(ROSTER_SOURCE_FIELD, ""))
                    == "generic"
                ):
                    notify(
                        context,
                        "没有读到战前编队，本场按通用作战运行（专属战斗逻辑不生效）",
                    )
                return snapshot
            logger.warning("战前名单无法组成队伍，改用缺省队伍: %s", roster)

        notify(context, "没有读到战前编队，本场按通用作战运行（专属战斗逻辑不生效）")
        snapshot = default_team_snapshot()
        combat.current_role_name = resolve_cls_label(snapshot.R)
        return snapshot
