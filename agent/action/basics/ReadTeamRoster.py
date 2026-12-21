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

"""作战开始前读编队：OCR「队长技设置」窗口里的三个角色名，写进 ``战斗队伍色位``。

为什么要有这一步：战斗框架进战只认 ``战斗队伍色位`` 这份战前名单，不再在战斗里识别
场上角色。选人链能写到名单的流程（战区/囚笼/主线/肉鸽）走选人；**预设编队、主线指定
编队、拟真围剿**这类流程没有选人也没有名字，就靠这里读一次真实编队。

界面（1280x720 真机实测，2026-12）：编队页左下角「⇄ 更换」按钮 → 点击后弹出「队长技
设置」窗口，三张卡横排、卡下是角色名，窗口右上角 ✕ 关闭。

**分工**：点「更换」、等窗口、关窗口都是界面导航，由 Pipeline 负责（每个入口一条独立链：
``点击更换_<入口>`` → ``确认更换界面开启_<入口>`` → 本动作 → ``关闭编队窗口_<入口>``，
见 ``Auto_Battle/Team_Roster.jsonc``）。
本动作被调到的时候窗口已经开着，只做三件事：截图一次 → 按三条 ROI 各读一次名字 →
匹配落账；返回时窗口还开着，关窗交给 ``关闭编队窗口`` 节点。

**横排位置 = 色位：左=蓝(B)，中=红(R)，右=黄(Y)**；缺谁就空哪一格，卡片不挪位。
首发由编队页右侧的「首个进场」设置，和队长技的「当前选择」无关。
ROI 与节点见 ``Auto_Battle/Team_Roster.jsonc``。

三条硬约束：

1. **宁可认不出，绝不猜错**：名字只用来挑战斗手法，猜错等于用错手法，比退化成通用
   作战更糟。只接受「角色库全名精确」「短名精确」「唯一包含」三种命中，多义算认不出；
   读到的名字不在角色库里时写 ``GeneralFight`` 通用作战，绝不套用别的角色的专属手法。
2. **读取编队就是权威**：这一位读到角色名就写入，哪怕与上次不同——肉鸽局内换人、
   编队被改都靠它跟上；只有没读到名字时才保留旧值，绝不清空。
   （旧规则是「已有专属 cls 的色位一律保留，选人链比 OCR 可信」，但选人链根本不
   写编队——它只写 ``选择角色程序.attach.picked``；那条规则实际保护的是本函数上一次
   写进去的旧值，后果是局内换人后 OCR 读到新角色也被丢掉。）
3. 窗口中三个位置都没读到任何文字时返回失败，不改名单，由已有节点恢复。
"""

from __future__ import annotations

import json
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

# 窗口里三张卡的横排位置 → 色位。真机实测（2026-12）：左=蓝、中=红、
# 右=黄；空位留空，卡片不挪位。顺序若因界面改版变了，只改这一行。
POS_TO_COLOR: dict[str, str] = {"pos1": "B", "pos2": "R", "pos3": "Y"}

# 节点名必须与 Auto_Battle/Team_Roster.jsonc 完全一致：
# test_read_team_roster.py 会读 JSONC 逐个比对，改名漏改这里立刻红。
#
# 界面导航（点击更换_* / 确认更换界面开启_* / 关闭编队窗口_*）全在 Pipeline 里：本动作不再
# 认按钮也不再点击，被调到就说明窗口已经开着，只读名字。
ROLE_NAME_NODE = "识别角色名"
# 肉鸽3 队伍调整页：按角色头像模板匹配（节点只在 Team_Roster.jsonc 里定义一次）
TEMPLATE_NODE = "识别角色模板"

# slots 模式缺省值（1280x720 真机实测 2026-12 矩阵循生「队伍调整」页）：
# 三个成员位竖直排列，头像框 90x94，行距 126；第一行会被流程强制改成红色位 → R。
#
# ROI 必须比模板宽出一截：模板宽 90，旧值 ROI 也宽 82/90 时模板在横向只有一两个
# 落点，最佳位置一旦在边界外就永远对不齐（2026-12 的 25 次读取失败全是这个原因，
# 命中框 x 恒等于 ROI 左边界）。这里左右各留 15px、上下留 7px。
# 行 y 取头像格顶边：208 / 334 / 460，命中框顶边落在 ±50 内即归该行。
DEFAULT_SLOT_ROI: tuple[int, int, int, int] = (190, 195, 120, 380)
DEFAULT_SLOT_ROWS: tuple[dict[str, Any], ...] = (
    {"slot": "R", "y": 208},
    {"slot": "B", "y": 334},
    {"slot": "Y", "y": 460},
)
# 命中框圆心离行框圆心多少像素以内算同一行（行距 126，取一半偏保守）
SLOT_ROW_TOLERANCE = 50
# 头像模板匹配阈值（矩阵卡面带绿底，走 green_mask）。
# 实测（2026-12，7 角色 × 2 帧）：正确角色用等比模板稳定在 0.91 左右，
# 误配最高 0.57（渡边·尘铭撞深红囚影）。阈值定 0.7 两边都留得住余量，
# 再配合「最高分明显高于次高分」（见 SLOT_SCORE_MARGIN）兜底。
SLOT_TEMPLATE_THRESHOLD = 0.7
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

# 干扰字符：OCR 常把间隔号读成各种空心点，试用的方括号标记也会混进正文。
_INTERPUNCT = "\u00b7\u2022\u2027\u30fb\u2219\uff65\u22c5"
_TRIAL_MARKS = ("[试用]", "【试用】", "［试用］")


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


# -- 文本归一化与角色名匹配 -------------------------------------------


def normalize_name(text: Any) -> str:
    """去掉空白、试用标记与空心点变体；用于比较，不用于展示。"""
    value = _display_name(text)
    for char in _INTERPUNCT:
        value = value.replace(char, "")
    return value


def _display_name(text: Any) -> str:
    """OCR 文本 → 名单展示名：去试用标记与空白，保留间隔号。"""
    value = str(text or "")
    for mark in _TRIAL_MARKS:
        value = value.replace(mark, "")
    return "".join(value.split())


def match_role_name(text: Any) -> str:
    """OCR 文本 → 角色库全名（``ROLE_ACTIONS`` 的 key）；认不出返回空串。

    匹配顺序：全名精确 → 短名精确 → 唯一包含。短名在角色库里没有重名（39 个角色里
    只有 cls_name=GeneralFight 被 17 个人共用，那不影响名字），所以短名可以精确比。
    包含匹配只在**唯一命中**时接受，多义一律算认不出——猜错角色等于用错手法。

    返回空串只表示「不是已知的专属角色」；调用方会把读到的原文按 ``GeneralFight``
    通用作战落账，不会把它当成空位。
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

    # 别名精确匹配：如 OCR 常把「阿德莱德·破澜」读成「阿德莱德·破渊」
    alias_hits = [
        full_name
        for full_name, role_info in ROLE_ACTIONS.items()
        if any(
            normalize_name(alias) == key
            for alias in (role_info.get("aliases") or [])
        )
    ]
    if len(alias_hits) == 1:
        return alias_hits[0]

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
    三张卡读到的角色名 → R/B/Y 色位（没读到的位留空串，三键每次都写满）。

    按横排位置映射：左 pos1=蓝(B)，中 pos2=红(R)，右 pos3=黄(Y)。
    读到的名字可以是角色库全名（走专属手法）或 OCR 原文（走通用作战）；
    只有该位置没读到任何文字才是空串。
    """
    return {color: positions.get(pos, "") for pos, color in POS_TO_COLOR.items()}


def merge_with_existing(
    context: Context, read_slots: dict[str, str]
) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """
    把读取编队读到的色位合并进现有 attach。

    :return: (roster, names, changed_colors)
        changed_colors = 读到的角色与旧值不同、被改写的色位（旧值为空的首次填充不算）。

    **读取编队就是权威**（2026-12-08 定）：这一位读到角色名就写入，哪怕与上次不同；
    没读到名字才保留旧值，绝不清空；读到但不在角色库里的名字按 ``GeneralFight``
    通用作战落账，名字照写，绝不猜成别的专属角色。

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

        if read_name:
            if not read_cls:
                read_cls = GENERIC_CLS_NAME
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
    """角色在肉鸽3 队伍调整页用的头像模板（``矩阵队伍_`` 前缀那套）。

    这套模板跟肉鸽3 的**卡面**模板（``矩阵_`` 前缀，选人在用）是**两套独立资源**：
    两个界面把同一张立绘画成不同大小（卡面 ~82px、队伍调整页 ~90px），各自按最优
    比例从标准头像生成（卡面 ×0.88、本套 ×0.955），共用一套必然有一边对不上。
    实测正常头像：本套 0.91~0.92、次优 ≤0.55。
    """
    templates = role_info.get("template") if isinstance(role_info, Mapping) else None
    if not isinstance(templates, (list, tuple)):
        return []
    return [item for item in templates if isinstance(item, str) and "矩阵队伍_" in item]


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


def _screencap(context: Context) -> Any:
    return context.tasker.controller.post_screencap().wait().get()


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


def _publish_generic(context: Context) -> None:
    """矩阵队伍认不出：红位写通用作战，蓝/黄清空，不沿用上一次读到的角色（#249）。"""
    publish_team_roster(
        context,
        {"R": GENERIC_CLS_NAME, "B": "", "Y": ""},
        names={color: "" for color in TEAM_COLORS},
        source="read",
    )


class ReadTeamRoster(CustomAction):
    """编队名单读取：``window`` 模式读「队长技设置」窗口，``slots`` 模式读矩阵队伍调整页。

    两种模式都**只读**：不点按钮、不开窗、不关窗，界面导航全在 Pipeline 里。
    """

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        mode = "window"
        try:
            params = _parse_param(getattr(argv, "custom_action_param", None))
            mode = str(params.get("mode") or "window").strip().lower()
            if mode == "slots":
                return self._run_slots(context, params)
            return self._run_window(context)
        except Exception:  # noqa: BLE001
            _log().exception("读取编队: 未捕获异常，按未读到处理")
            if mode == "slots":
                # 矩阵队伍调整页没有关窗分支：按通用作战继续，同样不沿用旧角色。
                _publish_generic(context)
                return CustomAction.RunResult(success=True)
            return CustomAction.RunResult(success=False)

    # ── window 模式：窗口已由 Pipeline 点开（点击更换 → 确认更换界面开启）──

    def _run_window(self, context: Context) -> CustomAction.RunResult:
        """
        窗口已经开着，本方法只读不点。

        截图一次 → 按 ``SLOT_NAME_ROIS`` 三条 ROI 各读一次名字 → 匹配落账。
        不点按钮、不开窗、不关窗：界面导航由 Pipeline 负责。
        """
        positions = self._read_slot_names(context)

        slots = slots_from_positions(positions)
        found = {color: name for color, name in slots.items() if name}
        if not found:
            _log().warning("读取编队失败：窗口里没读到任何角色名，保留原名单")
            return CustomAction.RunResult(success=False)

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
            _publish_generic(context)
            return CustomAction.RunResult(success=True)

        best_slot, best_score, _order, best_role = hits[0]
        second_score = hits[1][1] if len(hits) > 1 else 0.0
        if best_score < threshold:
            self._warn(
                context,
                f"矩阵队伍识别失败：最高分 {best_score:.2f}（{best_role}）低于阈值 {threshold:.2f}，本场按通用作战",
            )
            _publish_generic(context)
            return CustomAction.RunResult(success=True)
        if best_score - second_score < margin:
            self._warn(
                context,
                f"矩阵队伍识别失败：最高分 {best_score:.2f}（{best_role}）与次优 {second_score:.2f} 太接近，本场按通用作战",
            )
            _publish_generic(context)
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

    def _read_slot_names(self, context: Context) -> dict[str, str]:
        """窗口已开：一张卡一条 ROI，各读一次名字（三条 ROI 共用同一次截图）。"""
        image = _screencap(context)
        positions: dict[str, str] = {}
        for pos, roi in SLOT_NAME_ROIS.items():
            reco = context.run_recognition(
                ROLE_NAME_NODE,
                image,
                {ROLE_NAME_NODE: {"recognition": {"param": {"roi": list(roi)}}}},
            )
            text = _best_text(reco)
            matched = match_role_name(text)
            positions[pos] = matched or _display_name(text)
            if text and not matched:
                _log().debug(
                    "读取编队: %s 读到 %r 不在角色库，按通用作战", pos, text
                )
        return positions
