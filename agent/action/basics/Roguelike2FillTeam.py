"""厄愿潮声：编队页补两名队友，并把「首个进场」设成队友（配合「开局切回红位」）。

为什么（2026-12-11 用户）：离群（换人后护盾、每次换人永久 +40% 额外伤害，整局累计，最高 200%）、
升变（至少 2 名成员同时上阵）要队友在编队里、并且换过人才生效。作者战斗逻辑只写了主角色，
所以队友只负责首发，进战后由 ``core/opening_switch.py`` 切回红位主角色，之后单人作战。
编队整局保留，所以每局只需要补一次。

流程（每个空位）：点「+」→ 等选人列表（效应筛选）→ **按战力挑**：读这一页每张卡的
「战斗参数」（同作者 ``selection/power.py`` 两步读法：先找标签，再读右边的数字；数字只收
4~5 位，1 级没练的几百战力自然落选），跳过和「编队中」（含「编队中已有相同构造体」）同一行的卡，
从战力最高的开始点 → 右下按钮是「编入队伍」就点；不是（= 已在编队中）就试下一张。这一页没有
可选的就往下滑一页（最多 4 页）。挑不到就返回编队页。最后点「首个进场」里已补上的队友颜色（蓝优先）。

不用作者的 ``RolePicker``：它只认有卡面模板（= 写了专属打法）的角色，招募来的队友（游麟、
戏炎、擎驱……）大多不在表里，一张都认不出来（2026-12-11 截图实测）。

入口节点 ``补队友_厄愿潮声``（编队页 + 红位有人 + 蓝 / 黄还有「+」空位才命中）。补不满时
把入口关掉，免得 JumpBack 回来又命中、在编队页打转；招募到新成员后由 ``rearm`` 重新打开。
只能失败，不能断链：任何异常都吞掉，交回流水线照常点作战开始。
"""

from __future__ import annotations

import time
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger

ENTRY_NODE = "补队友_厄愿潮声"
SLOTS = (
    # 色位, 空位「+」节点, 「首个进场」按钮节点
    ("B", "编队空位_蓝_厄愿潮声", "首个进场_蓝_厄愿潮声"),
    ("Y", "编队空位_黄_厄愿潮声", "首个进场_黄_厄愿潮声"),
)
RED_FIRST_NODE = "首个进场_红_厄愿潮声"
LIST_NODE = "选人列表_厄愿潮声"
LABEL_NODE = "选人战斗参数_厄愿潮声"
POWER_NODE = "选人战力_厄愿潮声"
IN_TEAM_NODE = "选人编队中_厄愿潮声"
JOIN_NODE = "编入按钮_厄愿潮声"
MAX_PAGES = 4
SWIPE = (150, 580, 150, 120, 500)  # 同作者 pick_role 的翻页滑动
ROW_ABOVE, ROW_BELOW = 60, 40  # 卡片相对「战斗参数」标签的上下范围（1280x720 实测）
FORMATION_NODE = "作战开始识别"
BACK_NODE = "返回_文字"
POPUP_NODES = ("关闭未拥有人物提示", "关闭战斗力提示")
MAX_TRIES = 4
DETAIL_SETTLE = 1.5  # 选中后详情页加载（2026-12-10 实测 1.4 秒就点编入会不生效）


def _log():
    return get_logger(__name__)


def _cap(context: Context) -> Any:
    return context.tasker.controller.post_screencap().wait().get()


def _hit(context: Context, node: str, image: Any = None) -> Any | None:
    reco = context.run_recognition(node, image if image is not None else _cap(context))
    if reco and getattr(reco, "hit", False) and getattr(reco, "best_result", None):
        return reco
    return None


def _click(context: Context, reco: Any) -> None:
    box = reco.best_result.box
    x, y, w, h = (box.x, box.y, box.w, box.h) if hasattr(box, "x") else tuple(box)[:4]
    context.tasker.controller.post_click(int(x + w / 2), int(y + h / 2)).wait()


def _wait(context: Context, node: str, timeout: float, interval: float = 0.4) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if _hit(context, node):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def _attach(context: Context, node: str) -> dict:
    try:
        data = context.get_node_data(node) or {}
    except Exception:  # noqa: BLE001
        return {}
    attach = data.get("attach") if isinstance(data, dict) else None
    return attach if isinstance(attach, dict) else {}


def _xywh(box: Any) -> tuple[int, int, int, int]:
    if hasattr(box, "x"):
        return int(box.x), int(box.y), int(box.w), int(box.h)
    x, y, w, h = tuple(box)[:4]
    return int(x), int(y), int(w), int(h)


def _results(reco: Any) -> list[Any]:
    if not (reco and getattr(reco, "hit", False)):
        return []
    return list(getattr(reco, "filtered_results", None) or [])


def page_candidates(context: Context, image: Any) -> list[tuple[int, int, int]]:
    """这一页可选的卡：[(战力, 点击 x, 点击 y)]，战力降序。在编队中的、读不到 4 位战力的都不要。"""
    in_team_y = [
        _xywh(r.box)[1] + _xywh(r.box)[3] // 2
        for r in _results(context.run_recognition(IN_TEAM_NODE, image))
    ]
    out: list[tuple[int, int, int]] = []
    for label in _results(context.run_recognition(LABEL_NODE, image)):
        lx, ly, lw, lh = _xywh(label.box)
        if any(ly - ROW_ABOVE <= y <= ly + ROW_BELOW for y in in_team_y):
            continue
        value = context.run_recognition(
            POWER_NODE,
            image,
            {POWER_NODE: {"recognition": {"param": {"roi": [lx + lw, ly - 10, 90, lh + 20]}}}},
        )
        digits = ""
        for r in _results(value):
            digits = "".join(ch for ch in str(getattr(r, "text", "")) if ch.isdigit())
            if digits:
                break
        if not digits:
            continue
        out.append((int(digits), 150, ly - 15))
    out.sort(reverse=True)
    return out


def rearm(context: Context) -> None:
    """招募到新成员后重新打开入口（只在任务选项开着时：attach.want）。"""
    try:
        if _attach(context, ENTRY_NODE).get("want"):
            context.override_pipeline({ENTRY_NODE: {"enabled": True}})
    except Exception:  # noqa: BLE001
        pass


class Roguelike2FillTeam(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        try:
            self.fill(context)
        except Exception:  # noqa: BLE001 - 补不上也不能打断这一局
            _log().exception("补队友出错，交回流水线")
            context.override_pipeline({ENTRY_NODE: {"enabled": False}})
        return CustomAction.RunResult(success=True)

    def fill(self, context: Context) -> None:
        for color, plus_node, _first in SLOTS:
            plus = _hit(context, plus_node)
            if not plus:
                continue
            _click(context, plus)
            if not _wait(context, LIST_NODE, 5.0):
                _log().warning("补队友 %s: 点了空位但没进选人列表", color)
                self._back_to_formation(context)
                continue
            power = self._pick_one(context)
            if power:
                _log().debug("补队友 %s: 编入战力 %d 的成员", color, power)
                self._confirm_joined(context)
            else:
                _log().debug("补队友 %s: 这一页没有可编入的成员，先空着", color)
                self._back_to_formation(context)

        image = _cap(context)
        empty = [c for c, plus_node, _ in SLOTS if _hit(context, plus_node, image)]
        filled = [(c, first) for c, _plus, first in SLOTS if c not in empty]
        # 有队友就让队友首发；一个都没有就改回红色（主角色）：「首个进场」跨局保留，
        # 新一局编队清空后还停在上次的蓝色，首发就落在空位上（2026-12-11 16:10 截图）
        color, first_node = filled[0] if filled else ("R", RED_FIRST_NODE)
        button = _hit(context, first_node, image)
        if button:
            _click(context, button)
            time.sleep(0.5)
            _log().debug("补队友: 首个进场设为 %s 位", color)
        if empty:
            # 补不满（成员不够 / 都在队里）：关掉入口，招募到新成员后再由 rearm 打开
            context.override_pipeline({ENTRY_NODE: {"enabled": False}})
            _log().debug("补队友: %s 位仍空着，等招募到新成员再补", "/".join(empty))

    def _pick_one(self, context: Context) -> int:
        """按战力挑一张能编入的卡并点「编入队伍」；返回战力，挑不到返回 0。"""
        ctrl = context.tasker.controller
        for page in range(MAX_PAGES):
            candidates = page_candidates(context, _cap(context))
            _log().debug("补队友: 第 %d 页候选战力 %s", page + 1, [c[0] for c in candidates])
            for power, x, y in candidates[:MAX_TRIES]:
                ctrl.post_click(x, y).wait()
                time.sleep(DETAIL_SETTLE)
                join = _hit(context, JOIN_NODE)
                if join:
                    _click(context, join)
                    return power
                _log().debug("补队友: 战力 %d 的成员不能编入（按钮不是「编入队伍」），试下一张", power)
            if page + 1 < MAX_PAGES:
                ctrl.post_swipe(*SWIPE).wait()
                time.sleep(0.8)
        return 0

    def _confirm_joined(self, context: Context) -> None:
        """点完编入：等回到编队页；弹窗就关掉，「编入队伍」还在就再点一次。"""
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            image = _cap(context)
            if _hit(context, FORMATION_NODE, image):
                time.sleep(0.5)
                return
            for node in POPUP_NODES:
                if _hit(context, node, image):
                    context.run_task(node, {node: {"next": []}})
                    break
            else:
                join = _hit(context, JOIN_NODE, image)
                if join:
                    _click(context, join)
            time.sleep(0.6)
        _log().warning("补队友: 点了编入 8 秒还没回到编队页，返回")
        self._back_to_formation(context)

    def _back_to_formation(self, context: Context) -> None:
        for _ in range(3):
            if _hit(context, FORMATION_NODE):
                return
            back = _hit(context, BACK_NODE)
            if back:
                _click(context, back)
            time.sleep(1.2)
