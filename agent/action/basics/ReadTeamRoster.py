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
本动作被调到的时候窗口已经开着，一次 OCR 读取整行名字，全部未命中时另截一帧重读。
返回时窗口还开着，关窗交给 ``关闭编队窗口`` 节点。

**横排位置 = 色位：左=蓝(B)，中=红(R)，右=黄(Y)**；缺谁就空哪一格，卡片不挪位。
预设的「选择成员」和队长技窗口的「当前未上阵成员」都能确认空位。ROI 与节点见 ``Auto_Battle/Team_Roster.jsonc``。

三条硬约束：

1. **宁可认不出，绝不猜错**：名字只用来挑战斗手法，猜错等于用错手法，比退化成通用
   作战更糟。只接受「角色库全名精确」「短名精确」「唯一包含」三种命中，多义算认不出。
2. **读取编队就是权威**：这一位读到角色名就写入，哪怕与上次不同——肉鸽局内换人、
   编队被改都靠它跟上；未认出名字时保留旧值，明确未上阵才清空。
   （旧规则是「已有专属 cls 的色位一律保留，选人链比 OCR 可信」，但选人链根本不
   写编队——它只写 ``选择角色程序.attach.picked``；那条规则实际保护的是本函数上一次
   写进去的旧值，后果是局内换人后 OCR 读到新角色也被丢掉。）
3. **只能失败，不能断链**：异常一律吞掉，任务照常往下点作战开始，最坏结果只是没读到
   （战斗框架按缺省值退回通用作战并播报）。
"""

from __future__ import annotations

import json
from typing import Any, Mapping

import numpy as np
from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.notify import notify
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    ROSTER_SOURCE_FIELD,
    TEAM_COLORS,
    confirmed_empty_colors,
    load_team_attach,
    load_team_names_from_context,
    publish_team_roster,
    role_display_name_to_cls,
)

# 窗口里三张卡的横排位置 → 色位。真机实测（2026-12）：左=蓝、中=红（带「当前选择」）、
# 右=黄；空位留空，卡片不挪位。顺序若因界面改版变了，只改这一行。
POS_TO_COLOR: dict[str, str] = {"pos1": "B", "pos2": "R", "pos3": "Y"}

# 节点名必须与 Auto_Battle/Team_Roster.jsonc 完全一致：
# test_read_team_roster.py 会读 JSONC 逐个比对，改名漏改这里立刻红。
#
# 界面导航（点击更换_* / 确认更换界面开启_* / 关闭编队窗口_*）全在 Pipeline 里：本动作不再
# 认按钮也不再点击，只读角色名和空位提示。
ROLE_NAME_NODE = "识别角色名"
EMPTY_SLOT_NODE = "识别未上阵成员"
PRESET_EMPTY_NODE = "识别预设空位"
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

# 1280×720。每行只做一次 OCR，按文字框中心归位，不能用 OCR 返回顺序推断缺卡。
WINDOW_CENTERS = {"B": 337, "R": 640, "Y": 943}
PRESET_CENTERS = {"B": 445, "R": 772, "Y": 1098}
CARD_CENTER_TOLERANCE = 65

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


def slots_from_positions(
    positions: dict[str, str], *, allow_solo_fallback: bool = True
) -> dict[str, str]:
    """
    三张卡读到的角色名 → R/B/Y 色位（认不出的位留空串，三键每次都写满）。

    按横排位置映射：左 pos1=蓝(B)，中 pos2=红(R)，右 pos3=黄(Y)。
    预设或已有队友时，侧卡单独命中也要留在原位。其余情况沿用单人队红位兜底。
    """
    slots = {color: "" for color in TEAM_COLORS}
    for pos, name in positions.items():
        if not name:
            continue
        color = POS_TO_COLOR.get(pos)
        if color:
            slots[color] = name

    filled = [color for color in TEAM_COLORS if slots[color]]
    if allow_solo_fallback and not slots["R"] and len(filled) == 1:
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


def _preset_has_plus(image: np.ndarray) -> bool:
    """满队跳过空位 OCR。粗筛加号横臂，实际清空仍以整句「选择成员」为准。"""
    for x in PRESET_CENTERS.values():
        # 1280×720 下横臂约 88×10，中心 y=301。只看中间 56px，容许缩放偏移。
        strip = image[290:313, x - 28 : x + 28, :3]
        gray = (strip.min(axis=2) >= 130) & (strip.max(axis=2) <= 230)
        if np.any(gray.sum(axis=1) >= 46):
            return True
    return False


def _card_texts(
    context: Context, image: Any, node: str, centers: dict[str, int]
) -> dict[str, str]:
    """一次读一行，忽略落在两张卡之间的文字和同一卡内相互矛盾的结果。"""
    result = context.run_recognition(node, image)
    if not result or not result.hit:
        return {}
    texts: dict[str, set[str]] = {}
    for item in result.filtered_results:
        if item.box is None or not item.text:
            continue
        x, _, width, _ = item.box
        for color, center in centers.items():
            if abs(x + width / 2 - center) <= CARD_CENTER_TOLERANCE:
                texts.setdefault(color, set()).add(item.text)
                break
    return {color: next(iter(values)) for color, values in texts.items() if len(values) == 1}


def _cached_frame(context: Context) -> Any:
    """读前一节点的截图。部分 Agent 通道不提供缓存。"""
    try:
        return context.tasker.controller.cached_image
    except (AttributeError, RuntimeError):
        return None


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


class ReadTeamRoster(CustomAction):
    """编队名单读取：``window`` 模式读「队长技设置」窗口，``slots`` 模式读矩阵队伍调整页。

    ``preset`` 模式复用「使用」按钮识别帧读空卡。各模式都**只读**：不点按钮、不开窗、不关窗，界面导航全在 Pipeline 里。
    """

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        # 读不到编队是本流程的正常结局之一，不能把任务链打断。
        try:
            params = _parse_param(getattr(argv, "custom_action_param", None))
            mode = str(params.get("mode") or "window").strip().lower()
            if mode == "slots":
                return self._run_slots(context, params)
            if mode == "preset":
                return self._run_preset(context)
            # 读取编队节点刚用同一帧确认过窗口标题。
            return self._run_window(context)
        except Exception:  # noqa: BLE001
            _log().exception("读取编队: 未捕获异常，按未读到处理（不改节点）")
            return CustomAction.RunResult(success=True)

    def _run_preset(self, context: Context) -> CustomAction.RunResult:
        """使用预设后的 DirectHit 不截屏，缓存仍是点「使用」前的预设页。"""
        empty: set[str] = set()
        try:
            image = _cached_frame(context)
            if image is not None and _preset_has_plus(image):
                empty = set(_card_texts(context, image, PRESET_EMPTY_NODE, PRESET_CENTERS))
        except Exception:
            _log().exception("读取预设空位失败，按预设占位初始化")
        # 每次选预设都覆盖旧队伍。没有有效画面时也不能沿用上一队的名字。
        if len(empty) == len(TEAM_COLORS):
            empty.clear()
        roster = {c: "" if c in empty else GENERIC_CLS_NAME for c in TEAM_COLORS}
        publish_team_roster(context, roster, names={}, source="preset", empty_colors=empty)
        return CustomAction.RunResult(success=True)

    # ── window 模式：窗口已由 Pipeline 点开（点击更换 → 确认更换界面开启）──

    def _run_window(self, context: Context) -> CustomAction.RunResult:
        """
        窗口已经开着，本方法只读不点。

        三张卡共用一帧。窗口刚打开时名字可能尚未出现，全空才重新截一帧。
        不点按钮、不开窗、不关窗：关窗是 ``关闭编队窗口_<入口>`` 节点的事，所以这里任何
        提前返回都不会留下一个开着的窗口。
        """
        image = _cached_frame(context)
        if image is None:
            image = _screencap(context)
        positions = self._read_slot_names(context, image)
        if not any(positions.values()):
            image = _screencap(context)
            positions = self._read_slot_names(context, image)

        missing = {POS_TO_COLOR[pos] for pos, name in positions.items() if not name}
        empty = confirmed_empty_colors(context) & missing if missing else set()
        if missing - empty:
            # 只扫最后一帧。预设已经确认的空位无需重复跑 OCR。
            vacant = _card_texts(context, image, EMPTY_SLOT_NODE, WINDOW_CENTERS)
            empty.update(vacant.keys() & missing)

        # 三张卡都空不可能开战，拒绝用异常画面覆盖上一次的名单。
        if len(empty) == len(TEAM_COLORS) or (not empty and not any(positions.values())):
            self._warn(context, "读取编队失败：未取得有效编队，保留原名单")
            return CustomAction.RunResult(success=True)

        # 预设可能预填三个通用作战。空位和队友都按卡片位置记，漏读保留旧值。
        attach = load_team_attach(context) if len(missing) == 2 else {}
        slots = slots_from_positions(
            positions,
            allow_solo_fallback=(
                not empty
                and attach.get(ROSTER_SOURCE_FIELD) not in ("preset", "read")
                and not attach.get("B")
                and not attach.get("Y")
            ),
        )
        roster, names, changed = merge_with_existing(context, slots)
        if changed:
            _log().info(
                "读取编队: 色位 %s 与上次不同，按读取编队为准更新",
                ",".join(sorted(changed)),
            )
        for color in empty:
            roster[color] = names[color] = ""
        if len(empty) == 2:
            # 角色库未收录唯一成员时，只给这个位置保留通用作战。
            only = next(color for color in TEAM_COLORS if color not in empty)
            roster[only] = roster[only] or GENERIC_CLS_NAME
        elif "R" not in empty and not roster["R"]:
            roster["R"] = GENERIC_CLS_NAME
            self._warn(context, "红位角色没认出，保留已识别的队友，红位按通用作战处理")

        if not any(roster.values()):
            self._warn(context, "读取编队失败：未取得有效编队，保留原名单")
            return CustomAction.RunResult(success=True)
        publish_team_roster(context, roster, names=names, source="read", empty_colors=empty)
        _log().info(
            "读取编队完成: %s",
            ", ".join(
                f"{color}={names[color] or roster[color] or '空'}" for color in TEAM_COLORS
            ),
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

    def _read_slot_names(self, context: Context, image: Any) -> dict[str, str]:
        row = _card_texts(context, image, ROLE_NAME_NODE, WINDOW_CENTERS)
        return {pos: match_role_name(row.get(color)) for pos, color in POS_TO_COLOR.items()}
