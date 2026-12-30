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

"""QTE 技能 ready 识别与点击（独立于 core 包，避免循环 import）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from action.combat.qte import detect_qte

if TYPE_CHECKING:
    from maa.context import Context
    from maa.define import NeuralNetworkResult

_AUTO_RELEASE_SCAN_ORDER = ("R", "B", "Y")


def _box_center(box: Any) -> tuple[int, int]:
    return int(box[0] + box[2] / 2), int(box[1] + box[3] / 2)


def _click_box(context: Context, box: Any) -> None:
    x, y = _box_center(box)
    context.tasker.controller.post_click(x, y).wait()


def recognize_release_qte(
    context: Context, color: str, image: Any
) -> NeuralNetworkResult | None:
    """返回指定色位的技能就绪头像。"""
    return detect_qte(context, image).skill_target(color)


def click_release_qte_if_ready(context: Context, color: str, image: Any) -> bool:
    """识别 ready 则点击，不再走 run_action 二次识别。"""
    result = recognize_release_qte(context, color, image)
    if not result:
        return False
    _click_box(context, result.box)
    return True


def click_any_release_qte(
    context: Context,
    image: Any,
    colors: tuple[str, ...] = _AUTO_RELEASE_SCAN_ORDER,
) -> str | None:
    """一次检测所有就绪头像，按指定色位顺序点击第一个。"""
    if not colors:
        return None
    qte = detect_qte(context, image)
    for color in colors:
        target = qte.skill_target(color)
        if target is not None:
            _click_box(context, target.box)
            return color.upper()
    return None
