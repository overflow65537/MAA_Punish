"""进战前的索敌搜索：点索敌 → 前进 → 再索敌，直到血条出现或超时。

为什么是这个形状（真机确认过的三条约束）：
1. **索敌会转镜头**：点一次索敌，镜头转向最近的敌人（索敌范围很大）。
   所以"方向"不需要规划——索敌本身就是方向来源。
2. **只有"前"是可靠移动**：这是第三人称视角，按左/右/后会因为镜头跟随变成
   原地转圈，所以走位只用"前进"。
3. **撞墙不可观测**：卡住没有反馈，只能靠"总时长上界 + 定期转镜头"兜底。

失败语义：返回 False 并落一条 warning，由调用方决定怎么办（退战交回低代码），
这里**不**停任务、不点撤退。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from action.combat.core.session import CombatTask

__all__ = ["EnemySearcher"]


class EnemySearcher:
    """进战前的索敌：点索敌、前进、再索敌，直到看见敌方血条。"""

    # 每次前进多久（秒）
    WALK_STEP_S = 2.0
    # 前进期间隔多久点一次索敌 + 查一次血条
    PROBE_DURING_WALK_S = 1.0
    # 点完索敌后等镜头转完再看血条
    PROBE_SETTLE_S = 0.3
    # 整个搜索阶段的上界
    MAX_TOTAL_S = 60.0
    # 每几轮补一次转镜头（索敌范围内真没敌人时用）
    TURN_EVERY = 3

    # 低代码动作节点（ADB / Win32 各有一套实现）
    PROBE_ACT = "索敌"
    WALK_ACT = "走位_前进"
    STOP_ACT = "走位_停"
    TURN_ACT = "转镜头"

    def __init__(self, combat: CombatTask) -> None:
        self.combat = combat
        self.context = combat.context
        self.logger = combat.logger
        self._ui_miss = 0

    # ── 对外 ──────────────────────────────────────────────

    def search(self) -> bool:
        """搜索敌人：找到返回 True；超时/被停止返回 False。"""
        started = time.monotonic()
        rounds = 0
        while time.monotonic() - started < self.MAX_TOTAL_S:
            if self.combat.should_stop():
                self.logger.info("搜索: 收到停止信号，放弃搜索")
                return False

            if self._probe():
                self.logger.info(
                    "搜索: 索敌命中（第 %d 轮，%.1fs）",
                    rounds + 1,
                    time.monotonic() - started,
                )
                return True

            if self._combat_ui_gone():
                self.logger.warning("搜索中断: 战斗界面已消失（暂停键连续未命中）")
                return False

            rounds += 1
            if self._walk():
                self.logger.info(
                    "搜索: 前进途中索敌命中（第 %d 轮，%.1fs）",
                    rounds,
                    time.monotonic() - started,
                )
                return True

            if self.TURN_EVERY and rounds % self.TURN_EVERY == 0:
                self._run_action(self.TURN_ACT)

        self.logger.warning(
            "搜索失败: %.0fs 内点了 %d 次索敌仍未见敌方血条",
            self.MAX_TOTAL_S,
            rounds + 1,
        )
        return False

    # ── 内部 ──────────────────────────────────────────────

    def _probe(self) -> bool:
        """点一次索敌，等镜头转过去，再看血条。"""
        self._run_action(self.PROBE_ACT)
        if self.PROBE_SETTLE_S > 0:
            time.sleep(self.PROBE_SETTLE_S)
        return self._bar_visible()

    def _combat_ui_gone(self) -> bool:
        """连续两次 probe 都看不到战斗 UI → 认为已经退出战斗，别再找了。"""
        try:
            visible = self.combat.combat_check.in_combat(self.context, self.combat)
        except (RuntimeError, OSError):
            self.logger.exception("搜索: 读战斗 UI 失败")
            return False
        if visible:
            self._ui_miss = 0
            return False
        self._ui_miss += 1
        return self._ui_miss >= 2

    def _walk(self) -> bool:
        """按住前进走一段，期间定期索敌；任何出口都保证松开。"""
        self._run_action(self.WALK_ACT)
        try:
            deadline = time.monotonic() + self.WALK_STEP_S
            next_probe = time.monotonic() + self.PROBE_DURING_WALK_S
            while time.monotonic() < deadline:
                if self.combat.should_stop():
                    return False
                if time.monotonic() >= next_probe:
                    next_probe = time.monotonic() + self.PROBE_DURING_WALK_S
                    if self._probe():
                        return True
                time.sleep(0.1)
            return False
        finally:
            self._run_action(self.STOP_ACT)

    def _bar_visible(self) -> bool:
        """抓**新帧**读敌方血条（不能复用 combat.frame，那是上一轮的旧图）。"""
        try:
            self.combat.frame = (
                self.context.tasker.controller.post_screencap().wait().get()
            )
            return self.combat.combat_check.read_enemy_bar(
                self.context, self.combat
            ).visible
        except (RuntimeError, OSError):
            self.logger.exception("搜索: 读敌方血条失败")
            return False

    def _run_action(self, node: str) -> bool:
        try:
            self.context.run_action(node)
            return True
        except (RuntimeError, OSError):
            self.logger.exception("搜索: 动作失败 %s", node)
            return False
