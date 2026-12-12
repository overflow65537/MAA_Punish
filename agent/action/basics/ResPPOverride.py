"""
MAA_Punish
MAA_Punish 资源级 pipeline 覆盖（``PPOverride`` 的 resource 版）
作者:overflow65537
"""

import json

from maa.context import Context
from maa.custom_action import CustomAction


class ResPPOverride(CustomAction):
    """resource 级 pipeline 覆盖：patch 跨任务生效。

    param 与 ``PPOverride`` 同形，直接就是 patch。区别只有一个——``PPOverride``
    走 ``context.override_pipeline``，只在本任务内有效；本动作走
    ``tasker.resource.override_pipeline``，改的是 Resource，后续任务都看得见。
    """

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        try:
            param: dict = json.loads(argv.custom_action_param or "{}")
        except (TypeError, ValueError):
            return CustomAction.RunResult(success=False)
        if not isinstance(param, dict):
            return CustomAction.RunResult(success=False)
        if not param:
            return CustomAction.RunResult(success=True)

        return CustomAction.RunResult(
            success=bool(context.tasker.resource.override_pipeline(param))
        )
