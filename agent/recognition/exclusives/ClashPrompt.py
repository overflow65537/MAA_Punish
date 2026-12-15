"""历战对刀提示：找白色圆心和比两侧更亮的同心圆环。"""

import numpy as np
from maa.custom_recognition import CustomRecognition


# 1280×720 截图中圆心约 (1024, 540)，白点半径 12，外环半径约 46。
_CENTER = (1024, 540)
_SEARCH = 60
_PAD = 60  # 最外侧需采样半径 56 的像素
_ANGLES = np.arange(16) * (np.pi / 8)
_DX = np.cos(_ANGLES)
_DY = np.sin(_ANGLES)


def find_clash_center(image: np.ndarray) -> tuple[int, int] | None:
    """在样本位置附近搜索，按 16 个方向的亮度差验证圆环。"""
    if image is None or image.ndim != 3 or image.shape[2] < 3:
        return None

    # 先在白点上筛选候选中心，只对候选点检查圆环。
    radius = _SEARCH + _PAD
    left, top = _CENTER[0] - radius, _CENTER[1] - radius
    side = 2 * radius + 1
    roi = image[top : top + side, left : left + side, :3]
    if roi.shape[:2] != (side, side):
        return None
    white = roi.min(axis=2).astype(np.int16)
    y, x = np.nonzero(white[_PAD:-_PAD:3, _PAD:-_PAD:3] >= 210)
    if not x.size:
        return None
    x, y = x[:, None] * 3 + _PAD, y[:, None] * 3 + _PAD

    def sample(radius: int) -> np.ndarray:
        rows = y + np.rint(radius * _DY).astype(int)
        cols = x + np.rint(radius * _DX).astype(int)
        return white[rows, cols]

    core = (sample(8) >= 210).sum(axis=1) >= 14
    x, y = x[core], y[core]
    if not x.size:
        return None

    # 半透明底色随场景变化，比较同一方向上环与内外两侧的亮度。
    rim = np.maximum.reduce([sample(r) for r in (42, 44, 46, 48, 50)])
    contrast = rim - np.maximum(sample(32), sample(56))
    hits = (rim >= 160) & (contrast >= 24)
    scores = np.where(hits, contrast, 0).sum(axis=1)
    scores[hits.sum(axis=1) < 13] = 0
    peak = scores.max()
    if not peak:
        return None
    # 同一白点内可能有多个等分采样点，取其中心，避免总是点到左上角。
    best = scores == peak
    if np.ptp(x[best]) > 12 or np.ptp(y[best]) > 12:
        return None
    return round(float(x[best].mean())) + left, round(float(y[best].mean())) + top


class ClashPrompt(CustomRecognition):
    def analyze(
        self, context, argv: CustomRecognition.AnalyzeArg
    ) -> CustomRecognition.AnalyzeResult:
        center = find_clash_center(argv.image)
        box = (*center, 1, 1) if center else None
        return CustomRecognition.AnalyzeResult(box=box, detail={})
