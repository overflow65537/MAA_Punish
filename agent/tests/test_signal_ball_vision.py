"""通用信号球视觉纯函数测试（全角色共用，零真机依赖）。

覆盖 issue #197 评审 B4 要求的通用层测试：
- bgr_to_hsv：OpenCV 语义等价、红色环绕 clamp（M7）
- detect_balls_slotwise：合成图逐槽识别、空槽过滤
- ball_color_sequence：观测序列映射
"""

from __future__ import annotations

import numpy as np
import pytest

from action.combat.actions.signal_ball_layout import SIGNAL_BALL_SLOT_CENTERS
from action.combat.actions.signal_ball_vision import (
    BallObservation,
    bgr_to_hsv,
    ball_color_sequence,
    detect_balls_slotwise,
)


def make_image_with_ball(slot: int, bgr: tuple[int, int, int], radius: int = 20):
    """在指定槽位中心画一个纯色圆，其余全黑。"""
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    if slot is None:
        return img
    cx, cy = SIGNAL_BALL_SLOT_CENTERS[slot]
    yy, xx = np.ogrid[0:720, 0:1280]
    mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= radius**2
    img[mask] = bgr
    return img


class TestBgrToHsv:
    """M7：H 必须 clamp 到 0~179（OpenCV 语义）。"""

    def test_red_wrap_clamps_to_179(self):
        # BGR=(1,0,255)：浮点取模得 H≈180，须 clamp
        h = bgr_to_hsv(np.array([[[1, 0, 255]]], dtype=np.uint8))[0, 0, 0]
        assert 0 <= int(h) <= 179

    def test_pure_red_is_zero(self):
        assert int(bgr_to_hsv(np.array([[[0, 0, 255]]], dtype=np.uint8))[0, 0, 0]) == 0

    def test_pure_green_hue(self):
        # 绿色 H=60（OpenCV 语义）
        h = bgr_to_hsv(np.array([[[0, 255, 0]]], dtype=np.uint8))[0, 0, 0]
        assert 58 <= int(h) <= 62

    def test_white_zero_saturation(self):
        hsv = bgr_to_hsv(np.array([[[255, 255, 255]]], dtype=np.uint8))
        assert int(hsv[0, 0, 1]) == 0 and int(hsv[0, 0, 2]) == 255

    def test_black_zero_value(self):
        hsv = bgr_to_hsv(np.zeros((1, 1, 3), dtype=np.uint8))
        assert int(hsv[0, 0, 2]) == 0

    def test_bad_shape_returns_empty(self):
        assert bgr_to_hsv(np.zeros((4, 4), dtype=np.uint8)).size == 0

    def test_output_dtype_and_shape(self):
        out = bgr_to_hsv(np.zeros((10, 20, 3), dtype=np.uint8))
        assert out.shape == (10, 20, 3) and out.dtype == np.uint8


class TestDetectBallsSlotwise:
    """合成图逐槽识别：颜色判定与空槽过滤。"""

    RED = (0, 0, 255)
    YELLOW = (0, 255, 255)
    BLUE = (255, 0, 0)

    def test_detects_red_ball_at_slot(self):
        obs = detect_balls_slotwise(make_image_with_ball(0, self.RED))
        assert len(obs) == 1 and obs[0].slot == 0 and obs[0].color == "red"

    def test_detects_yellow_ball(self):
        obs = detect_balls_slotwise(make_image_with_ball(1, self.YELLOW))
        assert len(obs) == 1 and obs[0].slot == 1 and obs[0].color == "yellow"

    def test_detects_blue_ball(self):
        obs = detect_balls_slotwise(make_image_with_ball(2, self.BLUE))
        assert len(obs) == 1 and obs[0].slot == 2 and obs[0].color == "blue"

    def test_all_black_returns_empty(self):
        assert detect_balls_slotwise(np.zeros((720, 1280, 3), dtype=np.uint8)) == []

    def test_none_image_returns_empty(self):
        assert detect_balls_slotwise(None) == []

    def test_multiple_balls_detected_in_order(self):
        img = make_image_with_ball(0, self.RED)
        img |= make_image_with_ball(3, self.BLUE)
        img |= make_image_with_ball(5, self.YELLOW)
        obs = detect_balls_slotwise(img)
        slots = {o.slot: o.color for o in obs}
        assert slots == {0: "red", 3: "blue", 5: "yellow"}

    def test_ball_color_sequence_maps_slots(self):
        img = make_image_with_ball(0, self.RED)
        img |= make_image_with_ball(1, self.BLUE)
        seq = ball_color_sequence(detect_balls_slotwise(img))
        assert seq[0] == "red" and seq[1] == "blue"
        assert len(seq) == 8

    def test_observation_records_center(self):
        obs = detect_balls_slotwise(make_image_with_ball(4, self.RED))
        cx, cy = SIGNAL_BALL_SLOT_CENTERS[4]
        assert obs[0].center == (cx, cy)


class TestBallObservation:
    def test_dataclass_fields(self):
        o = BallObservation(
            slot=0, color="red", center=(1, 2), width=48, area=100, votes={"red": 5}
        )
        assert o.slot == 0 and o.votes["red"] == 5
