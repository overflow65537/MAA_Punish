"""厄愿潮声：读编队之后按角色名判属性。

「读取编队_厄愿潮声」用 ``ReadTeamRoster``（window 模式）把编队窗口三个色位的角色名
落到 ``战斗队伍色位`` 的 ``attach.names``；这里直接取那次结果，按 ``ROLE_ACTIONS`` 的
``metadata`` 元素分判角色属于哪个属性。命中 = 指定色位（缺省红位 = 场上的人 = 主角色）
就是 ``element`` 指定的属性。

参数（``custom_recognition_param``）：

- ``element``：``物理`` / ``火`` / ``雷`` / ``冰`` / ``暗``，必填；
- ``slot``：``R`` / ``B`` / ``Y``，缺省 ``R``。

为什么不在流水线里写死角色名：角色名和属性的对应关系由 ``ROLE_ACTIONS`` 唯一维护，
名字认不准（OCR 裁字、试用标记）也统一走 ``match_role_name`` 归一化，不在 JSON 里抄一份。
"""

from __future__ import annotations

import json
from typing import Any

from maa.context import Context
from maa.custom_recognition import CustomRecognition

from action.basics.ReadTeamRoster import match_role_name
from action.basics.selection.logging_util import get_logger
from action.basics.selection.types import element_of
from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.team import load_team_names_from_context

# ROLE_ACTIONS.metadata 的元素键 → 流水线里的中文属性（秘藏品「本属性」档就按这个认）
ELEMENT_CN = {
    "physical": "物理",
    "fire": "火",
    "ice": "冰",
    "lightning": "雷",
    "dark": "暗",
}

DEFAULT_SLOT = "R"


def _log():
    return get_logger(__name__)


def _parse_param(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    try:
        data = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def role_element(name: Any) -> str:
    """角色名 → 中文属性；认不出角色 / 没有元素信息（nihil 等）返回空串。"""
    full_name = match_role_name(name)
    if not full_name:
        return ""
    return ELEMENT_CN.get(element_of(ROLE_ACTIONS.get(full_name) or {}), "")


class Roguelike2Element(CustomRecognition):
    """指定色位的角色是不是指定属性。"""

    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg) -> Any:
        params = _parse_param(getattr(argv, "custom_recognition_param", None))
        want = str(params.get("element") or "").strip()
        slot = str(params.get("slot") or DEFAULT_SLOT).strip().upper()
        if not want:
            _log().warning("厄愿潮声属性: 没给 element 参数，按不命中处理")
            return None

        names = load_team_names_from_context(context)
        name = str(names.get(slot) or "").strip()
        element = role_element(name)
        if element != want:
            if name:
                _log().debug("厄愿潮声属性: %s 位「%s」是 %s，不是 %s", slot, name, element or "未知", want)
            return None

        _log().info("厄愿潮声属性: %s 位「%s」= %s 属性，命中 %s 档", slot, name, element, want)
        return CustomRecognition.AnalyzeResult(
            box=(0, 0, 100, 100),
            detail={"element": element, "name": name, "slot": slot},
        )
