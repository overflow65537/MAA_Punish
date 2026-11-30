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
MAA_Punish 选择角色
作者:overflow65537

attach / custom_action_param 可选 weight_mode：
- standard：滑动识别角色后按战力、属性、代数等计算权重并配队。
- exclusive（自行选择角色 / 排他）：跳过识别与权重，直接按 pick 名单查找并编入；不含试用角色。
  pick 首个角色固定编入主C（红位），其余按角色类型补装甲/支援位；同一角色只编入一次。
  须在任务 JSON 的 attach 中显式设置，不会自动启用。
"""

import time
from maa.context import Context
from maa.custom_action import CustomAction
from maa.define import TemplateMatchResult, OCRResult, ColorMatchResult
import datetime
import json
import os
from pathlib import Path
import numpy


from action.combat.config import ROLE_ACTIONS
from action.combat.core.team import (
    TEAM_COLORS,
    TEAM_ROSTER_NODE,
    publish_team_roster,
    roster_from_role_selection,
)
from action.basics import role_cache_policy as cache_policy
from logger_component import LoggerComponent


_SELECTION_MODE_TABLE: dict[str, dict] = {
    "standard": {
        "roguelike_equivalent": None,
        "scan_then_return": False,
        "default_max_try": 15,
    },
    "cache_refresh": {
        "roguelike_equivalent": None,
        "scan_then_return": True,
        "default_max_try": 15,
    },
    "roguelike_1": {
        "roguelike_equivalent": 1,
        "scan_then_return": False,
        "default_max_try": 1,
    },
    "roguelike_2": {
        "roguelike_equivalent": 2,
        "scan_then_return": False,
        "default_max_try": 1,
    },
    "roguelike_3": {
        "roguelike_equivalent": 3,
        "scan_then_return": False,
        "default_max_try": 5,
    },
    "roguelike_4": {
        "roguelike_equivalent": 4,
        "scan_then_return": False,
        "default_max_try": 1,
    },
}

# 肉鸽3（矩阵循生）内建角色列表：不扫描、不查缓存，直接用此列表构建角色数据
_ROGUELIKE3_ROLE_NAMES = ["终焉", "超刻", "深痕", "深谣", "囚影", "启明", "誓焰"]


def pick_best_power(samples: list[int | None]) -> int | None:
    """同一角色多个命中位置的战力读数里取最大值。

    同一张角色立牌会被模板匹配出多个相邻位置（同页抖动几像素，或本体/试用两张
    同头像的卡），战力 OCR 的 ROI 跟着 box 走，box 偏一点就只能读到被裁短的数
    （7408 → 7 / 740），甚至一个数字都读不到。这里只做"读到的值只往大覆盖"：
    多个命中里取最大值，读不到（None / 0）不参与比较。

    例：`[7, 7408, None, 58, 740]` → `7408`；`[None, None]` → `None`。
    """
    values = [v for v in samples if isinstance(v, int) and v > 0]
    return max(values) if values else None


def merge_role_power(current: int | None, new: int | None) -> int | None:
    """合并同一角色两次读数（跨页/跨扫描）：只覆盖更大的值，未知值不覆盖已知值。"""
    if not new:
        return current
    if not current:
        return new
    return max(current, new)


class RoleSelection(CustomAction):
    _CACHE_EXCLUDE_METADATA_KEYS = frozenset({"generation"})

    def __init__(self):
        super().__init__()
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger
        self._cache_prefix = ""
        self._refresh_hour = cache_policy.DEFAULT_REFRESH_HOUR

    def _cache_path(self) -> Path:
        return cache_policy.cache_path(self._cache_prefix)

    @classmethod
    def _cache_entry_from_metadata(cls, metadata: dict) -> dict:
        """扫描写入缓存：仅保留元素分等运行时字段，不含 generation。"""
        if not isinstance(metadata, dict):
            return {}
        return {
            k: v
            for k, v in metadata.items()
            if k not in cls._CACHE_EXCLUDE_METADATA_KEYS
        }

    @classmethod
    def _strip_generation_from_roles(cls, role: dict) -> dict:
        cleaned: dict = {}
        for name, info in role.items():
            if not isinstance(info, dict):
                cleaned[name] = info
                continue
            cleaned[name] = {
                k: v for k, v in info.items() if k not in cls._CACHE_EXCLUDE_METADATA_KEYS
            }
        return cleaned

    @staticmethod
    def _generation_from_config(role_name: str) -> int | float:
        base_name = role_name.replace("[试用]", "")
        metadata = ROLE_ACTIONS.get(base_name, {}).get("metadata", {})
        if isinstance(metadata, dict):
            return metadata.get("generation", 0)
        return 0

    @classmethod
    def _build_roguelike3_role_data(cls) -> dict:
        """肉鸽3：从内建角色列表构建角色数据，不扫描、不查缓存。"""
        role: dict = {}
        for short_name in _ROGUELIKE3_ROLE_NAMES:
            for full_name, action in ROLE_ACTIONS.items():
                if action.get("name") == short_name:
                    metadata = action.get("metadata", {})
                    if not isinstance(metadata, dict):
                        metadata = {}
                    role[full_name] = {
                        **cls._cache_entry_from_metadata(metadata),
                        "power": 0,
                    }
                    break
        return role

    def _current_week(self) -> int:
        return datetime.date.today().isocalendar().week

    def _load_cache(self, update_frequency: str) -> dict | None:
        cache_path = self._cache_path()
        cache_data = cache_policy.read_cache_data(cache_path)
        freq = cache_policy.normalize_frequency(update_frequency)
        cache_prefix_source = cache_policy.resolve_cache_prefix_source(
            cache_data=cache_data
        )
        if not cache_policy.is_focus_usable(cache_data, freq):
            if cache_data is None:
                self.logger.info(
                    "角色缓存文件不存在或无法解析, cache_path=%s, cache_file=%s, "
                    "cache_prefix=%r, cache_prefix_source=%s, update_frequency=%s",
                    cache_path,
                    cache_path.name,
                    self._cache_prefix,
                    cache_prefix_source,
                    freq,
                )
            elif cache_policy.get_focus(cache_data) is None:
                self.logger.info(
                    "角色缓存 focus 缺失或为空, cache_path=%s, cache_file=%s, "
                    "cache_prefix=%r, cache_prefix_source=%s, update_frequency=%s",
                    cache_path,
                    cache_path.name,
                    self._cache_prefix,
                    cache_prefix_source,
                    freq,
                )
            else:
                self.logger.info(
                    f"角色缓存未在有效期内, update_frequency={freq!r}"
                )
            return None
        focus = cache_policy.get_focus(cache_data)
        if focus is None:
            return None
        return self._strip_generation_from_roles(focus)

    def _get_role_element_task(self, role_dict: dict, role_name: str) -> str | None:
        base_role_name = role_name.replace("[试用]", "")
        role_action = role_dict.get(base_role_name, {})
        metadata = role_action.get("metadata", {})
        if not isinstance(metadata, dict):
            return None

        element_task_map = {
            "physical": "打开物理属性",
            "fire": "打开火属性",
            "ice": "打开冰属性",
            "lightning": "打开雷属性",
            "dark": "打开暗属性",
            "nihil": "打开空属性",
        }

        matched_task = None
        matched_score = float("-inf")
        for element_key, task_name in element_task_map.items():
            score = metadata.get(element_key)
            if isinstance(score, (int, float)) and score > matched_score:
                matched_task = task_name
                matched_score = score

        return matched_task

    @staticmethod
    def _normalize_exclusive_name(name: str) -> str:
        """排他模式仅使用正式角色名，去掉可能误配的试用后缀。"""
        return name.replace("[试用]", "").strip()

    @staticmethod
    def _role_type_key(role_name: str) -> str:
        base_name = role_name.replace("[试用]", "").strip()
        role_type_value = ROLE_ACTIONS.get(base_name, {}).get("type", "")
        return str(role_type_value).lower()

    @staticmethod
    def _is_attacker_only_candidates(
        candidates: list[tuple[str, float, str, str, bool]],
    ) -> bool:
        return bool(candidates) and all(item[2] == "attacker" for item in candidates)

    def _single_attacker_team(
        self, candidates: list[tuple[str, float, str, str, bool]]
    ) -> dict:
        attackers = [c for c in candidates if c[2] == "attacker"]
        attackers.sort(key=lambda item: item[1], reverse=True)
        top = attackers[0]
        self.logger.info("角色库仅有进攻型，只编入一名角色: %s", top[0])
        return {
            "attacker": {"name": top[0], "weight": top[1]},
            "tank": {"name": None, "weight": 0},
            "support": {"name": None, "weight": 0},
        }

    def _finalize_team_selection(
        self,
        best: dict,
        candidates: list[tuple[str, float, str, str, bool]],
        *,
        need_multi: bool,
    ) -> dict:
        if need_multi and self._is_attacker_only_candidates(candidates):
            return self._single_attacker_team(candidates)
        if not need_multi:
            return {
                "attacker": best["attacker"],
                "tank": {"name": None, "weight": 0},
                "support": {"name": None, "weight": 0},
            }
        return best

    @staticmethod
    def _template_match_hits(result) -> list[TemplateMatchResult]:
        """同页多实例时优先用 all_results；filtered_results 受 index 影响可能只有一条。"""
        for candidates in (result.all_results, result.filtered_results):
            hits = [r for r in candidates if isinstance(r, TemplateMatchResult)]
            if hits:
                return hits
        if isinstance(result.best_result, TemplateMatchResult):
            return [result.best_result]
        return []

    def _team_from_exclusive_pick(
        self, pick: list, need_multi: bool
    ) -> dict[str, str | None]:
        """按 pick 名单排出三个色位，同一角色最多占一个色位。

        首个 pick 固定编入主C（红位）：红位必须有人才能进战，用户为这一场挑的
        第一个角色就是场上角色，和它本身是进攻/装甲/支援型无关。
        其余 pick 按角色类型补装甲（黄）/支援（蓝）位；补不进的不编入，只记一条
        日志。

        不能先按类型归位、再用 ``names[0]`` 回填主C：支援/装甲型角色会先落到
        自己的色位，随后被回填成主C，同一角色同时占两个色位——第二个色位每次
        都要空找一轮 ``max_try`` 才失败，配队结果还会写成"支援=主C=同一人"
        （现场：pick=['布偶熊·骇影'] → 支援=主C=布偶熊·骇影）。
        """
        names: list[str] = []
        for entry in pick:
            if not isinstance(entry, str) or not entry.strip():
                continue
            name = self._normalize_exclusive_name(entry)
            # 同一角色重复出现（含本体 + [试用] 后缀）只认第一次
            if name and name not in names:
                names.append(name)
        if not names:
            return {"attacker": None, "tank": None, "support": None}

        team: dict[str, str | None] = {
            "attacker": names[0],
            "tank": None,
            "support": None,
        }
        if not need_multi:
            return team

        skipped: list[str] = []
        for name in names[1:]:
            role_type = self._role_type_key(name)
            if role_type in ("tank", "support") and team[role_type] is None:
                team[role_type] = name
            else:
                skipped.append(name)
        if skipped:
            self.logger.info(
                "排他模式: 主C 固定为 %s, 其余 pick 不再编入: %s",
                names[0],
                "、".join(skipped),
            )
        return team

    def _publish_combat_team_roster(
        self,
        context: Context,
        attacker: str | None,
        tank: str | None,
        support: str | None,
        *,
        need_multi: bool,
        roguelike_equivalent: int | None,
    ) -> None:
        """战前配队完成后写入战斗队伍色位，供 CombatTask 读取。"""
        if not need_multi or roguelike_equivalent is not None:
            tank = None
            support = None
        roster = roster_from_role_selection(attacker, tank, support)
        publish_team_roster(context, roster)
        attach = {
            color: str(roster.get(color, "")).strip() for color in TEAM_COLORS
        }
        self.logger.debug("%s attach: %s", TEAM_ROSTER_NODE, attach)
        unmapped = [
            label
            for label, name, cls_name in (
                ("主C", attacker, attach["R"]),
                ("装甲", tank, attach["Y"]),
                ("支援", support, attach["B"]),
            )
            if name and not cls_name
        ]
        if unmapped:
            self.logger.warning(
                "队伍色位未匹配到战斗策略: %s（该位按无人处理）", "、".join(unmapped)
            )
        # 选人完成后只播报一次队伍，战斗内不再逐场打印队伍快照
        team_line = (
            f"队伍构成: 支援={support or '无'} "
            f"主C={attacker or '无'} 装甲={tank or '无'}"
        )
        self.logger.info(team_line)
        self.send_msg(context, team_line)

    def _consume_cage_for_role(
        self, role_name: str, update_frequency: str
    ) -> None:
        role = self._load_cache(update_frequency) or {}
        role_key = role_name if role_name in role else role_name.replace("[试用]", "")
        if role_key not in role:
            role[role_key] = {}
        role[role_key]["cage"] = 0
        self.logger.info(f"{role_key} 编入成功, 清除囚笼次数")
        self.save_cache(role, update_frequency)

    def _abort_pick_not_found(
        self,
        context: Context,
        role_name: str | None,
        *,
        notified: bool = False,
    ) -> None:
        if context.tasker.stopping:
            self.logger.info("收到停止信号, 跳过未找到角色的 abort 流程")
            return
        time.sleep(0.5)
        if context.tasker.stopping:
            self.logger.info("收到停止信号, 跳过未找到角色的 abort 流程")
            return
        if not notified:
            msg = f"未找到{role_name}" if role_name else "未指定出战角色"
            self.send_msg(context, msg)
            if context.tasker.stopping:
                return
        context.run_task("返回主菜单")
        if context.tasker.stopping:
            return
        context.run_action("停止任务")

    def _run_exclusive_pick(
        self,
        context: Context,
        *,
        pick: list,
        need_multi: bool,
        cage: bool,
        roguelike_equivalent: int | None,
        update_frequency: str,
    ) -> CustomAction.RunResult:
        """排他模式：不扫描、不算权重，直接按 pick 查找角色。"""
        role_dict = ROLE_ACTIONS.copy()
        find_max_try = 16 if roguelike_equivalent is None else 5
        team = self._team_from_exclusive_pick(pick, need_multi)
        attacker_name = team["attacker"]
        tank_name = team["tank"]
        support_name = team["support"]

        self.logger.info(f"排他模式直接选人: pick={pick}")

        if not attacker_name:
            self.logger.warning("排他模式 pick 为空或未解析出首发角色")
            self._abort_pick_not_found(context, None)
            return CustomAction.RunResult(success=True)

        if not self.find_role(
            context, role_dict, attacker_name, find_max_try, allow_trial=False
        ):
            self._abort_pick_not_found(context, attacker_name, notified=True)
            return CustomAction.RunResult(success=True)

        if roguelike_equivalent is None and cage:
            self._consume_cage_for_role(attacker_name, update_frequency)
        context.run_task("编入队伍")

        if need_multi and roguelike_equivalent is None:
            if tank_name:
                context.run_task("打开黄色位置")
                if self.find_role(
                    context, role_dict, tank_name, allow_trial=False
                ):
                    if cage:
                        self._consume_cage_for_role(tank_name, update_frequency)
                    context.run_task("编入队伍")
                else:
                    time.sleep(0.5)
                    context.run_task("返回")

            if support_name:
                context.run_task("打开蓝色位置")
                if self.find_role(
                    context, role_dict, support_name, allow_trial=False
                ):
                    if cage:
                        self._consume_cage_for_role(support_name, update_frequency)
                    context.run_task("编入队伍")
                else:
                    time.sleep(0.5)
                    context.run_task("返回")

        self._publish_combat_team_roster(
            context,
            attacker_name,
            tank_name,
            support_name,
            need_multi=need_multi,
            roguelike_equivalent=roguelike_equivalent,
        )
        return CustomAction.RunResult(success=True)

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        param = json.loads(argv.custom_action_param) if argv.custom_action_param else {}
        if param is None:
            param = {}

        node_data = context.get_node_data(argv.node_name) or {}
        attach: dict = node_data.get("attach", {}) or {}
        self._cache_prefix = cache_policy.resolve_cache_prefix(attach, param)
        if self._cache_prefix:
            self.logger.info(f"多账号缓存前缀: {self._cache_prefix!r}")

        selection_mode: str = (
            attach["selection_mode"]
            if "selection_mode" in attach
            else param.get("selection_mode", "standard")
        )
        need_multi: bool = (
            bool(attach["need_multi"])
            if "need_multi" in attach
            else bool(param.get("need_multi", False))
        )

        mode_cfg = _SELECTION_MODE_TABLE.get(selection_mode, _SELECTION_MODE_TABLE["standard"])
        roguelike_equivalent: int | None = mode_cfg["roguelike_equivalent"]
        scan_then_return: bool = mode_cfg["scan_then_return"]

        pick: list = attach.get("pick", []) or param.get("pick", []) or []
        cage: bool = bool(attach.get("cage", False))
        need_element: str = attach.get("need_element", "") or ""
        max_try: int = int(attach.get("max_try", mode_cfg["default_max_try"]))
        weight_mode: str = (
            attach["weight_mode"]
            if "weight_mode" in attach
            else param.get("weight_mode", "standard")
        )
        cache_data_for_freq = cache_policy.read_cache_data(self._cache_path())
        update_frequency = cache_policy.resolve_update_frequency(
            attach, param, cache_data_for_freq
        )
        # 本节点不参与刷新时刻判定，仅把当前生效值记录进缓存，
        # 供之后没有拿到该参数的运行（如 CacheRole）回退使用。
        self._refresh_hour = cache_policy.resolve_refresh_hour(
            attach, param, cache_data_for_freq
        )
        if not self._cache_prefix:
            self._cache_prefix = cache_policy.resolve_cache_prefix(
                cache_data=cache_data_for_freq
            )

        self.logger.info(
            f"开始执行配队: selection_mode={selection_mode}, roguelike_equivalent={roguelike_equivalent}, "
            f"scan_then_return={scan_then_return}, need_multi={need_multi}, "
            f"cage={cage}, need_element={need_element!r}, pick={pick}, weight_mode={weight_mode}, "
            f"max_try={max_try}, update_frequency={update_frequency}, "
            f"refresh_hour={self._refresh_hour}"
        )

        if weight_mode == "exclusive" and pick and not scan_then_return:
            self.logger.info("排他模式: 跳过角色扫描与权重计算")
            return self._run_exclusive_pick(
                context,
                pick=pick,
                need_multi=need_multi,
                cage=cage,
                roguelike_equivalent=roguelike_equivalent,
                update_frequency=update_frequency,
            )

        condition = {
            "roguelike_mode": roguelike_equivalent,
            "pick": pick,
            "cage": cage,
            "need_element": need_element,
        }
        role_dict = ROLE_ACTIONS.copy()

        role = None
        if roguelike_equivalent is None and not scan_then_return:
            role = self._load_cache(update_frequency)
            if role:
                self.logger.info(f"读取文件缓存成功 (update_frequency={update_frequency})")
        # 肉鸽3：使用内建角色列表，不扫描、不查缓存
        elif roguelike_equivalent == 3:
            role = self._build_roguelike3_role_data()
            self.logger.info(f"肉鸽3内建角色列表, 共 {len(role)} 个")

        if not role:
            self.logger.info("未读取到缓存, 开始识别")
            role = {}
            scan_count = max_try
            performed_slide_count = 0

            self.logger.info(
                f"角色识别计划滑动次数: scan_count={scan_count}, roguelike_equivalent={roguelike_equivalent}"
            )

            for _ in range(scan_count):
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=True)
                # 跨页合并：战力只往大覆盖（后一页读失败不能抹掉前一页读到的值），
                # 其他字段仍保持"后页覆盖"。
                for name, info in self.recognize_role(
                    context,
                    role_dict,
                    cage,
                    roguelike_equivalent or 0,
                ).items():
                    existing = role.get(name)
                    if existing is None:
                        role[name] = info
                        continue
                    existing["power"] = merge_role_power(
                        existing.get("power"), info.get("power")
                    ) or 0
                    for key, value in info.items():
                        if key != "power":
                            existing[key] = value
                image = context.tasker.controller.post_screencap().wait().get()
                check_role = context.run_recognition("检查到未解锁角色", image)
                if check_role is not None and check_role.hit:
                    self.logger.info("检测到未解锁角色, 可能已经滑到底了")
                    break
                context.run_action("滑动_选人")
                performed_slide_count += 1

            if scan_then_return:
                for r in role.values():
                    r["cage"] = 3  # 强制设置为有次数
                self.save_cache(role, update_frequency)
                self.logger.info(f"识别完成并写入缓存, 共识别到角色数量: {len(role)}")
                return CustomAction.RunResult(success=True)

            reset_count = performed_slide_count + 1
            self.logger.info(
                f"角色识别实际滑动次数: performed_slide_count={performed_slide_count}, "
                f"reset_count={reset_count}"
            )
            for _ in range(reset_count):
                if context.tasker.stopping:
                    return CustomAction.RunResult(success=True)
                context.run_action("反向滑动_选人")

        role_weight = self.calculate_weight(role, condition)
        self.logger.info(f"根据识别结果计算权重完成, 共 {len(role_weight)} 个角色")
        effective_need_multi = need_multi and roguelike_equivalent is None
        best_team = self.select_best_team(
            role_weight, need_multi=effective_need_multi
        )
        self.logger.info(f"条件: {condition}")
        self.logger.info(f"角色权重: {role_weight}")
        attacker_name = best_team.get("attacker", {}).get("name")
        tank_name = best_team.get("tank", {}).get("name")
        support_name = best_team.get("support", {}).get("name")

        if attacker_name and self.find_role(
            context, role_dict, attacker_name, 16 if roguelike_equivalent is None else 5
        ):
            if roguelike_equivalent is None and cage:
                self._consume_cage_for_role(attacker_name, update_frequency)
            context.run_task("编入队伍")
        else:
            self._abort_pick_not_found(context, attacker_name, notified=True)
            return CustomAction.RunResult(success=True)

        if need_multi and roguelike_equivalent is None:
            if tank_name:
                context.run_task("打开黄色位置")
                if self.find_role(context, role_dict, tank_name):
                    if roguelike_equivalent is None and cage:
                        self._consume_cage_for_role(tank_name, update_frequency)
                    context.run_task("编入队伍")
                else:
                    time.sleep(0.5)
                    context.run_task("返回")

            if support_name:
                context.run_task("打开蓝色位置")
                if self.find_role(context, role_dict, support_name):
                    if roguelike_equivalent is None and cage:
                        self._consume_cage_for_role(support_name, update_frequency)
                    context.run_task("编入队伍")
                else:
                    time.sleep(0.5)
                    context.run_task("返回")

        self._publish_combat_team_roster(
            context,
            attacker_name,
            tank_name,
            support_name,
            need_multi=need_multi,
            roguelike_equivalent=roguelike_equivalent,
        )
        return CustomAction.RunResult(success=True)

    def find_role(
        self,
        context: Context,
        role_dict: dict,
        role_name: str,
        max_try: int = 16,
        role_element: str | None = None,
        *,
        allow_trial: bool = True,
    ) -> bool:
        _image_cache = []
        if not allow_trial:
            role_name = role_name.replace("[试用]", "")
            trial = False
        elif "[试用]" in role_name:
            role_name = role_name.replace("[试用]", "")
            trial = True
        else:
            trial = False
        if role_element is None:
            role_element = self._get_role_element_task(role_dict, role_name)
        self.logger.info(
            f"开始查找角色: {role_name}, max_try={max_try}, trial角色={trial}"
        )
        if role_element:
            self.logger.info(f"角色元素要求: {role_element}")
            context.run_task(role_element)

        for _ in range(max_try):
            image = context.tasker.controller.post_screencap().wait().get()
            _image_cache.append(image)
            # 不用「找到角色」的 And 取框：它只交出 box_index 指定那一个子识别的框，
            # 不保证和模板最高分是同一张卡（本体/试用同头像，实测 19 次里 12 次不是）。
            # 这里自己拿「识别角色」的全部命中，逐个探角标再挑。
            role_reco = context.run_recognition(
                entry="识别角色",
                image=image,
                pipeline_override={
                    "识别角色": {
                        "recognition": {
                            "param": {"template": role_dict[role_name]["template"]},
                        },
                    }
                },
            )
            box = None
            if role_reco and role_reco.hit:
                box = self._choose_role_box(
                    context,
                    image,
                    self._template_match_hits(role_reco),
                    trial=trial,
                )
            if box is not None:
                self.logger.info(
                    f"找到角色 {role_name}, box={list(box)}, "
                    f"trial={trial}, 开始尝试编入队伍"
                )
                click_x = box[0] + 34
                click_y = box[1] + 40
                for _ in range(4):
                    context.tasker.controller.post_click(click_x, click_y).wait()
                    image = context.tasker.controller.post_screencap().wait().get()
                    reco = context.run_recognition("编入队伍", image)
                    time.sleep(0.2)
                    if reco and reco.hit:
                        self.logger.info(f"角色 {role_name} 编入队伍识别成功")
                        break
                return True
            context.run_action("滑动_选人")
        self.logger.info(f"未找到{role_name}")
        self.send_msg(context, f"未找到{role_name}")
        for idx, error_image in enumerate(_image_cache):
            self.save_screenshot(error_image, f"{role_name}_{idx+1}")
        return False

    def _has_trial_badge(self, context: Context, image, box) -> bool:
        """在这张卡的命中框里探一次「试用」角标（颜色阈值仍用资源里的原值）。

        只覆盖 roi：`识别试用角色` 自带的 roi_offset/connected/count 不变，所以
        探测区就是这个模板框的左上角那块（71×29）。实测无角标本体卡 0 像素，
        带角标的试用卡 590 像素，判据很硬。
        """
        result = context.run_recognition(
            entry="识别试用角色",
            image=image,
            pipeline_override={
                "识别试用角色": {"recognition": {"param": {"roi": box}}},
            },
        )
        return bool(result and result.hit)

    def _choose_role_box(
        self, context: Context, image, hits, *, trial: bool
    ) -> tuple[int, int, int, int] | None:
        """从同页多个命中里挑出目标卡的 box（本体 / 试用按角标区分）。"""
        boxes = [
            tuple(hit.box)
            for hit in hits
            if getattr(hit, "box", None) is not None
        ]
        if not boxes:
            return None
        for box in boxes:
            if self._has_trial_badge(context, image, box) == trial:
                return box
        # 角标探测都不成立时仍用最高分命中，避免退化成"未找到角色"
        self.logger.warning(
            "未能按试用角标区分命中位置, 退回最高分命中: %s", list(boxes[0])
        )
        return boxes[0]

    def recognize_role(
        self,
        context: Context,
        role_actions: dict,
        cage: bool = False,
        roguelike_mode: int = 0,
    ) -> dict:

        # 对每个角色进行识别
        total_roles = len(role_actions)
        self.logger.info(
            f"开始整页角色识别, 待匹配模板数={total_roles}, "
            f"cage={cage}, roguelike_mode={roguelike_mode}"
        )
        role = {}
        image = context.tasker.controller.post_screencap().wait().get()
        #checked_count = 0
        for role_name, role_action in role_actions.items():
            """checked_count += 1
            if checked_count % 10 == 0:
                self.logger.info(
                    f"角色识别进度: {checked_count}/{total_roles}, "
                    f"当前={role_name}, 本页已识别={len(role)}"
                )"""
            if context.tasker.stopping:
                self.logger.info(
                    f"收到停止信号, 中断整页识别 "
                    #f"(进度 {checked_count}/{total_roles}, 本页已识别={len(role)})"
                )
                return role

            pipeline_override = {
                "识别角色": {
                    "recognition": {
                        "param": {"template": role_action["template"]},
                    },
                }
            }

            result = context.run_recognition(
                entry="识别角色",
                image=image,
                pipeline_override=pipeline_override,
            )

            if not (result and result.hit):
                #self.logger.debug(f"模板未命中: {role_name}")
                continue

            match_hits = self._template_match_hits(result)
            if not match_hits:
                self.logger.warning(
                    f"角色 {role_name} 识别命中但无有效模板匹配结果: "
                    f"best={type(result.best_result).__name__}"
                )
                continue

            is_have_role = context.run_recognition(
                entry="检查人物是否拥有",
                image=image,
            )
            if is_have_role and is_have_role.hit:
                self.logger.info(
                    f"检测到未拥有角色 {role_name}, 停止本页识别 "
                    #f"(进度 {checked_count}/{total_roles}, 本页已识别={len(role)})"
                )
                return role

            match_count = len(match_hits)
            if match_count > 1:
                self.logger.info(
                    f"角色 {role_name} 在本页匹配到 {match_count} 个位置"
                )

            power_samples: dict[str, list[int | None]] = {}
            for role_reco in match_hits:
                #self.logger.debug(f"角色 {role_name} box={role_reco.box}")

                trial_reco = context.run_recognition(
                    entry="识别试用角色",
                    image=image,
                    pipeline_override={
                        "识别试用角色": {
                            "recognition": {
                                "param": {"roi": role_reco.box},
                            },
                        }
                    },
                )
                trial = bool(trial_reco and trial_reco.hit)

                display_name = (
                    role_name + "[试用]"
                    if trial and "[试用]" not in role_name
                    else role_name
                )
                metadata = role_action.get("metadata", {})
                role[display_name] = self._cache_entry_from_metadata(metadata)

                power_reco = context.run_recognition(
                    entry="识别战斗参数",
                    image=image,
                    pipeline_override={
                        "识别战斗参数": {
                            "recognition": {
                                "param": {"roi": role_reco.box},
                            },
                        }
                    },
                )

                power_value: int | None = None
                if (
                    power_reco
                    and power_reco.hit
                    and isinstance(power_reco.best_result, OCRResult)
                ):
                    power_text = "".join(
                        c for c in power_reco.best_result.text if c.isdigit()
                    )
                    if power_text:
                        power_value = int(power_text)
                    else:
                        power_reco_2 = context.run_recognition(
                            entry="识别战力",
                            image=image,
                        )
                        if power_reco_2 and power_reco_2.hit and isinstance(
                            power_reco_2.best_result, OCRResult
                        ):
                            power_text = "".join(
                                c for c in power_reco_2.best_result.text if c.isdigit()
                            )
                            power_value = int(power_text) if power_text else None
                        else:
                            self.logger.warning(
                                f"角色 {display_name} 战力识别失败 "
                                f"(hit={power_reco_2.hit if power_reco_2 else None})"
                            )
                else:
                    self.logger.warning(
                        f"角色 {display_name} 战力识别失败 "
                        f"(hit={power_reco.hit if power_reco else None})"
                    )
                # 同一角色在本页的每个命中位置都记一条读数，循环结束后统一取最大值，
                # 避免"最后一个命中"（常是边缘半张卡、读不到）把前面的真实战力覆盖成 0。
                power_samples.setdefault(display_name, []).append(power_value)

                if cage:
                    if (
                        cage_3_result := context.run_recognition(
                            entry="识别囚笼次数3",
                            image=image,
                            pipeline_override={
                                "识别囚笼次数3": {
                                    "recognition": {
                                        "param": {
                                            "roi": role_reco.box,
                                        },
                                    }
                                }
                            },
                        )
                    ) is not None and cage_3_result.hit:
                        role[display_name]["cage"] = 3
                    elif (
                        cage_2_result := context.run_recognition(
                            entry="识别囚笼次数2",
                            image=image,
                            pipeline_override={
                                "识别囚笼次数2": {
                                    "recognition": {
                                        "param": {
                                            "roi": role_reco.box,
                                        },
                                    }
                                }
                            },
                        )
                    ) is not None and cage_2_result.hit:
                        role[display_name]["cage"] = 2
                    elif (
                        cage_1_result := context.run_recognition(
                            entry="识别囚笼次数1",
                            image=image,
                            pipeline_override={
                                "识别囚笼次数1": {
                                    "recognition": {
                                        "param": {
                                            "roi": role_reco.box,
                                        },
                                    }
                                }
                            },
                        )
                    ) is not None and cage_1_result.hit:
                        role[display_name]["cage"] = 1
                    else:
                        role[display_name]["cage"] = 0

                if roguelike_mode == 1:
                    mastery_result = context.run_recognition(
                        entry="识别精通等级",
                        image=image,
                        pipeline_override={
                            "识别精通等级": {
                                "recognition": {
                                    "param": {"roi": role_reco.box},
                                }
                            }
                        },
                    )
                    role[display_name]["master_level"] = bool(
                        mastery_result and mastery_result.hit
                    )

                detail_parts = [
                    f"box={role_reco.box}",
                    f"trial={trial}",
                    f"power={power_value if power_value is not None else 'N/A'}",
                    #f"战斗参数OCR={power_text if power_text is not None else 'None'}",
                ]
                if cage:
                    detail_parts.append(
                        f"cage={role[display_name].get('cage', 'N/A')}"
                    )
                if roguelike_mode == 1:
                    detail_parts.append(
                        f"master_level={role[display_name].get('master_level', 'N/A')}"
                    )
                self.logger.info(
                    f"识别到角色: {display_name}, {', '.join(detail_parts)}"
                )

            for display_name, samples in power_samples.items():
                best_power = pick_best_power(samples)
                role[display_name]["power"] = best_power if best_power else 0
                if len(samples) > 1:
                    readable = [s if s is not None else "N/A" for s in samples]
                    self.logger.info(
                        f"角色 {display_name} 战力读数合并: "
                        f"{readable} → {best_power if best_power else 'N/A'}"
                    )

        if role:
            summary = ", ".join(
                f"{name}(power={info.get('power', '?')}"
                + (f", cage={info.get('cage', '?')}" if cage else "")
                + (
                    f", master={info.get('master_level', '?')}"
                    if roguelike_mode == 1
                    else ""
                )
                + ")"
                for name, info in role.items()
            )
            self.logger.info(
                f"整页角色识别结束, 共 {len(role)} 个: {summary}"
            )
        else:
            self.logger.info(
                f"整页角色识别结束, 本页未识别到任何角色 "
                #f"(已遍历 {checked_count}/{total_roles} 个模板)"
            )
        return role

    # 计算权重
    def calculate_weight(self, role_info: dict, condition: dict) -> dict:
        """standard 模式：按战力、属性、代数、pick 加成与囚笼次数计算权重。"""
        weight = {}

        for role_name, info in role_info.items():
            # 战力
            power = info.get("power", 0)
            # 属性分数（按当前关卡 need_element）
            attribute_score = info.get(condition.get("need_element", ""), 0)
            # 代数分数：始终从 LoadSetting 读取，不依赖 role_cache
            element_score = self._generation_from_config(role_name)
            # 是否有次数
            has_count = info.get("cage", 0)
            # 肉鸽模式 0代表初始招募能量4，只需要提取是否被肉鸽选中。1代表初始招募能量3，只提取精通等级
            # 是否被选中
            if condition.get("roguelike_mode", 0) == 1:
                is_pick = role_name.replace("[试用]", "") in condition.get("pick", [])
                is_master_level_not_full = info.get("master_level", False)
            else:
                is_pick = role_name.replace("[试用]", "") in condition.get("pick", [])
                is_master_level_not_full = False

            # 精通等级是否未满

            # 权重计算
            # 1. 战力
            power_weight = power * 0.3

            # 1. 属性分数
            attribute_weight = attribute_score * 60

            # 2. 代数分数
            generation_weight = element_score * 2300

            # 3. 精通等级分数
            master_level_weight = 10000 if is_master_level_not_full else 0

            # 4. 被选中加成
            pick_bonus = 20000 if is_pick else 0

            # 5. 基础权重 = ( 属性 + 代数 + 精通) * 是否有次数
            base_weight = (
                power_weight
                + attribute_weight
                + generation_weight
                + master_level_weight
                + pick_bonus
            ) * (1 if (not condition.get("cage", False)) or has_count else 0)

            # 6. 最终权重 = 基础权重 + 选中加成
            w = base_weight

            self.logger.debug(
                f"{role_name}: 战力={power_weight}, 属性分={attribute_weight}, 代数分={generation_weight}, "
                f"精通分={master_level_weight}, 选中加成={pick_bonus}, 基础权重={base_weight}, "
                f"是否有次数={bool(1 if (not condition.get('cage', False)) or has_count else 0)}, 最终权重={w}"
            )
            weight[role_name] = w

        return weight

    def select_best_team(self, role_weight: dict, *, need_multi: bool = True) -> dict:
        self.logger.info(
            f"开始从 {len(role_weight)} 个角色中筛选最佳队伍 (need_multi={need_multi})"
        )

        best = {
            "attacker": {"name": None, "weight": 0},
            "tank": {"name": None, "weight": 0},
            "support": {"name": None, "weight": 0},
        }
        candidates = []
        for role_name, w in role_weight.items():
            if w <= 0:
                continue
            is_trial = "[试用]" in role_name
            base_name = role_name.replace("[试用]", "")
            role_type_value = ROLE_ACTIONS.get(base_name, {}).get("type", "")
            role_type_key = str(role_type_value).lower()
            if role_type_key not in best:
                continue
            candidates.append((role_name, w, role_type_key, base_name, is_trial))

        unique_candidates = {}
        for role_name, w, role_type_key, base_name, is_trial in candidates:
            if base_name not in unique_candidates:
                unique_candidates[base_name] = (
                    role_name,
                    w,
                    role_type_key,
                    base_name,
                    is_trial,
                )
                continue
            existing = unique_candidates[base_name]
            if w > existing[1] or (w == existing[1] and is_trial and not existing[4]):
                unique_candidates[base_name] = (
                    role_name,
                    w,
                    role_type_key,
                    base_name,
                    is_trial,
                )
        candidates = list(unique_candidates.values())

        if len(candidates) < 3:
            candidates.sort(key=lambda item: item[1], reverse=True)
            if candidates:
                best["attacker"] = {
                    "name": candidates[0][0],
                    "weight": candidates[0][1],
                }
                remaining = candidates[1:]
            else:
                remaining = []
            for role_name, w, role_type_key, _base_name, _is_trial in remaining:
                if w > best[role_type_key]["weight"]:
                    best[role_type_key] = {"name": role_name, "weight": w}

            self.logger.info("候选人不足三人, 使用降级策略组队")
            self.logger.debug("降级策略队伍详情: %s", best)
            return self._finalize_team_selection(
                best, candidates, need_multi=need_multi
            )

        support_candidates = []
        tank_candidates = []
        for role_name, w, role_type_key, _base_name, _is_trial in candidates:
            if role_type_key == "support":
                support_candidates.append((role_name, w))
            if role_type_key == "tank":
                tank_candidates.append((role_name, w))
            if w > best[role_type_key]["weight"]:
                best[role_type_key] = {"name": role_name, "weight": w}

        if not best["tank"]["name"] and len(support_candidates) >= 2:
            support_candidates.sort(key=lambda item: item[1], reverse=True)
            second_support = support_candidates[1]
            best["tank"] = {"name": second_support[0], "weight": second_support[1]}

        if not best["attacker"]["name"]:
            combined_candidates = tank_candidates + support_candidates
            exclude_names = {
                name for name in (best["tank"]["name"], best["support"]["name"]) if name
            }
            combined_candidates = [
                item for item in combined_candidates if item[0] not in exclude_names
            ]
            if combined_candidates:
                combined_candidates.sort(key=lambda item: item[1], reverse=True)
                best["attacker"] = {
                    "name": combined_candidates[0][0],
                    "weight": combined_candidates[0][1],
                }

        self.logger.debug("筛选完成, 最终队伍: %s", best)
        return self._finalize_team_selection(
            best, candidates, need_multi=need_multi
        )

    def save_screenshot(self, image: numpy.ndarray, img_type: str) -> bool:

        import struct
        import zlib
        import time

        height, width, _ = image.shape
        current_time = img_type + "_" + time.strftime("%Y-%m-%d_%H-%M-%S") + ".png"
        debug_path = os.path.join("debug", current_time)
        if not os.path.exists("debug"):
            os.makedirs("debug")

        def png_chunk(chunk_type, data):
            chunk = chunk_type + data
            return (
                struct.pack("!I", len(data))
                + chunk
                + struct.pack("!I", zlib.crc32(chunk))
            )

        # Convert BGR to RGB
        image = image[:, :, [2, 1, 0]]

        raw_data = b"".join(b"\x00" + image[i, :, :].tobytes() for i in range(height))
        ihdr = struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0)
        idat = zlib.compress(raw_data, level=9)

        with open(debug_path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            f.write(png_chunk(b"IHDR", ihdr))
            f.write(png_chunk(b"IDAT", idat))
            f.write(png_chunk(b"IEND", b""))
        return True

    def send_msg(self, context: Context, msg: str):
        msg_node = {
            "发送消息_这是程序自动生成的node所以故意写的很长来防止某一天想不开用了这个名字导致报错": {
                "focus": {"Node.Recognition.Succeeded": msg}
            }
        }
        context.run_task(
            "发送消息_这是程序自动生成的node所以故意写的很长来防止某一天想不开用了这个名字导致报错",
            pipeline_override=msg_node,
        )

    def save_cache(self, role: dict, update_frequency: str = "weekly"):
        cache_path = self._cache_path()
        role = self._strip_generation_from_roles(role)
        self.logger.info(f"正在保存缓存到 {cache_path}, 数据: {role}")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        # 保留 CacheRole 使用的字段（main_update_at / cage_update_week 等），避免被覆盖丢失。
        existing: dict = cache_policy.read_cache_data(cache_path) or {}

        now = datetime.datetime.now()
        cache_data = dict(existing)
        cache_data["last_time"] = self._current_week()
        cache_data["focus"] = role
        cache_data["main_update_at"] = now.timestamp()
        cache_data["update_frequency"] = cache_policy.normalize_frequency(
            update_frequency
        )
        cache_data["refresh_hour"] = self._refresh_hour
        cache_policy.write_cache_data(cache_data, cache_path)
        self.logger.info("缓存保存成功")
