"""角色策略配置雏形（Phase 2）。

Phase 2 只在 GeneralFight 上验证字段语义；Phase 3 再把注册表外置为数据文件。
字段对应调研文档：手法类型、球策略权重/目标色、QTE 开关、形态球色转换、特殊球。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RoleProfile:
    cls_name: str = "GeneralFight"
    style: str = "general"  # 手法六分类：triple/sequence/timing/stance/guard/general
    ball_target: str = "any"  # red/blue/yellow/any
    ball_strategy: str = "balanced"  # balanced/target_first/hypercompute（Step 3）
    qte_enabled: bool = False  # 换人开关默认关闭，QTE 只作可选增益
    ball_threshold: int = 7  # 球数达到该值才主动凑连消球
    low_hp_percent: int = 30  # 低血应急闪避阈值
    ball_transform: dict[str, str] = field(default_factory=dict)  # 形态→色池/转换
    special_balls: tuple[str, ...] = ()  # 魔魂/影袭/残光等独立识别分支
    # 识别源：template_only=只用角色模板（未标定角色的安全默认）；
    # hsv_aligned=HSV 优先、模板兜底（真机标定过的角色）；auto=HSV 优先。
    # 阈值只在 1280×720 木桩标定过，不能对全部角色无条件生效。
    vision: str = "template_only"

    def __post_init__(self) -> None:
        if self.ball_target not in ("any", "red", "blue", "yellow"):
            raise ValueError(f"非法 ball_target: {self.ball_target}")
        if self.ball_strategy not in ("balanced", "target_first", "hypercompute"):
            raise ValueError(f"非法 ball_strategy: {self.ball_strategy}")
        if self.vision not in ("template_only", "hsv_aligned", "auto"):
            raise ValueError(f"非法 vision: {self.vision}")


def profile_for(cls_name: str) -> RoleProfile:
    """按 cls_name 从 ROLE_ACTIONS 的可选 ``profile`` 字段构建配置（Step 3）。

    注册表未声明 profile 的角色返回默认值；GeneralFight 使用自己的类属性，
    不经过本函数。
    """
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    for role_info in ROLE_ACTIONS.values():
        if role_info.get("cls_name") == cls_name:
            data = dict(role_info.get("profile") or {})
            data.setdefault("cls_name", cls_name)
            return RoleProfile(**data)
    return RoleProfile(cls_name=cls_name)
