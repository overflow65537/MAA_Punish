"""
宣叙妄响：选完难度后，在「选择作品」页里挑指定名称的作品并点「使用」。

流程（坐标按 1280×720，2026-12-09 PC 端截图标定）：
1. 点难度页的「选择作品」（流水线节点已识别到它，这里直接点它的框）；
2. 作品页是 3 列网格，逐格点开，读右侧大字名称；名称包含目标就点「使用」；
   目标若已满级（右侧「获取途径」写着「已满级」），改用它后面第一件没满级的
   （到末尾再从头找），全都满级就还用目标；
   右下按钮不是「使用」（已在使用 / 卸下）就不点；
3. 回到难度页：点完「使用」后若没自动回去，就点左上「返回」；
4. 从作品页回来后游戏会把难度重置成「入门」（2026-12-09 实测），所以再按任务设置
   重新点一次难度，之后流水线才点「选定难度」。

找不到目标作品、页面没打开都不报错：记日志后回到难度页，继续原流程（不带作品开局）。
custom_action_param: {"name": "作品名"}；名称为空则什么都不做。
"""

from __future__ import annotations

import json
import time
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger

NAME_NODE = "作品名称_宣叙妄响"
USE_NODE = "作品使用按钮_宣叙妄响"
PAGE_NODE = "作品页_宣叙妄响"
MAXED_NODE = "作品满级_宣叙妄响"  # 右侧「获取途径」写着「已满级」
DIFFICULTY_NODE = "选定难度_宣叙妄响"
# 任务选项「选择宣叙妄响难度」覆盖的就是这个节点（all_of 指向 入门 / 通俗 / 精通）
PICK_DIFFICULTY_NODE = "选择难度_宣叙妄响"

# 作品格中心：3 列 × 3 行（截图里第 2 行只有 2 件，第 3 行留作以后作品变多）
SLOT_X = (369, 572, 774)
SLOT_Y = (176, 360, 544)
BACK_XY = (110, 36)  # 左上「Esc 返回」

PAGE_WAIT_S = 4.0
CLICK_SETTLE_S = 0.6
AFTER_USE_S = 1.2


def _log():
    return get_logger(__name__)


def _screencap(context: Context) -> Any:
    return context.tasker.controller.post_screencap().wait().get()


def _click(context: Context, x: int, y: int) -> None:
    context.tasker.controller.post_click(x, y).wait()


def _stopping(context: Context) -> bool:
    return bool(getattr(getattr(context, "tasker", None), "stopping", False))


def _hit(context: Context, node: str, image: Any, override: dict | None = None):
    try:
        detail = context.run_recognition(node, image, override or {})
    except Exception:  # noqa: BLE001
        _log().exception("识别「%s」失败", node)
        return None
    if detail is None or not getattr(detail, "hit", False):
        return None
    return detail


def _text(detail: Any) -> str:
    best = getattr(detail, "best_result", None)
    return str(getattr(best, "text", "") or "")


def _parse_param(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _sleep(context: Context, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not _stopping(context):
        time.sleep(min(0.05, end - time.monotonic()))


class SelectRoguelikeWork(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        # 选作品失败不能打断开局：任何异常都只记日志，照常返回成功
        try:
            params = _parse_param(getattr(argv, "custom_action_param", None))
            name = str(params.get("name") or "").strip()
            if not name:
                _log().info("选择作品: 未填写作品名称，跳过")
                return CustomAction.RunResult(success=True)
            box = getattr(argv, "box", None)
            self._select(context, name, box)
        except Exception:  # noqa: BLE001
            _log().exception("选择作品出错，按不带作品继续")
            self._back_to_difficulty(context)
        try:
            self._reselect_difficulty(context)
        except Exception:  # noqa: BLE001
            _log().exception("选择作品: 重新选难度出错")
        return CustomAction.RunResult(success=True)

    def _reselect_difficulty(self, context: Context) -> None:
        """回到难度页后重新点一次任务设置里的难度（游戏会把它重置成「入门」）。"""
        if _stopping(context):
            return
        hit = _hit(context, PICK_DIFFICULTY_NODE, _screencap(context))
        if hit is None:
            _log().warning("选择作品: 回到难度页后没认出要选的难度，按游戏当前难度继续")
            return
        x, y, w, h = (int(v) for v in hit.box)
        _click(context, x + w // 2, y + h // 2)
        _log().info("选择作品: 回到难度页后重新选难度「%s」", _text(hit) or "?")
        _sleep(context, CLICK_SETTLE_S)

    def _select(self, context: Context, name: str, box: Any) -> None:
        log = _log()
        if box is not None:
            try:
                x, y, w, h = (int(v) for v in box)
                _click(context, x + w // 2, y + h // 2)
            except (TypeError, ValueError):
                _click(context, 861, 638)
        else:
            _click(context, 861, 638)

        if not self._wait_page(context):
            log.warning("选择作品: 作品页没有打开，按不带作品继续")
            self._back_to_difficulty(context)
            return

        # 逐格点开读名字和是否满级。找到目标后：没满级就用它；满级了就往后找第一件
        # 没满级的（到末尾再从头找）；全都满级就还用目标。
        slots = [(r, c, x, y) for r, y in enumerate(SLOT_Y) for c, x in enumerate(SLOT_X)]
        seen: list[tuple[int, int, int, int, str, bool]] = []  # (行, 列, x, y, 名称, 满级)
        names: set[str] = set()
        target: tuple[int, int, int, int, str, bool] | None = None
        for row, col, x, y in slots:
            if _stopping(context):
                return
            info = self._open_slot(context, row, col, x, y)
            if info is None or info[4] in names:
                continue  # 空格（右侧还是上一件的名字）
            names.add(info[4])
            seen.append(info)
            if target is None and name in info[4]:
                target = info
                log.info(
                    "选择作品: 第 %d 行第 %d 格找到「%s」%s",
                    row + 1, col + 1, info[4], "（已满级）" if info[5] else "",
                )
                if not info[5]:
                    self._use_current(context)
                    self._back_to_difficulty(context)
                    return
                continue
            if target is not None and not info[5]:
                log.info("选择作品: 「%s」已满级，换成下一件「%s」", target[4], info[4])
                self._use_current(context)
                self._back_to_difficulty(context)
                return

        if target is None:
            log.warning("选择作品: 没找到「%s」，按不带作品继续", name)
            self._back_to_difficulty(context)
            return
        # 目标后面都满级了：从头找目标前面没满级的
        for info in seen:
            if info is target:
                break
            if not info[5]:
                if self._open_slot(context, *info[:4]) is None:
                    continue
                log.info("选择作品: 「%s」已满级，后面也都满级，换成前面的「%s」", target[4], info[4])
                self._use_current(context)
                self._back_to_difficulty(context)
                return
        log.info("选择作品: 所有作品都已满级，还是用「%s」", target[4])
        self._open_slot(context, *target[:4])
        self._use_current(context)
        self._back_to_difficulty(context)

    def _open_slot(
        self, context: Context, row: int, col: int, x: int, y: int
    ) -> tuple[int, int, int, int, str, bool] | None:
        """点开一格，返回 (行, 列, x, y, 名称, 是否满级)；读不到名称返回 None。"""
        _click(context, x, y)
        _sleep(context, CLICK_SETTLE_S)
        image = _screencap(context)
        shown = _hit(context, NAME_NODE, image)
        text = _text(shown).strip() if shown else ""
        if not text:
            return None
        maxed = _hit(context, MAXED_NODE, image) is not None
        _log().debug("选择作品: 第 %d 行第 %d 格是「%s」%s", row + 1, col + 1, text, "（满级）" if maxed else "")
        return (row, col, x, y, text, maxed)

    def _use_current(self, context: Context) -> None:
        """点右下「使用」；按钮不是「使用」就视为已在使用。"""
        use = _hit(context, USE_NODE, _screencap(context))
        if use is None:
            _log().info("选择作品: 右下按钮不是「使用」，视为已在使用")
            return
        ux, uy, uw, uh = (int(v) for v in use.box)
        _click(context, ux + uw // 2, uy + uh // 2)
        _log().info("选择作品: 已点「使用」")
        _sleep(context, AFTER_USE_S)

    def _wait_page(self, context: Context) -> bool:
        end = time.monotonic() + PAGE_WAIT_S
        while time.monotonic() < end and not _stopping(context):
            if _hit(context, PAGE_NODE, _screencap(context)) is not None:
                return True
            _sleep(context, 0.3)
        return False

    def _back_to_difficulty(self, context: Context) -> None:
        """回到难度页（看到「选定难度」为止，最多点两次返回）。"""
        for attempt in range(3):
            if _stopping(context):
                return
            if _hit(context, DIFFICULTY_NODE, _screencap(context)) is not None:
                return
            if attempt == 2:
                _log().warning("选择作品: 点了两次返回仍没看到「选定难度」，交给后续流程处理")
                return
            _click(context, *BACK_XY)
            _sleep(context, 1.2)
