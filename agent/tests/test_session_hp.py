"""Tests for the combat HP readout：一次 OCR 读回（当前, 上限）。

血量上限是框架判断「场上换人了」的唯一信号，所以两个数必须一起读、一起解析；
角色阵亡不再靠「血量归零」判（阵亡瞬间很短、几乎抓不到），这里不再有归零退战用例。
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
