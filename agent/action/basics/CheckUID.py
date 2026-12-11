"""检查 UID：读个人主页的 UID，派生缓存前缀并注入各消费节点。

**分工**：导航（进/出个人主页、回主菜单）全部由 Pipeline 的 next 链承担；
本动作只在**人已经站在个人主页上**时被调用，做且只做三件事：

1. 会话命中 → 直接注入，不读（同一队列里已经读过）；
2. ``run_recognition`` 跑低代码的 UID / 等级 / 勋阶节点，读 hit / text；
3. 校验 UID → 派生前缀（import 加密模块）→ 写会话 → 注入消费节点。

**不含任何导航编排**：不 run_task、不判断主界面、不点返回按钮——这些都在
``UID.jsonc`` 的 next 链里。退出个人主页由链的下一节点完成。

**失败语义**：UID 失败只失败当前任务（success=False），不 post_stop。
**预热模式**（warmup=true）：失败只告警、返回 success=True，不阻断进入游戏。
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
# ROI 由 pipeline 节点声明；这里只按节点名 run_recognition 取值。
UID_NODE = "个人主页_读UID"
LEVEL_NODE = "个人主页_读等级"
RANK_NODE = "个人主页_读勋阶"

# 消费节点：前缀要写到这些节点的 attach 上（SelectRole 只读当前节点）。
CACHE_CONSUMER_NODES = (
    "检查box缓存",
    "扫描角色",
    "计划队伍",
    "选人_R",
    "选人_Y",
    "选人_B",
)
CACHE_PREFIX_ATTACH_KEY = "cache_prefix"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _read_text(context: Context, node: str) -> str:
    """run_recognition 跑一个低代码 OCR 节点，取最可信的文本。

    Custom Action 的 RunArg 不带 image，所以这里取一次屏——这是 MAA 的
    Custom Action 接口限制，不是导航编排。识别本身（ROI/expected/超时）
    全在 UID.jsonc 节点里声明。
    """
    image = context.tasker.controller.post_screencap().wait().get()
    reco = context.run_recognition(node, image)
    if reco is None or not getattr(reco, "hit", False):
        return ""
    best = getattr(reco, "best_result", None)
    return str(getattr(best, "text", "") if best is not None else "").strip()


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
    """读 UID → 派生前缀 → 注入消费节点（导航由 pipeline 负责）。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = _log()
        params = _parse_param(getattr(argv, "custom_action_param", ""))
        warmup = bool(params.get("warmup", False))

        try:
            hardware = hardware_id(context.tasker.controller)
        except IdentityError as exc:
            return self._fail(log, f"取硬件码失败: {exc}", warmup)

        # 1. 会话命中：本轮已读过，直接注入，不读也不派生。
        session = get_session()
        if session.has_prefix() and session.hardware_id == hardware:
            log.info("检查UID: 复用本轮已读到的账号（硬件码一致）")
            _inject(context, session.cache_prefix, session.level, session.rank)
            return CustomAction.RunResult(success=True)

        # 2. 读低代码节点（此时人已在个人主页；进/出由 pipeline next 链负责）。
        uid_text = _read_text(context, UID_NODE)
        level_text = _read_text(context, LEVEL_NODE)
        rank_text = _read_text(context, RANK_NODE)

        level = _parse_level(level_text)
        rank = _parse_rank(rank_text)
        if level is None:
            log.warning("检查UID: 等级读不到（不影响功能）")
        if rank is None:
            log.warning("检查UID: 勋阶读不到（不影响功能）")

        # 3. 校验 UID → 派生前缀（加密模块）。
        try:
            uid = normalize_uid(uid_text)
            salt = load_or_create_salt()
            prefix = derive_prefix(uid, salt, hardware)
        except IdentityError as exc:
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
