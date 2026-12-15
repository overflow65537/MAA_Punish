"""矩阵循生「物归新主」开局（招募能量 3 点）选首发：精通低、但打得动的那张卡。

原来是纯 pipeline：三项 And 找「精通等级 0~2」的第一张卡。问题是列表里混着**没练过的
本体卡**（实测战斗参数 953，血量上限 948），它精通也是 0。点到它就每局第一场连死 8 次
「战斗失败」，赢不了精通就永远涨不上去，下一局又选它——2026-12-15 15:50~18:11 连续
23 局都是这样。

现在一次 OCR 读整页卡面的「精通等级 N」和「战斗参数 M」：

1. 从上往下翻页，点第一张 ``精通 < max_mastery`` 且 ``战斗参数 >= min_power`` 的卡；
2. 翻完都没有，回到顶部，点整张列表里战斗参数最高的那张（打得赢比练精通要紧）。

节点契约（见 ``Roguelike_3.jsonc`` 的「点击精通等级低于3的人物」）：::

    "attach": {"max_mastery": 3, "min_power": 3000, "max_pages": 6}
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Iterable

from action.basics.selection.logging_util import get_logger
from action.basics.selection.page_cards import xywh
from action.basics.selection.params import attach_of
from maa.context import Context
from maa.custom_action import CustomAction

READ_NODE = "点击精通等级低于3的人物_标题"  # OCR 全页卡面，all_results 里有所有文字
SWIPE_ACTION = "滑动_选人"
SWIPE_BACK_ACTION = "反向滑动_选人"
SETTLE = 0.6
IMAGE_DIFF_EPS = 2.0

DEFAULT_MAX_MASTERY = 3
DEFAULT_MIN_POWER = 3000
DEFAULT_MAX_PAGES = 6

MASTERY_LABEL = "精通等级"
POWER_LABEL = "战斗参数"
# 精通数字在标签右边（x≈283~310，两位数时更靠左），和标签同一行
MASTERY_MIN_DX = 60
ROW_TOLERANCE = 10
# 战斗参数在精通标签下面约 20 像素
POWER_MIN_DY = 8
POWER_MAX_DY = 40


def _log():
    return get_logger(__name__)


@dataclass(frozen=True)
class RecruitCard:
    """一张卡：``box`` 是「精通等级」标签框（点它就能选中这张卡）。"""

    box: tuple[int, int, int, int]
    mastery: int | None
    power: int | None


def _digits(text: str) -> int | None:
    found = re.sub(r"\D", "", text or "")
    return int(found) if found else None


def _center(box: tuple[int, int, int, int]) -> tuple[float, float]:
    x, y, w, h = box
    return x + w / 2, y + h / 2


def parse_cards(items: Iterable[Any]) -> list[RecruitCard]:
    """把整页 OCR 结果（带 box / text）拼成一张张卡，按屏幕从上到下排。"""
    texts: list[tuple[tuple[int, int, int, int], str]] = []
    for item in items:
        box = getattr(item, "box", None)
        text = str(getattr(item, "text", "") or "").strip()
        if box is None or not text:
            continue
        texts.append((tuple(xywh(box)), text))

    cards: list[RecruitCard] = []
    for box, text in texts:
        if MASTERY_LABEL not in text:
            continue
        lx, ly = _center(box)
        right = box[0] + box[2]
        mastery: int | None = None
        power: int | None = None
        # 「精通等级12」偶尔会连成一条
        tail = text.split(MASTERY_LABEL, 1)[1]
        if _digits(tail) is not None:
            mastery = _digits(tail)
        for other, other_text in texts:
            ox, oy = _center(other)
            if (
                mastery is None
                and other[0] >= box[0] + MASTERY_MIN_DX
                and abs(oy - ly) <= ROW_TOLERANCE
                and re.fullmatch(r"\d{1,2}", other_text)
            ):
                mastery = int(other_text)
            if POWER_MIN_DY <= oy - ly <= POWER_MAX_DY and ox < right + 150:
                if POWER_LABEL in other_text:
                    value = _digits(other_text.split(POWER_LABEL, 1)[1])
                    if value is not None:
                        power = value
                elif power is None and re.fullmatch(r"\d{3,6}", other_text):
                    power = int(other_text)
        cards.append(RecruitCard(box, mastery, power))
    return sorted(cards, key=lambda card: (card.box[1], card.box[0]))


def first_qualified(
    cards: Iterable[RecruitCard], max_mastery: int, min_power: int
) -> RecruitCard | None:
    """第一张精通够低、战斗参数够高的卡；读不到战斗参数的不算（宁可不选也别选到弱卡）。"""
    for card in cards:
        if card.mastery is None or card.power is None:
            continue
        if card.mastery < max_mastery and card.power >= min_power:
            return card
    return None


class MatrixRecruitPick(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        attach = attach_of(context, argv.node_name)
        max_mastery = int(attach.get("max_mastery", DEFAULT_MAX_MASTERY))
        min_power = int(attach.get("min_power", DEFAULT_MIN_POWER))
        max_pages = max(1, int(attach.get("max_pages", DEFAULT_MAX_PAGES)))
        picker = _Picker(context)
        ok = picker.pick(max_mastery, min_power, max_pages)
        return CustomAction.RunResult(success=ok)


class _Picker:
    def __init__(self, context: Any) -> None:
        self.context = context

    # -- 流程 ---------------------------------------------------------

    def pick(self, max_mastery: int, min_power: int, max_pages: int) -> bool:
        best: tuple[int, int] | None = None  # (战斗参数, 第几页)
        pages = 0
        previous = None
        for page in range(max_pages):
            image = self._screencap()
            if page and previous is not None and _same_image(previous, image):
                break  # 滑不动了：到底了
            previous = image
            pages = page + 1
            cards = self._read(image)
            _log().info(
                "物归新主选人: 第 %d 页 %s",
                page + 1,
                "、".join(f"精通{c.mastery} 战力{c.power}" for c in cards) or "没读到卡",
            )
            card = first_qualified(cards, max_mastery, min_power)
            if card is not None:
                _log().info(
                    "物归新主选人: 点精通 %s、战斗参数 %s 的卡（门槛：精通<%d，战力>=%d）",
                    card.mastery,
                    card.power,
                    max_mastery,
                    min_power,
                )
                self._click(card)
                return True
            for c in cards:
                if c.power is not None and (best is None or c.power > best[0]):
                    best = (c.power, page)
            if self._stopping():
                return False
            if page + 1 < max_pages:
                self._swipe(SWIPE_ACTION)

        if best is None:
            _log().warning("物归新主选人: 翻了 %d 页一张卡都没读到，交回 pipeline", pages)
            return False
        power, best_page = best
        _log().info(
            "物归新主选人: 没有精通<%d 且战力>=%d 的卡，改点战斗参数最高的 %d（第 %d 页）",
            max_mastery,
            min_power,
            power,
            best_page + 1,
        )
        for _ in range(pages):
            self._swipe(SWIPE_BACK_ACTION)
        # 滑动不完全可逆：按战斗参数在前几页里重新找那张卡
        for page in range(best_page + 2):
            for card in self._read(self._screencap()):
                if card.power == power:
                    self._click(card)
                    return True
            if self._stopping():
                return False
            self._swipe(SWIPE_ACTION)
        _log().warning("物归新主选人: 回头没找到战斗参数 %d 的卡，交回 pipeline", power)
        return False

    # -- 读屏 / 动作 ---------------------------------------------------

    def _read(self, image: Any) -> list[RecruitCard]:
        reco = self.context.run_recognition(entry=READ_NODE, image=image)
        if not reco:
            return []
        items = getattr(reco, "all_results", None) or getattr(reco, "filtered_results", None) or []
        return parse_cards(items)

    def _click(self, card: RecruitCard) -> None:
        x, y = _center(card.box)
        self.context.tasker.controller.post_click(int(x), int(y)).wait()
        time.sleep(SETTLE)

    def _swipe(self, action: str) -> None:
        self.context.run_action(action)
        time.sleep(SETTLE)

    def _screencap(self) -> Any:
        return self.context.tasker.controller.post_screencap().wait().get()

    def _stopping(self) -> bool:
        tasker = getattr(self.context, "tasker", None)
        return bool(getattr(tasker, "stopping", False))


def _same_image(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return False
    if isinstance(left, (bytes, bytearray)) or isinstance(right, (bytes, bytearray)):
        return False  # 测试替身：不当成同一帧
    try:
        import numpy as np

        if getattr(left, "shape", None) != getattr(right, "shape", None):
            return False
        diff = np.abs(np.asarray(left, dtype=np.int16) - np.asarray(right, dtype=np.int16))
        return float(diff.mean()) <= IMAGE_DIFF_EPS
    except Exception:  # noqa: BLE001
        return False
