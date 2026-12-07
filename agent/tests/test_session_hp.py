"""Tests for the combat HP readout：一次 OCR 读回（当前, 上限）。

血量上限是框架判断「场上换人了」的唯一信号，所以两个数必须一起读、一起解析；
阵亡判定不靠瞬时的「血量归零」（阵亡瞬间很短、几乎抓不到），持续归零的兜底
退战见 test_combat_zero_hp_retreat.py，这里只管解析与容错。
"""

from __future__ import annotations

from dataclasses import dataclass

from action.combat.core.provider import (
    CombatCheck,
    parse_hp_current,
    parse_hp_max,
    parse_hp_pair,
)

from test_support.fakes import FakeBestResult, FakeContext, FakeRecognitionResult


@dataclass
class _FakeCombat:
    frame: bytes = b"img"


def _hp_context(text: str, *, strict_hit: bool = True) -> FakeContext:
    return FakeContext(
        recognition_map={
            "检查血量": FakeRecognitionResult(
                hit=strict_hit,
                best_result=FakeBestResult(
                    box=(19, 15, 141, 29), text=text if strict_hit else ""
                ),
            )
        }
    )


class TestParseHpPair:
    def test_parses_fraction(self):
        assert parse_hp_pair("1234/5678") == (1234, 5678)

    def test_parses_zero_current(self):
        assert parse_hp_pair("0/10000") == (0, 10000)

    def test_allows_spaces(self):
        assert parse_hp_pair("0 / 100") == (0, 100)

    def test_rejects_plain_number(self):
        assert parse_hp_pair("1234") == (None, None)

    def test_empty_is_none(self):
        assert parse_hp_pair("") == (None, None)

    def test_current_and_max_helpers(self):
        assert parse_hp_current("1234/5678") == 1234
        assert parse_hp_max("1234/5678") == 5678


class TestParseHpDirtyReadings:
    """串读一律按「读不到」处理：不能把脏读当成「还活着」，也不能伪造上限。"""

    def test_rejects_current_over_max(self):
        """「85455/8455」当前值大于上限，血量不可能超过上限。"""
        assert parse_hp_pair("85455/8455") == (None, None)

    def test_rejects_zero_max(self):
        assert parse_hp_pair("0/0") == (None, None)

    def test_rejects_leading_zero_current(self):
        """「05/8455」是 0/xxxx 被串了一位，真实值说不清，不猜成 5。"""
        assert parse_hp_pair("05/8455") == (None, None)
        assert parse_hp_pair("00/8455") == (None, None)

    def test_accepts_single_zero_current(self):
        """单个 0 是正常死亡读数，不受前导 0 规则影响。"""
        assert parse_hp_pair("0/8455") == (0, 8455)


class TestParseHpSlashLostZero:
    """阵亡后 OCR 常把 0/8455 读成 08455，必须能认出"血量为 0"。"""

    def test_zero_with_slash_lost(self):
        assert parse_hp_current("08455") == 0

    def test_zero_with_space_separator(self):
        assert parse_hp_current("0 8455") == 0

    def test_zero_with_pipe_separator(self):
        assert parse_hp_current("0|8455") == 0

    def test_still_rejects_plain_number_without_leading_zero(self):
        assert parse_hp_current("8455") is None

    def test_slash_lost_keeps_max_for_switch_detection(self):
        assert parse_hp_pair("08455") == (0, 8455)

    def test_rejects_six_digit_tail(self):
        """「0568455」尾巴 6 位，真实上限没这么多位 —— 伪造成 568455 会触发假换人。"""
        assert parse_hp_pair("0568455") == (None, None)
        assert parse_hp_pair("0558455") == (None, None)

    def test_accepts_max_near_limit(self):
        """刚好到经验上界（20000）的读数必须认，别收得过头。"""
        assert parse_hp_pair("0/20000") == (0, 20000)
        assert parse_hp_pair("19999/20000") == (19999, 20000)
        assert parse_hp_pair("08720") == (0, 8720)

    def test_rejects_max_over_limit(self):
        """上限超过 2 万 = 串读（正常玩法几乎不会超过 20000）。"""
        assert parse_hp_pair("0/568455") == (None, None)
        assert parse_hp_pair("0/20001") == (None, None)
        assert parse_hp_pair("084555") == (None, None)

    def test_rejects_zero_max_after_slash_lost(self):
        assert parse_hp_pair("0000") == (None, None)


class TestReadHpPair:
    def test_reads_both_numbers_from_one_ocr(self):
        context = _hp_context("321/999")
        assert CombatCheck().read_hp_pair(context, _FakeCombat()) == (321, 999)
        assert len(context.recognition_calls) == 1

    def test_miss_is_none_pair(self):
        assert CombatCheck().read_hp_pair(FakeContext(), _FakeCombat()) == (None, None)

    def test_reads_current_from_ocr(self):
        context = _hp_context("321/999")
        assert CombatCheck().read_current_hp(context, _FakeCombat()) == 321

    def test_falls_back_when_strict_node_filters_zero(self):
        """严格节点把「08455」过滤成未命中时，宽松再识别一次仍要读出 0 和上限。"""
        context = FakeContext(
            result_seq={
                "检查血量": [
                    FakeRecognitionResult(hit=False),
                    FakeRecognitionResult(
                        hit=True,
                        best_result=FakeBestResult(
                            box=(19, 15, 141, 29), text="08455"
                        ),
                    ),
                ]
            }
        )
        assert CombatCheck().read_hp_pair(context, _FakeCombat()) == (0, 8455)
        assert len(context.recognition_calls) == 2

    def test_no_second_pass_when_strict_node_hits(self):
        context = _hp_context("321/999")
        assert CombatCheck().read_current_hp(context, _FakeCombat()) == 321
        assert len(context.recognition_calls) == 1
