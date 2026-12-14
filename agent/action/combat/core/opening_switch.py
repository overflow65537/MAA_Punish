"""
MAA_Punish
开局切回红位：队友首发、主角色在红位时，进战后先切到红位，之后照旧单人作战。

为什么要有这一步（厄愿潮声，2026-12-11）：部分羁绊要「换人」或「同时上阵」才生效
（离群：换人后护盾、每次换人永久 +40% 额外伤害；升变：至少 2 名成员同时上阵）。
战斗框架的专属手法只写了主角色，队友是招募来的试玩角色，让框架在队友之间轮换
容易出问题。所以编队里放两名队友、「首个进场」选队友，进战后切一次到红位（主角色），
羁绊就算「上阵 + 换过人」；战前名单仍只有红位，框架之后不会再换人。

开关：节点 ``开局切回红位`` 的 ``attach.enabled``（默认关，任务选项打开）。
没带队友或首发就是主角色时，右侧换人区看不到红位头像，直接跳过——只多一次截图。
只能失败，不能断链：任何异常都吞掉，按原流程继续作战。
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from action.combat.core.switch import detect_visible_team_colors
from action.combat.core.team import TeamSnapshot

if TYPE_CHECKING:
    from maa.context import Context

OPENING_SWITCH_NODE = "开局切回红位"
MAIN_COLOR = "R"
# 换人区从上到下第 1 / 第 2 个头像对应的动作：PC 端 qte1=Q、qte2=E（pgr_win32），
# 手机端点上方 / 下方头像（base）。作者的 attempt_switch_to_color 是点头像，
# PC 端点了没反应（2026-12-11 16:18 实测：点了 58 次、12 秒超时）。
SLOT_ACTIONS = ("qte1", "qte2")
RETRY_INTERVAL = 0.8
TIMEOUT = 8.0
# 切完后隔这么久再看一次换人区，两次都是「有队友头像、没有红位」才算切成功
CONFIRM_INTERVAL = 0.5
# 进战时换人区还没显示，最多等这么久
START_WAIT = 1.5

logger = logging.getLogger(__name__)


def opening_switch_enabled(context: Context) -> bool:
    try:
        node = context.get_node_data(OPENING_SWITCH_NODE) or {}
    except Exception:  # noqa: BLE001 - 没有这个节点（其他模式）就是关
        return False
    attach: Any = node.get("attach") if isinstance(node, dict) else None
    return isinstance(attach, dict) and bool(attach.get("enabled"))


def keep_main_only(context: Context, snapshot: TeamSnapshot | None, switched: bool | None, log: Any = None):
    """队友首发时进战名单只留红位（主角色）。

    队友只负责首发，切回主角色后单人作战（战斗换人也是关的）。招募来的队友有时能被读取编队
    认出名字，名单里就多了 B / Y（通用作战），场上追踪的「编队里没有别的存活角色就按 R 位
    上限变化处理」不再生效：局内加血上限的加成被当成「R 阵亡、游戏自动换人」，主角色从此按
    通用战斗乱打（2026-12-12 11:49 超刻 13512 -> 14158，之后连续阵亡）。切人没确认成功
    （switched is False）时不动名单，按原流程走。
    """
    log = log or logger
    if snapshot is None or switched is False or not opening_switch_enabled(context):
        return snapshot
    if not snapshot.cls_at(MAIN_COLOR) or snapshot.is_solo():
        return snapshot
    dropped = [f"{c}={snapshot.cls_at(c)}" for c in snapshot.filled_colors() if c != MAIN_COLOR]
    log.debug("队友首发：进战名单只留红位，去掉 %s", " / ".join(dropped))
    return TeamSnapshot(R=snapshot.cls_at(MAIN_COLOR), B="", Y="", current=MAIN_COLOR)


def _visible(context: Context) -> list[str]:
    """换人区可见的色位，按屏幕从上到下。"""
    image = context.tasker.controller.post_screencap().wait().get()
    return detect_visible_team_colors(context, image)


def opening_switch_to_red(context: Context, log: Any = None) -> bool | None:
    """开着且红位头像在换人区时切到红位。返回 None=没做，True/False=切人结果。"""
    log = log or logger
    try:
        if not opening_switch_enabled(context):
            return None
        visible = _visible(context)
        # 换人区整个没显示（进战动画还没结束）时先等一下再判断要不要切
        start_wait = time.monotonic() + START_WAIT
        while not visible and time.monotonic() < start_wait:
            time.sleep(CONFIRM_INTERVAL)
            visible = _visible(context)
        if MAIN_COLOR not in visible:
            log.debug("开局切回红位: 换人区没有红位头像（主角色已在场或没带队友），跳过 visible=%s", visible)
            return None
        deadline = time.monotonic() + TIMEOUT
        presses = 0
        while time.monotonic() < deadline:
            if MAIN_COLOR in visible:
                slot = visible.index(MAIN_COLOR)
                if slot >= len(SLOT_ACTIONS):
                    break
                context.run_action(SLOT_ACTIONS[slot])
                presses += 1
                time.sleep(RETRY_INTERVAL)
                visible = _visible(context)
                continue
            # 红位头像不见了不等于切过去了：换人区整个没显示（切人 / 进战动画）时也看不到它。
            # 2026-12-12 09:41：按 1 次后 0.8 秒没看到红位就算成功，实际场上还是队友（血量上限
            # 9031，超刻是 9561），拿超刻的打法操作队友直到阵亡。所以要看得到队友头像、
            # 且隔一下再看一次仍然一样，才算切到主角色。
            time.sleep(CONFIRM_INTERVAL)
            again = _visible(context)
            if visible and again and MAIN_COLOR not in again:
                log.debug(
                    "开局切回红位: 队友首发，已切到主角色（按了 %d 次，换人区 %s）", presses, again
                )
                return True
            visible = again
        log.warning(
            "开局切回红位: 按了 %d 次，没确认切到主角色（换人区 %s），按原流程继续", presses, visible
        )
        return False
    except Exception as exc:  # noqa: BLE001
        log.warning("开局切回红位出错，按原流程继续: %s", exc)
        return False
