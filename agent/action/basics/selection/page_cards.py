"""一页卡面：把识别结果拆成"一张一张卡"，含被试用角标压到阈值以下的试用卡。

为什么要单独一层：Maa 模板匹配的**收集线是框架写死的 0.5**，与节点 ``threshold`` 无关
（``TemplateMatcher.cpp``：先收 0.5 以上的候选，再按阈值筛进 ``filtered_results``，
``index`` 只决定 ``best_result``）。同一角色的试用卡是同一张立绘压了角标，实测分数会
掉进 0.5~0.7 这一档——只认 ``filtered_results`` 就会"本体和试用在同一页时丢掉其中
一个"（``pick_role._page_cards`` 的旧注释记着这条限制）。

补法是按**试用角标**把半档候选认回来（``识别试用角色`` 是 ColorMatch，ROI 就是这张卡）。
三条判据防张冠李戴：

- 跨角色 0.5~0.7 的"串味"是常态（实测誓焰在超刻的卡上 0.592），所以归属**按框聚合、
  取分数最高的角色**，不看遍历顺序；
- 格子压在**已经认出来的卡**上就不要——那是同一张卡的另一个框，或者根本是别人的卡；
- ``require_pair`` 时只补"本页已经认出本体"的角色：配对才是丢卡的真实场景，也顺手挡住
  "把陌生角色的试用卡记到本页某个角色名下"。

成本：每张已认出的卡要做一次角标识别（与改动前同量级），补试用那一步再受页级预算
``MAX_PAGE_TRIAL_PROBES`` 约束。残余限制：一页里"不与已认卡重叠"的低分噪声格子多到吃满
预算时，真试用卡可能探不到；坑位不够时先保分数高的。

调用方：``RolePicker._page_cards``（按权重/战力/精通挑卡）、``RolePicker._pick_by_name``
（按名字找卡，单角色、不走配对判据）、``RoleScanner._read_page``（扫缓存）。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from action.basics.selection.types import TRIAL_SUFFIX, templates_for

ROLE_NODE = "识别角色"
TRIAL_NODE = "识别试用角色"

# 框架收集线：0.5~节点阈值之间的候选只在 all_results 里，但可能是真卡。
SECOND_CARD_THRESHOLD = 0.5
# 同一张卡被不同模板命中时，两个框只差几像素。
SAME_CARD_TOL = 20
# 候选压在已认出的卡上超过这个比例就不再当卡（真卡之间互不重叠）。
CARD_OVERLAP = 0.1
# 补试用那一步一页最多做几次角标识别（已认出的卡各一次另计）。
MAX_PAGE_TRIAL_PROBES = 12

Box = tuple[int, int, int, int]


def xywh(box: Any) -> Box:
    """把 Rect / 元组 / 列表统一成 (x, y, w, h)。"""
    if hasattr(box, "x"):
        return (int(box.x), int(box.y), int(box.w), int(box.h))
    values = tuple(int(value) for value in box)[:4]
    if len(values) != 4:
        raise ValueError(f"无法解析 box: {box!r}")
    return values  # type: ignore[return-value]


@dataclass(frozen=True)
class RawHit:
    """一次识别里的一处命中：分数 + 框。"""

    score: float
    box: Box


@dataclass(frozen=True)
class PageCard:
    """一页里的一张卡：角色表 key + 框 + 是不是试用卡。"""

    role: str
    box: Box
    score: float = 0.0
    trial: bool = False

    @property
    def name(self) -> str:
        return f"{self.role}{TRIAL_SUFFIX}" if self.trial else self.role


@dataclass(frozen=True)
class RoleProbe:
    """一个角色在这一页的识别结果，按分数门槛分成两档。"""

    role: str
    hits: tuple[RawHit, ...] = ()
    """过节点阈值（``filtered_results``）的命中。"""
    loose: tuple[RawHit, ...] = ()
    """过了收集线、没过阈值（只在 ``all_results`` 里）的候选，按分数降序。"""


@dataclass
class _Cell:
    """全页候选按框聚合出来的一个格子；归属者是这个框上分最高的角色。"""

    box: Box
    score: float
    role: str


# -- 几何判据 ---------------------------------------------------------


def same_card(left: Box, right: Box, tol: int = SAME_CARD_TOL) -> bool:
    """两个框是不是**同一张卡**（同一个模板命中同一处，框只会差几像素）。"""
    return abs(left[0] - right[0]) <= tol and abs(left[1] - right[1]) <= tol


def overlap_ratio(box: Box, other: Box) -> float:
    """``box`` 有多大比例压在 ``other`` 上。"""
    x, y, w, h = box
    area = w * h
    if area <= 0:
        return 0.0
    ix = max(0, min(x + w, other[0] + other[2]) - max(x, other[0]))
    iy = max(0, min(y + h, other[1] + other[3]) - max(y, other[1]))
    return (ix * iy) / area


# -- 识别：一页 → 一张张卡 ---------------------------------------------


def trial_badge(context: Any, image: Any, box: Any) -> bool:
    """这张卡的左上角有没有试用角标（``识别试用角色`` 是 ColorMatch，ROI 就是这张卡）。"""
    reco = context.run_recognition(
        entry=TRIAL_NODE,
        image=image,
        pipeline_override={TRIAL_NODE: {"recognition": {"param": {"roi": xywh(box)}}}},
    )
    return bool(reco and reco.hit)


def probe_roles(
    context: Any,
    roles: Mapping[str, Mapping[str, Any]],
    image: Any,
    *,
    matrix: bool = False,
    rogue4: bool = False,
) -> list[RoleProbe]:
    """每个角色跑一次卡面模板，拿回"过阈值的命中"和"没过阈值的候选"。

    没有模板的角色（普通/矩阵）直接跳过——认不出来的角色写进结果只会张冠李戴。
    """
    probes: list[RoleProbe] = []
    for role_key, role in roles.items():
        templates = templates_for(role, matrix, rogue4)
        if not templates:
            continue
        reco = context.run_recognition(
            entry=ROLE_NODE,
            image=image,
            pipeline_override={
                ROLE_NODE: {"recognition": {"param": {"template": templates}}}
            },
        )
        hits = _merge(_hit_items(reco))
        probes.append(RoleProbe(role_key, hits, _loose_items(reco)))
    return probes


def resolve_cards(
    context: Any,
    probes: Iterable[RoleProbe],
    image: Any,
    *,
    logger: logging.Logger | None = None,
    recover_trial: bool = True,
    require_pair: bool = True,
    page_budget: int = MAX_PAGE_TRIAL_PROBES,
) -> list[PageCard]:
    """把各角色的识别结果合成"这一页有哪些卡"，按屏幕位置排序。

    - 同位置被多个模板命中时留分数最高的那个（阈值放宽后实测：超刻 0.88 与明晰梦 0.60
      会落在同一张卡上，别让误配决定选谁）；
    - ``recover_trial`` 时补"分数没过阈值、但带着试用角标"的卡；``require_pair`` 只补本页
      已经认出本体的角色（按名字单找一个角色时传 False）。格子归属给"本页没认出本体"的角色
      时整格丢掉：那个角色的试用卡本来也拿不到，换成"记到别的角色名下"只会更糟。

    点下去**读不到详情面板**的界面（矩阵）不要开 ``recover_trial``：身份核对不了，
    宁可少认一张卡，也不能把别人的卡当成本角色。
    """
    log = logger or logging.getLogger(__name__)
    probes = list(probes)
    cards: list[PageCard] = []
    for probe in probes:
        for hit in probe.hits:
            trial = trial_badge(context, image, hit.box)
            card = PageCard(probe.role, hit.box, hit.score, trial)
            for index, kept in enumerate(cards):
                if same_card(kept.box, card.box):
                    if card.score > kept.score:
                        cards[index] = card
                    break
            else:
                cards.append(card)

    if recover_trial and page_budget > 0:
        # _recover_trials 会把补出来的卡挂进 cards（后面的格子要按它判重叠）
        _recover_trials(context, probes, cards, image, log, page_budget, require_pair)

    return sorted(cards, key=lambda card: (card.box[1], card.box[0]))


def _recover_trials(
    context: Any,
    probes: list[RoleProbe],
    cards: list[PageCard],
    image: Any,
    log: logging.Logger,
    budget: int,
    require_pair: bool,
) -> None:
    """把掉到阈值以下的试用卡认回来，直接挂进 cards。"""
    bodies = {probe.role for probe in probes if probe.hits}
    cells: list[_Cell] = []
    for probe in probes:
        for hit in probe.loose:
            for cell in cells:
                if same_card(cell.box, hit.box):
                    # 一个框只留分最高的归属者：跨角色串味时分数说话，顺序不算数
                    if hit.score > cell.score:
                        cell.score, cell.role = hit.score, probe.role
                    break
            else:
                cells.append(_Cell(hit.box, hit.score, probe.role))

    spent = 0
    for cell in sorted(cells, key=lambda item: item.score, reverse=True):
        if spent >= budget:
            break
        if any(overlap_ratio(cell.box, card.box) >= CARD_OVERLAP for card in cards):
            # 压在已认出的卡上：同一张卡的另一个框，或者别的角色的卡。
            continue
        if require_pair and cell.role not in bodies:
            continue
        if any(card.role == cell.role and card.trial for card in cards):
            continue
        spent += 1
        if not trial_badge(context, image, cell.box):
            continue
        log.info(
            "选人: %s 的试用卡分数 %.3f 没过阈值，按试用角标认回（box=%s）",
            cell.role,
            cell.score,
            cell.box,
        )
        cards.append(PageCard(cell.role, cell.box, cell.score, trial=True))


# -- 识别结果解析 -----------------------------------------------------


def _hit_items(reco: Any) -> list[RawHit]:
    """过了节点阈值的命中；``filtered_results`` 优先（``all_results`` 的门槛是 0.5）。"""
    if not reco or not getattr(reco, "hit", False):
        return []
    return _raw_hits(_items(reco, ("filtered_results", "all_results", "best_result")))


def _loose_items(reco: Any) -> tuple[RawHit, ...]:
    """过了收集线、没过阈值的候选，按分数降序（``hit=False`` 时也要收）。"""
    if not reco:
        return ()
    loose = [
        hit
        for hit in _raw_hits(_items(reco, ("all_results",)))
        if hit.score >= SECOND_CARD_THRESHOLD
    ]
    loose.sort(key=lambda hit: hit.score, reverse=True)
    return _merge(loose)


def _items(reco: Any, attrs: Iterable[str]) -> list[Any]:
    """按优先级取识别结果项：先到先得，取到空列表就当没这个属性。"""
    for attr in attrs:
        values = getattr(reco, attr, None)
        if isinstance(values, (list, tuple)):
            if values:
                return list(values)
        elif values is not None:
            return [values]
    return []


def _raw_hits(items: Iterable[Any]) -> list[RawHit]:
    hits: list[RawHit] = []
    for item in items:
        box = getattr(item, "box", None)
        if box is None:
            continue
        hits.append(RawHit(float(getattr(item, "score", 0.0) or 0.0), xywh(box)))
    return hits


def _merge(hits: Iterable[RawHit]) -> tuple[RawHit, ...]:
    """同一张卡被多个模板命中时只留分数最高的那条。"""
    merged: list[RawHit] = []
    for hit in hits:
        for index, kept in enumerate(merged):
            if same_card(kept.box, hit.box):
                if hit.score > kept.score:
                    merged[index] = hit
                break
        else:
            merged.append(hit)
    return tuple(merged)
