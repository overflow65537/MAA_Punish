"""编入成功后的色位记账（§7.3 数据契约）。

只放无状态纯函数，不碰 Context、不碰 IO。

为什么必须返回**三键齐全**的新字典：``override_pipeline`` 对 ``attach`` 是
dict merge，缺键不会清空，而是保留上一次运行（或上一个色位）留下的旧值。
记账契约要求「记账只记实际编入」（R15），所以每个色位写入时都要把 R/Y/B
三个键一起写满，空位用空串表示。
"""

from __future__ import annotations

from collections.abc import Mapping

from action.combat.core.team import TEAM_COLORS

__all__ = ["merge_slot"]


def merge_slot(
    attach: Mapping[str, str] | None,
    slot: str,
    cls_name: str,
) -> dict[str, str]:
    """把 ``slot`` 色位改成 ``cls_name``，返回写满 R/Y/B 的新 attach。

    - ``attach`` 里其它色位原样保留（空串 = 该位无人）；
    - 不认识的键直接丢弃，结果永远只有 R/Y/B 三个键；
    - 不修改传入的 ``attach``；
    - ``slot`` 非法（不在 R/Y/B 内）抛 ``KeyError``。

    色位大小写不敏感（``"r"`` 等价 ``"R"``），值会去掉首尾空白。
    """
    key = str(slot or "").strip().upper()
    if key not in TEAM_COLORS:
        raise KeyError(f"无效色位: {slot!r}")

    roster = {
        color: str((attach or {}).get(color) or "").strip() for color in TEAM_COLORS
    }
    roster[key] = str(cls_name or "").strip()
    return roster
