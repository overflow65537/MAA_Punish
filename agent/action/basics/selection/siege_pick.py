"""拟真围剿选人：按 OCR 文本挑一张"可编入"的卡。

判据只有两条文本：

- ``战斗参数`` —— 每张卡都有，用它把卡片切成一行一行（不写死行号，滚到哪都能用）；
- ``编队中``   —— 只要这张卡的范围内出现它，这张卡就不能用。

``编队中`` 同时覆盖两种情况：卡片上的「编队中」徽标、以及漂浮提示
「编队中已有相同构造体」——后者也以「编队中」开头，所以一个关键词就够。

只做纯计算：输入 OCR 结果列表（每项有 ``box`` 和 ``text``），输出点击点或 None。
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Card", "PickResult", "pick_card_by_text", "box_center"]

ROW_KEYWORD = "战斗参数"
BAD_KEYWORDS = ("编队中",)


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
    blocked_by: str | None = None


def box_center(box) -> tuple[int, int]:
    """兼容 maa 的 Rect（.x/.y/.w/.h）与测试里的元组。"""
    x, y, w, h = box.x, box.y, box.w, box.h
    return (int(x) + int(w) // 2, int(y) + int(h) // 2)


def _attr(item, name: str) -> str:
    value = getattr(item, name, "")
    return value if isinstance(value, str) else ""


def _box(item):
    box = getattr(item, "box", None)
    if box is None:
        raise ValueError(f"OCR 结果缺少 box: {item!r}")
    return box


def _split(results):
    """把 OCR 结果分成「行锚点」和「禁用标记」两类框。"""
    rows: list = []
    bad: list = []
    for item in results or []:
        text = _attr(item, "text")
        if not text:
            continue
        if ROW_KEYWORD in text:
            rows.append(_box(item))
        elif any(word in text for word in BAD_KEYWORDS):
            bad.append(_box(item))
    return rows, bad


def pick_card_by_text(
    results,
    *,
    band_up: int = 80,
    band_down: int = 30,
    click_dx: int = -74,
    click_dy: int = -11,
) -> PickResult | None:
    """按从上到下的顺序，返回第一张没有被「编队中」覆盖的卡。

    ``band_up/band_down``：卡片判定范围（相对战斗参数文本的 y）。
    徽标在文本上方约 68px，浮动提示会落在临近行的范围里——两者都算这张卡不行。
    """
    rows, bad = _split(results)
    if not rows:
        return None

    for row in sorted(rows, key=lambda b: int(b.y)):
        top = int(row.y) - band_up
        bottom = int(row.y) + band_down
        blocked = None
        for marker in bad:
            _, my = box_center(marker)
            if top <= my <= bottom:
                blocked = marker
                break
        if blocked is not None:
            continue
        card = Card(row=Box(int(row.x), int(row.y), int(row.w), int(row.h)))
        return PickResult(
            x=int(row.x) + click_dx,
            y=int(row.y) + click_dy,
            card=card,
        )
    return None
