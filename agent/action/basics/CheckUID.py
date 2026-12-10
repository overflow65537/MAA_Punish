"""检查 UID：读个人主页的 UID，派生缓存前缀并注入各消费节点。

**分工（按维护者要求）**：界面导航（回主菜单、点个人主页入口、等窗口、点返回）
全部由 Pipeline 侧 ``UID.jsonc`` 的低代码链承担；本动作只做最后一步——

1. 查运行会话：已有前缀且硬件码一致 → 直接注入，不打开个人主页；
2. 否则 ``context.run_task("进入个人主页")`` 触发低代码导航链；
3. 读低代码识别出的 UID / 等级 / 勋阶（自己 ``run_recognition`` 跑 OCR 节点）；
4. 算前缀 → 写会话 → 写 ``检查UID.attach`` → 注入 6 个缓存消费节点。

**失败语义**：UID 识别失败只失败**当前任务**（``success=False`` + ``logger.error``），
不调 ``post_stop``——那会停掉整个 tasker 实例，把后续队列任务一起带走。

**预热模式**（``warmup: true``）：只告警不失败，用于 ``进入游戏`` 里提前把 UID 读好；
读失败也不阻断进入游戏，后续缓存任务会自己再读一次。
"""

from __future__ import annotations

import json
from typing import Any

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger
from action.basics.uid_identity import (
    IdentityError,
    derive_prefix,
    hardware_id,
    load_or_create_salt,
    normalize_uid,
)
from action.basics.uid_session import get_session, store
from maa.context import Context
from maa.custom_action import CustomAction

# 低代码侧的个人主页识别节点（定义在 resource/base/pipeline/UID.jsonc）。
# ROI 由本模块硬编码后用 pipeline_override 覆盖识别节点的 ROI——和
# ReadTeamRoster 读角色名的做法一致：低代码管"在哪、点什么"，Python 管"读什么、怎么解析"。
UID_NODE = "个人主页_读UID"
LEVEL_NODE = "个人主页_读等级"
RANK_NODE = "个人主页_读勋阶"

# ROI 标定（1280×720 基准，2026-12-10 真机 OCR 实测；MAA 运行时自动缩放）。
#
# 个人主页（角色信息）界面：
#   - UID：「识别码：24527703」在右侧信息栏，OCR 把它当成一整块文本，
#     所以 ROI 要框住整行（标签 + 数字），Python 侧再提取数字串。
#   - 等级：中间圆圈里的大数字。
#   - 勋阶：圆圈里等级下方那行美术字（"GRAY RAVEN" / "零级"），
#     OCR 会拆成几块且读不准，读不到只告警。
UID_ROI: tuple[int, int, int, int] = (980, 194, 224, 40)
LEVEL_ROI: tuple[int, int, int, int] = (340, 205, 195, 175)
RANK_ROI: tuple[int, int, int, int] = (355, 338, 125, 52)

# 低代码导航链入口。
ENTER_PROFILE_TASK = "进入个人主页"
EXIT_PROFILE_TASK = "个人主页_退出"

# 主界面判定与回主菜单（现成节点，不新造）。
MAIN_SCREEN_NODE = "检查主界面2"
BACK_TO_MENU_TASK = "返回主菜单"
MAIN_SCREEN_MAX_TRY = 2

# 消费节点：前缀要写到这些节点的 attach 上（SelectRole 只读当前节点）。
CACHE_CONSUMER_NODES = (
    "检查box缓存",
    "扫描角色",
    "计划队伍",
    "选人_R",
    "选人_Y",
    "选人_B",
)

# 消费节点里"计划队伍"的节点名在 PlanTeamAction 里是 NODE_R，这里用字面量保持一致。
CACHE_PREFIX_ATTACH_KEY = "cache_prefix"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _screencap(context: Context) -> Any:
    return context.tasker.controller.post_screencap().wait().get()


def _best_text(reco: Any) -> str:
    """取识别结果里最可信的文本。"""
    if reco is None or not getattr(reco, "hit", False):
        return ""
    best = getattr(reco, "best_result", None)
    text = getattr(best, "text", "") if best is not None else ""
    return str(text or "").strip()


def _read_ocr(context: Context, node: str, roi: tuple[int, int, int, int]) -> str:
    """按 ROI 跑一次 OCR 节点，返回文本。

    低代码节点只声明"识别个人主页上的某块区域"，具体 ROI 由这里覆盖——
    和 ``ReadTeamRoster._read_slot_names`` 同一套路。
    """
    image = _screencap(context)
    reco = context.run_recognition(
        node,
        image,
        {node: {"recognition": {"param": {"roi": list(roi)}}}},
    )
    return _best_text(reco)


def _at_main_screen(context: Context) -> bool:
    """当前是否在主界面（认「检查主界面2」）。"""
    try:
        reco = context.run_recognition(MAIN_SCREEN_NODE, _screencap(context))
    except Exception:  # noqa: BLE001 - 识别异常按"不在主界面"处理
        return False
    return bool(reco is not None and getattr(reco, "hit", False))


def _parse_level(raw: str) -> int | None:
    """等级：取文本里的第一段数字；取不到就 None（不阻断任务）。"""
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def _parse_rank(raw: str) -> str | None:
    """勋阶：去空白后非空即为有效。"""
    text = "".join(str(raw or "").split())
    return text or None


def _inject(context: Context, prefix: str, level: int | None, rank: str | None) -> None:
    """把前缀写进检查UID + 6 个消费节点的 attach。

    ``override_pipeline`` 对 attach 是 dict merge：只写 ``cache_prefix`` 不会清掉
    节点上已有的 ``update_frequency`` / ``refresh_hour`` / ``cage`` / ``pick``。
    """
    patch: dict[str, Any] = {
        "检查UID": {
            "attach": {
                CACHE_PREFIX_ATTACH_KEY: prefix,
                "level": level,
                "rank": rank,
            }
        }
    }
    for node in CACHE_CONSUMER_NODES:
        patch[node] = {"attach": {CACHE_PREFIX_ATTACH_KEY: prefix}}
    context.override_pipeline(patch)


class CheckUID(CustomAction):
    """读 UID → 派生前缀 → 注入消费节点。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = _log()
        params = _parse_param(getattr(argv, "custom_action_param", ""))
        warmup = bool(params.get("warmup", False))

        try:
            hardware = hardware_id(context.tasker.controller)
        except IdentityError as exc:
            return self._fail(log, f"取硬件码失败: {exc}", warmup)

        # 1. 会话命中：同一轮队列里已经读过，直接注入，不再打开个人主页。
        session = get_session()
        if session.has_prefix() and session.hardware_id == hardware:
            log.info("检查UID: 复用本轮已读到的账号（硬件码一致）")
            _inject(context, session.cache_prefix, session.level, session.rank)
            return CustomAction.RunResult(success=True)

        # 2. 确保在主界面：个人主页入口在主界面上，不在主界面先回主菜单。
        #    最多试 2 次（每次回完重新识别），仍不在主界面就失败当前任务。
        if not self._ensure_main_screen(context, log):
            return self._fail(log, "不在主界面，无法打开个人主页", warmup)

        # 3. 低代码导航链：进个人主页（**只进不出**，读完还要在主页上取值）。
        try:
            context.run_task(ENTER_PROFILE_TASK)
        except Exception as exc:  # noqa: BLE001 - 导航失败按识别失败处理
            return self._fail(log, f"进入个人主页失败: {exc}", warmup)

        # 4. 读低代码识别出的三样东西（此时人还在个人主页界面上）。
        uid_text = _read_ocr(context, UID_NODE, UID_ROI)
        level_text = _read_ocr(context, LEVEL_NODE, LEVEL_ROI)
        rank_text = _read_ocr(context, RANK_NODE, RANK_ROI)

        # 5. 退出个人主页，回到主界面（后面的任务要正常在主界面跑）。
        self._leave_profile(context, log)

        level = _parse_level(level_text)
        rank = _parse_rank(rank_text)
        if level is None:
            log.warning("检查UID: 等级读不到（不影响功能）")
        if rank is None:
            log.warning("检查UID: 勋阶读不到（不影响功能）")

        # 4. 校验 UID 并派生前缀。
        try:
            uid = normalize_uid(uid_text)
            salt = load_or_create_salt()
            prefix = derive_prefix(uid, salt, hardware)
        except IdentityError as exc:
            self._leave_profile(context, log)
            return self._fail(log, f"UID 识别失败: {exc}", warmup)

        store(
            uid=uid,
            cache_prefix=prefix,
            hardware_id=hardware,
            level=level,
            rank=rank,
        )
        _inject(context, prefix, level, rank)
        log.info("检查UID: 读到账号，前缀 %s 已注入 %d 个节点", prefix, len(CACHE_CONSUMER_NODES))
        return CustomAction.RunResult(success=True)

    @staticmethod
    def _ensure_main_screen(context: Context, log: Any) -> bool:
        """确保当前在主界面；不在就调现成的「返回主菜单」节点，最多 2 次。

        「返回主菜单」自身会再识别「检查主界面2」，这里只把它当导航子任务，
        不递归调用「检查UID」。
        """
        for attempt in range(1, MAIN_SCREEN_MAX_TRY + 1):
            if _at_main_screen(context):
                return True
            log.info("检查UID: 不在主界面（第 %d 次），调「返回主菜单」", attempt)
            try:
                context.run_task(BACK_TO_MENU_TASK)
            except Exception:
                log.warning("检查UID: 调用「返回主菜单」失败", exc_info=True)
        return _at_main_screen(context)

    @staticmethod
    def _leave_profile(context: Context, log: Any) -> None:
        """退出个人主页、回到主界面（走低代码返回链，不在 Python 里手点）。

        失败只 warning：退出不成功不该让已经读到的 UID 白费。
        """
        try:
            context.run_task(EXIT_PROFILE_TASK)
        except Exception:
            log.warning("检查UID: 退出个人主页失败", exc_info=True)

    @staticmethod
    def _fail(log: Any, message: str, warmup: bool) -> CustomAction.RunResult:
        """失败处理：预热只告警，其余失败当前任务（不 post_stop）。"""
        if warmup:
            log.warning("检查UID(预热): %s", message)
            return CustomAction.RunResult(success=True)
        log.error("检查UID: %s", message)
        return CustomAction.RunResult(success=False)


def _parse_param(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}
