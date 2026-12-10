"""P5 采集层：把玩家 box 扫成按元素分组的缓存（``box_cache.json``）。

扫描规则（2026-12-02 与需求方确认）：

- **只扫一遍**，不切元素 tab：按列表从上到下遇到角色，就在它所属元素里 +1；
  （第 1 张物理 → 物理1，第 2 张火 → 火1，第 3 张物理 → 物理2 ……）
- 不读战力（主界面成员列表已经没有战力了）；
- 仅在 ``read_cage`` 时读囚笼次数（3/2/1 三点）；
- 没有模板的角色**不计数**，所以记下来的 id 永远 ≤ 真实行号 —— 选人时按 id 跳
  只会跳近、不会跳远，跳完往后扫即可；
- 遇到"未解锁 / 未拥有"或翻到 ``max_pages`` 就停。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

from action.basics.selection.cage_bar import measure_cage
from action.basics.selection.cache import DEFAULT_CAGE, BoxCache
from action.basics.selection.page_cards import (
    PageCard,
    probe_roles,
    resolve_cards,
    xywh,
)
from action.basics.selection.power import read_power
from action.basics.selection.types import Card, element_of

ROLE_NODE = "识别角色"
END_UNLOCKED_NODE = "检查到未解锁角色"
END_NOT_OWNED_NODE = "检查人物是否拥有"

ELEMENT_KEYS = ("physical", "fire", "ice", "lightning", "dark", "nihil")

SWIPE_ACTION = "滑动_选人"
SWIPE_BACK_ACTION = "反向滑动_选人"
SWIPE_BEGIN = (150, 580)
SWIPE_END = (150, 120)
SWIPE_DURATION = 500
SWIPE_SETTLE = 0.8


@dataclass(frozen=True)
class ScanRequest:
    """一次扫描的入参。"""

    read_cage: bool = False
    max_pages: int = 20
    cache_prefix: str = ""
    matrix: bool = False
    """肉鸽 3（矩阵循生）的卡面不同，要用 ``矩阵_`` 前缀的模板。"""
    rogue4: bool = False
    """肉鸽 4（寒境曙光）的卡面也另有一版渲染，要用 ``肉鸽4_`` 前缀的模板。"""
    read_power: bool = False
    """同时读战力：选人列表按战力降序，缓存下来给"目标在上还是在下"做判据（#186）。"""
    restore_top: bool = True
    """扫完把列表滑回顶部：后面紧跟着的选人要从顶开始找。"""


@dataclass
class ScanResult:
    """扫描结果：缓存 + 统计（用于日志和验收）。"""

    cache: BoxCache = field(default_factory=BoxCache)
    pages: int = 0
    cards: int = 0

    @property
    def ok(self) -> bool:
        return self.cards > 0



class RoleScanner:
    """界面扫描器：一页一页读，返回按元素分组的缓存。"""

    def __init__(
        self,
        context: Any,
        role_actions: Mapping[str, Mapping[str, Any]],
        logger: logging.Logger | None = None,
    ) -> None:
        self.context = context
        self.roles = role_actions
        self.logger = logger or logging.getLogger(__name__)

    def scan(self, request: ScanRequest) -> ScanResult:
        cache = BoxCache(cache_prefix=request.cache_prefix)
        seen: set[tuple[str, bool]] = set()
        pending: dict[str, Mapping[str, Any]] = dict(self.roles)
        pages = 0
        swipes = 0
        no_new_pages = 0

        for page in range(max(1, request.max_pages)):
            if self._stopping():
                self.logger.info("ScanRoles: 收到停止信号，已扫 %d 页", pages)
                break
            started = time.time()
            image = self._screencap()
            cards = self._read_page(image, pending, request.matrix, request.rogue4)
            pages += 1
            new_hits: list[PageCard] = []
            for card in cards:
                # 同页同一张卡被多个模板/抖动命中时只记一条，并把统计口径对齐缓存条数
                if (card.role, card.trial) in seen:
                    continue
                if any(
                    (other.role, other.trial) == (card.role, card.trial)
                    for other in new_hits
                ):
                    continue
                new_hits.append(card)
            for card in new_hits:
                seen.add((card.role, card.trial))
                # 见过这个角色就不必再匹配它的模板了
                pending.pop(card.role, None)
                element = element_of(self.roles.get(card.role) or {})
                if not element:
                    self.logger.debug("ScanRoles: %s 没有元素信息，跳过", card.name)
                    continue
                cage = (
                    self._read_cage(image, card.box)
                    if request.read_cage
                    else DEFAULT_CAGE
                )
                power = (
                    read_power(self.context, image, card.box)
                    if request.read_power
                    else None
                )
                cache.elements.setdefault(element, []).append(
                    Card(name=card.name, cage=cage, power=power)
                )
            self.logger.info(
                "ScanRoles: 第 %d 页，认出 %d 张，新增 %d 张，待匹配模板 %d 个，耗时 %.1fs",
                pages,
                len(cards),
                len(new_hits),
                len(pending),
                time.time() - started,
            )
            if self._at_end(image):
                self.logger.info("ScanRoles: 第 %d 页出现未解锁/未拥有，到底", pages)
                break
            if not pending:
                self.logger.info("ScanRoles: 所有角色模板都匹配到了，结束")
                break
            # 到底以后继续滑，画面还是那几张卡：连着两页都没有新角色才收手。
            # 留一页余量，避免"这一页恰好全是没模板的角色"把后面的漏掉。
            if new_hits:
                no_new_pages = 0
            else:
                no_new_pages += 1
                if no_new_pages >= 2:
                    self.logger.info(
                        "ScanRoles: 连续 %d 页没有新角色，判定到底", no_new_pages
                    )
                    break
            if page == max(1, request.max_pages) - 1:
                self.logger.info("ScanRoles: 到达页数上限 %d", request.max_pages)
                break
            self._swipe()
            swipes += 1

        if request.restore_top and swipes:
            for _ in range(swipes):
                self._swipe_back()

        result = ScanResult(cache=cache, pages=pages, cards=len(seen))
        self.logger.info(
            "ScanRoles: 扫了 %d 页，认出 %d 张卡，元素分布 %s",
            pages,
            result.cards,
            {el: len(cards) for el, cards in cache.elements.items()},
        )
        return result

    # -- 读屏 ---------------------------------------------------------

    def _read_page(
        self,
        image: Any,
        roles: Mapping[str, Mapping[str, Any]],
        matrix: bool = False,
        rogue4: bool = False,
    ) -> list[PageCard]:
        """认出当前页的卡，按屏幕从上到下排序。

        ``roles`` 只传**还没见过**的角色模板：见一个就把它从待匹配集合里拿掉，
        后面几页就不用再跑它的模板了（39 个模板 × 13 页 → 大约减半）。
        代价是同一角色的另一张副本（本体 / 试用）如果出现在后面的页会漏掉——见过的
        角色就把模板摘了，可以接受。

        同一页里本体和试用同时出现时两张都要记：试用卡分数常常掉到节点阈值以下
        （只在框架 0.5 收集线以上的 ``all_results`` 里），``page_cards.resolve_cards``
        会按试用角标把它认回来——丢的正是其中一张的时候，靠这个补。
        """
        probes = probe_roles(self.context, roles, image, matrix=matrix, rogue4=rogue4)
        return resolve_cards(self.context, probes, image, logger=self.logger)

    def _read_cage(self, image: Any, box: Any) -> int:
        """量卡片下方的次数条；读不到/不可用都回落到默认满次数。"""
        reading = measure_cage(image, xywh(box))
        if not reading.known or reading.unavailable:
            self.logger.debug(
                "ScanRoles: 次数条读不到或不可用（known=%s unavailable=%s），按默认 %d 处理",
                reading.known,
                reading.unavailable,
                DEFAULT_CAGE,
            )
            return DEFAULT_CAGE
        return int(reading.count or 0)

    def _at_end(self, image: Any) -> bool:
        for node in (END_UNLOCKED_NODE, END_NOT_OWNED_NODE):
            reco = self.context.run_recognition(entry=node, image=image)
            if reco and reco.hit:
                return True
        return False

    # -- 动作 ---------------------------------------------------------

    def _swipe(self) -> None:
        # 用 pipeline 节点：带 end_hold 的滑动不会因惯性甩过头
        if self.context.run_action(SWIPE_ACTION):
            time.sleep(SWIPE_SETTLE)
            return
        self.logger.warning("ScanRoles: 滑动_选人 执行失败，退回裸滑动")
        self.context.tasker.controller.post_swipe(
            *SWIPE_BEGIN, *SWIPE_END, SWIPE_DURATION
        ).wait()
        time.sleep(SWIPE_SETTLE)

    def _swipe_back(self) -> None:
        """反向滑回，把列表还原到顶部。"""
        if self.context.run_action(SWIPE_BACK_ACTION):
            time.sleep(SWIPE_SETTLE)
            return
        self.context.tasker.controller.post_swipe(
            *SWIPE_END, *SWIPE_BEGIN, SWIPE_DURATION
        ).wait()
        time.sleep(SWIPE_SETTLE)

    def _screencap(self) -> Any:
        return self.context.tasker.controller.post_screencap().wait().get()

    def _stopping(self) -> bool:
        tasker = getattr(self.context, "tasker", None)
        return bool(getattr(tasker, "stopping", False))


