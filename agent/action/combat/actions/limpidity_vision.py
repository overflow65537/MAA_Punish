"""霁梦专属视觉判据（角色层）。

2026-12-05 真机标定（1280×720 窗口 + MAA Win32），详见
docs/霁梦角色逻辑改造.md 与 docs/战双战斗机制调研.md §18。

本文件只放**角色特有知识**：
- 形态映射（全蓝=潜梦 / 含红黄=常态）——映射表由角色注入通用判定框架
- 白球计数使用 Pipeline「检查核心球_霁梦」整排模板匹配

通用机制（能量条数值化、形态判定框架）在 actions/energy_vision.py
与 actions/form_vision.py。
"""

from __future__ import annotations

__all__ = [
    "FORM_P1",
    "FORM_P2",
    "LIMPIDITY_FORM_MAP",
    "detect_form",
]

FORM_P1 = "P1"
FORM_P2 = "P2"

# 形态判定映射（角色知识）：通用框架按此表判定
LIMPIDITY_FORM_MAP: dict[str, str] = {
    "all_blue": FORM_P2,  # 全蓝 = 潜梦形态（官方：一段大后红黄一比一转蓝）
    "any_red_yellow": FORM_P1,  # 含红/黄 = 常态形态
}


def detect_form(ball_sequence) -> str | None:
    """霁梦形态判定（全蓝=潜梦 / 含红黄=常态）。"""
    from action.combat.actions.form_vision import detect_form as _detect

    return _detect(ball_sequence, LIMPIDITY_FORM_MAP)
