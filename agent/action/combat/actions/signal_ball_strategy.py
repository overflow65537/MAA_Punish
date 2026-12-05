"""信号球三消决策：纯算法，不依赖 Maa Framework。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal, Mapping

BallColor = Literal["red", "blue", "yellow"] | None


@dataclass(frozen=True)
class EliminationPlan:
    """一次消球决策的显式产物：目标槽 + 本帧可用圆心。

    归一化 Step 1：识别结果不再靠 CombatActions 实例状态隐式传递。
    正数 target=直接三消，负数=凑连/移球，0=无效。
    """

    target: int
    centers: dict[int, tuple[int, int]] = field(default_factory=dict)

    def center_for(self, target: int | None = None) -> tuple[int, int] | None:
        """取目标槽（1~8）对应的圆心；无识别结果时返回 None（回退固定槽位）。"""
        slot = abs(self.target if target is None else target) - 1
        return self.centers.get(slot)


def resolve_ball_colors(
    ball_list: list[BallColor],
    ball_transform: Mapping[str, str] | None,
) -> list[BallColor]:
    """按角色的形态球色转换规则重映射颜色序列（归一化 Step 3）。

    例如深红囚影大太刀形态蓝球随机转红/黄，决策时把 blue 视作可消耗的目标色池；
    转换只影响颜色语义，不改变槽位与圆心映射。空映射原样返回。
    """
    if not ball_transform:
        return list(ball_list)
    return [
        ball_transform.get(color, color) if color is not None else None
        for color in ball_list
    ]


def find_elimination_target(
    ball_list: list[BallColor],
    target_ball: str = "any",
    *,
    style: str = "balanced",
    log: logging.Logger | None = None,
) -> int:
    """消球决策；正数为直接三消槽位，负数为移球策略，0 为无效。

    :param style: 策略样式（Step 3，由 RoleProfile.ball_strategy 配置）：
        - ``balanced``（默认）：直消 > 凑连 > 移球凑三连 > 兜底，历史行为；
        - ``target_first``：指定 target_ball 时跳过「移球凑非目标色三连」，
          避免为无关颜色浪费点击（爱因/凯瑟琳减抗挂目标色时使用）；
        - ``hypercompute``：超算空间模式——任意消球均按三消结算，直接点
          最长同色段起点（单次点击消耗最多），不再做凑连/移球。
    """
    last_non_none_index = next(
        (i for i, x in enumerate(reversed(ball_list)) if x is not None), None
    )
    valid_length = (
        len(ball_list) - last_non_none_index
        if last_non_none_index is not None
        else 0
    )

    if log is not None:
        #log.info("有效长度: %s", valid_length)
        pass

    if valid_length == 0:
        if log is not None:
            log.info("未找到有效操作")
        return 0

    if style == "hypercompute":
        return _hypercompute_target(ball_list, log=log)

    is_any = target_ball == "any"

    if result := _check_triple_direct(
        ball_list, valid_length, is_any, target_ball, log=log
    ):
        return result

    if result := _check_combo_opportunity(
        ball_list, valid_length, is_any, target_ball, log=log
    ):
        return result

    if is_any or style == "balanced":
        if result := _check_any_triple(ball_list, log=log):
            return result

    return _select_non_empty(ball_list)


def _hypercompute_target(
    ball_list: list[BallColor],
    *,
    log: logging.Logger | None,
) -> int:
    """超算模式：点击最长相邻同色段的起点（1-based 槽位）。"""
    best_start = -1
    best_len = 0
    run_start = 0
    while run_start < len(ball_list):
        color = ball_list[run_start]
        if color is None:
            run_start += 1
            continue
        run_len = 1
        while (
            run_start + run_len < len(ball_list)
            and ball_list[run_start + run_len] == color
        ):
            run_len += 1
        if run_len > best_len:
            best_start, best_len = run_start, run_len
        run_start += run_len
    if best_start < 0:
        return _select_non_empty(ball_list)
    if log is not None:
        log.info("超算模式：最长同色段 %d 颗，点槽 %d", best_len, best_start + 1)
    return best_start + 1


def _check_triple_direct(
    ball_list: list[BallColor],
    valid_length: int,
    is_any: bool,
    target: str,
    *,
    log: logging.Logger | None,
) -> int:
    for i in range(valid_length - 2):
        if (
            is_any and ball_list[i] == ball_list[i + 1] == ball_list[i + 2]
        ) or (
            not is_any
            and ball_list[i] == target
            and ball_list[i + 1] == target
            and ball_list[i + 2] == target
        ):
            if log is not None:
                """log.info(
                    "第一优先级：%s三连消除",
                    "任意" if is_any else "目标",
                )"""
                pass
            return i + 1
    return 0


def _check_combo_opportunity(
    ball_list: list[BallColor],
    valid_length: int,
    is_any: bool,
    target: str,
    *,
    log: logging.Logger | None,
) -> int:
    candidate = 0
    for i in [
        idx for idx, x in enumerate(ball_list[:valid_length]) if x is not None
    ]:
        temp = ball_list[:i] + ball_list[i + 1 :]
        for j in range(min(len(temp) - 1, valid_length - 1)):
            if j <= len(temp) - 3:
                if (is_any and temp[j] == temp[j + 1] == temp[j + 2]) or (
                    not is_any and temp[j : j + 3] == [target] * 3
                ):
                    if log is not None:
                        """log.info(
                            "第二优先级：可形成%s三连",
                            "任意" if is_any else "目标",
                        )"""
                        pass
                    return -i

            if (is_any and temp[j] == temp[j + 1]) or (
                not is_any and temp[j] == target and temp[j + 1] == target
            ):
                if log is not None:
                    """log.info(
                        "第二优先级：可形成%s二连",
                        "任意" if is_any else "目标",
                    )"""
                    pass
                candidate = -i
    return candidate


def _check_any_triple(
    ball_list: list[BallColor],
    *,
    log: logging.Logger | None,
) -> int:
    for i in range(len(ball_list)):
        if ball_list[i] is None:
            continue
        temp = ball_list[:i] + ball_list[i + 1 :]
        for j in range(len(temp) - 2):
            if temp[j] is not None and temp[j] == temp[j + 1] == temp[j + 2]:
                if log is not None:
                    log.info("第三优先级：任意三连消除")
                return -i
    return 0


def _select_non_empty(ball_list: list[BallColor]) -> int:
    return -2 if ball_list[0] is None else -1
