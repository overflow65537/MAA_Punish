"""退战判定：三轴（界面/敌方/我方）+ 硬上限看门狗；盲按后退已移除。

敌方轴走低代码节点「检查敌方血条 / 检查敌方血条_掉血」（ColorMatch），
这里用假 read_enemy_bar 驱动。
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
from action.combat.core.provider import CombatCheck, EnemyBarReading
from action.combat.core.session import CombatTask, classify_reason
from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult


class _FakeCheck(CombatCheck):
    """在场/血条都可控的 CombatCheck。"""

    def __init__(
        self,
        *,
        in_combat: bool = True,
        bar: EnemyBarReading | None = None,
    ):
        self._in_combat = in_combat
        self._bar = bar or EnemyBarReading()

    def in_combat(self, context, combat) -> bool:
        return self._in_combat

    def in_outer_interface(self, context, combat) -> bool:
        return False

    def read_enemy_bar(self, context, combat) -> EnemyBarReading:
        return self._bar


def _combat(check: CombatCheck | None = None, *, enemy_axis: bool = True) -> CombatTask:
    """把敌方轴显式打开；需要观察模式的用例传 enemy_axis=False。"""
    combat = CombatTask(FakeContext(), check or _FakeCheck())
    combat.enemy_axis_enabled = enemy_axis
    return combat


class TestClashPrompt:
    def test_clash_takes_priority_even_when_pause_icon_visible(self):
        combat = _combat()
        combat.frame = b"clash"
        combat.combat_ui_visible = True
        combat._last_in_combat_time = combat._enemy_last_seen = 1.0
        context = combat.context
        context.node_data["历战_对刀"] = {"enabled": True}
        context.result_seq["历战_对刀"] = [
            FakeRecognitionResult(hit=True, best_result=FakeBestResult((1004, 555, 1, 1))),
            FakeRecognitionResult(hit=False),
        ]
        context.run_action = Mock(return_value=SimpleNamespace(success=True))

        assert combat._handle_clash()
        assert combat._last_in_combat_time > 1.0
        assert combat._check_enemy_axis() == ""
        assert not combat._handle_clash()
        context.run_action.assert_called_once_with("历战_对刀", box=(1004, 555, 1, 1))

    def test_disabled_or_missing_frame_skips_recognition(self):
        combat = _combat()
        combat.frame = b"normal"
        combat.context.node_data["历战_对刀"] = {"enabled": False}
        assert not combat._handle_clash()
        combat.frame = None
        combat.context.node_data["历战_对刀"]["enabled"] = True
        assert not combat._handle_clash()
        assert combat.context.recognition_calls == []

    def test_failed_click_does_not_extend_combat(self):
        combat = _combat()
        combat.frame = b"clash"
        combat.context.node_data["历战_对刀"] = {"enabled": True}
        combat.context.recognition_map["历战_对刀"] = FakeRecognitionResult(
            hit=True, best_result=FakeBestResult((1024, 540, 1, 1))
        )
        combat.context.run_action = Mock(return_value=SimpleNamespace(success=False))
        combat._last_in_combat_time = 1.0
        assert not combat._handle_clash()
        assert combat._last_in_combat_time == 1.0


class TestNoBlindBackPress:
    def test_retreat_pulse_is_gone(self):
        """旧防卡死脉冲的常量、状态与方法全部删掉，别再长回来。"""
        assert not hasattr(CombatTask, "RETREAT_AFTER_S")
        assert not hasattr(CombatTask, "RETREAT_PRESS_NODE")
        combat = _combat()
        assert not hasattr(combat, "_update_retreat")
        assert not hasattr(combat, "_release_retreat")

    def test_hour_long_fight_does_not_press_keys(self):
        """拖到一小时也只走判据：唯一的结果是退战，不是盲发按键。"""
        combat = _combat()
        combat._combat_started_at = time.monotonic() - 3600.0
        for _ in range(5):
            combat._check_combat_presence()
        assert combat.context.actions == []
        assert combat._check_hard_limit() == "watchdog"


class TestEnemyBarObservation:
    def test_counts_and_marks_last_seen(self):
        combat = _combat(_FakeCheck(bar=EnemyBarReading(white_px=2133, red_px=0)))
        combat._observe_enemy_bars()
        assert combat._enemy_bar_visible is True
        assert combat._enemy_bar_white == 2133
        assert combat._enemy_bar_red == 0
        assert combat._enemy_bar_seen_ticks == 1
        assert combat._enemy_bar_max_white == 2133
        assert combat._enemy_last_seen is not None

    def test_red_only_still_counts_as_visible(self):
        """掉血动画期间白可能先缩到很小，红段还在——敌人仍然在。"""
        combat = _combat(_FakeCheck(bar=EnemyBarReading(white_px=40, red_px=1372)))
        combat._observe_enemy_bars()
        assert combat._enemy_bar_visible is True
        assert combat._enemy_bar_red == 1372
        assert combat._enemy_bar_red_ticks == 1

    def test_counts_ticks_without_bar(self):
        combat = _combat(_FakeCheck())
        combat._observe_enemy_bars()
        assert combat._enemy_bar_visible is False
        assert combat._enemy_bar_total_ticks == 1
        assert combat._enemy_bar_seen_ticks == 0
        assert combat._enemy_last_seen is None

    def test_combat_end_copies_observation_into_telemetry(self):
        combat = _combat(_FakeCheck(bar=EnemyBarReading(white_px=2133, red_px=196)))
        combat._observe_enemy_bars()
        combat._observe_enemy_bars()
        combat.combat_end()
        assert combat.telemetry.enemy_bar_ticks == 2
        assert combat.telemetry.enemy_bar_ticks_total == 2
        assert combat.telemetry.enemy_bar_max_count == 2133
        assert combat.telemetry.enemy_bar_red_ticks == 2
        # 下一场从零开始
        assert combat._enemy_bar_total_ticks == 0
        assert combat._enemy_bar_max_white == 0


class TestEnemyAxis:
    def test_never_seen_never_judges(self):
        """整场没见过敌方血条（节点/分辨率不符）→ 这条轴不判，与闪避键同一口径。"""
        combat = _combat()
        assert combat._check_enemy_axis() == ""

    def test_waits_for_confirm_window(self):
        combat = _combat()
        combat._enemy_last_seen = time.monotonic() - (combat.enemy_gone_confirm_s - 1.0)
        assert combat._check_enemy_axis() == ""

    def test_fires_after_confirm_window(self):
        combat = _combat()
        combat._enemy_last_seen = time.monotonic() - (combat.enemy_gone_confirm_s + 0.1)
        assert combat._check_enemy_axis() == "enemy_gone"

    def test_observation_refreshes_last_seen(self):
        combat = _combat(_FakeCheck(bar=EnemyBarReading(white_px=2133)))
        combat._observe_enemy_bars()
        assert combat._check_enemy_axis() == ""


class TestUiEnemyMerge:
    def test_ui_lost_with_enemy_bar_keeps_fighting(self):
        """界面轴断了但敌方血条还在＝遮挡/过场，不退战。"""
        combat = _combat(
            _FakeCheck(in_combat=False, bar=EnemyBarReading(white_px=2133))
        )
        combat._observe_enemy_bars()
        assert combat._check_combat_presence() == ""

    def test_ui_lost_without_enemy_evidence_retreats(self):
        combat = _combat(_FakeCheck(in_combat=False))
        assert combat._check_combat_presence() == "combat_ui_lost"

    def test_both_axes_down_prefers_ui_reason(self):
        """两条同时断：界面轴为准（结算/死亡面板能解释敌人也没了）。"""
        combat = _combat(_FakeCheck(in_combat=False))
        combat._enemy_last_seen = time.monotonic() - (combat.enemy_gone_confirm_s + 1.0)
        assert combat._check_combat_presence() == "combat_ui_lost"

    def test_enemy_axis_alone_can_retreat(self):
        combat = _combat()
        combat._enemy_last_seen = time.monotonic() - (combat.enemy_gone_confirm_s + 1.0)
        assert combat._check_combat_presence() == "enemy_gone"


class TestColorSniffing:
    """血条一个色都没认出来时，吐一次 ROI 主色——用来发现蓝/粉等未标定配色。"""

    def test_logs_dominant_colors_once(self):
        combat = _combat()
        combat._combat_started_at = time.monotonic() - 60.0
        combat.combat_ui_visible = True
        combat.context.node_data["检查敌方血条"] = {
            "recognition": {"param": {"roi": [389, 44, 491, 22]}}
        }
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[44:66, 389:880] = (50, 100, 200)  # BGR → RGB (200,100,50)
        combat.frame = frame

        samples = combat._sniff_enemy_bar_colors()
        assert combat._enemy_bar_sniffed is True
        # BGR (50,100,200) 应报成 RGB (200,100,50)
        assert "(200,100,50)" in samples

        # 第二次不再采样
        assert combat._sniff_enemy_bar_colors() == ""

    def test_samples_using_blood_bar_node_roi_with_calibration_offset(self):
        combat = _combat()
        combat._combat_started_at = time.monotonic() - 60.0
        combat.combat_ui_visible = True
        combat.context.node_data["检查敌方血条"] = {
            "recognition": {
                "param": {
                    "roi": [389, 44, 491, 22],
                    "roi_offset": [10, 5, 0, 0],
                }
            }
        }
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[49:71, 399:890] = (10, 20, 30)  # BGR → RGB (30,20,10)
        combat.frame = frame

        assert "(30,20,10)" in combat._sniff_enemy_bar_colors()

    def test_missing_blood_bar_node_roi_skips_sampling(self):
        combat = _combat()
        combat._combat_started_at = time.monotonic() - 60.0
        combat.combat_ui_visible = True
        combat.frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        assert combat._sniff_enemy_bar_colors() == ""
        assert combat._enemy_bar_sniffed is False

    def test_waits_before_sniffing(self):
        combat = _combat()
        combat._combat_started_at = time.monotonic() - 1.0
        combat.combat_ui_visible = True
        combat.frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        assert combat._sniff_enemy_bar_colors() == ""
        assert combat._enemy_bar_sniffed is False


class TestEnemyAxisDisabled:
    """关掉敌方轴之后：血条只观察，不参与任何退战决策（默认是开着的，见 test_enabled_by_default）。"""

    def test_enabled_by_default(self):
        combat = CombatTask(FakeContext(), _FakeCheck())
        assert combat.enemy_axis_enabled is True

    def test_never_retreats_on_enemy_gone_when_disabled(self):
        combat = _combat(enemy_axis=False)
        combat._enemy_last_seen = time.monotonic() - 600.0
        assert combat._check_enemy_axis() == ""
        assert combat._check_combat_presence() == ""

    def test_bar_does_not_suppress_ui_retreat_when_disabled(self):
        """关掉之后血条也不能拿来压界面轴——界面轴断就是断。"""
        combat = _combat(
            _FakeCheck(in_combat=False, bar=EnemyBarReading(white_px=2133)),
            enemy_axis=False,
        )
        combat._observe_enemy_bars()
        assert combat._check_combat_presence() == "combat_ui_lost"


class TestHardLimit:
    def test_no_limit_before_threshold(self):
        combat = _combat()
        combat._combat_started_at = time.monotonic() - 5.0
        assert combat._check_hard_limit() == ""

    def test_limit_fires_after_threshold(self):
        combat = _combat()
        combat._combat_started_at = time.monotonic() - (
            combat.combat_hard_limit_s + 1.0
        )
        assert combat._check_hard_limit() == "watchdog"

    def test_no_limit_without_combat_start(self):
        combat = _combat()
        assert combat._check_hard_limit() == ""


class TestReasonClass:
    def test_normal_reasons(self):
        for reason in ("outer_interface", "combat_ui_lost", "enemy_gone"):
            assert classify_reason(reason) == "正常"

    def test_abnormal_reasons(self):
        for reason in ("watchdog", "on_combat_check_failed", "stopped", "unknown"):
            assert classify_reason(reason) == "异常"
