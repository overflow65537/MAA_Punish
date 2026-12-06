"""拟真围剿选人：按 OCR 文本挑一张"可编入"的卡。

判据只有两条文本：

- ``战斗参数`` —— 每张卡都有，用它把卡片切成一行一行（不写死行号，滚到哪都能用）；
- ``编队中``   —— 只要这张卡的范围内出现它，这张卡就不能用。

``编队中`` 同时覆盖两种情况：卡片上的「编队中」徽标、以及浮动提示
「编队中已有相同构造体」——后者也以「编队中」开头，所以一个关键词就够。

只做纯计算：输入 OCR 结果列表（每项有 ``box`` 和 ``text``），输出候选点击点。
``box`` 两种形态都要吃：

- ``maa.define.Rect``（单元测试里手工构造的，部分绑定版本也返回这个），有 ``.x/.y/.w/.h``；
- 运行时 ``OCRResult.box`` 是 ``list[int]``（maa 5.11+ 实测），没有属性。

旧实现只认 ``.x/.y/.w/.h``，真机上每调一次就抛 ``AttributeError``，
自定义动作被框架吞掉、界面一点不动——见 2026-12-06 的拟真围剿卡死报告。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = [
    "Box",
    "Card",
    "PickResult",
    "box_center",
    "iter_cards",
    "pick_card_by_text",
    "row_band",
    "xywh",
]

ROW_KEYWORD = "战斗参数"
BAD_KEYWORDS = ("编队中",)


def xywh(box: Any) -> tuple[int, int, int, int]:
    """``Rect`` / ``list`` / ``tuple`` → ``(x, y, w, h)``。

    与 ``selection/pick_role.py`` 里的同名工具保持一致；这里单独实现是为了让本模块
    保持零依赖（纯计算、可单独导入）。
    """
    if hasattr(box, "x"):
        return (int(box.x), int(box.y), int(box.w), int(box.h))
    values = tuple(int(value) for value in box)[:4]
    if len(values) != 4:
        raise ValueError(f"无法解析 box: {box!r}")
    return values  # type: ignore[return-value]


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.w // 2, self.y + self.h // 2)


@dataclass(frozen=True)
class Card:
    """一张卡：战斗参数文本的框（行锚点）。"""

    row: Box

    @property
    def y(self) -> int:
        return self.row.y


@dataclass(frozen=True)
class PickResult:
    x: int
    y: int
    card: Card


def box_center(box: Any) -> tuple[int, int]:
    """兼容 maa 的 Rect 与运行时的 list box。"""
    x, y, w, h = xywh(box)
    return (x + w // 2, y + h // 2)


def row_band(row: Any, band_up: int = 80, band_down: int = 30) -> tuple[int, int]:
    """一张卡的范围（相对战斗参数文本的 y）。

    徽标在文本上方一点点，浮动提示会落到附近的卡上——两者都算这张卡不行。
    """
    _, y, _, _ = xywh(row)
    return (y - band_up, y + band_down)


def _text_of(item: Any) -> str:
    value = getattr(item, "text", "")
    return value if isinstance(value, str) else ""


def _box_of(item: Any) -> Any:
    box = getattr(item, "box", None)
    if box is None:
        raise ValueError(f"OCR 结果缺少 box: {item!r}")
    return box


def _split(results) -> tuple[list, list]:
    """把 OCR 结果分成「行锚点」和「禁用标记」两类框。"""
    rows: list = []
    bad: list = []
    for item in results or []:
        text = _text_of(item)
        if not text:
            continue
        if ROW_KEYWORD in text:
            rows.append(_box_of(item))
        elif any(word in text for word in BAD_KEYWORDS):
            bad.append(_box_of(item))
    return rows, bad


def iter_cards(
    results,
    *,
    band_up: int = 80,
    band_down: int = 30,
    click_dx: int = -74,
    click_dy: int = -11,
) -> list[PickResult]:
    """按从上到下的顺序返回所有没被「编队中」覆盖的卡（候选点击点）。

    动作层会逐张试：OCR 漏掉某张卡上的「编队中」徽标时，点上去顶多弹个
    「编队中已有相同构造体」，还来得及换下一张；只返回第一张会原地打转。
    """
    rows, bad = _split(results)
    centers = [box_center(marker)[1] for marker in bad]

    cards: list[PickResult] = []
    for row in sorted(rows, key=lambda item: xywh(item)[1]):
        top, bottom = row_band(row, band_up, band_down)
        if any(top <= center <= bottom for center in centers):
            continue
        x, y, w, h = xywh(row)
        cards.append(
            PickResult(
                x=x + click_dx,
                y=y + click_dy,
                card=Card(row=Box(x, y, w, h)),
            )
        )
    return cards


def pick_card_by_text(results, **kwargs) -> PickResult | None:
    """只要第一张可用卡时用这个（``iter_cards`` 的便捷包装）。"""
    cards = iter_cards(results, **kwargs)
    return cards[0] if cards else None
