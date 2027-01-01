"""P2 决策层：候选 + 关卡条件 → 队伍计划（纯函数）。

调用方给三样东西：

- ``cache``：玩家 box 快照（按元素分组，只记身份 / 元素序号 / 囚笼次数）；
- ``condition``：关卡条件（元素、是否计囚笼次数、人数）；
- ``role_info``：角色表（默认 ``ROLE_ACTIONS``），提供类型 / 元素分 / 代数。

输出 ``TeamPlan``：R/Y/B 三个色位的**缓存角色名**。本体 / 试用按 ``[试用]`` 后缀区分，
下游 ``PickRole`` 靠这个后缀定位具体那张卡，所以这里保留原样、不归一化。

规则（需求 §6 / R16）：

1. 候选 = 缓存里的全部卡；角色表里没有的跳过；囚笼模式再过滤 ``cage == 0``；
2. 排序 = 元素分 → 代数 → 战力，全部降序；关卡没指定元素时元素分一律按 100；
3. 同一角色（``base_name`` 相同，本体 / 试用算一个）只留一条：**本体优先**，
   本体不在缓存里才用试用（规避排序键把试用排到前面、派一张试用卡上场）；
4. R = 最好的进攻型；没有进攻型时 R 是万能位，取装甲 / 辅助里最好的；
5. Y = 剩下里最好的装甲型，B = 剩下里最好的辅助型；缺类型留空，绝不跨类型补位；
6. 人数按 ``condition.size`` 截断：超出时先丢 B，再丢 Y（R1：R 必须留）。

纯函数：无 IO、不碰 Context、不读文件。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from action.basics.selection.cache import BoxCache
from action.basics.selection.types import Card, LevelCondition, TeamPlan, base_name
from action.combat.config.LoadSetting import ROLE_ACTIONS

logger = logging.getLogger(__name__)

ATTACKER = "attacker"
TANK = "tank"
SUPPORT = "support"

FULL_ELEMENT_SCORE = 100
DEFAULT_GENERATION = 0
TRUNCATE_ORDER = ("B", "Y")


@dataclass(frozen=True, eq=False)
class _Candidate:
    """排过序的一个候选：缓存里的卡 + 角色表里读到的类型 / 元素分 / 代数。

    ``eq=False``：候选之间按对象身份比较，避免两张内容相同的 ``Card`` 在出池时误伤。
    """

    card: Card
    role_type: str
    element_score: int
    generation: int

    @property
    def sort_key(self) -> tuple[int, int, int]:
        """元素分 → 代数 → 战力；越大越优先。

        列表按战力降序，同元素同代数时战力高的本来就排在更前面，用战力当 tie-break
        比记一个"列表序号"准（序号会随最近获得/升级而漂移）。战力读不到按 0 算。
        """
        return (self.element_score, self.generation, self.card.power or 0)


def plan_team(
    cache: BoxCache,
    condition: LevelCondition,
    role_info: Mapping[str, Mapping] | None = None,
) -> TeamPlan:
    """按关卡条件从 box 缓存里算出一套队伍计划。

    ``role_info`` 为 ``None`` 时用角色表 ``ROLE_ACTIONS``。返回的计划可能只有 R 位
    （够不够打由调用方看 ``TeamPlan.is_valid()`` / ``count``），缓存没货时返回空计划。
    """
    info = ROLE_ACTIONS if role_info is None else role_info
    candidates = _ranked_candidates(cache, condition, info)

    picked: dict[str, _Candidate | None] = {"R": None, "Y": None, "B": None}

    best = _take_best(candidates, ATTACKER)
    if best is None:
        # R 是万能位：没有进攻型时，装甲 / 辅助里最好的顶上
        best = _take_best(candidates, TANK, SUPPORT)
    picked["R"] = best

    picked["Y"] = _take_best(candidates, TANK)
    picked["B"] = _take_best(candidates, SUPPORT)

    _truncate(picked, condition.size)

    plan = TeamPlan(
        R=_name_of(picked["R"]),
        Y=_name_of(picked["Y"]),
        B=_name_of(picked["B"]),
    )
    if plan.is_valid():
        logger.info(
            "队伍：%s",
            " / ".join(n for n in (plan.R, plan.Y, plan.B) if n),
            extra={"user_visible": True},
        )
    else:
        logger.warning("PlanTeam: 没有可用的 R 位，计划无效")
    return plan


def ranked_cards(
    cache: BoxCache,
    condition: LevelCondition,
    role_info: Mapping[str, Mapping] | None = None,
) -> list[_Candidate]:
    """对外暴露的候选池（已过滤 / 排序 / 同角色去重）。

    ``PlanTeam`` 和「耐力不足换人」（``NextCandidate``）共用同一套排序，避免两处
    对"下一个该选谁"给出不同答案。
    """
    info = ROLE_ACTIONS if role_info is None else role_info
    return _ranked_candidates(cache, condition, info)


def next_for_slot(
    cache: BoxCache,
    condition: LevelCondition,
    slot: str,
    excluded: Iterable[str],
    role_info: Mapping[str, Mapping] | None = None,
) -> str:
    """某色位的"下一个候选"（跳过 ``excluded`` 里的角色名）。

    类型规则跟 ``plan_team`` 保持一致：R 先进攻、没有就装甲/辅助里最优；Y 只要装甲；
    B 只要辅助。找不到返回空串。
    """
    ranked = ranked_cards(cache, condition, role_info)
    excluded_bases = {base_name(name) for name in excluded if base_name(name)}
    pool = [cand for cand in ranked if cand.card.base_name not in excluded_bases]

    if slot == "R":
        for cand in pool:
            if cand.role_type == ATTACKER:
                return cand.card.name
        for cand in pool:
            if cand.role_type in (TANK, SUPPORT):
                return cand.card.name
        return ""

    wanted = TANK if slot == "Y" else SUPPORT
    for cand in pool:
        if cand.role_type == wanted:
            return cand.card.name
    return ""


def _ranked_candidates(
    cache: BoxCache,
    condition: LevelCondition,
    role_info: Mapping[str, Mapping],
) -> list[_Candidate]:
    """过滤 + 排序 + 同角色去重，返回优先级从高到低的候选池。"""
    candidates: list[_Candidate] = []
    for card in cache.all_cards():
        info = role_info.get(card.base_name)
        if not isinstance(info, Mapping):
            logger.debug("PlanTeam: 角色 %s 不在角色表里，跳过", card.name)
            continue
        if condition.need_cage and card.cage <= 0:
            logger.debug(
                "PlanTeam: 角色 %s 囚笼次数已用完（cage=%d），跳过",
                card.name,
                card.cage,
            )
            continue

        metadata = info.get("metadata")
        if not isinstance(metadata, Mapping):
            metadata = {}
        element_score = (
            _as_int(metadata.get(condition.element, 0))
            if condition.element
            else FULL_ELEMENT_SCORE
        )
        candidates.append(
            _Candidate(
                card=card,
                role_type=_normalize_type(info.get("type")),
                element_score=element_score,
                generation=_as_int(
                    metadata.get("generation", DEFAULT_GENERATION), DEFAULT_GENERATION
                ),
            )
        )

    candidates.sort(key=lambda cand: cand.sort_key, reverse=True)
    ranked = _dedupe_roles(candidates)
    logger.debug(
        "PlanTeam: 候选 %d 张卡 → %d 个角色，条件 element=%r need_cage=%s size=%d",
        len(candidates),
        len(ranked),
        condition.element,
        condition.need_cage,
        condition.size,
    )
    return ranked


def _dedupe_roles(candidates: list[_Candidate]) -> list[_Candidate]:
    """同一角色（本体 / 试用算一个）只留一条，本体优先。

    排序键里的 ``id`` 可能让试用排在本体前面，但派一张试用卡上场不是用户想要的，
    所以同角色出现两条时用本体那条顶掉试用那条（换掉排序位置上的条目，名次不变）；
    本体不在缓存里时，试用才轮得到。
    """
    index_of: dict[str, int] = {}
    ranked: list[_Candidate] = []
    for cand in candidates:
        key = cand.card.base_name
        index = index_of.get(key)
        if index is None:
            index_of[key] = len(ranked)
            ranked.append(cand)
            continue
        kept = ranked[index]
        if kept.card.is_trial and not cand.card.is_trial:
            logger.debug(
                "PlanTeam: 角色 %s 保留本体 %s，丢弃试用条目 %s",
                key,
                cand.card.name,
                kept.card.name,
            )
            ranked[index] = cand
        else:
            logger.debug(
                "PlanTeam: 角色 %s 已有条目 %s，跳过 %s",
                key,
                kept.card.name,
                cand.card.name,
            )
    return ranked


def _take_best(candidates: list[_Candidate], *role_types: str) -> _Candidate | None:
    """从排好序的池子里取出第一个类型命中的候选（取走，不会再占第二个位）。"""
    for index, cand in enumerate(candidates):
        if cand.role_type in role_types:
            return candidates.pop(index)
    return None


def _truncate(picked: dict[str, _Candidate | None], size: int) -> None:
    """人数超出上限时先丢 B，再丢 Y；R 永远保留（R1）。"""
    for color in TRUNCATE_ORDER:
        if _filled(picked) <= size:
            break
        cand = picked[color]
        if cand is not None:
            logger.info(
                "PlanTeam: 人数上限 %d，丢弃 %s 位 %s", size, color, cand.card.name
            )
            picked[color] = None


def _filled(picked: dict[str, _Candidate | None]) -> int:
    return sum(1 for cand in picked.values() if cand is not None)


def _name_of(cand: _Candidate | None) -> str:
    """缓存里的准确名字（可能带 ``[试用]``）；空位返回空串。"""
    return cand.card.name if cand is not None else ""


def _normalize_type(value: Any) -> str:
    """类型统一成小写，兼容角色表里的 ``Attacker`` / ``Tank`` / ``Support``。"""
    return str(value or "").strip().lower()


def _as_int(value: Any, default: int = 0) -> int:
    """容忍脏数据：元素分 / 代数不是数字时按 ``default`` 计。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
