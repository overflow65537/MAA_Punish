# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 战斗中识别当前角色（复用 Pipeline「检查角色」）
作者:overflow65537
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from maa.context import Context

from action.combat.config.LoadSetting import ROLE_ACTIONS

logger = logging.getLogger(__name__)

# 「检查角色」节点：TemplateMatch + 攻击键 ROI，定义在 Auto_Battle.jsonc。
# 每个「有专属逻辑」的 cls 另有一个静态节点 ``检查角色_<Cls>``，手工维护在
# resource/base/pipeline/Auto_Battle/Check_Characters_Skill/_Role_Check.jsonc
# （agent/tests/test_role_check_nodes_json.py 校验它与 LoadSetting 一致）。
# 走静态节点是为了绕开「每次 run_recognition 带 override 都要重解析节点」（实测 ~28ms，
# 而模板匹配本身只有 3~7ms）。Maa 不接受用 override 动态新建节点，所以必须落成文件。
ROLE_CHECK_NODE = "检查角色"
_ROLE_CHECK_NODE_PREFIX = "检查角色_"
_ROLE_CHECK_THRESHOLD = 0.8
# 探测静态节点是否可用时随意取一个稳定存在的 cls
_PROBE_CLS = "InverseCrown"

_role_nodes_available: bool | None = None


def role_check_node_name(cls_name: str) -> str:
    return f"{_ROLE_CHECK_NODE_PREFIX}{cls_name}"


def _probe_role_nodes(context: Context) -> bool:
    """静态节点是否真的存在（每个进程只探一次，之后走缓存）。"""
    global _role_nodes_available
    if _role_nodes_available is not None:
        return _role_nodes_available
    node = context.get_node_data(role_check_node_name(_PROBE_CLS)) or {}
    param = (
        (node.get("recognition") or {}).get("param") if isinstance(node, dict) else None
    )
    _role_nodes_available = isinstance(param, dict) and bool(param.get("template"))
    if not _role_nodes_available:
        logger.warning(
            "静态识别节点 %s 不存在，退回逐次 pipeline_override 路径（每条多 ~28ms）",
            role_check_node_name(_PROBE_CLS),
        )
    return _role_nodes_available


def reset_role_nodes_probe() -> None:
    """测试用：清掉「静态节点可用性」缓存。"""
    global _role_nodes_available
    _role_nodes_available = None


def _normalize_attack_templates(raw: Any) -> list[Any]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [raw]
    return list(raw)


def attack_templates_for_cls(cls_name: str) -> list[Any]:
    """按 cls_name 取 attack_template；未找到返回空列表。"""
    if cls_name == _GENERIC_CLS:
        # 多个角色共用 GeneralFight，无单一 cls 级模板；勿取 ROLE_ACTIONS 中「第一个通用」误判
        return []
    for role_info in ROLE_ACTIONS.values():
        if role_info.get("cls_name") == cls_name:
            return _normalize_attack_templates(role_info.get("attack_template"))
    return []


def match_attack_template(
    context: Context, image: Any, templates: list[Any], *, cls_name: str | None = None
) -> bool:
    """用给定 attack_template 列表匹配当前画面。

    给了 ``cls_name`` 且静态节点可用时走 ``检查角色_<Cls>``（不带 override，快）；
    否则退回逐次 ``pipeline_override``。
    """
    if not templates:
        return False
    if cls_name and _probe_role_nodes(context):
        result = context.run_recognition(role_check_node_name(cls_name), image)
        return bool(result and result.hit)
    result = context.run_recognition(
        entry=ROLE_CHECK_NODE,
        image=image,
        pipeline_override={
            ROLE_CHECK_NODE: {
                "recognition": {
                    "param": {
                        "template": templates,
                        "threshold": [_ROLE_CHECK_THRESHOLD] * len(templates),
                    },
                }
            },
        },
    )
    return bool(result and result.hit)


def is_cls_on_field(context: Context, image: Any, cls_name: str) -> bool:
    """仅匹配指定 cls 的 attack_template，判断该角色是否在场。"""
    return match_attack_template(
        context, image, attack_templates_for_cls(cls_name), cls_name=cls_name
    )


_DODGE_NODE = "检查闪避"


def is_dodge_button_visible(context: Context, image: Any) -> bool:
    """战斗 HUD 闪避键是否可见。不可见时 attack_template 也不可靠。"""
    result = context.run_recognition(_DODGE_NODE, image)
    return bool(result and result.hit)


_GENERIC_CLS = "GeneralFight"


def _partition_role_entries() -> tuple[
    list[tuple[str, dict]], list[tuple[str, dict]]
]:
    dedicated: list[tuple[str, dict]] = []
    generic: list[tuple[str, dict]] = []
    for role_name, role_info in ROLE_ACTIONS.items():
        templates = _normalize_attack_templates(role_info.get("attack_template"))
        if not templates:
            continue
        cls_name = str(role_info.get("cls_name", _GENERIC_CLS))
        bucket = generic if cls_name == _GENERIC_CLS else dedicated
        bucket.append((role_name, role_info))
    return dedicated, generic


def _unique_cls(names: Sequence[str] | None) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for cls_name in names or ():
        key = str(cls_name or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def ordered_role_entries(
    *,
    prefer_cls: Sequence[str] | None = None,
    skip_cls: Sequence[str] | None = None,
    dedicated_only: bool = False,
    restrict_cls: Sequence[str] | None = None,
) -> list[tuple[str, dict]]:
    """
    角色模板扫描顺序：prefer_cls 先于其余专属，再通用。

    skip_cls 整段跳过（例如本次已对当前角色做过 is_cls_on_field）。
    dedicated_only 只保留专属 cls（有独立战斗逻辑的角色）—— 泛用角色打法与通用作战
    完全一致，扫它们只会让扫描条数翻倍，没有任何收益。
    restrict_cls 只在这些 cls 里认（死亡换人时只认编队内角色），给了就绝不越界。
    """
    dedicated, generic = _partition_role_entries()
    catalog = dedicated if dedicated_only else dedicated + generic
    if restrict_cls is not None:
        allow = set(_unique_cls(restrict_cls))
        catalog = [
            (name, info)
            for name, info in catalog
            if str(info.get("cls_name", _GENERIC_CLS)) in allow
        ]
    skip = set(_unique_cls(skip_cls))
    prefer = [cls_name for cls_name in _unique_cls(prefer_cls) if cls_name not in skip]

    ordered: list[tuple[str, dict]] = []
    seen_names: set[str] = set()

    def take_cls(cls_name: str) -> None:
        for name, info in catalog:
            if name in seen_names:
                continue
            if str(info.get("cls_name", _GENERIC_CLS)) != cls_name:
                continue
            ordered.append((name, info))
            seen_names.add(name)

    for cls_name in prefer:
        take_cls(cls_name)

    for name, info in catalog:
        if name in seen_names:
            continue
        if str(info.get("cls_name", _GENERIC_CLS)) in skip:
            continue
        ordered.append((name, info))
        seen_names.add(name)
    return ordered


def detect_current_role(
    context: Context,
    image: Any,
    *,
    on_tick: Callable[[], Any] | None = None,
    prefer_cls: Sequence[str] | None = None,
    skip_cls: Sequence[str] | None = None,
    dedicated_only: bool = True,
    restrict_cls: Sequence[str] | None = None,
) -> tuple[str, str]:
    """
    按 attack_template 模板匹配当前上场角色。

    默认只扫专属 cls（有独立战斗逻辑的角色）：泛用角色打法与通用作战完全一样，扫它们
    没有任何收益，只会让扫描条数从 22 条涨到 39 条、把每个 tick 拖长一倍。
    prefer_cls 会插到扫描队列最前（上次识别 / 队友），skip_cls 跳过已查过的 cls。
    restrict_cls 把候选限制在给定 cls（死亡换人只查编队内角色，≤3 条模板就扫完）。
    on_tick 会在每次模板匹配前调用（如盲发普攻，避免识别空转）。

    :return: (展示名, cls_name)
    """
    for role_name, role_info in ordered_role_entries(
        prefer_cls=prefer_cls,
        skip_cls=skip_cls,
        dedicated_only=dedicated_only,
        restrict_cls=restrict_cls,
    ):
        if on_tick is not None:
            on_tick()
        templates = _normalize_attack_templates(role_info.get("attack_template"))
        cls_name = str(role_info.get("cls_name", _GENERIC_CLS))
        if match_attack_template(context, image, templates, cls_name=cls_name):
            display = str(role_info.get("name") or role_name)
            return display, cls_name
    return "未知", _GENERIC_CLS


def is_switch_arrived(context: Context, image: Any, target_cls: str) -> bool:
    """
    切人到位判定：只匹配目标 cls 的 attack_template，未命中视为未到位。

    泛用目标（GeneralFight 等没有 attack_template 的 cls）比不出「切没切过去」，
    调用方走 QTE 消失判定（switch._switch_generic_target），不要在这里乱扫全表。
    """
    if not target_cls:
        return False
    return is_cls_on_field(context, image, target_cls)
