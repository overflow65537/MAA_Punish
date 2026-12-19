"""信号球色相识别（numpy 版，零 opencv 依赖）。

识别本体沿用 2026-12-05 真机标定的**列投影分组 + 色相投票**算法：
在球槽 ROI 内按列统计高饱和像素，连通列段即为一颗球（球间连接点宽度远小于
球体，会被阈值过滤），对每段做色相投票得红/黄/蓝；按屏幕 x 从右往左
对应槽 1~8。

**为什么不用 cv2**：BGR→HSV 用 numpy 公式实现（与 OpenCV 语义等价：
H 0~179、S/V 0~255，实测逐像素误差 ≤1），从而 Python 层零 opencv 依赖
（numpy 是 maafw 自带依赖），打包/CI 无需新增任何包。

**为什么不用 pipeline ColorMatch 连通域**：相邻信号球光晕会粘连，
连通域把 8 颗球并成 1~2 块（真机实测）；列投影靠列间空隙能可靠切开。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from action.combat.actions.signal_ball_layout import (
    SIGNAL_BALL_SLOT_AVOID_CENTERS,
    SIGNAL_BALL_SLOT_CENTERS,
    SIGNAL_BALL_SLOT_COUNT,
)

__all__ = [
    "BallObservation",
    "VisionConfig",
    "ball_color_sequence",
    "bgr_to_hsv",
    "detect_balls",
    "detect_balls_slotwise",
]

BallColor = str | None


@dataclass(frozen=True)
class VisionConfig:
    x_min: int = 400
    x_max: int = 1280
    y_min: int = 470
    y_max: int = 545
    sat_min: int = 80
    val_min: int = 80
    # 列内有足够多的高饱和像素才算球；连接点/特效细线达不到该高度
    column_hits: int = 8
    min_group_width: int = 28
    max_group_width: int = 80
    min_group_area: int = 100
    # 逐槽投票（detect_balls_slotwise）
    slot_radius: int = 24
    slot_min_colored: int = 150
    red_hi: int = 12
    yellow_lo: int = 15
    yellow_hi: int = 45
    blue_lo: int = 90
    blue_hi: int = 130
    offset: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class BallObservation:
    slot: int  # 0-based：0 = 屏幕最右侧（槽 1）
    color: BallColor
    center: tuple[int, int]
    width: int
    area: int
    votes: dict[str, int] = field(default_factory=dict)


def bgr_to_hsv(image: Any) -> np.ndarray:
    """BGR 图 → HSV（OpenCV 语义：H 0~179、S/V 0~255），numpy 实现。

    与 cv2.cvtColor(BGR2HSV) 数值等价（实测最大差 ≤1）。注意红色环绕处：
    浮点取模可得到接近 360° 的值（例 BGR=(1,0,255) → H=180），
    这里显式 clamp 到 179 与 OpenCV 语义一致。
    """
    bgr = np.asarray(image)
    if bgr.ndim != 3 or bgr.shape[2] != 3:
        return np.zeros((0, 0, 3), dtype=np.uint8)
    b = bgr[:, :, 0].astype(np.float32)
    g = bgr[:, :, 1].astype(np.float32)
    r = bgr[:, :, 2].astype(np.float32)
    maxc = bgr.max(axis=2).astype(np.float32)
    minc = bgr.min(axis=2).astype(np.float32)
    diff = maxc - minc
    safe = np.where(diff == 0, 1.0, diff)

    hue = np.zeros_like(maxc)
    is_r = (maxc == r) & (diff > 0)
    is_g = (maxc == g) & (diff > 0) & ~is_r
    is_b = (maxc == b) & (diff > 0) & ~is_r & ~is_g
    hue[is_r] = (60.0 * ((g[is_r] - b[is_r]) / safe[is_r])) % 360.0
    hue[is_g] = 60.0 * ((b[is_g] - r[is_g]) / safe[is_g]) + 120.0
    hue[is_b] = 60.0 * ((r[is_b] - g[is_b]) / safe[is_b]) + 240.0
    hue = np.clip(hue / 2.0, 0.0, 179.0)  # OpenCV: 0~179（环绕处 clamp）

    sat = np.where(maxc == 0, 0.0, diff / np.where(maxc == 0, 1.0, maxc)) * 255.0
    out = np.empty(bgr.shape, dtype=np.uint8)
    out[:, :, 0] = np.round(hue).astype(np.uint8)
    out[:, :, 1] = np.round(sat).astype(np.uint8)
    out[:, :, 2] = maxc.astype(np.uint8)
    return out


def _classify_hue(hues: np.ndarray, cfg: VisionConfig) -> tuple[BallColor, dict[str, int]]:
    if hues.size == 0:
        return None, {}
    votes = {
        "red": int(((hues <= cfg.red_hi) | (hues >= 179 - cfg.red_hi)).sum()),
        "yellow": int(((hues >= cfg.yellow_lo) & (hues <= cfg.yellow_hi)).sum()),
        "blue": int(((hues >= cfg.blue_lo) & (hues <= cfg.blue_hi)).sum()),
    }
    color = max(votes, key=votes.get)
    if votes[color] < 20:
        return None, votes
    return color, votes


def detect_balls(image: Any, cfg: VisionConfig | None = None) -> list[BallObservation]:
    """从一帧 BGR 图中检测球；失败或无球返回空列表。"""
    cfg = cfg or VisionConfig()
    if image is None:
        return []
    hsv = bgr_to_hsv(image)
    if hsv.size == 0:
        return []

    dx, dy = cfg.offset
    x0, x1 = max(0, cfg.x_min + dx), min(hsv.shape[1], cfg.x_max + dx)
    y0, y1 = max(0, cfg.y_min + dy), min(hsv.shape[0], cfg.y_max + dy)
    if x1 <= x0 or y1 <= y0:
        return []

    roi = hsv[y0:y1, x0:x1]
    colored = (roi[:, :, 1] >= cfg.sat_min) & (roi[:, :, 2] >= cfg.val_min)
    projection = colored.sum(axis=0)

    groups: list[tuple[int, int]] = []
    start: int | None = None
    for idx, hits in enumerate(projection):
        if hits >= cfg.column_hits and start is None:
            start = idx
        elif hits < cfg.column_hits and start is not None:
            groups.append((start, idx))
            start = None
    if start is not None:
        groups.append((start, len(projection)))

    observations: list[BallObservation] = []
    for left, right in groups:
        width = right - left
        if not (cfg.min_group_width <= width <= cfg.max_group_width):
            continue
        patch = colored[:, left:right]
        area = int(patch.sum())
        if area < cfg.min_group_area:
            continue
        patch_roi = roi[:, left:right]
        hues = patch_roi[:, :, 0][patch]
        color, votes = _classify_hue(hues, cfg)
        if color is None:
            continue
        ys, xs = np.nonzero(patch)
        center_x = int(round(x0 + left + xs.mean()))
        center_y = int(round(y0 + ys.mean()))
        observations.append(
            BallObservation(
                slot=0,  # 稍后按 x 重排编号
                color=color,
                center=(center_x, center_y),
                width=width,
                area=area,
                votes=votes,
            )
        )

    # 屏幕从右到左 = 槽 1~8；按相邻圆心间距推算空槽，避免被遮挡的球误编号
    observations.sort(key=lambda obs: obs.center[0], reverse=True)
    observations = observations[:SIGNAL_BALL_SLOT_COUNT]
    if len(observations) >= 2:
        gaps = [
            observations[i - 1].center[0] - observations[i].center[0]
            for i in range(1, len(observations))
        ]
        median_gap = float(np.median(gaps)) or 1.0
    else:
        median_gap = 1.0

    result: list[BallObservation] = []
    slot = 0
    for idx, obs in enumerate(observations):
        if idx > 0:
            gap = observations[idx - 1].center[0] - obs.center[0]
            slot += min(8, max(1, int(round(gap / median_gap))))
        if slot >= SIGNAL_BALL_SLOT_COUNT:
            break
        result.append(
            BallObservation(
                slot=slot,
                color=obs.color,
                center=obs.center,
                width=obs.width,
                area=obs.area,
                votes=obs.votes,
            )
        )
    return result


def ball_color_sequence(observations: list[BallObservation]) -> list[BallColor]:
    """转成 find_elimination_target 需要的 8 槽色序（None = 空槽）。"""
    sequence: list[BallColor] = [None] * SIGNAL_BALL_SLOT_COUNT
    for obs in observations:
        if 0 <= obs.slot < SIGNAL_BALL_SLOT_COUNT:
            sequence[obs.slot] = obs.color
    return sequence


def detect_balls_slotwise(
    image: Any,
    cfg: VisionConfig | None = None,
    *,
    hsv: np.ndarray | None = None,
) -> list[BallObservation]:
    """逐槽圆形 ROI 投票识别（抗技能特效遮挡，真机 8/8）。

    对每个槽心取半径 slot_radius 的圆，统计圆内高饱和像素并做色相投票；
    槽内有效像素不足 slot_min_colored 视为空槽。

    :param hsv: 可选的**已算好** HSV 帧（帧级缓存用）；不传才自行转换。
        另：disk 掩码只在槽位附近的 (2r+1)² 小窗口上算，不再对整幅
        1280×720 图生成 8 次全图掩码（实测 24ms → ≈0ms）。
    """
    cfg = cfg or VisionConfig()
    if image is None and hsv is None:
        return []
    hsv = bgr_to_hsv(image) if hsv is None else hsv
    if hsv.size == 0:
        return []
    height, width = hsv.shape[:2]

    def scan(centers: tuple[tuple[int, int], ...]) -> tuple[list[BallObservation], int]:
        observations: list[BallObservation] = []
        total_area = 0
        r = cfg.slot_radius
        for slot, (base_x, base_y) in enumerate(centers):
            cand_x, cand_y = base_x + cfg.offset[0], base_y + cfg.offset[1]
            if not (0 <= cand_x < width and 0 <= cand_y < height):
                continue
            # 裁剪到槽位小窗口：掩码与统计都只在这块 (2r+1)² 上做
            x0, x1 = max(0, cand_x - r), min(width, cand_x + r + 1)
            y0, y1 = max(0, cand_y - r), min(height, cand_y + r + 1)
            win = hsv[y0:y1, x0:x1]
            if win.size == 0:
                continue
            ys = np.arange(y0, y1).reshape(-1, 1)
            xs = np.arange(x0, x1).reshape(1, -1)
            disk = ((xs - cand_x) ** 2 + (ys - cand_y) ** 2) <= r * r
            patch = win[disk]
            if patch.size == 0:
                continue
            colored = (patch[:, 1] >= cfg.sat_min) & (patch[:, 2] >= cfg.val_min)
            colored_count = int(colored.sum())
            if colored_count < cfg.slot_min_colored:
                continue
            hues = patch[colored][:, 0]
            color, votes = _classify_hue(hues, cfg)
            if color is None:
                continue
            total_area += colored_count
            observations.append(
                BallObservation(
                    slot=slot,
                    color=color,
                    center=(cand_x, cand_y),
                    width=r * 2,
                    area=colored_count,
                    votes=votes,
                )
            )
        return observations, total_area

    if cfg.offset != (0, 0):
        return scan(SIGNAL_BALL_SLOT_CENTERS)[0]

    # 标准布局 vs 异形屏避让/新界面布局：两套槽位各扫一遍，整体选命中更多、
    # 有效像素更多的一套（逐槽挑候选会被背景/角色配色带偏）。
    std_obs, std_area = scan(SIGNAL_BALL_SLOT_CENTERS)
    avoid_obs, avoid_area = scan(SIGNAL_BALL_SLOT_AVOID_CENTERS)
    if (len(avoid_obs), avoid_area) > (len(std_obs), std_area):
        return avoid_obs
    return std_obs
