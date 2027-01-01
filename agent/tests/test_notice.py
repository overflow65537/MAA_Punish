"""初始黑卡只取首轮读数；缺少有效读数时不计算收益。"""

import json
from types import SimpleNamespace

import pytest
from action.basics.Notice import BLACK_CARD_GATE, Notice, reset_black_card
from test_support.fakes import FakeContext, make_hit, make_miss


def _read(context, action, text):
    result = make_miss() if text is None else make_hit()
    if result.best_result:
        result.best_result.text = text
    context.recognition_map["识别黑卡"] = result
    args = SimpleNamespace(custom_action_param=json.dumps({"action": action}))
    assert Notice().run(context, args).success
    return [
        call["pipeline_override"]["custom通知"]["focus"]["Node.Recognition.Succeeded"]
        for call in context.recognition_calls
        if call["entry"] == "custom通知"
    ]


@pytest.mark.parametrize(
    "start,end,messages",
    [
        ("1234", "1300", ["当前黑卡:1300", "收益:66"]),
        ("0", "50", ["当前黑卡:50", "收益:50"]),
        ("50", "0", ["当前黑卡:0", "收益:-50"]),
        (None, "80", ["当前黑卡:80"]),
        ("O0", "80", ["当前黑卡:80"]),
        ("1200", None, []),
    ],
)
def test_black_card_report(start, end, messages):
    context = FakeContext()
    _read(context, "set_black_card", start)
    assert context.node_data[BLACK_CARD_GATE]["enabled"] is False
    assert _read(context, "show_black_card", end) == messages
    assert not context.tasks


def test_new_flow_without_initial_balance_has_no_profit():
    context = FakeContext()
    _read(context, "set_black_card", "100")
    reset_black_card(context.tasker.resource)
    assert context.node_data[BLACK_CARD_GATE]["enabled"] is True
    assert _read(context, "show_black_card", "500") == ["当前黑卡:500"]


def test_energy_report_survives_missing_black_card():
    context = FakeContext()
    energy = make_hit()
    energy.best_result.text = "180"
    context.recognition_map["识别体力"] = energy
    messages = _read(context, "show_black_card", None)
    assert len(messages) == 1
    assert messages[0].startswith("下次体力恢复时间:")
