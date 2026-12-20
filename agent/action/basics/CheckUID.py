"""读个人主页上的 UID / 等级 / 勋阶，派生前缀，写进 UID 模块的数据节点。

**分工**：导航（进/出个人主页、点入口、确认页面）全在 ``UID.jsonc`` 的 next 链里；
本动作只在**人已经站在个人主页上**时被调用，做且只做：

1. 取一次屏；
2. 按三个识别节点各跑一次 ``run_recognition``，拿 OCR 文本；
3. 校验 UID → 派生前缀（盐 / 硬件码见 ``uid_identity``）→ 写 ``UID信息.attach``。

**失败即硬报错**：取硬件码、OCR、校验、派生、写入，任何一步不成立都只做
``logger.error`` + 把失败原因写进 ``检查UID_失败`` 的 ``focus`` + ``success=False``，
链上 ``检查UID_失败`` 直接 ``PostStop`` 停掉本次运行。不做自愈，也不拿空值 /
默认账号继续。

**不推数据**：不往任何消费节点写 attach，谁要前缀谁自己 ``get_cache_prefix()``。
"""

from __future__ import annotations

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
from action.basics.uid_module import UID_DATA_NODE, publish
from maa.context import Context
from maa.custom_action import CustomAction

# 低代码侧的识别节点（定义在 resource/base/pipeline/UID.jsonc）。
# ROI / 识别类型全在 pipeline 节点里声明，这里只按节点名取值。
UID_NODE = "个人主页_读UID"
LEVEL_NODE = "个人主页_读等级"
RANK_NODE = "个人主页_读勋阶"
FAILURE_NODE = "检查UID_失败"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _read_text(context: Context, image: Any, node: str) -> str:
    """对一个低代码 OCR 节点跑一次识别，取最可信的文本；没命中返回空串。

    直接取 ``hit`` / ``best_result`` / ``text``：三者分别是 ``RecognitionDetail``
    的必填字段和 ``OCRResult`` 的字段。节点要是被改成非 OCR，这里就该当场抛错，
    而不是用 ``getattr`` 静默返回空串——那会把配置错误报成"UID 读不到"。
    """
    reco = context.run_recognition(node, image)
    if reco is None or not reco.hit:
        return ""
    best = reco.best_result
    return best.text.strip() if best is not None else ""


def _report_failure(context: Context, reason: str) -> CustomAction.RunResult:
    """记日志，并把具体原因写到失败节点的 focus（任务级，随任务结束失效）。"""
    _log().error("检查UID: %s", reason)
    context.override_pipeline(
        {
            FAILURE_NODE: {
                "focus": {
                    "Node.Recognition.Succeeded": f"检查UID失败：{reason}（任务已停止）"
                }
            }
        }
    )
    return CustomAction.RunResult(success=False)


def _parse_level(raw: str) -> int | None:
    """等级：取文本里的第一段数字；没有数字就是 None（采集项，不参与判定）。"""
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return int(digits) if digits else None


def _parse_rank(raw: str) -> str | None:
    """勋阶：去空白后非空即为有效。"""
    return "".join(str(raw or "").split()) or None


class CheckUID(CustomAction):
    """读 UID → 派生前缀 → 写 ``UID信息``（导航由 pipeline 负责）。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = _log()

        # 一条直线：任何一步不成立都要么在这里抛 IdentityError，要么写入失败，
        # 两种都直接判失败——UID 是必须拿到的信息，没有中间状态。
        try:
            hardware = hardware_id(context.tasker.controller)
            image = context.tasker.controller.post_screencap().wait().get()
            uid_text = _read_text(context, image, UID_NODE)
            level = _parse_level(_read_text(context, image, LEVEL_NODE))
            rank = _parse_rank(_read_text(context, image, RANK_NODE))
            uid = normalize_uid(uid_text)
            salt = load_or_create_salt()
            prefix = derive_prefix(uid, salt, hardware)
        except IdentityError as exc:
            return _report_failure(context, str(exc))

        if not publish(
            context.tasker.resource, cache_prefix=prefix, level=level, rank=rank
        ):
            return _report_failure(context, f"写 {UID_DATA_NODE} 失败")

        log.info(
            "检查UID: 读到账号，前缀 %s（等级 %s / 勋阶 %s）已写入 %s",
            prefix,
            level,
            rank,
            UID_DATA_NODE,
        )
        return CustomAction.RunResult(success=True)
