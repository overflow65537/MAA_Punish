"""战斗 HUD 横向布局自动适配（异形屏避让 / 新界面）。

异形屏避让（或游戏的「新界面」）会把两侧贴边 HUD 向中心平移：右侧的
攻击 / 闪避 / 大招 / 信号球 / 辅助机 / 锁定 / 换人整体左移，左上血量与
能量条右移；底部居中的核心被动条与顶部居中的敌方血条不动。

资源里的识别 ROI 已扩成同时覆盖标准布局与避让布局；进战首帧再根据
「暂停键模板位置 + 血量文本位置」量出两侧偏移，按既有 zone 映射平移
识别区和固定触点。标准布局量出 0 时不做任何覆盖，行为与之前一致。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from maa.context import Context

from action.basics.InterfaceZone import LoadRoiZone as roi_layout

PAUSE_NODE = "战斗中"
HP_NODE = "检查血量"
ENERGY_NODE = "技能_能量条"
SEARCH_NODE = "索敌"
ACTION_NODE = "攻击"

# 1280×720 标准布局实测基线：暂停模板命中框 x=1191、血量文本左缘 x=25
STD_PAUSE_X = 1191
STD_HP_LEFT = 25
# 小于该值的抖动视为 0，避免模板匹配一两像素误差触发覆盖
SNAP_PX = 8
MAX_SHIFT_PX = 240

# 跟随右侧 HUD 一起平移的 zone（底部居中的 corepass_zone 不动）
RIGHT_ZONES = (
    "atk_zone",
    "dodge_zone",
    "skill_zone",
    "signal_zone",
    "assist_zone",
    "lock_zone",
    "switch_zone",
)
LEFT_NODES = (HP_NODE, ENERGY_NODE)
PAUSE_NODES = (PAUSE_NODE, "战斗中_布局错误")
# 与战斗 HUD 同处底部区域、但不是战斗中的界面节点（战前准备/剧情/对话）：
# 它们不应跟随战斗 HUD 的避让偏移一起平移。
NON_COMBAT_NODES = frozenset(
    {
        "战斗准备_速通",
        "播放剧情",
        "点击作战开始_速通",
        "点击对话",
        "跳过战斗对话_主线",
    }
)


@dataclass(frozen=True)
class BattleLayout:
    """进战首帧量到的 HUD 横向偏移（像素，1280×720 基准）。"""

    right_dx: int = 0
    left_dx: int = 0

    @property
    def shifted(self) -> bool:
        return bool(self.right_dx or self.left_dx)


def _snap(dx: int) -> int:
    if abs(dx) <= SNAP_PX or abs(dx) > MAX_SHIFT_PX:
        return 0
    return dx


def _is_touch_action(context: Context) -> bool:
    """只有触控布局的固定坐标节点需要平移；键盘/自定义键位原样保留。"""
    node = context.get_node_data(ACTION_NODE) or {}
    action = node.get("action") or {}
    if action.get("type") != "Click":
        return False
    return isinstance((action.get("param") or {}).get("target"), list)


def _layout_already_applied(context: Context) -> bool:
    """用户缓存布局（LoadRoiZone）已把非零偏移写到触点上 → 尊重缓存。"""
    for node_name, key in (
        (ACTION_NODE, "target_offset"),
        ("长按攻击", "begin_offset"),
    ):
        node = context.get_node_data(node_name) or {}
        params = (node.get("action") or {}).get("param") or {}
        offset = params.get(key)
        if isinstance(offset, list) and len(offset) >= 2 and (offset[0] or offset[1]):
            return True
    return False


def detect_battle_layout(context: Context, image: Any) -> BattleLayout:
    """从进战画面量两侧 HUD 的横向偏移；量不到时返回全 0（标准布局）。"""
    right_dx = 0
    pause = context.run_recognition(PAUSE_NODE, image)
    if pause and pause.hit and pause.best_result and pause.best_result.box:
        right_dx = _snap(int(pause.best_result.box[0]) - STD_PAUSE_X)

    left_dx = 0
    hp = context.run_recognition(
        HP_NODE,
        image,
        pipeline_override={HP_NODE: {"recognition": {"param": {"only_rec": False}}}},
    )
    if hp and hp.hit and hp.best_result and hp.best_result.box:
        left_dx = _snap(int(hp.best_result.box[0]) - STD_HP_LEFT)
    elif right_dx:
        # 血量一时读不到时，两侧避让量近似对称（实测 +44~48 vs -44~-45）
        left_dx = _snap(-right_dx)
    return BattleLayout(right_dx=right_dx, left_dx=left_dx)


def apply_battle_layout(
    context: Context, layout: BattleLayout
) -> dict[str, Any]:
    """把偏移应用到战斗节点的识别区与点击；标准布局直接跳过。"""
    if not layout.shifted or not _is_touch_action(context):
        return {}

    right_shift = [layout.right_dx, 0, 0, 0]
    left_shift = [layout.left_dx, 0, 0, 0]
    already_applied = _layout_already_applied(context)

    zone_offsets: dict[str, list[int]] = {}
    extra: dict[str, list[int]] = {}
    for node in PAUSE_NODES:
        extra[node] = right_shift
    for node in LEFT_NODES:
        extra[node] = left_shift
    if not already_applied:
        # zone 映射表已覆盖：攻击/闪避/大招/信号球/换人/锁定/辅助机以及各角色识别节点
        zone_offsets = {zone: right_shift for zone in RIGHT_ZONES}
        # 「索敌」在旧版映射表里没有（win32 ClickKey 覆盖导致扫描漏掉），这里显式补上
        extra[SEARCH_NODE] = right_shift

    return roi_layout.apply_zone_offsets(
        context,
        zone_offsets,
        extra_node_offsets=extra,
        exclude_nodes=set(NON_COMBAT_NODES),
    )
