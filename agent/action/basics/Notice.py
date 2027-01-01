"""
MAA_Punish
MAA_Punish 通知
作者:overflow65537
"""

import datetime
import json
from typing import Any

from action.basics.selection.logging_util import get_logger
from maa.context import Context
from maa.custom_action import CustomAction
from maa.resource import Resource

BLACK_CARD_GATE = "记录初始黑卡"


def reset_black_card(resource: Resource) -> None:
    """新一轮任务流重新采样。显式清空初值，防止沿用上次登录的余额。"""
    if not resource.override_pipeline(
        {BLACK_CARD_GATE: {"enabled": True, "attach": {"start_black_card": None}}}
    ):
        get_logger(__name__).warning("初始黑卡复位失败")


def _read_number(context: Context, image: Any, node: str) -> int | None:
    if image is None:
        return None
    result = context.run_recognition(node, image)
    if not result or not result.hit or not result.best_result:
        return None
    text = result.best_result.text.strip()
    return int(text) if text.isdecimal() else None


class Notice(CustomAction):
    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        action = json.loads(argv.custom_action_param).get("action")
        image = context.tasker.controller.post_screencap().wait().get()
        if action == "set_black_card":
            # 即使 OCR 失败也结束首轮采样，不能把领完奖励后的余额当成起点。
            start = _read_number(context, image, "识别黑卡")
            if not context.tasker.resource.override_pipeline(
                {
                    BLACK_CARD_GATE: {
                        "enabled": False,
                        "attach": {"start_black_card": start},
                    }
                }
            ):
                get_logger(__name__).warning("初始黑卡写入失败")
        elif action == "show_black_card" and image is not None:
            node = context.get_node_data(BLACK_CARD_GATE) or {}
            start = node.get("attach", {}).get("start_black_card")
            end = _read_number(context, image, "识别黑卡")
            energy = _read_number(context, image, "识别体力")
            if end is not None:
                self.custom_notify(context, image, f"当前黑卡:{end}")
                if isinstance(start, int):
                    self.custom_notify(context, image, f"收益:{end - start}")
            if energy is not None:
                minutes = max(0, 240 - energy) * 6
                now = datetime.datetime.now(tz=datetime.UTC)
                full = (now + datetime.timedelta(minutes=minutes)).astimezone()
                self.custom_notify(
                    context, image, f"下次体力恢复时间:{full:%Y-%m-%d %H:%M:%S}"
                )

        return CustomAction.RunResult(success=True)

    @staticmethod
    def custom_notify(context: Context, image: Any, msg: str) -> None:
        """复用结算截图触发 focus，不另开子任务。"""
        context.run_recognition(
            "custom通知",
            image,
            {"custom通知": {"focus": {"Node.Recognition.Succeeded": msg}}},
        )
