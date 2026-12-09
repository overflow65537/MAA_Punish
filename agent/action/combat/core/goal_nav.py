"""
前往目标点导航

一波怪清完后，左上角出现「前往目标点」，要走到场景里的 NOTICE 标记处才刷下一波。
原版战斗循环看不到这个提示，会一直原地对空气普攻。

做法：
1. 每秒 OCR 一次左上角「前往目标点」；出现后停止攻击，进入导航。
2. 画面里找到 NOTICE 标记：按住 W 往前走，边走边看标记位置——偏左就同时按 A、
   偏右就同时按 D（斜着走把标记拉回中间），居中就只按 W。
3. 清完怪后标记几乎总在画面里，不转镜头（后台模式游戏不认模拟鼠标，Tab 没敌人时
   也不转镜头）。画面里没有标记：先左移、右移看是否被角色挡住，还没有就按 S 后退
   最多 6 秒（在边缘对着场外），途中看到标记或碰到标记就停，循环直到找到。
   识别：跟踪时只在上次位置附近、用上次尺寸前后 5 档模板（约 0.2 s）；整屏先用一半
   尺寸档粗找（约 1.4 s），命中后在附近精确确认。
4. 提示消失 = 到达，松开所有方向键，回到正常战斗。
5. 提示持续 TIMEOUT_S 秒还没到达：返回 "timeout"，由战斗会话退出，
   交给流水线原有的「失败2_宣叙妄响」（Esc → 撤退）处理，避免无限卡住。
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from action.combat.core.session import CombatTask


class GoalNavigator:
    TEXT_NODE = "前往目标点"
    MARKER_NODE = "目标点标记"

    CHECK_INTERVAL_S = 1.0  # 不在导航时，多久 OCR 一次提示
    TIMEOUT_S = 60.0  # 提示持续这么久还没到达就放弃（撤退）
    MISS_REUSE_S = 1.5  # 刚刚整屏没找到标记，这段时间内的新 tick 直接接着转向，不再重复识别
    POLL_S = 0.1  # 走路时每轮额外等待（识别本身约 0.3 s）
    WALK_LEG_S = 4.0  # 一次连续走路最长时间（之后回主循环检查一次战斗状态）
    STEER_PX = 110  # 标记偏离画面中线超过这么多才斜着修正
    CENTER_X = 640
    LOST_KEEP_S = 1.2  # 走路中标记丢失后继续直走的时间（走近后标记会移出画面）
    # 画面里没有标记时依次：左移（被角色挡住？）→ 右移越过原位 → 后退（视角偏了，退后看更大范围）
    SEARCH_STEPS = (
        ("左", 0.5, "向左平移，看是不是被角色挡住"),
        ("右", 1.0, "向右平移，看是不是被角色挡住"),
        # 后退走长一些：多半是角色在场地边缘对着场外，退到另一端才看得到；
        # 也可能后退途中直接碰到标记（提示消失）
        ("后", 6.0, "左右都没有，可能视角偏了（在边缘对着场外），后退"),
    )

    SEARCH_ROI = (0, 40, 1280, 480)
    TEMPLATE_FMT = "战斗/目标点_NOTICE_%d.png"
    SIZES = (26, 29, 31, 35, 38, 42, 46, 51, 56, 61, 67, 74, 82, 90, 99, 109, 119, 131)
    COARSE_IDX = [1, 3, 5, 7, 9, 11, 13, 15, 17]  # 整屏粗找只用一半尺寸档（快一倍）
    COARSE_TH = 0.70
    MATCH_TH = 0.75
    TRACK_RADIUS = 160
    MIN_WHITE = 0.08
    MIN_ORANGE = 0.015  # 远处小标记橙色只占 0.02~0.03；纯色背景误判为 0

    MOVE_NODES = {
        "前": ("按下前进", "松开前进"),
        "左": ("按下左移", "松开左移"),
        "右": ("按下右移", "松开右移"),
        "后": ("按下后退", "松开后退"),
    }

    def __init__(self, task: "CombatTask") -> None:
        self.task = task
        self.context = task.context
        self.logger = task.logger
        self.disabled = False
        self.active = False
        self._checked_at = 0.0
        self._started_at = 0.0
        self._last_pos: tuple[int, int] | None = None
        self._last_w = 46
        self._track_misses = 0
        self._search_turns = 0
        self._held: set[str] = set()
        # 上一次「整屏没找到标记」的时间：主循环紧接着的下一 tick 不再重复识别同一画面
        # （18 档模板整屏匹配一次约 2.5 s）
        self._miss_frame_at = 0.0

    # ── 对外接口 ──────────────────────────────────────────

    def tick(self) -> str:
        """
        战斗主循环每 tick 调一次（self.task.frame 是本 tick 的截图）。
        返回 "" = 不在导航，照常战斗；"handled" = 本 tick 用于走路；
        "timeout" = 超时放弃。
        """
        if self.disabled or self.task.frame is None:
            return ""
        now = time.monotonic()
        if not self.active and now - self._checked_at < self.CHECK_INTERVAL_S:
            return ""
        self._checked_at = now
        if not self._text_on(self.task.frame):
            if self.active:
                self._arrive("「前往目标点」提示消失，已到达")
            return ""

        if not self.active:
            self.active = True
            self._started_at = now
            self._last_pos = None
            self._search_turns = 0
            self.logger.info("出现「前往目标点」，停止攻击，开始找 NOTICE 标记")
            self._release_attack()

        if now - self._started_at >= self.TIMEOUT_S:
            self.logger.warning(
                "前往目标点 %.0fs 仍未到达，放弃本场（交给流水线 Esc 撤退）",
                now - self._started_at,
            )
            self.reset()
            return "timeout"

        try:
            self._leg()
        finally:
            self._release_moves()
        return "handled"

    def reset(self) -> None:
        self._release_moves()
        self.active = False
        self._miss_frame_at = 0.0
        self._last_pos = None
        self._search_turns = 0

    # ── 一段导航 ──────────────────────────────────────────

    def _leg(self) -> None:
        frame = self.task.frame
        recently_missed = time.monotonic() - self._miss_frame_at < self.MISS_REUSE_S
        if (recently_missed or self._find_marker(frame) is None) and not self._search():
            self._miss_frame_at = time.monotonic()
            return
        self._miss_frame_at = 0.0
        self._walk_to_marker()

    def _search(self) -> bool:
        """画面里没有标记，分两种情况找（用户 2026-12-09 的思路）：
        1. 被角色挡住：先左移、再右移越过原位，看标记会不会露出来；
        2. 视角偏了、标记不在画面里：左右都没有就按 S 后退，看更大的范围。
        每走一步检查一次，找到返回 True；没找到下次接着走下一步，循环。"""
        label, duration, why = self.SEARCH_STEPS[self._search_turns % len(self.SEARCH_STEPS)]
        self._search_turns += 1
        self.logger.info(
            "前往目标点: 画面里没有标记，%s %.1fs（第 %d 次）", why, duration, self._search_turns
        )
        return self._hold_and_look(label, duration)

    def _hold_and_look(self, label: str, duration: float) -> bool:
        """按住方向键走 duration 秒，途中不停检查：提示消失 = 碰到标记（已到达），
        画面里出现标记就提前停下。找到标记返回 True。"""
        self._press(label)
        try:
            end = time.monotonic() + duration
            while not self._stopping():
                self._sleep(self.POLL_S)
                frame = self.task._capture_frame()
                if not self._text_on(frame):
                    self._release(label)
                    self._arrive("「前往目标点」提示消失，已到达（找标记途中碰到）")
                    return False
                if self._find_marker(frame) is not None:
                    self.logger.info(
                        "前往目标点: %s途中看到标记 %s",
                        {"左": "左移", "右": "右移", "后": "后退"}.get(label, label),
                        self._last_pos,
                    )
                    return True
                if time.monotonic() >= end:
                    return False
            return False
        finally:
            self._release(label)

    def _found_after_capture(self) -> bool:
        if self._stopping():
            return False
        frame = self.task._capture_frame()
        if not self._text_on(frame):
            self._arrive("「前往目标点」提示消失，已到达")
            return False
        return self._find_marker(frame) is not None

    def _walk_to_marker(self) -> None:
        """按住 W 走，标记偏了就加按 A / D 斜着修正；到达或标记丢失一会儿就停。"""
        self._search_turns = 0
        self._press("前")
        start = time.monotonic()
        lost_since: float | None = None
        steer = ""
        self.logger.info("前往目标点: 看到标记 %s，开始前进", self._last_pos)
        while time.monotonic() - start < self.WALK_LEG_S:
            if self._stopping():
                return
            self._sleep(self.POLL_S)
            frame = self.task._capture_frame()
            if not self._text_on(frame):
                self._arrive("「前往目标点」提示消失，已到达")
                return
            pos = self._find_marker(frame, track_only=True)
            now = time.monotonic()
            if pos is None:
                lost_since = lost_since or now
                if now - lost_since >= self.LOST_KEEP_S:
                    self.logger.info("前往目标点: 标记丢失 %.1fs，停下重新找", now - lost_since)
                    return
                new_steer = ""  # 刚丢失：直走（多半是走近后标记出了画面）
            else:
                lost_since = None
                dx = pos[0] - self.CENTER_X
                new_steer = "" if abs(dx) <= self.STEER_PX else ("左" if dx < 0 else "右")
            if new_steer != steer:
                if steer:
                    self._release(steer)
                if new_steer:
                    self._press(new_steer)
                steer = new_steer

    def _arrive(self, msg: str) -> None:
        if self.active:
            self.logger.info(msg)
        self.reset()
        self.task.on_goal_arrived()

    # ── 识别 ──────────────────────────────────────────────

    def _text_on(self, frame: Any) -> bool:
        try:
            detail = self.context.run_recognition(self.TEXT_NODE, frame)
        except Exception:  # noqa: BLE001
            self.logger.exception("「前往目标点」OCR 失败")
            return self.active  # 出错按原状态处理，不误停也不误开
        return bool(detail and detail.hit)

    def _match(self, frame: Any, roi: list[int], idx: list[int], threshold: float):
        """用指定尺寸档的模板在 roi 里匹配，返回 (x, y, w, h) 或 None。"""
        try:
            detail = self.context.run_recognition(
                self.MARKER_NODE,
                frame,
                {
                    self.MARKER_NODE: {
                        "recognition": {
                            "param": {
                                "roi": roi,
                                "template": [self.TEMPLATE_FMT % self.SIZES[i] for i in idx],
                                "threshold": threshold,
                            }
                        }
                    }
                },
            )
        except Exception:  # noqa: BLE001
            self.logger.exception("目标点标记识别失败")
            return None
        if not detail or not detail.hit or detail.best_result is None:
            return None
        try:
            return tuple(int(v) for v in detail.best_result.box)
        except (TypeError, ValueError):
            return None

    def _near_sizes(self, w: int) -> list[int]:
        """和宽度 w 最接近的尺寸档及前后各 2 档。"""
        k = min(range(len(self.SIZES)), key=lambda i: abs(self.SIZES[i] - w))
        return list(range(max(0, k - 2), min(len(self.SIZES), k + 3)))

    @staticmethod
    def _around(cx: int, cy: int, r: int) -> list[int]:
        x0, y0 = max(0, cx - r), max(0, cy - r)
        return [x0, y0, min(1280, cx + r) - x0, min(720, cy + r) - y0]

    def _find_marker(self, frame: Any, *, track_only: bool = False) -> tuple[int, int] | None:
        """
        找 NOTICE 标记，返回中心坐标。
        - 跟踪：上次位置附近、只用上次尺寸前后 5 档模板（约 0.2 s）；
        - 整屏：先用一半尺寸档粗找（约 1.4 s），命中后在附近用前后 5 档精确确认；
        最后都做颜色校验。track_only 时只跟踪不整屏找（走路途中用，保证更新快）。
        """
        box = None
        last = self._last_pos
        if last is not None:
            r = max(self.TRACK_RADIUS, self._last_w * 3) + self._track_misses * 60
            box = self._match(frame, self._around(*last, r), self._near_sizes(self._last_w), self.MATCH_TH)
        if box is None and not track_only:
            coarse = self._match(frame, list(self.SEARCH_ROI), self.COARSE_IDX, self.COARSE_TH)
            if coarse is not None:
                x, y, w, h = coarse
                box = self._match(
                    frame,
                    self._around(x + w // 2, y + h // 2, max(80, w * 2)),
                    self._near_sizes(w),
                    self.MATCH_TH,
                )
        if box is None:
            self._track_misses += 1
            if not track_only or self._track_misses > 6:
                self._last_pos = None
                self._track_misses = 0
            return None
        x, y, w, h = box
        roi = np.asarray(frame)[y : y + h, x : x + w, :3].astype(np.int16)
        if roi.size == 0:
            return None
        b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
        mn, mx = roi.min(axis=2), roi.max(axis=2)
        white = float(((mn > 185) & ((mx - mn) < 50)).mean())
        orange = float(((r > 165) & (g < 155) & (b < 135) & ((r - g) > 55)).mean())
        if white < self.MIN_WHITE or orange < self.MIN_ORANGE:
            self.logger.debug("目标点模板命中但颜色不符（白 %.2f 橙 %.2f），忽略", white, orange)
            return None
        self._last_pos = (x + w // 2, y + h // 2)
        self._last_w = w
        self._track_misses = 0
        return self._last_pos

    # ── 按键 ──────────────────────────────────────────────

    def _run(self, node: str) -> bool:
        try:
            result = self.context.run_action(node)
        except Exception:  # noqa: BLE001
            self.logger.exception("动作「%s」执行失败", node)
            result = None
        if result is None:
            self.disabled = True
            self.logger.warning("动作「%s」不可用（当前控制器未定义），本次运行停用目标点导航", node)
            return False
        return True

    def _press(self, label: str) -> None:
        if label in self._held:
            return
        if self._run(self.MOVE_NODES[label][0]):
            self._held.add(label)

    def _release(self, label: str) -> None:
        if label not in self._held:
            return
        self._held.discard(label)
        try:
            self.context.run_action(self.MOVE_NODES[label][1])
        except Exception:  # noqa: BLE001
            self.logger.exception("松开「%s」失败", label)

    def _release_moves(self) -> None:
        for label in list(self._held):
            self._release(label)

    def _hold_for(self, label: str, duration: float) -> None:
        self._press(label)
        try:
            self._sleep(duration)
        finally:
            self._release(label)

    def _release_attack(self) -> None:
        for node in ("松开攻击", "松开闪避"):
            try:
                self.context.run_action(node)
            except Exception:  # noqa: BLE001
                pass

    def _stopping(self) -> bool:
        return bool(self.context.tasker.stopping)

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not self._stopping():
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.05, left))
