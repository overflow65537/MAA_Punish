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
MAA_Punish 战斗换人 QTE（QTE.onnx 模型）
作者:overflow65537
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from action.combat.core.role_detect import (
    attack_templates_for_cls,
    is_cls_on_field,
    is_switch_arrived,
)
from action.combat.timing import active_delay

if TYPE_CHECKING:
    from maa.context import Context

logger = logging.getLogger(__name__)

# QTE.onnx 标签：
#   0 red_qte / 1 red_qte_ready   —— 换人 vs 放 QTE 技能
#   2 yellow_qte / 3 yellow_qte_ready
#   4 blue_qte / 5 blue_qte_ready
# 切人只匹配 *_qte；*_qte_ready 用于释放 QTE 技能。
COLOR_TO_SWITCH_CLASS: dict[str, int] = {
    "R": 0,
    "Y": 2,
    "B": 4,
}

COLOR_TO_SKILL_CLASS: dict[str, int] = {
    "R": 1,
    "Y": 3,
    "B": 5,
}

COLOR_TO_QTE_NODE: dict[str, str] = {
    "R": "切换红色QTE",
    "B": "切换蓝色QTE",
    "Y": "切换黄色QTE",
}

COLOR_TO_LOWCODE_NODE: dict[str, str] = {
    "R": "切换红",
    "Y": "切换黄",
    "B": "切换蓝",
}

_CLICK_QTE_MAX_LOOPS = 100
_DEFAULT_VERIFY_TIMEOUT = 12.0
_DEFAULT_VERIFY_POLL = 0.05
_QTE_CLICK_BURST = 3
CHAR_CHECK_ATTACK_COUNT = 2
# 全表扫描里每条模板识别前的盲发顺序：消球 → 普攻 → 大招。
# 只用于扫描路径；专属角色每 tick 的预检仍走 blind_attack_click，
# 免得盲消球打乱它们 Arrange_Signal_Balls 的三消。
SCAN_BALL_SLOT = 2
# 泛用目标（没有 attack_template 可比）的到位判定：等目标色 QTE 消失，
# 超时按已到位兜底——旧逻辑对泛用目标必然跑满 12s 并记失败。
_GENERIC_VERIFY_TIMEOUT = 1.5
_GENERIC_RECLICK_INTERVAL = 0.5
_GENERIC_MAX_CLICKS = 8


def blind_attack_click(context: Context, *, attack_count: int = 1) -> None:
    """识别等待期间盲发普攻/闪避，走 Pipeline 节点（Win32 为 ClickKey）。"""
    image = context.tasker.controller.post_screencap().wait().get()
    need_dodge = context.run_recognition("自动闪避", image)
    if need_dodge and need_dodge.hit:
        context.run_action("闪避")
    for _ in range(max(1, attack_count)):
        context.run_action("攻击")


def _ball_slot(ball_slot: int) -> int:
    """消球位收敛到 1~8；非法值退回 SCAN_BALL_SLOT。"""
    slot = abs(int(ball_slot))
    return slot if 1 <= slot <= 8 else SCAN_BALL_SLOT


def scan_action_tick(context: Context, *, ball_slot: int = SCAN_BALL_SLOT) -> None:
    """扫描等待期间的一轮盲发：消一次球 + 点一次普攻 + 按一次大招。

    全表扫描（``detect_current_role``）每条模板识别前调用一次。扫描期间场上多半是
    泛用角色，这样扫完一遍的几秒里也在持续消球/普攻/放技能，而不是只点普攻。
    """
    image = context.tasker.controller.post_screencap().wait().get()
    need_dodge = context.run_recognition("自动闪避", image)
    if need_dodge and need_dodge.hit:
        context.run_action("闪避")
    context.run_action(f"消球{_ball_slot(ball_slot)}")
    context.run_action("攻击")
    context.run_action("技能")


def _box_center(box: Any) -> tuple[int, int]:
    return int(box[0] + box[2] / 2), int(box[1] + box[3] / 2)


def _click_box(context: Context, box: Any) -> None:
    x, y = _box_center(box)
    context.tasker.controller.post_click(x, y).wait()


def _recognize_qte(
    context: Context, color: str, image: Any | None
) -> Any | None:
    node = COLOR_TO_QTE_NODE.get(color.upper())
    if not node:
        return None
    if image is None:
        image = context.tasker.controller.post_screencap().wait().get()
    result = context.run_recognition(node, image)
    if result and result.hit and result.best_result:
        return result
    return None


def detect_visible_team_colors(
    context: Context, image: Any | None = None
) -> list[str]:
    """
    扫描当前可见的换人 QTE，返回 R/B/Y 列表（按屏幕 y 从上到下）。
    """
    if image is None:
        image = context.tasker.controller.post_screencap().wait().get()

    candidates: list[tuple[float, str]] = []
    for color, node in COLOR_TO_QTE_NODE.items():
        result = context.run_recognition(node, image)
        if result and result.hit and result.best_result:
            box = result.best_result.box  # type: ignore[attr-defined]
            center_y = box[1] + box[3] / 2
            candidates.append((center_y, color))

    candidates.sort(key=lambda item: item[0])
    return [color for _, color in candidates]


def click_qte_by_color(
    context: Context, color: str, image: Any | None = None, *, burst: int = 1
) -> bool:
    """按色位持续点击 QTE 换人区（QTE.onnx），默认可连点 burst 次。"""
    result = _recognize_qte(context, color, image)
    if not result:
        return False

    box = result.best_result.box  # type: ignore[attr-defined]
    for _ in range(max(1, burst)):
        _click_box(context, box)
    return True


def _switch_generic_target(
    context: Context,
    color: str,
    qte_x: int,
    qte_y: int,
    *,
    attacker_callback: Callable[[], Any] | None = None,
    should_stop: Callable[[], bool] | None = None,
    poll_interval: float = _DEFAULT_VERIFY_POLL,
    timeout: float = _GENERIC_VERIFY_TIMEOUT,
) -> bool:
    """
    泛用目标（没有 attack_template）的到位判定：目标色 QTE 消失即到位。

    泛用角色 cls 同为 GeneralFight，模板比不出「切没切过去」，颜色级 QTE 是唯一可用
    信号。超过 ``timeout`` 仍未消失按已到位兜底——旧逻辑对泛用目标必然跑满 12s 再记
    失败，这里宁可少等，真正的场上角色由下一 tick 的扫描自纠。
    """
    deadline = time.monotonic() + timeout
    next_click_at = 0.0
    clicks = 0
    while clicks < _GENERIC_MAX_CLICKS:
        if should_stop is not None and should_stop():
            return False
        now = time.monotonic()
        if now >= deadline:
            break
        if now >= next_click_at:
            if attacker_callback is not None:
                attacker_callback()
            context.tasker.controller.post_click(qte_x, qte_y).wait()
            clicks += 1
            next_click_at = now + _GENERIC_RECLICK_INTERVAL
        image = context.tasker.controller.post_screencap().wait().get()
        if _recognize_qte(context, color, image) is None:
            logger.debug(
                "切人到位(泛用目标): 色位=%s QTE 已消失 clicks=%d", color, clicks
            )
            return True
        time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))

    logger.warning(
        "切人到位兜底: 色位=%s %.1fs 内 QTE 未消失，按已到位处理 clicks=%d",
        color,
        timeout,
        clicks,
    )
    return True


def attempt_switch_to_color(
    context: Context,
    color: str,
    target_cls: str,
    *,
    attacker_callback: Callable[[], Any] | None = None,
    verify_timeout: float = _DEFAULT_VERIFY_TIMEOUT,
    poll_interval: float = _DEFAULT_VERIFY_POLL,
    should_stop: Callable[[], bool] | None = None,
) -> bool:
    """
    切人：首次截屏须识别到目标 QTE，之后盲发「攻击 + 换人」直到成功或超时。

    循环内不再重复识别 QTE 位置；仅截屏验证是否已切到目标角色。
    泛用目标（无 attack_template）改用「目标色 QTE 消失 + 短兜底」判定，见
    ``_switch_generic_target``。
    """
    target = color.upper()
    deadline = time.monotonic() + verify_timeout
    # 泛用角色（GeneralFight 等）：模板比不出「切没切过去」，预检也判不了到位
    generic_target = not attack_templates_for_cls(target_cls)
    logger.debug(
        "切人尝试: 色位=%s cls=%s 超时=%.1fs%s",
        target,
        target_cls,
        verify_timeout,
        "（泛用目标，按 QTE 消失判定）" if generic_target else "",
    )

    image = context.tasker.controller.post_screencap().wait().get()
    if not generic_target and is_switch_arrived(context, image, target_cls):
        logger.debug("切人到位: %s (%s)", target, target_cls)
        return True

    qte_result = _recognize_qte(context, target, image)
    if not qte_result:
        logger.debug("切人失败: 色位=%s 未识别到 QTE", target)
        return False

    qte_x, qte_y = _box_center(qte_result.best_result.box)  # type: ignore[attr-defined]
    logger.debug("切人 QTE 已识别: 色位=%s 坐标=(%s, %s)", target, qte_x, qte_y)

    if generic_target:
        return _switch_generic_target(
            context,
            target,
            qte_x,
            qte_y,
            attacker_callback=attacker_callback,
            should_stop=should_stop,
            poll_interval=poll_interval,
        )

    while time.monotonic() < deadline:
        if should_stop is not None and should_stop():
            return False

        if attacker_callback is not None:
            attacker_callback()
        context.tasker.controller.post_click(qte_x, qte_y).wait()

        image = context.tasker.controller.post_screencap().wait().get()
        if is_switch_arrived(context, image, target_cls):
            logger.debug("切人到位: %s (%s)", target, target_cls)
            return True

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(poll_interval, remaining))

    logger.debug("切人超时: 色位=%s cls=%s", target, target_cls)
    return False


def click_qte_until_done(
    context: Context,
    color: str,
    image: Any | None = None,
    *,
    tick_callback: Callable[[], Any] | None = None,
    max_loops: int = _CLICK_QTE_MAX_LOOPS,
) -> bool:
    """
    点击 QTE 并在动画期间持续跟进，直到 QTE 区消失（对齐旧 switch _click_qte）。
    """
    if not click_qte_by_color(context, color, image):
        return False

    for _ in range(max_loops):
        if tick_callback is not None:
            tick_callback()
        image = context.tasker.controller.post_screencap().wait().get()
        result = _recognize_qte(context, color, image)
        if result:
            box = result.best_result.box  # type: ignore[attr-defined]
            for _ in range(_QTE_CLICK_BURST):
                _click_box(context, box)
        else:
            return True
        if not active_delay(
            _DEFAULT_VERIFY_POLL,
            on_tick=tick_callback,
        ):
            return False

    return True
