"""维系者行动。按本回合可见的三张牌做有限前瞻，不推测补牌。"""

import re
from itertools import permutations

START = "起点"
BATTLE = "战斗任务"
WAREHOUSE = "废弃仓库"
CRATE = "支援箱"
SUPPORT = "外部支援"
EXTRA = "额外行动"
SCAN = "精确遥感"
VERIFY = "交叉验证"
UNKNOWN = "未探索"
KNOWN_EVENTS = (START, BATTLE, WAREHOUSE, CRATE, SUPPORT, EXTRA, SCAN, VERIFY)
SHIFT = re.compile(r"调动([+-][1-9])")


def landing(board: list[str], position: int, steps: int) -> int | None:
    """只在落点处理调动。回到起点会截断多余步数。"""
    seen = set()
    while True:
        position += steps
        if position <= 0 or position >= len(board):
            return 0
        if position in seen:
            return None
        seen.add(position)
        shift = SHIFT.fullmatch(board[position])
        if not shift:
            return position
        steps = int(shift[1])


def choose_card(
    board: list[str],
    position: int,
    steps: list[int],
    remaining: dict[str, int],
    actions: int,
) -> int | None:
    """返回首张牌的下标。每条路径独立扣减任务和行动次数。"""
    if actions <= 0 or not any(remaining.values()) or not steps:
        return None

    def score(order: tuple[int, ...]):
        needs = remaining.copy()
        here, budget = position, actions
        rewards = early = turns = fights = distance = discovery = 0
        explored = set()
        for turn, index in enumerate(order):
            if budget <= 0 or not any(needs.values()):
                break
            dest = landing(board, here, steps[index])
            if dest is None:
                # 调动成环时无法预测结算，不继续推演这条路径。
                if turn == 0:
                    return None
                break
            distance += (dest if dest else len(board)) - here
            here = dest
            tile = board[here]
            budget -= 1
            if tile in (START, EXTRA):
                budget += 1
                turns += 1
            elif tile == UNKNOWN and here not in explored:
                explored.add(here)
                discovery += len(steps) - turn
            elif tile == BATTLE:
                # 流程固定避战，只有外部支援能代为完成战斗任务。
                fights += 1
            else:
                task = BATTLE if tile == SUPPORT else tile
                if needs.get(task, 0) > 0:
                    needs[task] -= 1
                    rewards += 1
                    early += len(steps) - turn
        # 同样的任务收益优先尽早兑现，再比较探索、额外行动和绕开战斗。
        return rewards, early, len(explored), discovery, turns, -fights, distance

    best_score = best_index = None
    for order in permutations(range(len(steps))):
        value = score(order)
        if value is not None and (best_score is None or value > best_score):
            best_score, best_index = value, order[0]
    return best_index
