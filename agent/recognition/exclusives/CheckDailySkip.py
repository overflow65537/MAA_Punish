"""自定义识别器：全流程模式下，若任务在当前游戏日（05:00刷新）已成功完成则命中并跳过。"""

from __future__ import annotations

import json

from logger_component import LoggerComponent
from maa.custom_recognition import CustomRecognition
from sink.daily_task_recorder import should_skip_task

logger_component = LoggerComponent(__name__)
logger = logger_component.logger


class CheckDailySkip(CustomRecognition):
    def analyze(
        self,
        context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        try:
            param = json.loads(argv.custom_recognition_param or "{}")
            task_name = param.get("task", "")
            if should_skip_task(task_name):
                logger.info(f"[CheckDailySkip] 全流程模式：任务「{task_name}」今日已完成，自动跳过")
                return CustomRecognition.AnalyzeResult(
                    box=(0, 0, 1, 1),
                    detail=f"skip:{task_name}",
                )
        except Exception as e:
            logger.warning(f"[CheckDailySkip] 检查跳过状态异常（已忽略，正常执行）: {e}")
        return None
