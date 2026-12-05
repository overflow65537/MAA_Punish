"""通用信号球色相识别（Phase 1）：不依赖角色模板、不依赖 Maa Framework。

思路：在球槽 ROI 内按列统计高饱和像素，连通列段即为一颗球（球之间的连接点
宽度远小于球体，会被阈值过滤），对每段做色相投票得到红/黄/蓝；球按屏幕
x 从右往左对应槽 1~8（右对齐、右锚），返回「识别-决策-点击」同帧所需的圆心。

特殊球（魔魂/影袭白球/残光球）走独立分支，当前仅留框架，待实帧标定。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from action.combat.actions.signal_ball_layout import (
    SIGNAL_BALL_SLOT_CENTERS,
    SIGNAL_BALL_SLOT_COUNT,
)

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
    red_lo: int = 0
    red_hi: int = 12
    yellow_lo: int = 15
    yellow_hi: int = 45
    blue_lo: int = 90
    blue_hi: int = 130


@dataclass(frozen=True)
class BallObservation:
    slot: int  # 0-based：0 = 屏幕最右侧（槽 1）
    color: BallColor
    center: tuple[int, int]
    width: int
    area: int
    votes: dict[str, int] = field(default_factory=dict)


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
    try:
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    except (cv2.error, TypeError, ValueError):
        return []

    x0, x1 = max(0, cfg.x_min), min(hsv.shape[1], cfg.x_max)
    y0, y1 = max(0, cfg.y_min), min(hsv.shape[0], cfg.y_max)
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

    # 屏幕从右到左 = 槽 1~8；球会收拢但特效可能遮掉某槽，
    # 因此按相邻圆心间距推算空槽，避免把被遮挡的球误编号到相邻槽。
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
    image: Any, cfg: VisionConfig | None = None
) -> list[BallObservation]:
    """逐槽圆形 ROI 色相投票（抗特效遮挡）。

    槽位固定（右对齐、右锚），对每个槽中心取半径 slot_radius 的圆域做
    高饱和色相投票；特效光晕多为大范围低饱和叠加，圆域内球体像素仍占主导。
    连通段方案（detect_balls）在技能特效横跨球槽时会断列漏检，实战帧已复现；
    本方案作为主识别，detect_balls 降级为对比/回退。
    """
    cfg = cfg or VisionConfig()
    if image is None:
        return []
    try:
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    except (cv2.error, TypeError, ValueError):
        return []

    height, width = hsv.shape[:2]
    results: list[BallObservation] = []
    for slot, (cx, cy) in enumerate(SIGNAL_BALL_SLOT_CENTERS):
        x0, x1 = max(0, cx - cfg.slot_radius), min(width, cx + cfg.slot_radius)
        y0, y1 = max(0, cy - cfg.slot_radius), min(height, cy + cfg.slot_radius)
        if x1 <= x0 or y1 <= y0:
            continue
        patch = hsv[y0:y1, x0:x1]
        mask = (patch[:, :, 1] >= cfg.sat_min) & (patch[:, :, 2] >= cfg.val_min)
        colored = int(mask.sum())
        if colored < cfg.slot_min_colored:
            continue
        hues = patch[:, :, 0][mask]
        color, votes = _classify_hue(hues, cfg)
        if color is None:
            continue
        ys, xs = np.nonzero(mask)
        center = (
            int(round(x0 + float(xs.mean()))),
            int(round(y0 + float(ys.mean()))),
        )
        results.append(
            BallObservation(
                slot=slot,
                color=color,
                center=center,
                width=cfg.slot_radius * 2,
                area=colored,
                votes=votes,
            )
        )
    return results


def detect_special_balls(image: Any, cfg: VisionConfig | None = None) -> list[BallObservation]:
    """特殊球独立识别分支（魔魂/影袭白球/残光球），待实帧标定。"""
    return []
