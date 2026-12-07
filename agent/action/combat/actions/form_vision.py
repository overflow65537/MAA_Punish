"""角色形态判定（通用层，映射驱动）。

很多角色在特定条件下切换形态（霁梦一段大后进入潜梦、炽焰重炮开镜等），
形态切换会同时改变**资源池、键位坐标与 UI 语义**，因此状态机必须显式
区分形态。

本模块只提供**判定框架**（通用机制），「什么颜色算哪种形态」属于角色知识，
由各角色注入映射表。

用法::

    FORM_MAP = {"all_blue": "P2", "has_warm": "P1"}
    form = detect_form(snapshot.ball_sequence, FORM_MAP)
"""

from __future__ import annotations

__all__ = ["detect_form", "detect_form_by_rules"]

# all_<color> 规则的最少有效槽数：只有 1 个槽被判成该色、其余为空时，
# 多半是识别噪声（例如霁梦 P1 下镜刃球图标被误判成蓝球），
# 不能据此切换形态——形态切换会清空玲珑心/飞刃等已攒资源。
_MIN_SLOTS_FOR_ALL_RULE = 4


def detect_form(ball_sequence, form_map: dict[str, str]) -> str | None:
    """按映射表判定形态。

    :param ball_sequence: 颜色序列（"red"/"yellow"/"blue"/None）
    :param form_map: 规则名 → 形态名。可用规则：
        - ``all_<color>``：全部球都是该颜色（例：``all_blue``）
        - ``has_<color>``：含该颜色（例：``has_red``）
        - ``any_<color1>_<color2>``：含其中任一颜色（例：``any_red_yellow``）
    :return: 形态名；无法判定返回 None
    """
    raw = list(ball_sequence or ())
    colors = [c for c in raw if c]
    if not colors:
        return None
    for rule, form_name in form_map.items():
        parts = rule.split("_")
        if parts[0] == "all" and len(parts) == 2:
            # 必须有足够多的**有效**槽位，避免单槽噪声触发形态切换
            if (
                len(colors) >= _MIN_SLOTS_FOR_ALL_RULE
                and all(c == parts[1] for c in colors)
            ):
                return form_name
        elif parts[0] == "has" and len(parts) == 2:
            if any(c == parts[1] for c in colors):
                return form_name
        elif parts[0] == "any" and len(parts) >= 3:
            wanted = set(parts[1:])
            if wanted & set(colors):
                return form_name
    return None


def detect_form_by_rules(
    ball_sequence,
    rules: list[tuple[str, str]],
) -> str | None:
    """按有序规则列表判定形态（第一个命中即返回）。

    :param ball_sequence: 颜色序列
    :param rules: [(判定函数名, 形态名)]，判定函数接受颜色列表
    """
    colors = [c for c in (ball_sequence or ()) if c]
    if not colors:
        return None
    for checker, form_name in rules:
        if checker == "all_blue":
            if (
                len(colors) >= _MIN_SLOTS_FOR_ALL_RULE
                and all(c == "blue" for c in colors)
            ):
                return form_name
        elif checker == "has_warm":
            if any(c in ("red", "yellow") for c in colors):
                return form_name
    return None
