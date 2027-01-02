"""维系者行动。读取同一帧的 Pipeline 结果，向 Click 返回选中牌的命中框。"""

import re

from maa.custom_recognition import CustomRecognition
from maa.define import OCRResult, RecognitionDetail, RectType

from .guardian_solver import (
    BATTLE,
    CRATE,
    KNOWN_EVENTS,
    SHIFT,
    START,
    UNKNOWN,
    WAREHOUSE,
    choose_card,
)

_TRADITIONAL = str.maketrans("戰鬥務廢棄倉庫額動確遙調點驗證", "战斗务废弃仓库额动确遥调点验证")


def _remaining(text: str) -> int | None:
    if text == "已完成":
        return 0
    match = re.fullmatch(r"([0-9]{1,2})/([1-9][0-9]?)", text)
    if not match:
        return None
    used, limit = map(int, match.groups())
    return limit - used if used <= limit else None


def _child(result: RecognitionDetail, name: str) -> RecognitionDetail | None:
    return next(
        (item for item in result.best_result.sub_results if item.hit and item.name == name), None
    )


def _center(box: RectType) -> tuple[int, int, int, int]:
    x, y, w, h = box
    return x + w // 2, y + h // 2, 1, 1


def _read_hand(hand: RecognitionDetail) -> list[OCRResult] | None:
    digits = _child(hand, "维系者_手牌步数")
    if not digits or len(digits.filtered_results) != 3:
        return None
    cards = sorted(digits.filtered_results, key=lambda item: item.box[0])
    right = 0
    for digit in cards:
        x, _, w, _ = digit.box
        if x < right or not re.fullmatch("[1-6]", digit.text):
            return None
        right = x + w
    return cards


def _read_board(results: list[RecognitionDetail]) -> tuple[list[str], int] | None:
    board = []
    position = None
    for index, result in enumerate(results):
        if (
            result.name != f"维系者_格{index:02d}"
            or not result.hit
            or not result.best_result.sub_results
        ):
            return None
        prefix = result.name + "_"
        # Or 在第一次命中后结束，只读取本格命中的分支。
        event = result.best_result.sub_results[-1]
        if event.name == prefix + "当前位置":
            if position is not None:
                return None
            position = index
            event = _child(event, prefix + "脚下格名")
            if not event:
                return None
        if event.name in (prefix + "格名", prefix + "脚下格名"):
            name = event.best_result.text.translate(_TRADITIONAL).strip("[]【】「」 ")
            name = name.replace("−", "-").replace("＋", "+")
            if name not in KNOWN_EVENTS and not SHIFT.fullmatch(name):
                shift = SHIFT.search(name)
                if shift:
                    name = shift.group(0)
                else:
                    matched = [ev for ev in KNOWN_EVENTS if ev in name]
                    if len(matched) == 1:
                        name = matched[0]
                    else:
                        return None
        elif event.name == prefix + "未探索":
            name = UNKNOWN if board else START
        else:
            name = event.name.removeprefix(prefix)
            if name not in (BATTLE, WAREHOUSE, CRATE):
                return None
        board.append(name)
    if len(board) != 16 or position is None or board[0] != START or board.count(START) != 1:
        return None
    if SHIFT.fullmatch(board[position]):  # 调动动画尚未结束
        return None
    return board, position


class GuardianMove(CustomRecognition):
    def analyze(
        self, context, argv: CustomRecognition.AnalyzeArg
    ) -> CustomRecognition.AnalyzeResult | None:
        def recognize(node: str) -> RecognitionDetail | None:
            result = context.run_recognition(node, argv.image)
            return result if result and result.hit else None

        title = recognize("开始行动")
        if not title:
            return None
        title_text = title.best_result.text
        if "戦闘任務" in title_text or "Battle Mission" in title_text:
            # 日服和国际服继续使用原来的首牌策略。
            digits = recognize("维系者_手牌白色数字")
            if not digits or len(digits.filtered_results) != 3:
                return None
            return self.AnalyzeResult(
                box=_center(digits.filtered_results[0].box), detail={"mode": "first"}
            )
        if BATTLE not in title_text.translate(_TRADITIONAL):
            return None

        progress = recognize("维系者_可行动")
        if not progress:
            return None

        def count(name: str) -> int | None:
            group = _child(progress, name)
            value = _child(group, name + "_数值") if group else None
            return _remaining(value.best_result.text) if value else None

        actions = count("维系者_每日行动次数")
        remaining = {task: count(f"维系者_{task}进度") for task in (BATTLE, WAREHOUSE, CRATE)}
        if not actions or None in remaining.values() or not any(remaining.values()):
            return None

        hand = recognize("维系者_手牌")
        cards = _read_hand(hand) if hand else None
        if not cards:
            return None
        steps = [int(card.text) for card in cards]

        grid = recognize("维系者_棋盘")
        state = _read_board(grid.best_result.sub_results) if grid else None
        if not state:
            return None
        board, position = state
        index = choose_card(board, position, steps, remaining, actions)
        if index is None:
            return None
        return self.AnalyzeResult(
            box=_center(cards[index].box),
            detail={
                "board": board,
                "position": position,
                "remaining": remaining,
                "actions": actions,
                "steps": steps,
                "index": index,
            },
        )
