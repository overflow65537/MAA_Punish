"""读卡片上的战力（战斗参数）——扫描和选人共用同一套两步 OCR。

选人列表按战力降序排列，所以战力可以当"位置键"用：拿页面最下方那张卡的战力跟
目标战力比大小，就能判断目标还在下面、还是已经被滑过头了（见 issue #186）。

两步走的原因：单步直接 OCR 卡面会读到「战斗参数」四个字本身，或者干脆读不到数字。
先用「识别战斗参数」定位标签（ROI 往右放宽，保证右边的数字也进框），再用
「识别战力」读标签右边的数字。
"""

from __future__ import annotations

from typing import Any

POWER_NODE = "识别战斗参数"
POWER_VALUE_NODE = "识别战力"
POWER_PATTERN = "^[1-9]\\d{2,5}$"

PAD_W = 200
PAD_H = 60


def _xywh(box: Any) -> tuple[int, int, int, int]:
    if hasattr(box, "x"):
        return (int(box.x), int(box.y), int(box.w), int(box.h))
    values = tuple(int(v) for v in box)[:4]
    if len(values) != 4:
        raise ValueError(f"无法解析 box: {box}")
    return values  # type: ignore[return-value]


def _first_box(reco: Any) -> Any | None:
    """取第一个有框的结果；只认过阈值的（``filtered_results`` 优先）。"""
    if not (reco and getattr(reco, "hit", False)):
        return None
    for attr in ("filtered_results", "all_results"):
        values = getattr(reco, attr, None)
        if values:
            for item in values:
                if getattr(item, "box", None) is not None:
                    return item.box
    best = getattr(reco, "best_result", None)
    return getattr(best, "box", None)


def _texts(reco: Any) -> list[str]:
    """取识别到的文本；``filtered_results`` 优先，``all_results`` 只作兜底。

    ``all_results`` 的门槛是框架写死的 0.3（OCR）/ 0.5（模板），低置信文本也挂在
    里面；拿它读战力会把别的卡上的数字读进来（口径同
    ``pick_role.RolePicker._raw_results``）。
    """
    if not reco:
        return []
    for attr in ("filtered_results", "all_results"):
        values = getattr(reco, attr, None)
        if values:
            return [str(getattr(item, "text", "") or "") for item in values]
    best = getattr(reco, "best_result", None)
    return [str(getattr(best, "text", "") or "")] if best is not None else []


def read_power(context: Any, image: Any, box: Any) -> int | None:
    """在卡片框里读战力；读不到返回 ``None``（不写 0，0 和"没读到"必须区分）。"""
    x, y, w, h = _xywh(box)
    label = context.run_recognition(
        entry=POWER_NODE,
        image=image,
        pipeline_override={
            POWER_NODE: {"recognition": {"param": {"roi": (x, y, w + PAD_W, h + PAD_H)}}}
        },
    )
    if not (label and label.hit):
        return None
    value = context.run_recognition(
        entry=POWER_VALUE_NODE,
        image=image,
        pipeline_override={
            POWER_VALUE_NODE: {"recognition": {"param": {"expected": [POWER_PATTERN]}}}
        },
    )
    texts = _texts(value) if (value and getattr(value, "hit", False)) else []
    if not texts:
        texts = _texts(label)
    for text in texts:
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits:
            return int(digits)
    return None
