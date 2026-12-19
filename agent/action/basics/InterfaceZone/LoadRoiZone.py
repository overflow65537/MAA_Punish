"""
MAA_Punish
MAA_Punish 载入识别区
作者:overflow65537
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from logger_component import LoggerComponent

from action.basics.InterfaceZone.roi_zone_controller import (
    offset_path,
    parse_controller,
    parse_param,
)
from action.basics.InterfaceZone.ReadRoiZone import capture_roi_zones

_ZONE_MAP_PATH = Path(__file__).with_name("combat_roi_zone_map.json")


class LoadRoiZone(CustomAction):
    _OFFSET_EXCLUDED_NODES = frozenset({"战斗中"})

    _ZONE_OFFSET_KEYS: dict[str, str] = {
        "ATK_ROI_ZONE": "atk_zone",
        "DODGE_ROI_ZONE": "dodge_zone",
        "SKILL_ROI_ZONE": "skill_zone",
        "LENS_LOCK_ROI_ZONE": "lock_zone",
        "AUXILIARY_MACHINE_ROI_ZONE": "assist_zone",
        "SINGNAL_BALL_ROI_ZONE": "signal_zone",
        "SWITCH_ROI_ZONE": "switch_zone",
        "CORE_ROI_ZONE": "corepass_zone",
    }

    def __init__(self):
        super().__init__()
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger

    def __getattr__(self, name: str) -> list[str]:
        if name in self._ZONE_OFFSET_KEYS:
            return _get_zone_lists()[name]
        raise AttributeError(name)

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        params = parse_param(argv.custom_action_param)
        controller = parse_controller(params)

        if params.get("from_screen"):
            self.logger.info(
                "LoadRoiZone controller=%s 在布局界面读取识别区",
                controller,
            )
            capture_roi_zones(context, controller)

        self.apply_offsets(context, controller)
        return CustomAction.RunResult(success=True)

    def apply_offsets(self, context: Context, controller: str) -> None:
        offset_file = offset_path(controller)
        if not offset_file.exists():
            self.logger.warning(
                "LoadRoiZone controller=%s 偏移配置不存在 (%s), 跳过加载",
                controller,
                offset_file,
            )
            return

        self.logger.info(
            "LoadRoiZone controller=%s 读取偏移配置 (%s)",
            controller,
            offset_file,
        )

        with open(offset_file, "r", encoding="utf-8") as f:
            offset_data = json.load(f)

        node_zone_map = _get_node_zone_map()
        available = set(context.tasker.resource.node_list)
        overrides: dict[str, Any] = {}
        for node_name, offset_key in node_zone_map.items():
            if node_name in self._OFFSET_EXCLUDED_NODES or node_name not in available:
                continue

            zone_offset = self._get_zone_offset(offset_data, offset_key)
            if zone_offset is None:
                continue

            # 只在载入布局时处理，保留当前资源对识别区域和动作的覆盖。
            node = context.get_node_data(node_name)
            if node and (patch := _offset_patch(node, zone_offset)):
                overrides[node_name] = patch

        if overrides:
            context.override_pipeline(overrides)
            self.logger.info(
                "LoadRoiZone controller=%s 本次覆盖 %d 个节点 (%s):\n%s",
                controller,
                len(overrides),
                offset_file,
                json.dumps(overrides, ensure_ascii=False, indent=2),
            )
        else:
            self.logger.info("LoadRoiZone 本次无覆盖内容")

    @staticmethod
    def _get_zone_offset(offset_data: dict, offset_key: str) -> list[int] | None:
        zone = offset_data.get(offset_key)
        if not isinstance(zone, dict):
            return None
        if not zone.get("hit"):
            return None
        offset = zone.get("offset")
        if (
            not isinstance(offset, list)
            or len(offset) != 4
            or not all(isinstance(v, (int, float)) for v in offset)
        ):
            return None
        return [int(v) for v in offset]


def _offset_patch(node: dict, offset: list[int]) -> dict:
    """识别区域和固定触点各自偏移。引用的节点由映射表独立处理。"""
    patch = {}
    shift = [offset[0], offset[1], 0, 0]

    # 采色窗口小到只有两行，不能把整个控件的宽高变化加到每个采样点上。
    def roi_offset(reco: dict) -> list[int]:
        return shift if reco.get("type") == "ColorMatch" else offset

    reco = node.get("recognition", {})
    recognition = reco.get("param", {})
    roi = recognition.get("roi")
    if isinstance(roi, list) and any(roi):
        patch["recognition"] = {"param": {"roi_offset": roi_offset(reco)}}

    for key in ("all_of", "any_of"):
        if key not in recognition:
            continue
        parts = deepcopy(recognition[key])
        changed = False
        for part in parts:
            if isinstance(part, dict):
                child = part.get("recognition", {})
                params = child.get("param", {})
                if isinstance(params.get("roi"), list):
                    params["roi_offset"] = roi_offset(child)
                    changed = True
        if changed:
            patch["recognition"] = {"param": {key: parts}}

    # 点击、按下和原地长按只平移，区域宽高变化不能把固定触点变成随机区域。
    action = node.get("action", {}).get("param", {})
    if isinstance(action.get("target"), list):
        patch["action"] = {"param": {"target_offset": shift}}
    elif isinstance(action.get("begin"), list) and isinstance(action.get("end"), list):
        patch["action"] = {"param": {"begin_offset": shift, "end_offset": shift}}
    return patch


def apply_zone_offsets(
    context: Context,
    zone_offsets: dict[str, list[int]],
    *,
    extra_node_offsets: dict[str, list[int]] | None = None,
    exclude_nodes: set[str] | None = None,
) -> dict[str, Any]:
    """按 zone 偏移表覆盖战斗节点；extra_node_offsets 直接按节点名指定偏移。

    与 ``apply_offsets``（用户缓存的界面布局）共用同一套 ``_offset_patch``：
    识别区加 roi_offset、固定触点加 target_offset/begin_offset，键盘键位不动。
    """
    overrides: dict[str, Any] = {}
    available = set(context.tasker.resource.node_list)
    excluded = exclude_nodes or set()
    for node_name, offset_key in _get_node_zone_map().items():
        if node_name in LoadRoiZone._OFFSET_EXCLUDED_NODES or node_name not in available:
            continue
        if node_name in excluded:
            continue
        zone_offset = zone_offsets.get(offset_key)
        if zone_offset is None:
            continue
        node = context.get_node_data(node_name)
        if node and (patch := _offset_patch(node, zone_offset)):
            overrides[node_name] = patch

    for node_name, node_offset in (extra_node_offsets or {}).items():
        if node_name not in available:
            continue
        node = context.get_node_data(node_name)
        if node and (patch := _offset_patch(node, node_offset)):
            overrides[node_name] = patch

    if overrides:
        context.override_pipeline(overrides)
    return overrides


@lru_cache(maxsize=1)
def _load_zone_map_file() -> dict[str, Any]:
    if not _ZONE_MAP_PATH.is_file():
        raise FileNotFoundError(
            f"缺少 {_ZONE_MAP_PATH.name}，请运行 tools/gen_combat_roi_zone_map.py 生成"
        )
    with open(_ZONE_MAP_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{_ZONE_MAP_PATH.name} 格式无效")
    return data


@lru_cache(maxsize=1)
def _get_node_zone_map() -> dict[str, str]:
    raw = _load_zone_map_file().get("node_zone_map", {})
    if not isinstance(raw, dict):
        raise ValueError(f"{_ZONE_MAP_PATH.name} 缺少 node_zone_map")
    return {str(name): str(zone_key) for name, zone_key in raw.items()}


@lru_cache(maxsize=1)
def _get_zone_lists() -> dict[str, list[str]]:
    attr_by_key = {
        offset_key: attr for attr, offset_key in LoadRoiZone._ZONE_OFFSET_KEYS.items()
    }
    lists: dict[str, list[str]] = {
        attr: [] for attr in LoadRoiZone._ZONE_OFFSET_KEYS
    }
    for node_name, offset_key in sorted(_get_node_zone_map().items()):
        attr = attr_by_key.get(offset_key)
        if attr is not None:
            lists[attr].append(node_name)
    return lists
