"""P3 界面层：在选人网格里把一张卡变成"选中态"。

只做三件事：切元素 tab、翻页找卡、点卡并确认选中。
不做编入、不做开位、不记账、不写 roster——那些是低代码和 WriteTeamSlot 的事。

三种目标（``PickRequest.target``）：
- 一个角色名：翻页直到找到它（本体/试用按 ``[试用]`` 后缀区分）
- ``@max_power``：只看当前一页，认出所有角色，点战力最高的
- ``@mastery_unfinished``：翻页直到遇到第一个精通等级 ≠12 的
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, replace
from typing import Any, Mapping

from action.basics.selection.cage_bar import measure_cage
from action.basics.selection.types import (
    ELEMENTS,
    base_name,
    element_of,
    templates_for,
)

ROLE_NODE = "识别角色"
TRIAL_NODE = "识别试用角色"
POWER_NODE = "识别战斗参数"
POWER_VALUE_NODE = "识别战力"
POWER_PATTERN = "^[1-9]\\d{2,5}$"
MASTERY_LABEL_NODE = "识别精通标签"
MASTERY_NODE = "识别精通数字"
DETAIL_NODE = "识别详情面板"
END_NODE = "检查到未解锁角色"

ELEMENT_TABS = {
    "physical": "打开物理属性",
    "fire": "打开火属性",
    "ice": "打开冰属性",
    "lightning": "打开雷属性",
    "dark": "打开暗属性",
    "nihil": "打开空属性",
}

MAX_POWER = "@max_power"
MASTERY_UNFINISHED = "@mastery_unfinished"

FALLBACK_PAGES = 3
SWIPE_ACTION = "滑动_选人"
SWIPE_BACK_ACTION = "反向滑动_选人"
SWIPE_BEGIN = (150, 580)
SWIPE_END = (150, 120)
SWIPE_DURATION = 500
SWIPE_SETTLE = 0.8
TAB_SETTLE = 0.8
CLICK_SETTLE = 0.35
CONFIRM_RETRY_DELAY = 0.8
# 按名字找卡失败时回顶重搜的轮数（含第一轮）；@max_power 只看一页，不重试
MAX_ROUNDS = 2
# 判"这一页就是长这样"之前，等画面稳定：连续两帧相同才算（切 tab / 翻页可能卡顿）
PAGE_SETTLE_TRIES = 3
PAGE_SETTLE_INTERVAL = 0.35
IMAGE_DIFF_EPS = 2.0  # 平均像素差小于这个值就当成同一帧


@dataclass(frozen=True)
class PickRequest:
    """一次选人的入参。"""

    target: str
    element: str = ""
    allow_trial: bool = True
    max_pages: int = 16
    matrix: bool = False
    """肉鸽 3（矩阵循生）的卡面不同，要用 ``矩阵_`` 前缀的模板。"""
    matrix_fallback: bool = False
    """翻完 max_pages 还没找到时，从"有矩阵模板的角色"里随机挑一个按名字找。"""
    cage: bool = False
    """囚笼模式：点卡前先读卡下方的次数条，次数为 0 / 不可用就不点。"""


@dataclass(frozen=True)
class PickResult:
    """一次选人的结果；``name`` 是实际点中的名字（可能带 [试用]）。

    ``observed`` 是本次顺带读到的次数（角色名 → 剩余次数），用于回写缓存：
    预检跳过的卡通常读到 0，正好把"缓存说过还有、实际已经用完"的漂移纠正回来。
    """

    ok: bool
    name: str = ""
    observed: dict[str, int] | None = None


def xywh(box: Any) -> tuple[int, int, int, int]:
    """把 Rect / 元组统一成 (x, y, w, h)。"""
    if hasattr(box, "x"):
        return (int(box.x), int(box.y), int(box.w), int(box.h))
    values = tuple(int(v) for v in box)[:4]
    if len(values) != 4:
        raise ValueError(f"无法解析 box: {box}")
    return values  # type: ignore[return-value]


class RolePicker:
    """界面驱动器：一个 ``pick()`` 调用 = 一次不可中断的网格内事务。"""

    def __init__(
        self,
        context: Any,
        role_actions: Mapping[str, Mapping[str, Any]],
        logger: logging.Logger | None = None,
    ) -> None:
        self.context = context
        self.roles = role_actions
        self.logger = logger or logging.getLogger(__name__)
        # 本次调用里顺带读到的次数（角色名 → 剩余次数），由 pick() 带回给 SelectRole
        self._observed: dict[str, int] = {}
        # 详情面板只显示短名（如「深谣」），用它反查角色表的全名
        self._short_index = {
            str(role.get("name") or "").strip(): key
            for key, role in role_actions.items()
            if str(role.get("name") or "").strip()
        }

    # -- 对外入口 -----------------------------------------------------

    def pick(self, request: PickRequest) -> PickResult:
        """一次选人；把本次读到的次数一并挂到结果上。"""
        self._observed = {}
        try:
            result = self._pick(request)
            observed = dict(self._observed)
        finally:
            self._observed = {}
        return replace(result, observed=observed) if observed else result

    def _pick(self, request: PickRequest) -> PickResult:
        if not request.target:
            self.logger.error("PickRole: target 为空")
            return PickResult(False)
        if request.target not in (MAX_POWER, MASTERY_UNFINISHED) and (
            base_name(request.target) not in self.roles
        ):
            self.logger.error("PickRole: 角色表里没有 %s，直接失败", request.target)
            return PickResult(False)
        if request.element:
            self._open_element_tab(request.element)

        # 按名字找卡失败时回顶再搜一轮：单帧空白（切 tab 卡顿/加载中）或某一页漏检
        # 都会让目标被"滑过去"，只向前滑是回不来的。
        rounds = 1 if request.target == MAX_POWER else MAX_ROUNDS
        for attempt in range(rounds):
            result, swipes = self._search_pages(request)
            if result is not None:
                return result
            if attempt + 1 >= rounds:
                break
            self.logger.warning(
                "PickRole: 第 %d 轮没找到 %s（翻了 %d 页），回顶再搜一轮",
                attempt + 1,
                request.target,
                swipes,
            )
            self._back_to_top(swipes)

        if request.target == MASTERY_UNFINISHED:
            self.logger.info(
                "PickRole: 翻完 %d 页没有精通未满的角色", request.max_pages
            )
            if request.matrix_fallback:
                return self._matrix_fallback(request)
        self.logger.info("PickRole: 未找到 %s", request.target)
        return PickResult(False)

    def _search_pages(
        self, request: PickRequest
    ) -> tuple[PickResult | None, int]:
        """从当前位置往下翻，返回 (找到的结果, 本次一共下滑了几页)。

        没找到时返回 ``None``，由 ``_pick`` 决定要不要回顶再来一轮。
        """
        last_signature: tuple | None = None
        empty_pages = 0
        swipes = 0
        for page in range(max(1, request.max_pages)):
            if self._stopping():
                self.logger.info("PickRole: 收到停止信号")
                return PickResult(False), swipes
            image = self._screencap()
            if request.target == MAX_POWER:
                result = self._pick_by_power(image, request)
            elif request.target == MASTERY_UNFINISHED:
                boxes = self._page_boxes(image, request.matrix)
                signature = tuple(sorted(boxes))
                self.logger.info(
                    "PickRole: 第 %d 页，认出 %d 个卡框", page + 1, len(boxes)
                )
                # 滑到底后画面不再变化：一整页的卡框和上一页完全一样就是到底了。
                # 空页面不算——中间几页恰好没有"认识"的卡时，后面可能还有。
                if signature and signature == last_signature:
                    self.logger.info("PickRole: 页面没有变化，判定到底")
                    break
                if signature:
                    empty_pages = 0
                else:
                    empty_pages += 1
                    if empty_pages >= 2:
                        self.logger.info("PickRole: 连续 %d 页没有卡框，判定到底", empty_pages)
                        break
                last_signature = signature
                result = self._pick_by_mastery(image, boxes, request.matrix)
            else:
                result = self._pick_by_name(image, request)
            if result.ok:
                return result, swipes
            if request.target == MAX_POWER:
                break  # 只看一页
            if self._at_list_end(image):
                self.logger.info("PickRole: 已到列表底部，第 %d 页", page + 1)
                break
            self._swipe_next_page()
            swipes += 1
        return None, swipes

    # -- 三种策略 -----------------------------------------------------

    def _pick_by_name(
        self,
        image: Any,
        request: PickRequest,
        require_name: bool = True,
        match_trial: bool = True,
    ) -> PickResult:
        role = self.roles.get(base_name(request.target))
        if not role:
            self.logger.error("PickRole: 角色表里没有 %s", request.target)
            return PickResult(False)
        templates = templates_for(role, request.matrix)
        if not templates:
            self.logger.error(
                "PickRole: %s 没有%s模板", request.target, "矩阵" if request.matrix else "普通"
            )
            return PickResult(False)
        reco = self.context.run_recognition(
            entry=ROLE_NODE,
            image=image,
            pipeline_override={
                ROLE_NODE: {"recognition": {"param": {"template": templates}}}
            },
        )
        want_trial = "[试用]" in request.target
        for box in self._hits(reco):
            trial = self._has_trial_badge(image, box)
            if match_trial and trial != want_trial:
                continue
            if trial and not request.allow_trial:
                continue
            if request.cage and not self._cage_available(image, box, request.target):
                continue
            if self._try_click(box, request.target, require_name=require_name):
                return PickResult(True, request.target)
        return PickResult(False)

    def _cage_available(self, image: Any, box: Any, name: str) -> bool:
        """囚笼预检：点之前先读卡下方的次数条。

        - 读到 0 次 → 不点（游戏侧会弹「耐力不足」，白跑一趟），并记下来回写缓存；
        - 条是灰蓝色（不可用态）→ 不点，但不改缓存（不确定它是不是"已在队伍里"）；
        - 读不到条（界面不对/加载中/被遮挡）→ 当未知，照旧点击。
        """
        reading = measure_cage(image, xywh(box))
        key = base_name(name)
        if not reading.known:
            self.logger.debug("PickRole: %s 读不到次数条，按未知处理继续点", name)
            return True
        if reading.unavailable:
            self.logger.info("PickRole: %s 次数条显示不可用（灰蓝），跳过", name)
            return False
        self._observed[key] = int(reading.count or 0)
        if not reading.count:
            self.logger.info(
                "PickRole: %s 次数已用尽（蓝 %d / 槽 %d），跳过不点",
                name,
                reading.blue,
                reading.track,
            )
            return False
        return True

    def _pick_by_power(self, image: Any, request: PickRequest) -> PickResult:
        scored: list[tuple[int, Any]] = []
        for box in self._page_boxes(image, request.matrix):
            power = self._read_power(image, box)
            if power is not None:
                scored.append((power, box))
        if not scored:
            return PickResult(False)
        scored.sort(key=lambda item: item[0], reverse=True)
        power, box = scored[0]
        self.logger.info("PickRole: 本页战力最高 = %s，开始点卡", power)
        return self._click_and_read_name(box, f"战力 {power}", require_name=not request.matrix)

    def _pick_by_mastery(
        self,
        image: Any,
        boxes: list[tuple[int, int, int, int]],
        matrix: bool = False,
    ) -> PickResult:
        for box in boxes:
            if not self._mastery_unfinished(image, box):
                continue
            self.logger.info("PickRole: 找到精通未满的卡，开始点卡")
            return self._click_and_read_name(
                box, "精通未满", require_name=not matrix
            )
        return PickResult(False)

    def _matrix_fallback(self, request: PickRequest) -> PickResult:
        """矩阵兜底：从"有矩阵模板的角色"（= 旧白名单 7 人）里随机挑一个，按名字找。"""
        candidates = [
            name for name, role in self.roles.items() if templates_for(role, matrix=True)
        ]
        if not candidates:
            self.logger.error("PickRole: 没有任何角色带矩阵模板，无法兜底")
            return PickResult(False)
        chosen = random.choice(candidates)
        role = self.roles.get(chosen) or {}
        element = element_of(role)
        self.logger.info(
            "PickRole: 兜底随机选 %s（属性 %s），切 tab 后按名字找", chosen, element or "-"
        )
        if element:
            self._open_element_tab(element)
        for page in range(FALLBACK_PAGES):
            image = self._screencap()
            result = self._pick_by_name(
                image,
                PickRequest(
                    target=chosen,
                    matrix=request.matrix,
                    allow_trial=request.allow_trial,
                    max_pages=1,
                ),
                require_name=False,
                match_trial=False,
            )
            if result.ok:
                return result
            if self._stopping():
                break
            self._swipe_next_page()
        self.logger.warning("PickRole: 兜底也没找到 %s", chosen)
        return PickResult(False)

    # -- 读屏 ---------------------------------------------------------

    def _page_boxes(
        self, image: Any, matrix: bool = False
    ) -> list[tuple[int, int, int, int]]:
        """当前页所有"像角色卡"的位置，按屏幕从上到下、去重。"""
        boxes: dict[tuple[int, int], tuple[int, int, int, int]] = {}
        for role in self.roles.values():
            templates = templates_for(role, matrix)
            if not templates:
                continue
            reco = self.context.run_recognition(
                entry=ROLE_NODE,
                image=image,
                pipeline_override={
                    ROLE_NODE: {"recognition": {"param": {"template": templates}}}
                },
            )
            for box in self._hits(reco):
                x, y, w, h = xywh(box)
                boxes.setdefault((round(x / 12), round(y / 12)), (x, y, w, h))
        return sorted(boxes.values(), key=lambda b: (b[1], b[0]))

    def _read_detail_name(self) -> str:
        """从右侧详情面板读当前选中角色的名字（短名匹配回角色表全名）。"""
        reco = self.context.run_recognition(
            entry=DETAIL_NODE,
            image=self._screencap(),
            pipeline_override={
                DETAIL_NODE: {"recognition": {"param": {"expected": ".*"}}}
            },
        )
        texts = [t.strip().replace(" ", "") for t in self._texts(reco) if t.strip()]
        for text in texts:
            if text in self._short_index:
                return self._short_index[text]
        for text in texts:
            for short, full in self._short_index.items():
                if short and short in text:
                    return full
        return ""

    def _click_and_read_name(
        self, box: Any, label: str, require_name: bool = True
    ) -> PickResult:
        """点卡并读名字。

        ``require_name=False``（肉鸽 3 矩阵循生）：那个界面右侧是"套装配置"、
        没有角色详情面板，读不到名字是正常的——点中就算成功，名字留空。
        """
        x, y, w, h = xywh(box)
        click_x = x + w // 2
        click_y = y + h // 2
        name = ""
        for attempt in range(2):
            self.context.tasker.controller.post_click(click_x, click_y).wait()
            time.sleep(CLICK_SETTLE if attempt == 0 else CONFIRM_RETRY_DELAY)
            name = self._read_detail_name()
            if name or not require_name:
                break
        if not name and require_name:
            self.logger.warning("PickRole: 点了 %s 但详情面板读不到角色名，box=(%d,%d)", label, x, y)
            return PickResult(False)
        if not name:
            self.logger.info("PickRole: 点了 %s，界面没有详情面板，按点中处理", label)
            return PickResult(True, "")
        self.logger.info("PickRole: 选中 %s（%s），box=(%d,%d)", name, label, x, y)
        return PickResult(True, name)

    def _read_power(self, image: Any, box: Any) -> int | None:
        """读一张卡的战力。

        两步走（和旧 ``recognize_role`` 一样）：先用「识别战斗参数」定位标签
        （ROI 放宽，保证标签右边的数字也在框里），再用「识别战力」读标签右边的数字。
        单步直接 OCR 卡面会读到「战斗参数」这四个字本身，或者干脆读不到数字。
        """
        x, y, w, h = xywh(box)
        label = self.context.run_recognition(
            entry=POWER_NODE,
            image=image,
            pipeline_override={
                POWER_NODE: {
                    "recognition": {"param": {"roi": (x, y, w + 200, h + 60)}}
                }
            },
        )
        if not (label and label.hit):
            return None
        value = self.context.run_recognition(
            entry=POWER_VALUE_NODE,
            image=image,
            pipeline_override={
                POWER_VALUE_NODE: {
                    "recognition": {"param": {"expected": [POWER_PATTERN]}}
                }
            },
        )
        text = self._text(value) if value and value.hit else self._text(label)
        digits = "".join(ch for ch in text if ch.isdigit())
        return int(digits) if digits else None

    def _mastery_unfinished(self, image: Any, box: Any) -> bool:
        """读这张卡的精通等级，判断是否 < 12。

        两步走：先找「精通等级」标签（卡面上还有「等级 5」这种单数字，直接整卡
        OCR 会把它当成精通等级），再读标签右边的数字；正则只收 0~11，命中即未满。
        """
        x, y, w, h = xywh(box)
        label = self.context.run_recognition(
            entry=MASTERY_LABEL_NODE,
            image=image,
            pipeline_override={
                MASTERY_LABEL_NODE: {
                    "recognition": {"param": {"roi": (x, y, w + 200, h + 60)}}
                }
            },
        )
        if not (label and label.hit) or not self._hits(label):
            return False
        lx, ly, lw, lh = xywh(self._hits(label)[0])
        value = self.context.run_recognition(
            entry=MASTERY_NODE,
            image=image,
            pipeline_override={
                MASTERY_NODE: {
                    "recognition": {
                        "param": {"roi": (lx + lw - 4, ly - 8, 90, lh + 16)}
                    }
                }
            },
        )
        return bool(value and value.hit)

    def _has_trial_badge(self, image: Any, box: Any) -> bool:
        reco = self.context.run_recognition(
            entry=TRIAL_NODE,
            image=image,
            pipeline_override={TRIAL_NODE: {"recognition": {"param": {"roi": xywh(box)}}}},
        )
        return bool(reco and reco.hit)

    def _at_list_end(self, image: Any) -> bool:
        reco = self.context.run_recognition(entry=END_NODE, image=image)
        return bool(reco and reco.hit)

    def _confirm_selected(self, name: str) -> bool:
        """点卡后用右侧详情面板确认选中生效（`编入` 按钮常驻，不能当信号）。"""
        wanted = {base_name(name)}
        short = (self.roles.get(base_name(name)) or {}).get("name")
        if short:
            wanted.add(str(short))
        wanted.discard("")
        reco = self.context.run_recognition(
            entry=DETAIL_NODE,
            image=self._screencap(),
            pipeline_override={
                DETAIL_NODE: {"recognition": {"param": {"expected": ".*"}}}
            },
        )
        texts = self._texts(reco)
        return any(any(token in text for token in wanted) for text in texts)

    # -- 动作 ---------------------------------------------------------

    def _try_click(self, box: Any, name: str, require_name: bool = True) -> bool:
        x, y, w, h = xywh(box)
        # 点模板框中心，比原来的固定偏移 (+34,+40) 稳：肉鸽/主线卡面尺寸不一样，
        # 固定偏移会落到卡片边缘，点了等于没点（日志里"右侧详情没变"就是这么来的）。
        click_x = x + w // 2
        click_y = y + h // 2
        self.context.tasker.controller.post_click(click_x, click_y).wait()
        if not require_name:
            # 矩阵界面没有详情面板，点了就按选中处理
            self.logger.info("PickRole: 点了 %s（无详情面板，直接按选中处理）", name)
            return True
        # 详情面板刷新有延迟，单次等待容易误判成"没选中"——多等一轮再判。
        for attempt in range(2):
            time.sleep(CLICK_SETTLE if attempt == 0 else CONFIRM_RETRY_DELAY)
            if self._confirm_selected(name):
                self.logger.info("PickRole: 选中 %s，box=(%d,%d)", name, x, y)
                return True
        self.logger.warning("PickRole: 点了 %s 但右侧详情没变，box=(%d,%d)", name, x, y)
        return False

    def _swipe_next_page(self) -> None:
        # 走 pipeline 的「滑动_选人」：它带 end_hold: 200，直接 post_swipe 没有这个参数，
        # 松手太快会被惯性甩过头（矩阵那种长列表尤其明显）。
        if not self.context.run_action(SWIPE_ACTION):
            self.logger.warning("PickRole: 滑动_选人 执行失败，退回裸滑动")
            self.context.tasker.controller.post_swipe(
                *SWIPE_BEGIN, *SWIPE_END, SWIPE_DURATION
            ).wait()
        self._wait_settled()

    def _back_to_top(self, swipes: int) -> None:
        """沿本次下滑的页数反向滑回去（至少一页）。"""
        for _ in range(max(1, swipes)):
            if self._stopping():
                return
            if not self.context.run_action(SWIPE_BACK_ACTION):
                self.context.tasker.controller.post_swipe(
                    *SWIPE_END, *SWIPE_BEGIN, SWIPE_DURATION
                ).wait()
            time.sleep(SWIPE_SETTLE)

    def _wait_settled(self) -> Any:
        """等画面稳定后返回这一帧。

        切 tab / 翻页之后游戏可能还在转场或卡顿，这时候截到的第一帧可能是**上一屏的
        残留**（没有头像、也没有未解锁占位）。拿这一帧去判定"这页没有目标卡"就会
        白滑一页、把顶部角色永久滑掉，所以要先等连续两帧一样。
        """
        previous = self._screencap()
        for _ in range(PAGE_SETTLE_TRIES):
            time.sleep(PAGE_SETTLE_INTERVAL)
            current = self._screencap()
            if self._same_image(previous, current):
                return current
            previous = current
        return previous

    @staticmethod
    def _same_image(left: Any, right: Any) -> bool:
        if left is None or right is None:
            return False
        if isinstance(left, (bytes, bytearray)) or isinstance(right, (bytes, bytearray)):
            return left == right
        try:
            import numpy as np

            if getattr(left, "shape", None) != getattr(right, "shape", None):
                return False
            diff = np.abs(
                np.asarray(left, dtype=np.int16) - np.asarray(right, dtype=np.int16)
            )
            return float(diff.mean()) <= IMAGE_DIFF_EPS
        except Exception:  # noqa: BLE001 - 非图像输入按"不同"处理
            return False

    def _open_element_tab(self, element: str) -> None:
        """切到目标属性 tab，并保证列表回到顶部。

        只点一次 tab 不够：**目标 tab 本来就是选中态时，点击未必让游戏重置滚动**
        （扫描完停在底部、换人重试时列表停在中间都会踩到，见 issue #186）。所以先点
        一个**别的** tab 制造一次真正的切换，再点回目标 tab——第二次一定是"切换"，
        游戏一定把列表重置到该属性的第一页。
        """
        node = ELEMENT_TABS.get(element)
        if not node:
            self.logger.warning("PickRole: 未知属性 %r，跳过切 tab", element)
            return
        other = self._click_any_other_tab(element)
        if other:
            self.logger.info(
                "PickRole: 先切到 %s 再切回 %s，强制列表回顶", other, element
            )
        self._click_tab(element)
        self._wait_settled()

    def _click_tab(self, element: str, *, quiet: bool = False) -> bool:
        node = ELEMENT_TABS.get(element)
        if not node:
            return False
        reco = self.context.run_recognition(entry=node, image=self._screencap())
        if not (reco and reco.hit):
            if not quiet:
                self.logger.warning("PickRole: 没看到 %s 的 tab", element)
            return False
        x, y, w, h = xywh(self._first_box(reco))
        controller = self.context.tasker.controller
        controller.post_click(x + w // 2, y + h // 2).wait()
        time.sleep(TAB_SETTLE)
        return True

    def _click_any_other_tab(self, element: str) -> str:
        """随便切到一个别的属性 tab（用来制造一次真实的切换）。"""
        for other in ELEMENTS:
            if other == element:
                continue
            if self._click_tab(other, quiet=True):
                return other
        return ""

    # -- 小工具 -------------------------------------------------------

    def _screencap(self) -> Any:
        return self.context.tasker.controller.post_screencap().wait().get()

    def _stopping(self) -> bool:
        tasker = getattr(self.context, "tasker", None)
        return bool(getattr(tasker, "stopping", False))

    @staticmethod
    def _raw_results(reco: Any) -> list[Any]:
        if not reco:
            return []
        for attr in ("all_results", "filtered_results"):
            values = getattr(reco, attr, None)
            if values:
                return list(values)
        best = getattr(reco, "best_result", None)
        return [best] if best is not None else []

    def _hits(self, reco: Any) -> list[Any]:
        """只认"真的命中"的框。

        ⚠️ 不能直接读 ``all_results``：MaaFramework 会把**低于阈值**的候选也塞进
        all_results（实测露娜·终焉的模板在别的卡上给出 0.38 的候选，``box`` 是 null
        表示整体没命中）。拿候选当命中会点到空位、还会张冠李戴。
        """
        if not reco or not getattr(reco, "hit", False):
            return []
        return [
            item.box
            for item in self._raw_results(reco)
            if getattr(item, "box", None) is not None
        ]

    def _first_box(self, reco: Any) -> Any:
        hits = self._hits(reco)
        if not hits:
            raise ValueError("识别命中但没有 box")
        return hits[0]

    def _texts(self, reco: Any) -> list[str]:
        return [
            str(getattr(item, "text", "") or "")
            for item in self._raw_results(reco)
        ]

    def _text(self, reco: Any) -> str:
        texts = self._texts(reco)
        if texts and texts[0]:
            return texts[0]
        best = getattr(reco, "best_result", None)
        return str(getattr(best, "text", "") or "")
