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
2. **读取编队就是权威**：这一位读到角色名就写入，哪怕与上次不同——肉鸽局内换人、
   编队被改都靠它跟上；只有没读到名字时才保留旧值，绝不清空。
   （旧规则是「已有专属 cls 的色位一律保留，选人链比 OCR 可信」，但选人链根本不
   写编队——它只写 ``选择角色程序.attach.picked``；那条规则实际保护的是本函数上一次
   写进去的旧值，后果是局内换人后 OCR 读到新角色也被丢掉。）
3. **只能失败，不能断链**：异常一律吞掉，任务照常往下点作战开始，最坏结果只是没读到
   （战斗框架按缺省值退回通用作战并播报）。
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.notify import notify
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_COLORS,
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
# 肉鸽3 队伍调整页：按角色头像模板匹配（节点只在 Team_Roster.jsonc 里定义一次）
TEMPLATE_NODE = "识别角色模板"

# slots 模式缺省值（1280x720 真机实测 2026-12 矩阵循生「队伍调整」页）：
# 三个成员位竖直排列，头像框 82x88，行距 ~126；第一行会被流程强制改成红色位 → R。
DEFAULT_SLOT_ROI: tuple[int, int, int, int] = (205, 217, 82, 341)
DEFAULT_SLOT_ROWS: tuple[dict[str, Any], ...] = (
    {"slot": "R", "y": 217},
    {"slot": "B", "y": 343},
    {"slot": "Y", "y": 470},
)
# 命中框圆心离行框圆心多少像素以内算同一行（行距 126，取一半偏保守）
SLOT_ROW_TOLERANCE = 50
# 头像模板匹配阈值（矩阵卡面带绿底，走 green_mask）。
# 实测：队伍调整页头像和「矩阵_」模板同位置同尺寸，但模板抠图构图略有差异，
# 正确答案只有 0.56 左右、次优 0.44；所以阈值不能按常规 0.85 卡，改成
# 「过阈值 + 最高分明显高于次高分」双条件（见 SLOT_SCORE_MARGIN）。
SLOT_TEMPLATE_THRESHOLD = 0.5
# 最高分要比次高分高这么多才算认出来，避免两张相似头像五五开时猜错
SLOT_SCORE_MARGIN = 0.03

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
CLOSE_WINDOW_TRIES = 3  # 点 ✕ 后窗口还在就再点
CLOSE_WINDOW_SETTLE = 0.8  # 点 ✕ 后等窗口收起再确认
WINDOW_CLICK_RETRY = 1  # 点「更换」后没等到窗口时补点的次数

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
    把读取编队读到的色位合并进现有 attach。

    :return: (roster, names, changed_colors)
        changed_colors = 读到的角色与旧值不同、被改写的色位（旧值为空的首次填充不算）。

    **读取编队就是权威**（2026-12-08 定）：这一位读到角色名就写入，哪怕与上次不同；
    没读到名字才保留旧值，绝不清空。

    旧规则「已有专属 cls 的色位一律保留（选人链比 OCR 可信）」已废弃：选人链根本不写
    编队（只写 ``选择角色程序.attach.picked``），那条规则实际保护的是本函数上一次写
    进去的旧值——实测肉鸽局内换人后，18:50/18:54 两次都读到「比安卡·深痕」0.9996，
    仍被丢掉按旧值「拉弥亚·深谣」跑，深谣的阶段判据全程 miss，整场不消球。
    """
    attach = load_team_attach(context)
    old_names = load_team_names_from_context(context)
    roster: dict[str, str] = {}
    names: dict[str, str] = {}
    changed: list[str] = []

    for color in TEAM_COLORS:
        old_cls = str(attach.get(color, "")).strip()
        old_name = old_names.get(color, "")
        read_name = str(read_slots.get(color, "") or "").strip()
        read_cls = role_display_name_to_cls(read_name) if read_name else ""

        if read_cls:
            if old_cls and old_cls != read_cls:
                changed.append(color)
            roster[color] = read_cls
            names[color] = read_name
            continue

        roster[color] = old_cls
        names[color] = old_name

    return roster, names, changed


# -- slots 模式（矩阵队伍调整页）参数与归类 ---------------------------


def _matrix_templates(role_info: Any) -> list[str]:
    """角色在肉鸽3 界面用的头像模板（``矩阵_`` 前缀那套）。"""
    templates = role_info.get("template") if isinstance(role_info, Mapping) else None
    if not isinstance(templates, (list, tuple)):
        return []
    return [item for item in templates if isinstance(item, str) and "矩阵_" in item]


def _as_roi(raw: Any, default: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        try:
            return tuple(int(value) for value in raw)  # type: ignore[return-value]
        except (TypeError, ValueError):
            pass
    return default


def _as_rows(raw: Any) -> tuple[dict[str, Any], ...]:
    """``[{"slot": "R", "y": 217}, ...]``；非法项跳过，全空回缺省三行。"""
    if not isinstance(raw, (list, tuple)):
        return DEFAULT_SLOT_ROWS
    rows: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        slot = str(item.get("slot", "")).upper()
        if slot not in TEAM_COLORS:
            continue
        try:
            y = int(item.get("y"))
        except (TypeError, ValueError):
            continue
        rows.append({"slot": slot, "y": y})
    return tuple(rows) or DEFAULT_SLOT_ROWS


def _row_slot(rows: tuple[dict[str, Any], ...], box: Any) -> str | None:
    """命中框按 y 归行；离所有行都太远返回 None。"""
    if hasattr(box, "y"):
        top = int(box.y)
    else:
        try:
            top = int(tuple(box)[1])
        except (TypeError, ValueError, IndexError):
            return None
    for row in rows:
        if abs(top - int(row["y"])) <= SLOT_ROW_TOLERANCE:
            return str(row["slot"])
    return None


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


def _parse_param(raw: Any) -> dict[str, Any]:
    """解析 custom_action_param（框架给的是 JSON 字符串；单测里也可能直接给 dict）。"""
    if not raw:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        _log().error("读取编队: custom_action_param 不是合法 JSON，按缺省参数处理: %r", raw)
        return {}
    return value if isinstance(value, dict) else {}


class ReadTeamRoster(CustomAction):
    """编队名单读取：``window`` 模式读左下切换窗口，``slots`` 模式读矩阵队伍调整页。"""

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        # 读不到编队是本流程的正常结局之一，不能把任务链打断。
        try:
            params = _parse_param(getattr(argv, "custom_action_param", None))
            mode = str(params.get("mode") or "window").strip().lower()
            if mode == "slots":
                return self._run_slots(context, params)
            return self._run_window(context)
        except Exception:  # noqa: BLE001
            _log().exception("读取编队: 未捕获异常，按未读到处理（不改节点）")
            return CustomAction.RunResult(success=True)

    # ── window 模式：编队页左下「⇄ 更换」→ 队长技设置 → 逐卡 OCR ─────

    def _run_window(self, context: Context) -> CustomAction.RunResult:
        image = _screencap(context)
        button_box = _box_of(context.run_recognition(SWITCH_BUTTON_NODE, image))
        if button_box is None:
            # 不在编队页（或这版界面没有切换按钮）：静默放过，别在别的界面上乱点。
            _log().info("读取编队: 没认到左下切换按钮，跳过（保持节点现值）")
            return CustomAction.RunResult(success=True)

        opened = False
        for attempt in range(1 + WINDOW_CLICK_RETRY):
            if attempt:
                # 实测偶发：点了「更换」但窗口没弹（界面还没就绪就点了）。补点一次。
                button_box = _box_of(
                    context.run_recognition(SWITCH_BUTTON_NODE, _screencap(context))
                )
                if button_box is None:
                    break  # 按钮不见了：窗口可能晚开、挡住了按钮，交给下面的关闭
                _log().info("读取编队: 窗口没弹出来，再点一次切换按钮")
            click_x, click_y = _box_center(button_box)
            _log().info("读取编队: 点开左下切换按钮 (%s, %s)", click_x, click_y)
            context.tasker.controller.post_click(click_x, click_y).wait()
            opened = self._wait_window(context)
            if opened or _stopping(context):
                break
        positions = self._read_slot_names(context) if opened else {}
        self._close_window(context)

        slots = slots_from_positions(positions)
        found = {color: name for color, name in slots.items() if name}
        if not found:
            self._warn(context, "读取编队失败：窗口里没认出任何角色，本场按节点现值（通用作战）")
            return CustomAction.RunResult(success=True)

        roster, names, changed = merge_with_existing(context, slots)
        if changed:
            _log().info(
                "读取编队: 色位 %s 与上次不同，按读取编队为准更新",
                ",".join(sorted(changed)),
            )
        if not roster.get("R"):
            # 红位 = 中间那张卡 = 进战时在场上的人，认不出他就不知道开谁的手法。
            # 但队友信息不该跟着丢：红位占位通用作战，蓝/黄照写。
            roster["R"] = GENERIC_CLS_NAME
            self._warn(
                context,
                f"红位（在场上的人）没认出，本场按通用作战起手；队友仍记为 {found}",
            )

        publish_team_roster(context, roster, names=names, source="read")
        _log().info(
            "读取编队完成: %s",
            ", ".join(f"{color}={names[color] or '空'}" for color in TEAM_COLORS),
        )
        return CustomAction.RunResult(success=True)

    # ── slots 模式：矩阵循生「队伍调整」页 → 三行头像位模板匹配 ──────

    def _run_slots(
        self, context: Context, params: dict[str, Any]
    ) -> CustomAction.RunResult:
        """
        不点任何按钮，直接对队伍调整页的三行头像位做角色头像模板匹配。

        Maa 的多模板匹配结果不带模板名，所以按角色逐个跑：一个角色一次识别，
        模板限制在该角色自己的 ``矩阵_`` 头像上；命中框按 y 归到哪一行。
        """
        roi = _as_roi(params.get("roi"), DEFAULT_SLOT_ROI)
        rows = _as_rows(params.get("rows"))
        threshold = float(params.get("threshold", SLOT_TEMPLATE_THRESHOLD))
        margin = float(params.get("margin", SLOT_SCORE_MARGIN))
        image = _screencap(context)

        hits: list[tuple[str, float, int, str]] = []
        for order, (role_key, role_info) in enumerate(ROLE_ACTIONS.items()):
            templates = _matrix_templates(role_info)
            if not templates:
                continue
            override = {
                TEMPLATE_NODE: {
                    "recognition": {
                        "param": {
                            "roi": list(roi),
                            "template": templates,
                            "threshold": [threshold] * len(templates),
                            "green_mask": True,
                        }
                    }
                }
            }
            reco = context.run_recognition(TEMPLATE_NODE, image, override)
            box = _box_of(reco)
            if box is None:
                continue
            slot = _row_slot(rows, box)
            if slot is None:
                continue
            score = float(
                getattr(getattr(reco, "best_result", None), "score", 0.0) or 0.0
            )
            hits.append((slot, score, order, role_key))

        hits.sort(key=lambda item: (-item[1], item[2]))
        _log().info(
            "矩阵头像匹配分数: %s",
            ", ".join(f"{role}={score:.3f}" for _slot, score, _order, role in hits),
        )

        if not hits:
            self._warn(
                context,
                "矩阵队伍识别失败：队伍调整页没匹配到任何角色，本场按通用作战",
            )
            return CustomAction.RunResult(success=True)

        best_slot, best_score, _order, best_role = hits[0]
        second_score = hits[1][1] if len(hits) > 1 else 0.0
        if best_score < threshold:
            self._warn(
                context,
                f"矩阵队伍识别失败：最高分 {best_score:.2f}（{best_role}）低于阈值 {threshold:.2f}，本场按通用作战",
            )
            return CustomAction.RunResult(success=True)
        if best_score - second_score < margin:
            self._warn(
                context,
                f"矩阵队伍识别失败：最高分 {best_score:.2f}（{best_role}）与次优 {second_score:.2f} 太接近，本场按通用作战",
            )
            return CustomAction.RunResult(success=True)

        # 同一行可能被多个模板命中（皮肤/误配），取分数最高的那个
        chosen: dict[str, str] = {}
        for slot, score, _order, role_key in hits:
            if score < threshold:
                continue
            if slot == best_slot and role_key != best_role:
                continue
            chosen.setdefault(slot, role_key)

        roster, names, changed = merge_with_existing(context, chosen)
        if changed:
            _log().info(
                "矩阵队伍: 色位 %s 与上次不同，按读取编队为准更新",
                ",".join(sorted(changed)),
            )
        if not roster.get("R"):
            roster["R"] = GENERIC_CLS_NAME
            self._warn(
                context,
                f"矩阵红位（首发）没认出，按通用作战起手；已认出位置 {sorted(chosen)}",
            )
        publish_team_roster(context, roster, names=names, source="read")
        _log().info(
            "矩阵队伍读取完成: %s",
            ", ".join(f"{slot}={name}" for slot, name in sorted(chosen.items())),
        )
        return CustomAction.RunResult(success=True)

    # ── 公共小工具 ──────────────────────────────────────────────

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
        关窗口：先识别「关闭编队窗口」（认到「队长技设置」），认到才执行它的点击（右上角 ✕）。

        不能用 ``run_task``：节点继承 ``default_pipeline`` 的 ``on_error=返回主菜单_err``，
        窗口没开时识别会一直等到超时（约 20 s），然后整条任务被带回主界面、重进肉鸽
        （实测 15:39 / 18:04 / 21:51 三次，都是点「更换」没弹窗之后）。
        窗口不在就什么都不做；点击坐标仍取节点配置，不在代码里写死。
        点完要确认窗口真的关了：刚读完名字马上点 ✕ 偶尔会被忽略（2026-12-10 实测，读完 0.3 s
        后点，窗口没关，之后「作战开始」点在窗口后面，窗口里的「当前选择」又被别的确认节点
        反复点击），所以最多点 CLOSE_WINDOW_TRIES 次。
        """
        try:
            for attempt in range(CLOSE_WINDOW_TRIES):
                reco = context.run_recognition(CLOSE_WINDOW_NODE, _screencap(context))
                if reco is None or not getattr(reco, "hit", False):
                    return  # 窗口不在（或已关掉）
                if attempt:
                    _log().info("读取编队: 编队窗口还开着，再点一次关闭（第 %d 次）", attempt + 1)
                context.run_action(CLOSE_WINDOW_NODE)
                time.sleep(CLOSE_WINDOW_SETTLE)
            _log().warning("读取编队: 点了 %d 次关闭，编队窗口仍未关闭", CLOSE_WINDOW_TRIES)
        except Exception:  # noqa: BLE001 - 关不掉也要继续，最坏是下一屏识别被挡
            _log().debug("读取编队: 关闭编队窗口失败", exc_info=True)
