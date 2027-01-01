"""
MAA_Punish
MAA_Punish pipeline 兑换码程序
作者:overflow65537
"""

import json
import logging
from pathlib import Path

from action.basics.selection.action_guard import guarded
from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

logger = logging.getLogger(__name__)
INPUT_NODE = "输入兑换码"
RECORD_PATH = Path("inv_code.json")


def load_redeemed_codes() -> list[str]:
    """沿用工作目录下的兑换记录。"""
    try:
        with RECORD_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    if data is None:
        return []
    if not isinstance(data, dict) or not isinstance(data.get("inv_code", []), list):
        raise TypeError("兑换码记录格式错误")
    return [str(code) for code in data.get("inv_code", [])]


class CheckRedeemCode(CustomRecognition):
    """只选本轮要输入的码，输入成功后才由 RedeemCode 记录。"""

    def analyze(
        self,
        context: Context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        try:
            params = json.loads(argv.custom_recognition_param or "{}")
            codes = params.get("code") if isinstance(params, dict) else None
            if not isinstance(codes, list) or not codes:
                return None
            consumed = load_redeemed_codes()
        except (OSError, TypeError, ValueError):
            logger.exception("读取兑换码配置或记录失败，跳过兑换")
            return None
        for value in codes:
            if value is None:
                continue
            code = str(value).strip()
            if not code or code in consumed:
                continue
            # 只覆盖当前任务，初次检查就没有待用码时保持静默。
            if not context.override_pipeline(
                {
                    INPUT_NODE: {
                        "action": {"param": {"input_text": code}},
                        "focus": {"Node.Recognition.Succeeded": f"开始兑换 {code}"},
                    },
                    "兑换码_结束": {
                        "focus": {"Node.Recognition.Succeeded": "所有兑换码已兑换"}
                    },
                }
            ):
                logger.error("设置兑换码输入节点失败")
                return None
            return CustomRecognition.AnalyzeResult(
                box=(0, 0, 0, 0),
                detail={"status": "need_redeem", "code": code},
            )
        return None


class RedeemCode(CustomAction):
    """记录刚才输入的码，不重新从列表选取。"""

    @guarded
    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        node = context.get_node_data(INPUT_NODE) or {}
        code = node.get("action", {}).get("param", {}).get("input_text")
        if not code:
            logger.error("没有可标记的兑换码")
            return CustomAction.RunResult(success=False)

        consumed = load_redeemed_codes()
        if code not in consumed:
            consumed.append(code)
            with RECORD_PATH.open("w", encoding="utf-8") as f:
                json.dump({"inv_code": consumed}, f, indent=4)
        return CustomAction.RunResult(success=True)
