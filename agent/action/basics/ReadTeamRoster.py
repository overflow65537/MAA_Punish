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

"""作战开始前读编队：点开左下切换按钮，OCR 窗口里的角色名，写进 ``战斗队伍色位``。

为什么要有这一步：战斗框架进战只认 ``战斗队伍色位`` 这份战前名单，不再在战斗里识别
场上角色。选人链能写到名单的流程（战区/囚笼/主线/肉鸽）走选人；**预设编队、主线指定
编队、拟真围剿**这类流程没有选人也没有名字，就靠这里读一次真实编队。

界面（1280x720 真机实测，2026-12）：编队页左下角「⇄ 更换」按钮 → 点击后弹出「队长技
设置」窗口，三张卡横排、卡下是角色名，窗口右上角 ✕ 关闭。

**横排位置 = 色位：左=蓝(B)，中=红(R)，右=黄(Y)**；缺谁就空哪一格，卡片不挪位。
中间那张带「当前选择」，也就是编队页右侧「首个进场」的红色位——进战站在场上的就是它，
所以 current 固定按 R 处理。ROI 与节点见 ``Auto_Battle/Team_Roster.jsonc``。

三条硬约束：

1. **宁可认不出，绝不猜错**：名字只用来挑战斗手法，猜错等于用错手法，比退化成通用
   作战更糟。只接受「角色库全名精确」「短名精确」「唯一包含」三种命中，多义算认不出。
2. **只补空位，不覆盖选人结果**：已经写着专属 cls 且带名字的色位保持原样——选人链
   比 OCR 可靠；只填空位和 ``GeneralFight`` 占位位。
3. **只能失败，不能断链**：异常一律吞掉，任务照常往下点作战开始，最坏结果只是没读到
   （战斗框架按缺省值退回通用作战并播报）。
"""

from __future__ import annotations

import time
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.notify import notify
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_COLORS,
    is_placeholder_cls,
    load_team_attach,
    load_team_names_from_context,
    publish_team_roster,
    role_display_name_to_cls,
)

# 窗口里三张卡的横排位置 → 色位。真机实测（2026-12）：左=蓝、中=红（带「当前选择」）、
# 右=黄；空位留空，卡片不挪位。顺序若因界面改版变了，只改这一行。
POS_TO_COLOR: dict[str, str] = {"pos1": "B", "pos2": "R", "pos3": "Y"}

# 四个节点名必须与 Auto_Battle/Team_Roster.jsonc 完全一致：
# test_read_team_roster.py 会读 JSONC 逐个比对，改名漏改这里立刻红。
#
# 「读取编队」同时是 Pipeline 触发器（挂作战开始门前）和按钮识别节点：本动作只用
# run_recognition 跑它的识别，不会连带触发它自己的 Custom action，所以 ROI 只有一份。
SWITCH_BUTTON_NODE = "读取编队"
ROLE_NAME_NODE = "识别角色名"
LEADER_FLAG_NODE = "识别队长位置"
CLOSE_WINDOW_NODE = "关闭编队窗口"

# 三张卡下角色名的 ROI（1280x720）。位置沿用旧 IdentifyRoles 的实测值
# （pos1 209,303 / pos2 514,308 / pos3 821,302），纵向放宽到 288..330：
# 这一版界面的名字基线在 y≈297..318，照旧值会切掉字头。三条横向不重叠。
SLOT_NAME_ROIS: dict[str, tuple[int, int, int, int]] = {
    "pos1": (200, 288, 280, 42),
    "pos2": (510, 288, 270, 42),
    "pos3": (815, 288, 260, 42),
}

# 点完按钮到窗口出来要多久没有定论：轮询窗口名单节点比 sleep 固定时长更稳。
WINDOW_WAIT_TIMEOUT = 3.0
WINDOW_POLL_INTERVAL = 0.3

# 干扰字符：OCR 常把间隔号读成各种空心点，试用的方括号标记也会混进正文。
_INTERPUNCT = "\u00b7\u2022\u2027\u30fb\u2219\uff65\u22c5"
_TRIAL_MARKS = ("[试用]", "【试用】", "［试用］")


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


# -- 文本归一化与角色名匹配 -------------------------------------------


def normalize_name(text: Any) -> str:
    """去掉空白、试用标记与空心点变体；用于比较，不用于展示。"""
    value = str(text or "")
    for mark in _TRIAL_MARKS:
        value = value.replace(mark, "")
    for char in _INTERPUNCT:
        value = value.replace(char, "")
    return "".join(value.split())


def match_role_name(text: Any) -> str:
    """OCR 文本 → 角色库全名（``ROLE_ACTIONS`` 的 key）；认不出返回空串。

    匹配顺序：全名精确 → 短名精确 → 唯一包含。短名在角色库里没有重名（39 个角色里
    只有 cls_name=GeneralFight 被 17 个人共用，那不影响名字），所以短名可以精确比。
    包含匹配只在**唯一命中**时接受，多义一律算认不出——猜错角色等于用错手法。
    """
    key = normalize_name(text)
    if not key:
        return ""

    for full_name in ROLE_ACTIONS:
        if normalize_name(full_name) == key:
            return full_name

    short_hits = [
        full_name
        for full_name, role_info in ROLE_ACTIONS.items()
        if normalize_name(role_info.get("name")) == key
    ]
    if len(short_hits) == 1:
        return short_hits[0]

    # 双向包含：OCR 可能多读后缀（战力/等级），也可能少读姓氏前缀。
    contains = [
        full_name
        for full_name in ROLE_ACTIONS
        if key in normalize_name(full_name)
        or normalize_name(full_name) in key
    ]
    if len(contains) == 1:
        return contains[0]
    if contains:
        _log().info("读取编队: 名字 %r 命中多个角色 %s，按认不出处理", text, contains)
    return ""


def slots_from_positions(positions: dict[str, str]) -> dict[str, str]:
    """
    三张卡读到的角色名 → R/B/Y 色位（认不出的位留空串，三键每次都写满）。

    按横排位置映射：左 pos1=蓝(B)，中 pos2=红(R)，右 pos3=黄(Y)。
    只有一个名字而它不在红位时兜底落到红位——单人队的唯一成员必然是首发红色。
    """
    slots = {color: "" for color in TEAM_COLORS}
    for pos, name in positions.items():
        if not name:
            continue
        color = POS_TO_COLOR.get(pos)
        if color:
            slots[color] = name

    filled = [color for color in TEAM_COLORS if slots[color]]
    if not slots["R"] and len(filled) == 1:
        only = filled[0]
        slots["R"], slots[only] = slots[only], ""
    return slots


def merge_with_existing(
    context: Context, read_slots: dict[str, str]
) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """
    把 OCR 读到的色位合并进现有 attach。

    :return: (roster, names, kept_colors)
        kept_colors = 因为「已经是专属角色 + 有名字」而没被 OCR 覆盖的色位。

    规则：已有专属 cls 的色位一律保留（选人链比 OCR 可信）；空位与 ``GeneralFight``
    占位位用 OCR 结果补。某位没读到名字时保留原有值，不会被读空。
    """
    attach = load_team_attach(context)
    old_names = load_team_names_from_context(context)
    roster: dict[str, str] = {}
    names: dict[str, str] = {}
    kept: list[str] = []

    for color in TEAM_COLORS:
        old_cls = str(attach.get(color, "")).strip()
        old_name = old_names.get(color, "")
        read_name = str(read_slots.get(color, "") or "").strip()
        read_cls = role_display_name_to_cls(read_name) if read_name else ""

        if old_cls and not is_placeholder_cls(old_cls):
            roster[color] = old_cls
            names[color] = old_name
            if read_cls and read_cls != old_cls:
                kept.append(color)
            continue

        roster[color] = read_cls or old_cls
        names[color] = read_name or old_name

    return roster, names, kept


# -- 框架交互小工具 ---------------------------------------------------


def _best_text(reco: Any) -> str:
    """取最佳结果的文本；没命中就空串。"""
    if not (reco and getattr(reco, "hit", False)):
        return ""
    best = getattr(reco, "best_result", None)
    return str(getattr(best, "text", "") or "") if best is not None else ""


def _box_of(reco: Any) -> Any | None:
    """取命中框；真没命中时框架会把 box 置 None，所以不能只看 hit。"""
    if not (reco and getattr(reco, "hit", False)):
        return None
    for attr in ("filtered_results", "all_results"):
        values = getattr(reco, attr, None)
        if values:
            for item in values:
                box = getattr(item, "box", None)
                if box is not None:
                    return box
    return getattr(getattr(reco, "best_result", None), "box", None)


def _box_center(box: Any) -> tuple[int, int]:
    if hasattr(box, "x"):
        return int(box.x + box.w / 2), int(box.y + box.h / 2)
    x, y, w, h = (int(value) for value in tuple(box)[:4])
    return x + w // 2, y + h // 2


def _screencap(context: Context) -> Any:
    return context.tasker.controller.post_screencap().wait().get()


def _stopping(context: Context) -> bool:
    tasker = getattr(context, "tasker", None)
    return bool(getattr(tasker, "stopping", False))


class ReadTeamRoster(CustomAction):
    """把左下切换窗口里的编队名字写进 ``战斗队伍色位``。"""

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        # 读不到编队是本流程的正常结局之一，不能把任务链打断。
        try:
            return self._run(context)
        except Exception:  # noqa: BLE001
            _log().exception("读取编队: 未捕获异常，按未读到处理（不改节点）")
            return CustomAction.RunResult(success=True)

    def _run(self, context: Context) -> CustomAction.RunResult:
        image = _screencap(context)
        button_box = _box_of(context.run_recognition(SWITCH_BUTTON_NODE, image))
        if button_box is None:
            # 不在编队页（或这版界面没有切换按钮）：静默放过，别在别的界面上乱点。
            _log().info("读取编队: 没认到左下切换按钮，跳过（保持节点现值）")
            return CustomAction.RunResult(success=True)

        click_x, click_y = _box_center(button_box)
        _log().info("读取编队: 点开左下切换按钮 (%s, %s)", click_x, click_y)
        context.tasker.controller.post_click(click_x, click_y).wait()

        opened = self._wait_window(context)
        positions = self._read_slot_names(context) if opened else {}
        self._close_window(context)

        slots = slots_from_positions(positions)
        found = {color: name for color, name in slots.items() if name}
        if not found:
            self._warn(context, "读取编队失败：窗口里没认出任何角色，本场按节点现值（通用作战）")
            return CustomAction.RunResult(success=True)

        roster, names, kept = merge_with_existing(context, slots)
        if kept:
            _log().info(
                "读取编队: 色位 %s 已是选人结果，保持不覆盖", ",".join(sorted(kept))
            )
        if not roster.get("R"):
            # 红位 = 中间那张卡 = 进战时在场上的人，认不出他就不知道开谁的手法。
            # 但队友信息不该跟着丢：红位占位通用作战，蓝/黄照写。
            roster["R"] = GENERIC_CLS_NAME
            self._warn(
                context,
                f"红位（在场上的人）没认出，本场按通用作战起手；队友仍记为 {found}",
            )

        publish_team_roster(
            context, roster, names=names, source="read", consumed=False
        )
        _log().info(
            "读取编队完成: %s",
            ", ".join(f"{color}={names[color] or '空'}" for color in TEAM_COLORS),
        )
        return CustomAction.RunResult(success=True)

    def _warn(self, context: Context, message: str) -> None:
        notify(context, message)

    def _wait_window(self, context: Context) -> bool:
        """
        轮询「识别队长位置」（窗口里那行「当前选择」）确认窗口真的开出来了。

        拿它当窗口信号比直接轮询三个名字便宜：一次识别就能判断，读名字只在
        确认之后做一遍。
        """
        deadline = time.monotonic() + WINDOW_WAIT_TIMEOUT
        while time.monotonic() < deadline:
            if _stopping(context):
                return False
            reco = context.run_recognition(LEADER_FLAG_NODE, _screencap(context))
            if reco is not None and getattr(reco, "hit", False):
                return True
            time.sleep(WINDOW_POLL_INTERVAL)
        _log().info("读取编队: %.1fs 内没等到队长技设置窗口", WINDOW_WAIT_TIMEOUT)
        return False

    def _read_slot_names(self, context: Context) -> dict[str, str]:
        """按旧 IdentifyRoles 的老办法：一张卡一条 ROI，各读一次名字。"""
        image = _screencap(context)
        positions: dict[str, str] = {}
        for pos, roi in SLOT_NAME_ROIS.items():
            reco = context.run_recognition(
                ROLE_NAME_NODE,
                image,
                {ROLE_NAME_NODE: {"recognition": {"param": {"roi": list(roi)}}}},
            )
            text = _best_text(reco)
            positions[pos] = match_role_name(text)
            if text and not positions[pos]:
                _log().debug("读取编队: %s 读到 %r 但不是角色名", pos, text)
        return positions

    def _close_window(self, context: Context) -> None:
        """
        关窗口：跑「关闭编队窗口」节点（认到「队长技设置」才点右上角 ✕）。

        识别与点击都在节点里，识别不到就什么都不做——比在这里盲点坐标安全，
        窗口没开时不会误触编队页上的其他按钮。
        """
        try:
            context.run_task(CLOSE_WINDOW_NODE)
        except Exception:  # noqa: BLE001 - 关不掉也要继续，最坏是下一屏识别被挡
            _log().debug("读取编队: 关闭编队窗口失败", exc_info=True)
