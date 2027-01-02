from types import SimpleNamespace

import pytest
from recognition.exclusives.guardian_solver import (
    BATTLE,
    CRATE,
    EXTRA,
    SCAN,
    START,
    SUPPORT,
    UNKNOWN,
    VERIFY,
    WAREHOUSE,
    choose_card,
    landing,
)
from recognition.exclusives.GuardianMove import GuardianMove, _remaining
from test_support.fakes import FakeContext, make_miss


def board():
    return [START] + [SCAN] * 15


def test_skip_battle_and_do_not_collect_completed_tasks():
    cells = board()
    cells[1:4] = BATTLE, SUPPORT, CRATE
    needs = {BATTLE: 1, CRATE: 0}
    assert choose_card(cells, 0, [1, 3, 2], needs, 1) == 2
    assert needs == {BATTLE: 1, CRATE: 0}
    assert choose_card(cells, 0, [1, 3, 2], needs, 0) is None
    assert choose_card(cells, 0, [1, 3, 2], {BATTLE: 0}, 3) is None


def test_lookahead_saves_the_warehouse_card_for_after_start():
    # 从 15 出发，无论出哪张牌都停在起点，留 6 步下一次拿仓库。
    cells = board()
    cells[6] = WAREHOUSE
    assert landing(cells, 15, 6) == 0
    assert choose_card(cells, 15, [6, 2, 3], {WAREHOUSE: 1}, 1) in (1, 2)


def test_lookahead_beats_immediate_reward_and_respects_budget():
    cells = board()
    cells[1], cells[2], cells[5], cells[6] = CRATE, EXTRA, WAREHOUSE, CRATE
    needs = {WAREHOUSE: 1, CRATE: 1}
    # 2 → 3 → 1 能拿到两项；先走 1 无法落到仓库。
    assert choose_card(cells, 0, [1, 2, 3], needs, 2) == 1
    assert choose_card(cells, 0, [1, 2, 3], needs, 1) == 0


def test_only_landing_reveals_a_cell_and_shifts_can_chain():
    cells = board()
    cells[1:5] = UNKNOWN, UNKNOWN, "调动+2", UNKNOWN
    cells[5] = "调动-1"
    assert landing(cells, 0, 3) == 4
    assert choose_card(cells, 0, [6, 3, 5], {CRATE: 1}, 1) in (1, 2)
    cells[5] = "调动-2"
    assert landing(cells, 0, 3) is None
    assert choose_card(cells, 0, [3, 1, 5], {CRATE: 1}, 1) == 1


def test_same_reward_prefers_earlier_landing_and_caps_progress():
    cells = board()
    cells[1], cells[2], cells[4], cells[5] = CRATE, SUPPORT, SUPPORT, SUPPORT
    needs = {BATTLE: 1, CRATE: 1}
    # 先 2 再 3 只完成一次战斗，先 1 再 3 可以完成两种任务。
    assert choose_card(cells, 0, [2, 3, 1], needs, 1) == 0
    assert choose_card(cells, 0, [2, 3, 1], needs, 2) == 2


@pytest.mark.parametrize(
    "text, expected",
    [
        ("4/5", 1),
        ("0/8", 8),
        ("10/10", 0),
        ("已完成", 0),
        ("10/1", None),
        ("", None),
        ("1/0", None),
        ("3", None),
    ],
)
def test_progress(text, expected):
    assert _remaining(text) == expected


def _node(name, *, text="", children=(), results=()):
    return SimpleNamespace(
        name=name,
        hit=True,
        filtered_results=results,
        best_result=SimpleNamespace(text=text, sub_results=children),
    )


def _grid(events, position=0):
    cells = []
    for index, event in enumerate(events):
        cell = f"维系者_格{index:02d}"
        if index == position:
            label = _node(cell + "_脚下格名", text=f"[{event}]")
            match = _node(cell + "_当前位置", children=[label])
        elif event in (BATTLE, WAREHOUSE, CRATE, UNKNOWN):
            match = _node(cell + "_" + event)
        else:
            match = _node(cell + "_格名", text=event)
        cells.append(_node(cell, children=[make_miss(), match]))
    return _node("维系者_棋盘", children=cells)


def _context(boxes, actions="7/8", digits="123"):
    status = {
        "每日行动次数": actions,
        "战斗任务进度": "4/5",
        "废弃仓库进度": "已完成",
        "支援箱进度": "已完成",
    }
    progress = []
    for name, text in status.items():
        group = "维系者_" + name
        value = _node(group + "_数值", text=text)
        progress.append(_node(group, children=[_node("标题", text=name), value]))
    cards = [SimpleNamespace(box=box, text=digit) for box, digit in zip(boxes, digits)]
    hand = [_node("维系者_手牌白色数字"), _node("维系者_手牌步数", results=cards)]
    return FakeContext(
        recognition_map={
            "开始行动": _node("开始行动", text=BATTLE),
            "维系者_可行动": _node("维系者_可行动", children=progress),
            "维系者_手牌": _node("维系者_手牌", children=hand),
            "维系者_棋盘": _grid([START] + [UNKNOWN] * 15),
        }
    )


def _analyze(move, context):
    # 识别器只能把当前帧原样交给 Pipeline。
    frame = object()
    context.recognition_calls.clear()
    result = move.analyze(context, SimpleNamespace(image=frame))
    assert all(call["image"] is frame for call in context.recognition_calls)
    assert not context.tasker.controller.clicks
    return result


@pytest.mark.parametrize("left", [960, 994, 901])
def test_each_frame_uses_current_events_and_node_boxes(left):
    boxes = [(left + 110 * i, 605, 5, 7) for i in range(3)]
    context = _context(boxes)
    move = GuardianMove()
    result = _analyze(move, context)
    assert result.detail["board"] == [START] + [UNKNOWN] * 15
    assert result.box == (left + 222, 608, 1, 1)

    cells = [START, BATTLE, SUPPORT, CRATE] + [UNKNOWN] * 12
    context.recognition_map["维系者_棋盘"] = _grid(cells)
    result = _analyze(move, context)
    assert result.detail["position"] == 0
    assert result.detail["board"] == cells
    assert result.box == (left + 112, 608, 1, 1)

    cells[2] = "无法识别"
    context.recognition_map["维系者_棋盘"] = _grid(cells)
    assert _analyze(move, context) is None


def test_reject_partial_or_unstable_results():
    move = GuardianMove()
    boxes = [(i, 12, 1, 1) for i in range(3)]
    assert _analyze(move, _context(boxes, actions="10/10")) is None
    assert _analyze(move, _context(boxes, digits="12")) is None
    assert _analyze(move, _context(boxes, digits="173")) is None
    assert _analyze(move, _context(boxes + [(3, 12, 1, 1)], digits="1234")) is None
    context = _context(boxes)
    context.recognition_map["维系者_可行动"].best_result.sub_results[1].best_result.sub_results.pop()
    assert _analyze(move, context) is None
    context = _context(boxes)
    for grid in (make_miss(), _grid(board()[:-1]), _grid(board(), position=None)):
        context.recognition_map["维系者_棋盘"] = grid
        assert _analyze(move, context) is None
    context.recognition_map["维系者_棋盘"] = _grid([START, "调动+2"] + [UNKNOWN] * 14, 1)
    assert _analyze(move, context) is None
    grid = _grid(board())
    context.recognition_map["维系者_棋盘"] = grid
    grid.best_result.sub_results[2] = grid.best_result.sub_results[1]
    assert _analyze(move, context) is None


def test_hand_pairs_steps_with_their_own_click_targets():
    # 预览时第三张牌抬起，按横坐标关联步数和点击位置，保留相同步数的两张牌。
    boxes = [(968, 574, 50, 68), (1078, 576, 50, 66), (1187, 563, 50, 66)]
    context = _context(boxes, digits="113")
    hand = context.recognition_map["维系者_手牌"].best_result.sub_results
    cards = hand[1].filtered_results
    cards.reverse()
    result = _analyze(GuardianMove(), context)
    assert result.detail["steps"] == [1, 1, 3]
    assert result.box == (1212, 596, 1, 1)
    cards[0] = cards[1]
    assert _analyze(GuardianMove(), context) is None
    hand.pop()
    assert _analyze(GuardianMove(), context) is None


@pytest.mark.parametrize("title", ["戦闘任務", "Battle Mission"])
def test_first_card_fallback_uses_the_left_center(title):
    digits = [SimpleNamespace(box=(974 + i * 110, 580, 38, 56)) for i in range(3)]
    context = FakeContext(
        recognition_map={
            "开始行动": _node("开始行动", text=title),
            "维系者_手牌白色数字": _node("维系者_手牌白色数字", results=digits),
        }
    )
    assert _analyze(GuardianMove(), context).box == (993, 608, 1, 1)
    digits.pop()
    assert _analyze(GuardianMove(), context) is None


@pytest.mark.parametrize("tile, expected", [("交叉驗证", VERIFY), ("(支援箱", CRATE)])
def test_decorated_ocr_labels(tile, expected):
    boxes = [(964 + 110 * i, 570, 60, 72) for i in range(3)]
    context = _context(boxes, actions="3/10", digits="326")
    cells = [
        "RA起点",
        "X调动+3Y",
        BATTLE,
        " \t「調動−2」 ",
        tile,
        "【廢棄倉庫】",
        "（調動＋1）",
    ] + [SCAN] * 8 + [WAREHOUSE]
    context.recognition_map["维系者_棋盘"] = _grid(cells, position=4)
    result = _analyze(GuardianMove(), context)
    assert result is not None
    assert result.detail["position"] == 4
    assert result.detail["board"][:7] == [
        START,
        "调动+3",
        BATTLE,
        "调动-2",
        expected,
        WAREHOUSE,
        "调动+1",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "调动+10",
        "调动+3调动-2",
        "调动+2战斗任务",
        "调动+1(支援箱)",
        "未知战斗任务",
        "交叉验证2",
        "调动a3",
        "调动13",
    ],
)
def test_reject_ambiguous_or_malformed_ocr_labels(text):
    context = _context([(i, 12, 1, 1) for i in range(3)])
    cells = board()
    cells[1] = text
    context.recognition_map["维系者_棋盘"] = _grid(cells)
    assert _analyze(GuardianMove(), context) is None
