"""自动主线：在当前章节选择页里选一个「已勾选、可见、未满进度」的章节。

替代原来的 ``检查需要进入的关卡``（And：章节名 OCR + 点击 ``章节名`` box 偏移出来的
进度 ROI）。原写法的问题：

1. ``roi`` 引用 ``检查需要进入的关卡_章节名`` 时，引擎取 filtered 列表里**最后一个**
   章节框来算 ROI；同屏多章时，进度会和张冠李戴（例如 09/10 同屏会拿 10 的框
   去点 10 的 0%，跳过 09），而且框靠边时还会触发 ``correct_roi`` 越界；
2. 进度框用固定大偏移挂在标题框上，整屏 OCR 对小字进度也不稳定（43 章的 4%
   在整屏 OCR 里有时只剩一个 ``%``，本地 ROI 才能读成 ``4%``）。

这里一次 OCR 拿章节名，再**按每个章节标题框的布局规则裁出本地 ROI**，只在该 ROI
里 OCR 百分比；按 ``检查需要进入的关卡.next`` 的章节顺序取第一个确认未满进度
（< 100%）的章节，返回章节标题框供 Pipeline 点击（不点 0% 文本）。已勾选章节取
``自动主线.attach``，和 ``MainStoryChapterSelect`` 的收窄逻辑保持一致。

卡面布局（进度在卡片右上角 / 左上角）：

- 主章节：序章 ~ 41 → 右上角；42 及以后（42~47）→ 左上角；
- ER 章节：ER15 及之前 → 右上角；ER16 及以后 → 左上角。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from action.basics.MainStoryChapterSelect import (
    chapter_pattern,
    enabled_chapters,
    next_node_name,
)
from action.basics.selection.logging_util import get_logger
from maa.context import Context
from maa.custom_recognition import CustomRecognition

LIST_NODE = "检查需要进入的关卡"
SOURCE_NODE = "自动主线"
CHAPTER_OCR_NODE = "检查需要进入的关卡_章节名"
PERCENT_OCR_NODE = "MainStoryUnfinishedChapter_Percent"
PERCENT_EXPECTED = r"^(?:100|[0-9]|[1-9]\d)%$"

# 主章节 42 起、ER16 起进度在左上角；其之前（序章~41 / ER15 及之前）在右上角。
# 41（长路归航）实测进度仍在右上角，42（歧海循光）起才移到左上角。
MAIN_LEFT_FROM = 42
ER_LEFT_FROM = 16

# 进度框的本地 ROI，相对章节标题框**中心**（1280x720 坐标，来自实机截图）。
# 百分比徽标固定在卡片上，不随标题文字宽窄移动：标题越长，标题右缘离徽标越近
# （37「眠于厄寐之境」标题右缘外只有 ~14px，旧的右缘外 70 起会把徽标裁掉）。
#   右上角布局：标题中心右 70..230，标题顶上方 270..20；
#   左上角布局：标题中心左 230..70，标题顶上方 270..150。
# 顶部 270 的起点同时避开左上分组标题（如「命途 0%」）的百分比。
_RIGHT_DX = 70
_RIGHT_W = 160
_RIGHT_DY = -270
_RIGHT_H = 250
_LEFT_DX = -230
_LEFT_W = 160
_LEFT_DY = -270
_LEFT_H = 120

_MAIN_KEY = re.compile(r"^(\d+)_")
_ER_KEY = re.compile(r"^ER(\d+)_")
_PERCENT_TEXT = re.compile(r"^(100|[0-9]|[1-9]\d)\s*[%％]$")


@dataclass(frozen=True)
class ChapterCard:
    """当前画面里识别到的一个章节标题。"""

    key: str
    box: tuple[int, int, int, int]
    score: float = 0.0


def progress_side(chapter_key: str) -> str:
    """返回该章节的进度位置：``"left"`` 或 ``"right"``（相对卡片顶部）。"""
    er = _ER_KEY.match(chapter_key)
    if er:
        return "left" if int(er.group(1)) >= ER_LEFT_FROM else "right"
    main = _MAIN_KEY.match(chapter_key)
    if main:
        return "left" if int(main.group(1)) >= MAIN_LEFT_FROM else "right"
    # 未知章节名保持旧版（右上角）行为
    return "right"


def parse_percent(text: Any) -> int | None:
    """把 OCR 文本 ``NN%`` 转成整数；不收 ``00%`` / ``101%`` 这类误读。"""
    if not isinstance(text, str):
        return None
    matched = _PERCENT_TEXT.match(text.strip())
    return int(matched.group(1)) if matched else None


def progress_roi(
    title_box: tuple[int, int, int, int],
    side: str,
    image_size: tuple[int, int],
) -> tuple[int, int, int, int] | None:
    """按标题框和卡面布局算进度框的本地 ROI，并裁到画面内。"""
    x, y, w, _ = title_box
    center_x = x + w // 2
    if side == "left":
        rx, ry, rw, rh = (
            center_x + _LEFT_DX,
            y + _LEFT_DY,
            _LEFT_W,
            _LEFT_H,
        )
    else:
        rx, ry, rw, rh = (
            center_x + _RIGHT_DX,
            y + _RIGHT_DY,
            _RIGHT_W,
            _RIGHT_H,
        )

    width, height = image_size
    x1, y1 = max(0, rx), max(0, ry)
    x2, y2 = min(int(width), rx + rw), min(int(height), ry + rh)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2 - x1, y2 - y1


def _target_order(context: Context) -> list[str]:
    """已勾选的章节 key，按章节顺序。"""
    node = context.get_node_data(LIST_NODE) or {}
    order = [
        name
        for item in (node.get("next") or [])
        if (name := next_node_name(item)) is not None
        and name != LIST_NODE
    ]
    if not order:
        return []
    source = context.get_node_data(SOURCE_NODE) or {}
    attach = source.get("attach") if isinstance(source, dict) else None
    enabled = set(enabled_chapters(attach))
    if enabled:
        order = [key for key in order if key in enabled]
    return order


def _result_items(result: Any) -> list[Any]:
    if result is None:
        return []
    for attr in ("filtered_results", "all_results"):
        items = getattr(result, attr, None)
        if items:
            return list(items)
    return []


def _box(value: Any) -> tuple[int, int, int, int] | None:
    if value is None:
        return None
    try:
        x, y, w, h = (int(v) for v in value)
    except (TypeError, ValueError):
        return None
    return x, y, w, h


def _chapter_cards(result: Any, order: list[str]) -> list[ChapterCard]:
    patterns = [(key, re.compile(chapter_pattern(key))) for key in order]
    best: dict[str, ChapterCard] = {}
    for item in _result_items(result):
        text = str(getattr(item, "text", "") or "")
        box = _box(getattr(item, "box", None))
        if not text or box is None:
            continue
        for key, pattern in patterns:
            if not pattern.search(text):
                continue
            score = float(getattr(item, "score", 0.0) or 0.0)
            current = best.get(key)
            if current is None or score > current.score:
                best[key] = ChapterCard(key=key, box=box, score=score)
            break
    return sorted(best.values(), key=lambda card: order.index(card.key))


def _image_size(image: Any) -> tuple[int, int]:
    shape = getattr(image, "shape", None)
    if shape is not None and len(shape) >= 2:
        return int(shape[1]), int(shape[0])
    return 1280, 720


def _read_percent(context: Context, image: Any, roi: tuple[int, int, int, int]) -> int | None:
    override = {
        PERCENT_OCR_NODE: {
            "recognition": {
                "type": "OCR",
                # 不加 color_filter：卡片选中/未选中时百分比文字亮度不同，
                # 白字色过滤会把暗淡卡上的 8% / 0% 一起滤掉（实测 22:17 祈旅页）。
                "param": {"roi": list(roi), "expected": PERCENT_EXPECTED},
            }
        }
    }
    result = context.run_recognition(PERCENT_OCR_NODE, image, override)
    best_percent: int | None = None
    best_score = -1.0
    for item in _result_items(result):
        percent = parse_percent(getattr(item, "text", ""))
        if percent is None:
            continue
        score = float(getattr(item, "score", 0.0) or 0.0)
        if score > best_score:
            best_percent = percent
            best_score = score
    return best_percent


class MainStoryUnfinishedChapter(CustomRecognition):
    """返回可见章节中第一个「已勾选且确认未满进度」的标题框。"""

    def analyze(
        self,
        context: Context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        log = get_logger(__name__)
        order = _target_order(context)
        if not order:
            log.warning("[MainStoryUnfinishedChapter] 取不到章节顺序，放弃")
            return None

        chapters = context.run_recognition(CHAPTER_OCR_NODE, argv.image)
        cards = _chapter_cards(chapters, order)
        if not cards:
            log.info("[MainStoryUnfinishedChapter] 画面里没有已勾选的章节标题")
            return None

        image_size = _image_size(argv.image)
        for card in cards:
            side = progress_side(card.key)
            roi = progress_roi(card.box, side, image_size)
            if roi is None:
                continue
            percent = _read_percent(context, argv.image, roi)
            if percent is None:
                log.info(
                    "[MainStoryUnfinishedChapter] %s 在 ROI %s 内未读到进度",
                    card.key,
                    roi,
                )
                continue
            if percent >= 100:
                log.info(
                    "[MainStoryUnfinishedChapter] %s 已满进度 %s%%，跳过",
                    card.key,
                    percent,
                )
                continue
            log.info(
                "[MainStoryUnfinishedChapter] 选中 %s 进度=%s%% 侧=%s box=%s",
                card.key,
                percent,
                side,
                card.box,
            )
            return CustomRecognition.AnalyzeResult(
                box=card.box,
                detail={"chapter": card.key, "progress": percent, "side": side},
            )

        log.info(
            "[MainStoryUnfinishedChapter] 可见章节=%s，没有可确认未满进度的",
            [card.key for card in cards],
        )
        return None
