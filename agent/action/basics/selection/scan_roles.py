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
from action.basics.selection.power import read_power
from action.basics.selection.types import (
    Card,
    base_name,
    element_of,
    templates_for,
)

ROLE_NODE = "识别角色"
TRIAL_NODE = "识别试用角色"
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
            hits = self._read_page(image, pending, request.matrix)
            pages += 1
            new_hits = [
                item for item in hits if (base_name(item[0]), item[1]) not in seen
            ]
            for role_name, trial, box in new_hits:
                seen.add((base_name(role_name), trial))
                # 见过这个角色就不必再匹配它的模板了
                pending.pop(base_name(role_name), None)
                role = self.roles.get(base_name(role_name)) or {}
                element = element_of(role)
                if not element:
                    self.logger.debug("ScanRoles: %s 没有元素信息，跳过", role_name)
                    continue
                display = f"{role_name}[试用]" if trial else role_name
                cage = (
                    self._read_cage(image, box) if request.read_cage else DEFAULT_CAGE
                )
                power = read_power(self.context, image, box) if request.read_power else None
                cache.elements.setdefault(element, []).append(
                    Card(name=display, cage=cage, power=power)
                )
            self.logger.info(
                "ScanRoles: 第 %d 页，认出 %d 张，新增 %d 张，待匹配模板 %d 个，耗时 %.1fs",
                pages,
                len(hits),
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
    ) -> list[tuple[str, bool, Any]]:
        """认出当前页的角色卡，按屏幕从上到下排序。

        ``roles`` 只传**还没见过**的角色模板：见一个就把它从待匹配集合里拿掉，
        后面几页就不用再跑它的模板了（39 个模板 × 13 页 → 大约减半）。
        代价是同一角色的「试用」副本如果出现在后面的页会漏掉——记账只用本体，
        可以接受。
        """
        found: dict[tuple[str, bool], tuple[int, int, Any]] = {}
        for role_name, role in roles.items():
            reco = self.context.run_recognition(
                entry=ROLE_NODE,
                image=image,
                pipeline_override={
                    ROLE_NODE: {
                        "recognition": {"param": {"template": templates_for(role, matrix)}}
                    }
                },
            )
            for box in self._hits(reco):
                x, y, w, h = _xywh(box)
                trial = self._has_trial_badge(image, box)
                key = (role_name, trial)
                # 同一页多次命中（模板抖动）只留最靠上的一条
                if key not in found or y < found[key][0]:
                    found[key] = (y, x, box)
        ordered = sorted(found.items(), key=lambda item: (item[1][0], item[1][1]))
        return [(name, trial, box) for (name, trial), (_, _, box) in ordered]

    def _read_cage(self, image: Any, box: Any) -> int:
        """量卡片下方的次数条；读不到/不可用都回落到默认满次数。"""
        reading = measure_cage(image, _xywh(box))
        if not reading.known or reading.unavailable:
            self.logger.debug(
                "ScanRoles: 次数条读不到或不可用（known=%s unavailable=%s），按默认 %d 处理",
                reading.known,
                reading.unavailable,
                DEFAULT_CAGE,
            )
            return DEFAULT_CAGE
        return int(reading.count or 0)

    def _has_trial_badge(self, image: Any, box: Any) -> bool:
        reco = self.context.run_recognition(
            entry=TRIAL_NODE,
            image=image,
            pipeline_override={TRIAL_NODE: {"recognition": {"param": {"roi": _xywh(box)}}}},
        )
        return bool(reco and reco.hit)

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

    @staticmethod
    def _hits(reco: Any) -> list[Any]:
        """只认真的命中；``filtered_results`` 优先（过阈值的才算命中）。

        不能拿 ``all_results`` 当命中清单：它的门槛是框架写死的 0.5，与节点
        ``threshold`` 无关，而且每个模板若一个位置都不过 0.5，框架还会把「最接近」
        的那一项塞进去——一旦某模板在页面任何一处过阈值，它在别的卡上 0.5~阈值 的
        候选也会被当成卡（口径同 ``pick_role.RolePicker._raw_results``）。
        """
        if not reco or not getattr(reco, "hit", False):
            return []
        for attr in ("filtered_results", "all_results"):
            values = getattr(reco, attr, None)
            if values:
                return [item.box for item in values if getattr(item, "box", None) is not None]
        best = getattr(reco, "best_result", None)
        box = getattr(best, "box", None)
        return [box] if box is not None else []


def _xywh(box: Any) -> tuple[int, int, int, int]:
    if hasattr(box, "x"):
        return (int(box.x), int(box.y), int(box.w), int(box.h))
    values = tuple(int(v) for v in box)[:4]
    if len(values) != 4:
        raise ValueError(f"无法解析 box: {box}")
    return values  # type: ignore[return-value]
