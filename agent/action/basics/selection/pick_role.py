"""P3 界面层：在选人网格里把一张卡变成"选中态"。

只做三件事：切元素 tab、翻页找卡、点卡并确认选中。
不做编入、不做开位、不记账、不写 roster——那些是低代码和战前读取链的事。

四种目标（``PickRequest.target``）：
- 一个角色名：翻页直到找到它（本体/试用按 ``[试用]`` 后缀区分）
- ``@weight``：只看当前一页，按**角色权重**（代数）挑角色，同一角色多张卡再比战力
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
from action.basics.selection.page_cards import probe_roles, resolve_cards, xywh
from action.basics.selection.power import read_power
from action.basics.selection.types import (
    ELEMENTS,
    TRIAL_SUFFIX,
    base_name,
    element_of,
    templates_for,
)

ROLE_NODE = "识别角色"
POWER_NODE = "识别战斗参数"
POWER_VALUE_NODE = "识别战力"
POWER_PATTERN = "^[1-9]\\d{2,5}$"
MASTERY_LABEL_NODE = "识别精通标签"
MASTERY_NODE = "识别精通数字"
DETAIL_NODE = "识别详情面板"

ELEMENT_TABS = {
    "physical": "打开物理属性",
    "fire": "打开火属性",
    "ice": "打开冰属性",
    "lightning": "打开雷属性",
    "dark": "打开暗属性",
    "nihil": "打开空属性",
}

MAX_POWER = "@max_power"
WEIGHT_PICK = "@weight"
MASTERY_UNFINISHED = "@mastery_unfinished"

# 角色权重：沿用重构前 ``calculate_weight`` 的口径，但战力项**只在同角色内起作用**。
# 战力按 WEIGHT_PER_POWER 折算后最多几百，压不过一带代数差（2300），所以不会重演
# "战力养得高的老角色压过新角色"（肉鸽里就是这么选错的），又能把同一角色的本体和
# 试用分开——两代同属性时只有战力不同。
WEIGHT_PER_GENERATION = 2300
WEIGHT_PER_ATTRIBUTE = 60
WEIGHT_PER_POWER = 0.1

FALLBACK_PAGES = 3
SWIPE_ACTION = "滑动_选人"
SWIPE_BACK_ACTION = "反向滑动_选人"
SWIPE_BEGIN = (150, 580)
SWIPE_END = (150, 120)
SWIPE_DURATION = 500
SWIPE_SETTLE = 0.8
TAB_SETTLE = 0.8
# 切属性 tab 的确认：标签模板是未选中的样子，点完一直匹配到不再命中才算切过去。
# 实测未选中 0.92 以上；选中后一般 0.58~0.71，背景立绘偶尔会抬到 0.75。
TAB_UNSELECTED_SCORE = 0.85
TAB_CLICKS = 2
TAB_POLLS = 5
STATE_POLL_INTERVAL = 0.2
CLICK_SETTLE = 0.35
CONFIRM_RETRY_DELAY = 0.8
# 按名字找卡失败时回顶重搜的轮数（含第一轮）；@max_power 只看一页，不重试
MAX_ROUNDS = 2
# 判"这一页就是长这样"之前，等画面稳定：连续两帧相同才算（切 tab / 翻页可能卡顿）
PAGE_SETTLE_TRIES = 3
PAGE_SETTLE_INTERVAL = 0.35
IMAGE_DIFF_EPS = 2.0  # 平均像素差小于这个值就当成同一帧
# 矩阵点卡确认：点完一直看「矩阵选中框」，出现在这张卡上才算选中
SELECTED_NODE = "矩阵选中框"
MATRIX_CLICKS = 3
MATRIX_SELECT_POLLS = 10
# 选中框左侧上下两个角框相对卡面头像框（识别角色的框）的位置
SELECTED_ROI_OFFSET = (-14, -12, 10, 106)
# 位置判据（#186）：列表按战力降序，页底卡战力跟目标比大小可知目标在上还是在下
POWER_TOL = 50  # 战力差小于这个值就认为"同一档"，不判方向（同战力并列很常见）
MAX_BACK_STEPS = 2  # 一次搜索里最多往回退几页（发现滑过头时）
MAX_FLIPS = 2  # 方向来回跳几次就放弃用战力导航
HINT_BUDGET = 8  # 一次搜索里最多做几次战力判向（每页多 3 次识别，别无节制）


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
    rogue4: bool = False
    """肉鸽 4（寒境曙光）的卡面也另有一版渲染，要用 ``肉鸽4_`` 前缀的模板。"""
    cage: bool = False
    """囚笼模式：点卡前先读卡下方的次数条，次数为 0 / 不可用就不点。"""
    power: int | None = None
    """目标角色的战力（来自缓存）。给了就能在找不到时判断"目标在上还是在下"。"""


@dataclass(frozen=True)
class PickResult:
    """一次选人的结果；``name`` 是实际点中的名字（可能带 [试用]）。

    ``observed`` 是本次顺带读到的次数（角色名 → 剩余次数），用于回写缓存：
    预检跳过的卡通常读到 0，正好把"缓存说过还有、实际已经用完"的漂移纠正回来。
    """

    ok: bool
    name: str = ""
    observed: dict[str, int] | None = None


def _as_int(value: Any, default: int = 0) -> int:
    """角色表里的代数字段可能缺失或写成字符串，统一转成整数。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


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
        # 本轮还能做几次"战力判向"（每页要多 3 次识别，给个预算）
        self._hints_left = HINT_BUDGET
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
        if request.target not in (MAX_POWER, WEIGHT_PICK, MASTERY_UNFINISHED) and (
            base_name(request.target) not in self.roles
        ):
            self.logger.error("PickRole: 角色表里没有 %s，直接失败", request.target)
            return PickResult(False)
        if request.element:
            self._open_element_tab(request.element)

        # 按名字找卡失败时回顶再搜一轮：单帧空白（切 tab 卡顿/加载中）或某一页漏检
        # 都会让目标被"滑过去"，只向前滑是回不来的。
        # "挑一张"没有"找某张卡"的语义，第二轮看到的必然是同一份列表，只跑一轮：
        # @max_power / @weight 只看当前页，@mastery_unfinished 扫全表挑一张。
        rounds = (
            1
            if request.target in (MAX_POWER, WEIGHT_PICK, MASTERY_UNFINISHED)
            else MAX_ROUNDS
        )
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
        backs = 0
        flips = 0
        last_direction: str | None = None
        self._hints_left = HINT_BUDGET
        for page in range(max(1, request.max_pages)):
            if self._stopping():
                self.logger.info("PickRole: 收到停止信号")
                return PickResult(False), swipes
            image = self._screencap()
            if request.target == MAX_POWER:
                result = self._pick_by_power(image, request)
            elif request.target == WEIGHT_PICK:
                result = self._pick_by_weight(image, request)
            elif request.target == MASTERY_UNFINISHED:
                cards = self._page_cards(image, request.matrix, request.rogue4)
                last_signature, empty_pages, at_end = self._track_page(
                    cards, last_signature, empty_pages
                )
                if at_end:
                    break
                self.logger.info(
                    "PickRole: 第 %d 页，认出 %d 个卡框", page + 1, len(cards)
                )
                result = self._pick_by_mastery(
                    image, cards, request.matrix, request.allow_trial
                )
            else:
                result = self._pick_by_name(image, request)
                if not result.ok:
                    # 目标卡看到了但次数为 0：继续翻页/回顶再搜没有意义。
                    if (
                        request.cage
                        and self._observed.get(base_name(request.target)) == 0
                    ):
                        self.logger.info(
                            "PickRole: %s 次数已用尽，停止搜索", request.target
                        )
                        return result, swipes
                    # 页面没有变化 / 连续空页 = 列表到底，不再按 max_pages 硬翻。
                    cards = self._page_cards(image, request.matrix, request.rogue4)
                    last_signature, empty_pages, at_end = self._track_page(
                        cards, last_signature, empty_pages
                    )
                    if at_end:
                        break
            if result.ok:
                return result, swipes
            if request.target in (MAX_POWER, WEIGHT_PICK):
                break  # 只看一页

            direction = self._direction_hint(image, request)
            if direction == "up" and backs < MAX_BACK_STEPS and swipes > 0:
                if last_direction == "down":
                    flips += 1
                if flips < MAX_FLIPS:
                    self.logger.info("PickRole: 目标在上方，回退一页重找（第 %d 次）", backs + 1)
                    self._swipe_page_back()
                    backs += 1
                    swipes = max(0, swipes - 1)
                    last_direction = "up"
                    continue
                self.logger.warning("PickRole: 方向反复横跳，放弃战力判向，改回线性")
                self._hints_left = 0
            last_direction = direction or last_direction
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
        """按名字找这一张卡；本体 / 试用按 ``[试用]`` 后缀区分。

        找试用卡时多一步：试用角标会把卡面分数压到节点阈值以下（只剩框架 0.5 收集线
        以上的候选），只认 ``filtered_results`` 就永远找不到它。``resolve_cards`` 会在
        ``recover_trial`` 时按角标把这张卡认回来——点下去还有详情面板兜底，认错也只是
        多点一次而不是选错人。
        """
        role_key = base_name(request.target)
        role = self.roles.get(role_key)
        if not role:
            self.logger.error("PickRole: 角色表里没有 %s", request.target)
            return PickResult(False)
        if not templates_for(role, request.matrix, request.rogue4):
            kind = "肉鸽4" if request.rogue4 else ("矩阵" if request.matrix else "普通")
            self.logger.error("PickRole: %s 没有%s模板", request.target, kind)
            return PickResult(False)
        want_trial = TRIAL_SUFFIX in request.target
        cards = resolve_cards(
            self.context,
            probe_roles(
                self.context,
                {role_key: role},
                image,
                matrix=request.matrix,
                rogue4=request.rogue4,
            ),
            image,
            logger=self.logger,
            # 找本体时那一档候选用不上，省掉角标识别；点完读不到详情面板时也不补
            # （身份核对不了，宁可不选）
            recover_trial=match_trial and want_trial and require_name,
            # 单角色搜索不靠"本体在同页"配对：本页可能只有这张试用卡
            require_pair=False,
        )
        for card in cards:
            if match_trial and card.trial != want_trial:
                continue
            if card.trial and not request.allow_trial:
                continue
            if request.cage and not self._cage_available(
                image, card.box, request.target
            ):
                if self._observed.get(base_name(request.target)) == 0:
                    return PickResult(False)
                continue
            if self._try_click(card.box, request.target, require_name=require_name):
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
        for box in self._page_boxes(image, request.matrix, request.rogue4):
            power = self._read_power(image, box)
            if power is not None:
                scored.append((power, box))
        if not scored:
            return PickResult(False)
        scored.sort(key=lambda item: item[0], reverse=True)
        power, box = scored[0]
        self.logger.info("PickRole: 本页战力最高 = %s，开始点卡", power)
        return self._click_and_read_name(box, f"战力 {power}", require_name=not request.matrix)

    def _pick_by_weight(self, image: Any, request: PickRequest) -> PickResult:
        """按角色权重挑一张卡。

        权重 = 代数 + 属性 + 战力 × 0.1（见 ``_role_weight``）：本体的卡和试用的卡是
        **两个独立的候选**（名字差一个 ``[试用]``），同代数同属性时由战力分出高下。
        战力系数只有 0.1，所以跨角色比较时仍然由代数说了算，不会重演"战力养得高的
        老角色压过新角色"（肉鸽里就是这么选错的：艾拉 5606 压过超刻 1794）。
        """
        cards_by_role: dict[str, list[tuple[int, Any]]] = {}
        for role_key, box in self._page_cards(image, request.matrix, request.rogue4):
            if TRIAL_SUFFIX in role_key and not request.allow_trial:
                continue
            power = self._read_power(image, box)
            cards_by_role.setdefault(role_key, []).append((power or 0, box))
        if not cards_by_role:
            return PickResult(False)

        ranked: list[tuple[int, int, str, Any]] = []
        for role_key, cards in cards_by_role.items():
            # 同一张卡被多个模板命中会合并到这里，取战力最高的那条
            power, box = max(cards, key=lambda card: card[0])
            weight = self._role_weight(role_key, request.element, power)
            ranked.append((weight, power, role_key, box))
            self.logger.debug(
                "PickRole: 候选 %s 权重 %d（战力 %d）",
                role_key,
                weight,
                power,
            )
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        weight, power, role_key, box = ranked[0]
        self.logger.info(
            "PickRole: 权重最高 = %s（权重 %d，战力 %d），开始点卡", role_key, weight, power
        )
        return self._click_and_read_name(
            box, f"权重 {weight} 战力 {power}", require_name=not request.matrix
        )

    def _role_weight(
        self, role_key: str, element: str = "", power: int = 0
    ) -> int:
        """角色权重 = 代数 × 2300 + 属性 × 60 + 战力 × 0.1。

        战力项只用来分开"同一角色的本体 / 试用"这种同代数同属性的情况——它的上限
        （满战力 ~700）远小于一代差（2300），跨角色比较时不会翻盘。

        ``role_key`` 可能带 ``[试用]`` 后缀：先剥后缀再查角色表，否则试用卡的代数会读成
        0，权重只剩战力项——同一角色的本体和试用就比不出高下了。
        """
        metadata = (self.roles.get(base_name(role_key)) or {}).get("metadata")
        if not isinstance(metadata, Mapping):
            metadata = {}
        generation = _as_int(metadata.get("generation"))
        attribute = _as_int(metadata.get(element)) if element else 0
        return (
            generation * WEIGHT_PER_GENERATION
            + attribute * WEIGHT_PER_ATTRIBUTE
            + round(max(0, power) * WEIGHT_PER_POWER)
        )

    def _pick_by_mastery(
        self,
        image: Any,
        cards: list[tuple[str, tuple[int, int, int, int]]],
        matrix: bool = False,
        allow_trial: bool = True,
    ) -> PickResult:
        """点第一张精通未满的卡，并把**卡面识别给出的名字**当结果返回。

        矩阵页右侧是「套装配置」，没有角色详情面板，点完再读名字只会读到空——所以
        身份在点之前就已经有了（卡面模板逐个角色跑出来的 0.99），别再退化成"未知"。
        试用卡的名字带 ``[试用]``，``allow_trial=False`` 时直接跳过。
        """
        for name, box in cards:
            if TRIAL_SUFFIX in name and not allow_trial:
                continue
            if not self._mastery_unfinished(image, box):
                continue
            self.logger.info("PickRole: 找到精通未满的卡（%s），开始点卡", name)
            return self._click_and_read_name(
                box,
                "精通未满",
                require_name=not matrix,
                known_name=name if matrix else "",
            )
        return PickResult(False)

    def _matrix_fallback(self, request: PickRequest) -> PickResult:
        """矩阵兜底：从"有矩阵模板的角色"里随机挑一个，按名字找。"""
        candidates = [
            name
                for name, role in self.roles.items()
                if templates_for(
                    role, matrix=request.matrix, rogue4=request.rogue4
                )
        ]
        if not candidates:
            self.logger.error("PickRole: 没有任何角色带矩阵模板，无法兜底")
            return PickResult(False)
        chosen = random.choice(candidates)
        element = element_of(self.roles.get(chosen) or {})
        self.logger.info(
            "PickRole: 兜底随机选 %s（属性 %s），切 tab 后按名字找", chosen, element or "-"
        )
        if element:
            self._open_element_tab(element)
        for _ in range(FALLBACK_PAGES):
            image = self._screencap()
            card = self._fallback_card(image, request, chosen)
            if card is not None:
                box, label = card
                self._matrix_click(box, chosen, label == "试用", chosen)
                return PickResult(True, chosen)
            if self._stopping():
                return PickResult(False)
            self._swipe_next_page()
        self.logger.warning("PickRole: 兜底也没找到 %s", chosen)
        return PickResult(False)

    def _fallback_card(
        self, image: Any, request: PickRequest, chosen: str
    ) -> tuple[Any, str] | None:
        """本页 ``chosen`` 的卡里挑战斗参数最高的一张；本页没有返回 ``None``。

        本体和试用都算：没练过的本体可能比试用卡弱一截（实测精通 12 的本体 4385，
        同列表的试用卡 5800 上下），练起来以后又会反过来，所以按战斗参数比。
        读不到战斗参数的当 0；一样高时按屏幕顺序取前面那张（和原来的行为一致）。
        """
        role = self.roles.get(chosen) or {}
        if not templates_for(role, request.matrix, request.rogue4):
            return None
        cards = resolve_cards(
            self.context,
            probe_roles(
                self.context,
                {chosen: role},
                image,
                matrix=request.matrix,
                rogue4=request.rogue4,
            ),
            image,
            logger=self.logger,
            # 矩阵点完没有详情面板，核对不了身份：只认过了阈值的卡
            recover_trial=False,
            require_pair=False,
        )
        scored: list[tuple[int, Any, str]] = []
        for card in cards:
            if card.trial and not request.allow_trial:
                continue
            power = self._read_power(image, card.box)
            label = "试用" if card.trial else "本体"
            scored.append((power or 0, card.box, label))
        if not scored:
            return None
        power, box, label = max(scored, key=lambda item: item[0])
        if len(scored) > 1:
            self.logger.info(
                "PickRole: 兜底 %s 本页有 %d 张卡（%s），选战斗参数最高的%s卡 %d",
                chosen,
                len(scored),
                "、".join(f"{lab} {pw}" for pw, _, lab in scored),
                label,
                power,
            )
        return box, label

    # -- 读屏 ---------------------------------------------------------

    def _page_cards(
        self, image: Any, matrix: bool = False, rogue4: bool = False
    ) -> list[tuple[str, tuple[int, int, int, int]]]:
        """当前页每张卡的 (显示名, 框)，按屏幕从上到下、按位置去重。

        同一位置可能被多个角色的模板命中（阈值放宽后常见：实测 ``超刻`` 0.88 与
        ``明晰梦`` 0.60 落在同一张卡上），留分数最高的那个，别让误配决定选谁。

        试用标记单独认一次（``识别试用角色``），名字带上 ``[试用]`` 后缀：本体和试用
        在挑卡阶段就是**两个独立候选**，只有组队时才不允许同时占两格。

        同一角色的本体和试用可能同时在这一页：试用卡是同一张立绘压了角标，实测分数
        会掉到节点阈值以下（只在框架 0.5 收集线以上的 ``all_results`` 里）。
        ``page_cards.resolve_cards`` 会按试用角标把它认回来，所以这里一页能同时给出
        本体和试用两张卡——丢的正是其中一张的时候，靠这个补。
        """
        probes = probe_roles(
            self.context, self.roles, image, matrix=matrix, rogue4=rogue4
        )
        cards = resolve_cards(
            self.context,
            probes,
            image,
            logger=self.logger,
            # 矩阵界面没有详情面板，点完核对不了身份：宁可少认一张卡
            recover_trial=not matrix,
        )
        return [(card.name, card.box) for card in cards]

    def _page_boxes(
        self, image: Any, matrix: bool = False, rogue4: bool = False
    ) -> list[tuple[int, int, int, int]]:
        """当前页所有"像角色卡"的位置（只关心位置时用）。"""
        return [box for _role_key, box in self._page_cards(image, matrix, rogue4)]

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
        self,
        box: Any,
        label: str,
        require_name: bool = True,
        known_name: str = "",
    ) -> PickResult:
        """点卡并读名字。

        ``known_name`` 给的是**已经知道的身份**（矩阵卡面识别出来的名字）：这种界面
        右侧是"套装配置"、没有角色详情面板，点完读名字只会读到空，直接点中即选中。
        """
        x, y, w, h = xywh(box)
        click_x = x + w // 2
        click_y = y + h // 2
        if known_name:
            self._matrix_click(
                box, base_name(known_name), TRIAL_SUFFIX in known_name, known_name
            )
            self.logger.info(
                "PickRole: 选中 %s（%s），box=(%d,%d)（卡面识别给出的身份，未读详情面板）",
                known_name,
                label,
                x,
                y,
            )
            return PickResult(True, known_name)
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
        """读一张卡的战力（扫描侧共用同一个实现）。"""
        return read_power(self.context, image, box)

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

    def _track_page(
        self,
        cards: list[tuple[str, tuple[int, int, int, int]]],
        last_signature: tuple | None,
        empty_pages: int,
    ) -> tuple[tuple | None, int, bool]:
        """用「卡名 + 卡框」页签名判断是否滑到底，返回 (签名, 连续空页数, 是否到底).

        不能只看卡框：网格每页的卡位通常相同，只看框会把第 2 页误判成上一页。
        连续两页认不出任何卡框也判定到底，兼容空白页/暂时识别不到卡的情况。
        """
        signature = tuple(sorted((name, box) for name, box in cards))
        if signature and signature == last_signature:
            self.logger.info("PickRole: 页面没有变化，判定到底")
            return signature, empty_pages, True
        if signature:
            empty_pages = 0
        else:
            empty_pages += 1
            if empty_pages >= 2:
                self.logger.info("PickRole: 连续 %d 页没有卡框，判定到底", empty_pages)
                return signature, empty_pages, True
        return signature, empty_pages, False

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

    def _matrix_click(self, box: Any, role_key: str, trial: bool, label: str) -> bool:
        """矩阵点卡：点完持续识别选中框，直到它出现在这张卡上。

        矩阵右侧没有详情面板可核对；点击没生效时，选中框停在切 tab 后默认的第 1 张卡上，
        上场的就是别人。等满 ``MATRIX_SELECT_POLLS`` 次还没出现，说明这一下没点上
        （列表也可能被带着滑了一段），重新找到这张卡再点。
        始终没出现只记警告、照旧往下走（读编队会按实际上场的人或通用作战打）。
        返回是否确认选中。
        """
        for attempt in range(MATRIX_CLICKS):
            image = self._wait_settled()
            found = self._find_same_card(image, role_key, trial, box)
            if found is not None:
                box = found
            elif attempt:
                self.logger.warning("PickRole: 没确认选中 %s，本页也找不到这张卡了", label)
                return False
            x, y, w, h = xywh(box)
            self.context.tasker.controller.post_click(x + w // 2, y + h // 2).wait()
            for poll in range(MATRIX_SELECT_POLLS):
                time.sleep(STATE_POLL_INTERVAL)
                if self._is_selected(self._screencap(), box):
                    self.logger.info(
                        "PickRole: 已确认选中 %s（第 %d 次点击，第 %d 次识别）",
                        label,
                        attempt + 1,
                        poll + 1,
                    )
                    return True
                if self._stopping():
                    return False
            self.logger.warning(
                "PickRole: 点了 %s，选中框一直没出现在这张卡上（第 %d 次点击），box=(%d,%d)",
                label,
                attempt + 1,
                x,
                y,
            )
        return False

    def _find_same_card(
        self, image: Any, role_key: str, trial: bool, old_box: Any
    ) -> Any | None:
        """在这一帧里重新找同一张卡（同角色、同本体/试用），取离原位置最近的。"""
        role = self.roles.get(role_key) or {}
        if not templates_for(role, True, False):
            return None
        cards = resolve_cards(
            self.context,
            probe_roles(self.context, {role_key: role}, image, matrix=True),
            image,
            logger=self.logger,
            recover_trial=False,
            require_pair=False,
        )
        old_y = xywh(old_box)[1]
        boxes = [card.box for card in cards if bool(card.trial) == bool(trial)]
        if not boxes:
            return None
        return min(boxes, key=lambda b: abs(xywh(b)[1] - old_y))

    def _is_selected(self, image: Any, box: Any) -> bool:
        """矩阵选人列表：这张卡两侧有没有黑色选中角框。"""
        if image is None:
            return False
        x, y, _w, _h = xywh(box)
        dx, dy, w, h = SELECTED_ROI_OFFSET
        roi = [max(x + dx, 0), max(y + dy, 0), w, h]
        reco = self.context.run_recognition(
            entry=SELECTED_NODE,
            image=image,
            pipeline_override={SELECTED_NODE: {"recognition": {"param": {"roi": roi}}}},
        )
        return bool(reco and reco.hit)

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

    def _swipe_page_back(self) -> None:
        """往回退一页（发现滑过头时用）。"""
        if not self.context.run_action(SWIPE_BACK_ACTION):
            self.context.tasker.controller.post_swipe(
                *SWIPE_END, *SWIPE_BEGIN, SWIPE_DURATION
            ).wait()
        self._wait_settled()

    def _element_templates(
        self, element: str, matrix: bool, rogue4: bool = False
    ) -> list[str]:
        """该属性下所有角色的模板（用来在一页里认出"任意一张卡"）。"""
        templates: list[str] = []
        for role in self.roles.values():
            if element_of(role) != element:
                continue
            templates.extend(templates_for(role, matrix, rogue4))
        return templates

    def _direction_hint(self, image: Any, request: PickRequest) -> str | None:
        """目标在下面还是上面：拿**页面最下方那张卡**的战力跟目标比。

        列表按战力降序；已经编入的角色会浮到最上面（战力乱序），所以只信最下面那张。
        返回 ``"down"`` / ``"up"`` / ``None``（判不出来）。
        """
        if not request.power or request.power <= 0:
            return None
        if not request.element or self._hints_left <= 0:
            return None
        templates = self._element_templates(
            request.element, request.matrix, request.rogue4
        )
        if not templates:
            return None

        self._hints_left -= 1
        reco = self.context.run_recognition(
            entry=ROLE_NODE,
            image=image,
            pipeline_override={
                ROLE_NODE: {"recognition": {"param": {"template": templates}}}
            },
        )
        boxes = self._hits(reco)
        if not boxes:
            return None
        bottom = max(boxes, key=lambda box: xywh(box)[1] + xywh(box)[3])
        power = self._read_power(image, bottom)
        if not power:
            return None

        if power > request.power + POWER_TOL:
            self.logger.info(
                "PickRole: 页底卡战力 %d > 目标 %d，目标在下方", power, request.power
            )
            return "down"
        if power < request.power - POWER_TOL:
            self.logger.info(
                "PickRole: 页底卡战力 %d < 目标 %d，目标在上方（滑过头了）",
                power,
                request.power,
            )
            return "up"
        return None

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
        """点属性 tab，并持续匹配标签模板，直到不再匹配（= 已切过去）。"""
        node = ELEMENT_TABS.get(element)
        if not node:
            return False
        reco = self.context.run_recognition(entry=node, image=self._screencap())
        if not (reco and reco.hit):
            if not quiet:
                self.logger.warning("PickRole: 没看到 %s 的 tab", element)
            return False
        x, y, w, h = xywh(self._first_box(reco))
        for _ in range(TAB_CLICKS):
            self.context.tasker.controller.post_click(x + w // 2, y + h // 2).wait()
            time.sleep(TAB_SETTLE)
            for poll in range(TAB_POLLS):
                if poll:
                    time.sleep(STATE_POLL_INTERVAL)
                if not self._tab_unselected(node):
                    return True
                if self._stopping():
                    return False
        self.logger.warning("PickRole: 点了 %s 的 tab，但标签一直是未选中的样子", element)
        return False

    def _tab_unselected(self, node: str) -> bool:
        """标签是否还是未选中的样子（门槛比找标签时高，选中态不会误命中）。"""
        reco = self.context.run_recognition(
            entry=node,
            image=self._screencap(),
            pipeline_override={
                node: {"recognition": {"param": {"threshold": TAB_UNSELECTED_SCORE}}}
            },
        )
        return bool(reco and reco.hit)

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
        """取识别结果项；**优先只认过阈值的** ``filtered_results``。

        不能用 ``all_results`` 当命中清单：它的门槛是框架写死的 0.5（见
        ``TemplateMatcher.cpp``），与节点 ``threshold`` 无关，而且每个模板只要一个
        位置都不过 0.5，框架还会把「最接近」的那一项也塞进去。于是一旦某个角色在
        页面任何一处过阈值，它 0.5~阈值 之间的候选也会挂进 ``all_results``——按
        ``all_results`` 取卡位就会把别人的卡算成它的卡（2026-12-07 实测：誓焰在超刻
        的卡上只有 0.592，仍然被当成「誓焰卡」点掉）。
        """
        if not reco:
            return []
        for attr in ("filtered_results", "all_results"):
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
        return [item.box for item in self._hit_items(reco)]

    def _hit_items(self, reco: Any) -> list[Any]:
        """真的命中的结果项（带 box / score），判断口径同 ``_hits``。

        过阈值与否由 ``_raw_results`` 决定（``filtered_results`` 优先），这里只补一条：
        整体没命中时框架仍可能挂着候选，一律当空。
        """
        if not reco or not getattr(reco, "hit", False):
            return []
        return [
            item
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
