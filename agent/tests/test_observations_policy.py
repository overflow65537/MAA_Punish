"""_observations 统一识别入口的回归测试。

策略（2026-12-07 定稿）：**HSV 优先，有模板就兜底**。
- HSV 对全部角色可用（N1：纯模板优先曾让 17 个无模板角色静默不消球）；
- 模板是已标定资源，HSV 未命中时不浪费。

用例锁住：HSV 主路径、模板兜底触发条件、全失败返回 []。
"""

from __future__ import annotations

from unittest.mock import patch

import numpy as np

from action.combat.actions.CombatActions import CombatActions
from action.combat.actions.signal_ball_layout import SIGNAL_BALL_SLOT_CENTERS


def _image_with_ball(slot: int, bgr=(0, 0, 255)) -> np.ndarray:
    """槽位画一颗纯色球，其余全黑。"""
    img = np.zeros((720, 1280, 3), dtype=np.uint8)
    cx, cy = SIGNAL_BALL_SLOT_CENTERS[slot]
    yy, xx = np.ogrid[0:720, 0:1280]
    img[(xx - cx) ** 2 + (yy - cy) ** 2 <= 20**2] = bgr
    return img


class _QuietLogger:
    debug = info = warning = error = exception = staticmethod(lambda *a, **k: None)


def _make_action(template: dict | None = None) -> CombatActions:
    """构造脱离 maa context 的最小 CombatActions。"""
    ca = CombatActions.__new__(CombatActions)
    ca.template = template or {}
    ca._hsv_frame = None
    ca._hsv_cache = None
    ca.role_name = "test"
    ca.logger = _QuietLogger()
    if hasattr(ca, "_role"):
        del ca._role
    return ca


BLACK = np.zeros((720, 1280, 3), dtype=np.uint8)


class TestHsvFirst:
    """HSV 主路径：与模板有无无关，识别结果一致。"""

    def test_no_template_uses_hsv(self):
        # N1 场景：泛用角色无模板，HSV 主路径必须工作
        ca = _make_action()
        seq = ca._observations(_image_with_ball(1))
        assert seq[1] == "red"

    def test_with_template_still_hsv_first(self):
        # 有模板的专属角色同样 HSV 优先（模板不被调用）
        ca = _make_action(template={"red": {}})
        with patch.object(ca, "_detect_signal_ball_status") as m:
            seq = ca._observations(_image_with_ball(1))
            assert seq[1] == "red"
            m.assert_not_called()

    def test_detects_three_colors(self):
        img = _image_with_ball(0, (0, 0, 255))          # 红
        img |= _image_with_ball(2, (0, 255, 255))       # 黄
        img |= _image_with_ball(4, (255, 0, 0))         # 蓝
        seq = _make_action()._observations(img)
        assert (seq[0], seq[2], seq[4]) == ("red", "yellow", "blue")


class TestTemplateFallback:
    """HSV 未命中：有模板就兜底（不浪费），没模板返回 []。"""

    def test_falls_back_to_template_when_available(self):
        # 全黑图 HSV 未命中 → 有模板走兜底
        ca = _make_action(template={"red": {}})
        with patch.object(
            ca, "_detect_signal_ball_status", return_value=["red"] + [None] * 7
        ) as m:
            seq = ca._observations(BLACK)
            assert seq[0] == "red"
            m.assert_called_once()

    def test_no_template_returns_empty_on_miss(self):
        ca = _make_action()
        assert ca._observations(BLACK) == []

    def test_template_all_none_result_is_rejected(self):
        # 兜底返回全 None 不采纳：宁可空，不返回假 8 长
        ca = _make_action(template={"red": {}})
        with patch.object(ca, "_detect_signal_ball_status", return_value=[None] * 8):
            assert ca._observations(BLACK) == []
