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
MAA_Punish 通用战斗对象
作者:HCX0426,overflow
"""

from maa.context import Context
from maa.define import (
    AndRecognitionResult,
    ColorMatchResult,
    OCRResult,
    TemplateMatchResult,
)
import time
import re
from typing import Any

from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.actions.signal_ball_layout import (
    SIGNAL_BALL_SLOT_COUNT,
    slot_index_from_box,
)
from action.combat.actions.signal_ball_strategy import (
    EliminationPlan,
    find_elimination_target,
    resolve_ball_colors,
)
from action.combat.actions.signal_ball_vision import (
    ball_color_sequence,
    detect_balls,
    detect_balls_slotwise,
)
from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.energy_vision import energy_bar_value
from action.combat.timing import DEFAULT_ACTIVE_TICK, active_delay
from logger_component import LoggerComponent

# run_recognition / 截图等基础设施故障；正常「未命中」不抛这些异常。
_RECOGNITION_INFRA_ERRORS = (
    RuntimeError,
    OSError,
    ValueError,
    TypeError,
    AttributeError,
)


class CombatActions:
    """通用战斗功能"""

    SKILL_BURST_TIMEOUT = 5.0

    def __init__(
        self, context: Context, role_name: str = "", *, skip_combat_gate: bool = False
    ):
        self.context = context
        self.role_name = role_name
        self.skip_combat_gate = skip_combat_gate

        self.template = {}
        if role_name in ROLE_ACTIONS:
            self.template = ROLE_ACTIONS[role_name].get("skill_template", {})
        else:
            for role in ROLE_ACTIONS.values():
                if role_name == role["name"]:
                    self.template = role.get("skill_template", {})
                    break
        self._logger_component = LoggerComponent(__name__)
        self.logger = self._logger_component.logger

    def _combat_task(self):
        role = getattr(self, "_role", None)
        return role.combat if role is not None else None

    def _get_image(self, *, fresh: bool = False) -> Any:
        """优先复用 CombatTask.frame；fresh 或帧已失效时再截屏。"""
        combat = self._combat_task()
        if not fresh and combat is not None and combat.frame is not None:
            return combat.frame
        image = self.context.tasker.controller.post_screencap().wait().get()
        if combat is not None:
            combat.frame = image
        return image

    def _invalidate_frame(self) -> None:
        combat = self._combat_task()
        if combat is not None:
            combat.frame = None
            # 动作间隙顺带推进后退保底的重按节奏（无需线程）
            combat._update_retreat()

    def _run_recognition(
        self,
        label: str,
        node: str,
        image: Any,
        pipeline_override: dict | None = None,
    ) -> Any | None:
        """调用 Pipeline 识别；基础设施异常记 ERROR 堆栈并返回 None（非「未命中」）。"""
        try:
            if pipeline_override is None:
                return self.context.run_recognition(node, image)
            return self.context.run_recognition(node, image, pipeline_override)
        except _RECOGNITION_INFRA_ERRORS:
            self.logger.exception("识别异常 [%s]", label)
            return None

    def _auto_dodge(self, image=None):
        """
        自动闪避
        检测到敌方攻击预警时执行闪避操作。
        :param image: 可选，调用方已截屏时传入以避免重复截图
        """
        if image is None:
            image = self._get_image()
        need_dodge = self.context.run_recognition("自动闪避", image)
        if need_dodge and need_dodge.hit:
            time.sleep(0.1)
            self.context.run_action("闪避")
            self._invalidate_frame()
            self.logger.info("自动闪避")
            return True
        return False

    def down_attack(self, contact: int = 0):
        """按下攻击键（长按普攻起始）。"""
        self.context.override_pipeline(
            {"按下攻击": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("按下攻击")

    def up_attack(self, contact: int = 0):
        """松开攻击键（长按普攻结束）。"""
        self.context.override_pipeline(
            {"松开攻击": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("松开攻击")

    def sleep_with_attack(
        self, seconds: float, *, interval: float = DEFAULT_ACTIVE_TICK
    ) -> None:
        """等待期间周期性 ``attack``，避免 delay 空转。"""
        active_delay(seconds, on_tick=self.attack, tick_interval=interval)

    def attack(self):
        """
        攻击
        执行一次攻击操作。
        """
        image = self._get_image()
        if not self.skip_combat_gate:
            result = self.context.run_recognition("战斗中", image)
            if not (result and result.hit):
                return False
        self._auto_dodge(image)
        action_result = self.context.run_action("攻击")
        self._invalidate_frame()
        return action_result

    def continuous_attack(self, count: int = 10, interval: int = 100) -> bool:
        """
        连续攻击
        连续执行多次攻击操作。
        :param count: 攻击次数，默认10
        :param interval: 每次攻击间隔（毫秒），默认100
        :return: True
        """
        for _ in range(count):
            start_time = time.monotonic()
            self.attack()
            elapsed_ms = (time.monotonic() - start_time) * 1000
            remaining_ms = interval - elapsed_ms
            if remaining_ms > 0:
                time.sleep(remaining_ms / 1000)
        return True

    def attack_burst(self, count: int = 5, interval: int = 0) -> bool:
        """
        连打普攻（少识别版）
        只在开头做一次自动闪避判定，随后连续发「攻击」动作，不再逐次识别，
        用于把连打间隔压到最小。
        :param count: 攻击次数，默认5
        :param interval: 每次攻击间隔（毫秒），默认0（尽可能短）
        :return: True
        """
        image = self._get_image()
        if not self.skip_combat_gate:
            result = self.context.run_recognition("战斗中", image)
            if not (result and result.hit):
                return False
        self._auto_dodge(image)
        for _ in range(max(1, count)):
            self.context.run_action("攻击")
            if interval > 0:
                time.sleep(interval / 1000)
        self._invalidate_frame()
        return True

    def long_press_attack(self, duration: int = 1000):
        """
        长按攻击
        按住攻击键一段时间。
        :param duration: 长按时间（毫秒），默认1000
        """
        if duration != 1000:
            self.context.override_pipeline(
                {"长按攻击": {"action": {"param": {"duration": duration}}}}
            )
        return self.context.run_action("长按攻击")

    def long_press_xy(self, x: int, y: int, duration: int = 1000) -> None:
        """在指定坐标长按（形态专属键位用，不走 pipeline 节点）。

        角色形态切换后按键位置可能变化（如霁梦潜梦态的羽刃键），
        此时用坐标长按而不是 pipeline 的「长按攻击」。
        """
        controller = self.context.tasker.controller
        controller.post_touch_down(x, y, 0).wait()
        time.sleep(max(0, duration) / 1000)
        controller.post_touch_up(0).wait()

    def dodge(self):
        """
        闪避
        执行一次闪避操作。
        """
        return self.context.run_action("闪避")

    def long_press_dodge(self, duration: int = 1000):
        """
        长按闪避
        按住闪避键一段时间。
        :param duration: 长按时间（毫秒），默认1000
        """
        if duration != 1000:
            self.context.override_pipeline(
                {"长按闪避": {"action": {"param": {"duration": duration}}}}
            )
        return self.context.run_action("长按闪避")

    def long_press_dodge_until(
        self,
        status_node: str,
        *,
        timeout: float = 3.0,
        poll_interval: float = 0.05,
    ) -> bool:
        """
        长按闪避直至识别命中或超时（与 ``long_press_dodge`` 同键位，可视觉松手）。

        Pipeline 的「长按闪避」为固定时长 Swipe/LongPressKey，无法在充能条满时提前松开；
        本方法用「按下闪避 / 松开闪避」持键并轮询 ``status_node``。

        :return: True 表示 status_node 命中；False 为超时或收到停止信号
        """
        self.down_dodge()
        deadline = time.monotonic() + timeout
        hit = False
        try:
            while time.monotonic() < deadline:
                if self.context.tasker.stopping:
                    return False
                if self.check_status(status_node):
                    hit = True
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(poll_interval, remaining))
        finally:
            self.up_dodge()
        return hit

    def use_skill(self, duration: int = 0):
        """
        使用技能
        执行一次技能释放操作。
        :param duration: 技能释放后等待时间（毫秒），默认0
        """
        self.context.run_action("技能")
        time.sleep(duration / 1000)
        self._invalidate_frame()
        return True

    def use_skill_until_empty(
        self,
        *,
        timeout: float = SKILL_BURST_TIMEOUT,
        skill_delay_ms: int = 0,
        poll_interval: float = 0.05,
    ) -> bool:
        """
        持续释放大招直到能量条消失或超时。

        每轮：按技能 → 检查「技能_能量条」；能量空则结束，否则普攻（防卡死）。

        :return: True 能量已空；False 超时或收到停止信号
        """
        deadline = time.monotonic() + timeout
        presses = 0
        while time.monotonic() < deadline:
            if self.context.tasker.stopping:
                self.logger.info("大招连放中止: 收到停止信号 presses=%d", presses)
                return False
            self.use_skill(skill_delay_ms)
            presses += 1
            if not self.check_Skill_energy_bar():
                self.logger.info("大招连放结束: presses=%d", presses)
                return True
            self.attack()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(poll_interval, remaining))
        self.logger.warning(
            "大招连放超时: %.1fs presses=%d",
            timeout,
            presses,
        )
        return False

    def long_press_skill(self, time: int = 1000):
        """
        长按技能
        按住技能键一段时间。
        :param time: 长按时间（毫秒），默认1000
        """
        if time != 1000:
            self.context.override_pipeline(
                {"长按技能": {"action": {"param": {"duration": time}}}}
            )
        return self.context.run_action("长按技能")

    def down_dodge(self, contact: int = 0):
        """
        按下闪避
        按下闪避操作。
        :param contact: 触摸编号
        """
        self.context.override_pipeline(
            {"按下闪避": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("按下闪避")

    def up_dodge(self, contact: int = 0):
        """
        松开闪避
        松开闪避操作。
        :param contact: 触摸编号
        """
        self.context.override_pipeline(
            {"松开闪避": {"action": {"param": {"contact": contact}}}}
        )
        return self.context.run_action("松开闪避")

    def _record_ball_elimination(self, count: int = 1) -> None:
        """把消球次数记入本场遥测（仅计数，不影响决策）。"""
        combat = self._combat_task()
        if combat is not None:
            combat.telemetry.ball_eliminations += count

    def tap_xy(
        self, x: int, y: int, *, times: int = 1, interval_ms: int = 250
    ) -> None:
        """裸点击屏幕坐标（不走 pipeline 节点）。

        供无低代码节点的 UI 元素使用，如霁梦镜刃球（信号球栏最右侧、
        槽 1 上方，真机标定 (1207, 451)）。需连段的元素调用方保证间隔。
        """
        controller = self.context.tasker.controller
        for i in range(times):
            controller.post_click(x, y).wait()
            if i < times - 1 and interval_ms > 0:
                time.sleep(interval_ms / 1000)
        if times > 1:
            self.logger.debug("tap_xy (%s, %s) x%d", x, y, times)

    def ball_elimination_target(
        self,
        target: int | EliminationPlan = 2,
        center: tuple[int, int] | None = None,
    ):
        """
        指定消球位置。
        传入 `plan_signal_ball_elimination()` 的返回值即可按检测圆心点击；
        传整数则按固定槽位（兼容旧调用方）。圆心不跨帧复用。
        :param target: 消球位置（1~8）或 EliminationPlan，默认2；负数按绝对值处理
        :param center: 可选，直接指定点击圆心（屏幕/控制器坐标）
        """
        if isinstance(target, EliminationPlan):
            plan = target
            target = plan.target
            if center is None:
                center = plan.center_for()
        effective = abs(target)
        if effective == 0:
            effective = 2
        elif effective < 1 or effective > 8:
            return False
        self._auto_dodge(self._get_image())
        node = f"消球{effective}"
        click_center = center
        if click_center is not None:
            override = {
                node: {
                    "action": {
                        "param": {"target": [int(click_center[0]), int(click_center[1])]}
                    }
                }
            }
            try:
                result = self.context.run_action(node, pipeline_override=override)
            except _RECOGNITION_INFRA_ERRORS:
                self.logger.exception("圆心点击失败，回退固定槽位 %s", node)
                result = self.context.run_action(node)
        else:
            result = self.context.run_action(node)
        self._record_ball_elimination()
        self._invalidate_frame()
        return result

    def ball_elimination_burst(self, target: int = 2, count: int = 5, interval: int = 0):
        """
        连续消同一位球（少识别版）
        只在开头做一次自动闪避判定，随后连续点同一位球，不再逐次识别。
        :param target: 消球位置（1~8），默认2
        :param count: 消球次数，默认5
        :param interval: 每次消球间隔（毫秒），默认0（尽可能短）
        :return: True（次数用尽）/ False（位置非法）
        """
        target = abs(target)
        if target == 0:
            target = 2
        elif target < 1 or target > 8:
            return False
        self._auto_dodge(self._get_image())
        for _ in range(max(1, count)):
            self.context.run_action(f"消球{target}")
            if interval > 0:
                time.sleep(interval / 1000)
        self._record_ball_elimination(count)
        self._invalidate_frame()
        return True

    def trigger_qte(self, target: int = 1):
        """
        触发QTE/换人
        执行QTE或换人操作。
        :param target: QTE位置（1或2），默认1
        :return: 点击操作结果
        """
        if target not in (1, 2):
            raise ValueError("target 参数必须为 1 或 2")
        self._auto_dodge(self._get_image())
        result = self.context.run_action(f"qte{target}")
        self._invalidate_frame()
        return result

    def use_qte(self):
        """
        同时使用 QTE（低代码 qte1 + qte2，上方/下方 QTE 键位各触发一次）。
        不识别、不自动闪避，仅 run_action。

        ⚠️ 已全局停用（各角色调用点均已注释）：qte1/qte2 是右上角的队友换人键，
        盲点会意外把场上角色换走，导致主 C 掉场、后续输出断档。
        需要换人请统一走 ``self.combat.request_role_switch(self)``（按色位识别 + 到位校验）。
        """
        self.context.run_action("qte1")
        result = self.context.run_action("qte2")
        self._invalidate_frame()
        return result

    def _role_switch(self, color: str) -> bool:
        role = getattr(self, "_role", None)
        if role is None:
            self.logger.warning("切换角色需在战斗角色脚本内调用")
            return False
        return role._switch_to_color(color)

    def switch_red(self) -> bool:
        """切换到红色位（进攻）。"""
        return self._role_switch("R")

    def switch_yellow(self) -> bool:
        """切换到黄色位（装甲）。"""
        return self._role_switch("Y")

    def switch_blue(self) -> bool:
        """切换到蓝色位（支援）。"""
        return self._role_switch("B")

    def lens_lock(self):
        """
        镜头锁定
        执行镜头锁定操作。
        """
        self._auto_dodge(self._get_image())
        result = self.context.run_action("锁定视角")
        self._invalidate_frame()
        return result

    def auxiliary_machine(self):
        """
        辅助机
        执行辅助机操作。
        """
        self._auto_dodge(self._get_image())
        result = self.context.run_action("辅助机")
        self._invalidate_frame()
        return result

    def check_status(self, node: str, pipeline_override: dict | None = None, *, image: Any = None):
        """
        检查状态
        检查指定Pipeline节点状态，返回识别结果。
        :param node: Pipeline节点名
        :param pipeline_override: 节点覆盖参数
        :param image: 可选，复用已有截图
        :return: 识别结果或False
        """
        if pipeline_override is None:
            pipeline_override = {}
        if image is None:
            image = self._get_image()
        result = self._run_recognition(node, node, image, pipeline_override)
        if result and result.hit:
            return result
        return False

    def check_Skill_energy_bar(self, *, image: Any = None, fresh: bool = False) -> bool:
        """
        检查技能能量条
        检查技能能量是否足够，足够时返回True。
        :param image: 已有截图时直接用；与 fresh 同时传入时以 image 为准
        :param fresh: 为 True 时强制重新截屏，避免长按/轮询复用过期帧
        :return: bool
        """
        if image is None:
            image = self._get_image(fresh=fresh)
        energy_result = self._run_recognition("技能_能量条", "技能_能量条", image)
        return bool(energy_result and energy_result.hit)

    def _detect_signal_ball_status(self, image) -> list:
        """三色 TemplateMatch → 长度 8 的状态表；基础设施失败返回 []。"""
        ball_status: list = [None] * SIGNAL_BALL_SLOT_COUNT
        for color in ["red", "blue", "yellow"]:
            result = self._run_recognition(
                f"识别信号球/{color}",
                "识别信号球",
                image,
                self.template.get(color, {}),
            )
            if result is None:
                return []
            has_hit = bool(result.hit)
            """self.logger.info(
                "识别到%s球: %s",
                color,
                result.filtered_results if has_hit else "无",
            )"""
            if not has_hit:
                continue
            for item in result.filtered_results:
                if not isinstance(item, TemplateMatchResult):
                    continue
                pos = slot_index_from_box(item.box)
                if isinstance(pos, int) and 0 <= pos < len(ball_status):
                    ball_status[pos] = color
                else:
                    self.logger.warning("无效的位置索引: %s", pos)
        #self.logger.info("信号球状态: %s", ball_status)
        return ball_status

    def plan_signal_ball_elimination(
        self,
        target_ball: str = "any",
        *,
        style: str = "balanced",
        ball_transform: dict[str, str] | None = None,
        ignore_slots: set[int] | None = None,
    ) -> EliminationPlan:
        """
        识别-决策同帧闭环，返回显式 `EliminationPlan`。
        优先用通用 HSV 色相识别（不依赖角色模板）；失败才回退旧的模板匹配。
        :param target_ball: 目标球颜色（red|blue|yellow|any）
        :param style: 策略样式（balanced|target_first|hypercompute）
        :param ball_transform: 形态球色转换映射（如囚影大太刀 blue->red）
        :param ignore_slots: 忽略的槽位索引（0-based），如霁梦 P2 槽 1 被镜刃球图标覆盖
        """
        try:
            image = self._get_image(fresh=True)
        except _RECOGNITION_INFRA_ERRORS:
            self.logger.exception("截屏失败，无法消球决策")
            return EliminationPlan(0)

        try:
            # 主识别：逐槽圆形 ROI 投票（抗技能特效遮挡，真机 8/8）；连通段为回退
            observations = detect_balls_slotwise(image)
            if not observations:
                observations = detect_balls(image)
        except Exception:  # noqa: BLE001 - 识别失败必须回退，不能中断战斗
            self.logger.exception("HSV 球色识别异常，回退模板匹配")
            observations = []

        if ignore_slots:
            observations = [o for o in observations if o.slot not in ignore_slots]

        centers: dict[int, tuple[int, int]] = {}
        if observations:
            ball_list = ball_color_sequence(observations)
            centers = {obs.slot: obs.center for obs in observations}
            self.logger.debug("HSV 球色: %s", ball_list)
        else:
            if self.template == {}:
                self.logger.error("模板未加载且 HSV 未识别到球")
                return EliminationPlan(0)
            ball_list = self._detect_signal_ball_status(image)
            if not ball_list:
                self.logger.info("球色识别无结果")
                return EliminationPlan(0)

        ball_list = resolve_ball_colors(ball_list, ball_transform)
        try:
            target = find_elimination_target(
                ball_list, target_ball, style=style, log=self.logger
            )
        except _RECOGNITION_INFRA_ERRORS:
            self.logger.exception("消球决策异常")
            return EliminationPlan(0)
        self.logger.info("最终目标球: %s", target)
        return EliminationPlan(target, centers)

    def Arrange_Signal_Balls(self, target_ball: str = "any") -> int:
        """兼容旧接口：只返回目标槽；圆心请改用 `plan_signal_ball_elimination()`。"""
        return self.plan_signal_ball_elimination(target_ball).target

    def vision_frame(self, *, fresh: bool = False) -> Any:
        """取当前画面（供角色专属视觉判据复用，避免重复截屏逻辑）。"""
        return self._get_image(fresh=fresh)

    def build_snapshot(self, image: Any | None = None) -> BattleSnapshot:
        """从同一帧组装完整感知快照；策略后续只读该快照，不再重复截屏。"""
        if image is None:
            image = self._get_image(fresh=True)

        try:
            observations = detect_balls_slotwise(image)
            if not observations:
                observations = detect_balls(image)
        except Exception:  # noqa: BLE001 - 识别异常必须降级，不能中断战斗
            self.logger.exception("快照 HSV 识别异常，回退模板")
            observations = []

        if observations:
            sequence = ball_color_sequence(observations)
            centers = {obs.slot: obs.center for obs in observations}
        elif self.template:
            sequence = self._detect_signal_ball_status(image)
            centers = {}
        else:
            sequence = [None] * SIGNAL_BALL_SLOT_COUNT
            centers = {}

        role = getattr(self, "_role", None)
        return BattleSnapshot(
            ball_sequence=tuple(sequence),
            ball_centers=centers,
            ball_count=self.count_signal_balls(image),
            energy_ready=self.check_Skill_energy_bar(image=image),
            energy_value=energy_bar_value(image),
            hp_percent=self.get_hp_percent(image),
            current_color=getattr(role, "color", "R"),
            current_cls=getattr(role, "cls_name", ""),
        )

    @staticmethod
    def plan_from_snapshot(
        snapshot: BattleSnapshot,
        target_ball: str = "any",
        *,
        style: str = "balanced",
        ball_transform: dict[str, str] | None = None,
        ignore_slots: set[int] | None = None,
    ) -> EliminationPlan:
        """从快照生成消球计划（无截屏、无识别）；样式与球色转换透传决策层。"""
        return snapshot.to_plan(
            target_ball, style=style, ball_transform=ball_transform
        )

    def count_signal_balls(self, image: Any | None = None) -> int:
        """
        统计当前信号球数量。传入 image 时复用同一帧，避免快照构建重复截屏。
        :return: int，信号球数量
        """
        _signal_ball_max = 16

        def _parse_from_ocr(text: str) -> int | None:
            """
            从 OCR 文本解析当前信号球数量（0～16）。
            预期形态接近「当前/16」；分隔符常被误识，总分也可能被拆成 1 与 6。
            上述规则都未命中时：取文本前两位，能解析为 0～16 的整数则采用；
            否则再试第一位。
            """
            if not text or not str(text).strip():
                return None
            s = re.sub(r"\s+", "", str(text).strip())
            s = s.replace("丨", "|").replace("∣", "|")
            s_norm = s.replace("|", "1").replace("7", "1")

            def _from_group(m: re.Match[str]) -> int | None:
                try:
                    n = int(m.group(1))
                except (ValueError, IndexError):
                    return None
                return n if 0 <= n <= _signal_ball_max else None

            m = re.search(r"(\d{1,2})[/|\\:：.、·∕／\-_７7]+16(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})[17](16)(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})[17]6(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})\D{1,3}16(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})\D{1,3}1\s*6(?:\D|$)", s)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            m = re.search(r"(\d{1,2})[/|\\:：.、·∕／\-_]+16(?:\D|$)", s_norm)
            if m:
                v = _from_group(m)
                if v is not None:
                    return v

            def _from_prefix(token: str) -> int | None:
                if not token.isdigit():
                    return None
                n = int(token)
                return n if 0 <= n <= _signal_ball_max else None

            if len(s) >= 2:
                two = _from_prefix(s[:2])
                if two is not None:
                    return two
            return _from_prefix(s[:1])

        if image is None:
            image = self._get_image()
        result = self.context.run_recognition("统计信号球数量", image)

        if (
            result
            and result.hit
            and isinstance(result.best_result, AndRecognitionResult)
            and len(result.best_result.sub_results) > 1
            and result.best_result.sub_results[1].hit
            and isinstance(result.best_result.sub_results[1].best_result, OCRResult)
        ):
            text = result.best_result.sub_results[1].best_result.text
            parsed = _parse_from_ocr(text)
            if parsed is not None:
                #self.logger.info(f"识别到信号球数量: {parsed}（OCR 原文: {text!r}）")
                return parsed
            self.logger.info(f"信号球 OCR 无法解析为 0～16: {text!r}")

        self.logger.info("未识别到信号球数量")
        return 0

    def get_hp_percent(self, image: Any | None = None) -> int:
        """
        获取当前血量百分比。传入 image 时复用同一帧。
        :return: int，血量百分比（0~100）
        """
        if image is None:
            image = self._get_image()
        result = self.context.run_recognition("检查血量百分比", image)

        if result and result.hit and isinstance(result.best_result, ColorMatchResult):
            hp_pixels = int(result.best_result.count)
            hp_percent = int((hp_pixels / 429) * 100)
            self.logger.info(f"当前血量百分比: {hp_percent}%")
            return min(max(hp_percent, 0), 100)
        else:
            return 0
