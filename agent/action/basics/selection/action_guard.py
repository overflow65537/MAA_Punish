"""CustomAction 的统一兜底：异常必须变成"失败"，不能被框架当成成功。

踩过的坑：MaaFramework 的 Python 绑定在自定义动作抛异常时会**返回成功**，
于是 NameError 这种低级错误在任务里表现为"动作成功但什么都没做"。
这里统一兜住，异常 → 记 traceback → ``success=False``。
"""

from __future__ import annotations

import functools
from typing import Any, Callable

from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger


def guarded(run: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(run)
    def wrapper(self: Any, context: Any, argv: Any) -> Any:
        try:
            return run(self, context, argv)
        except Exception:
            get_logger(type(self).__module__).exception(
                "%s 未捕获异常，按失败处理", type(self).__name__
            )
            return CustomAction.RunResult(success=False)

    return wrapper
