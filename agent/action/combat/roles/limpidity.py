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

"""霁梦战斗程序

形态驱动的状态机（2026-12-05 真机标定，见 docs/霁梦角色逻辑改造.md）::

    P1 常态（红黄球）
      idle ──三消优先，无三消则连续普攻──► 攒飞刃
        └─飞刃满（长按闪避=天闪霆光 +45 能量）──► p1_dodge ──► p1_ult（一段大潜梦）
    P2 潜梦（蓝球池 + 白球 + 流影值 + 玲珑心）
      p2_white（消 2 组蓝三消 → 白球 4）──► p2_mirror（镜刃球连点至白球清零）
        ──► p2_longatk（长按普攻=晓梦寻光两段）──► p2_ult（二段大镜映新生）
        ──► 球转红黄回 P1

关键机制（官方技能描述 A 档 + 真机验证）：
    飞刃只有**三消**才获得（消红黄球三消 +2，上限 4）；攒满长按闪避触发
    「天闪霆光」（+45 能量 + 超算）。一段大「潜梦」80 能量把红黄球一比一转蓝；
    潜梦中**蓝球三消**得白球（上限 4），连点镜刃球每段耗 1 白球、
    +25 流影值 / +25 晴音 / 6/6/9/9 能量 / 1/1/2/2 玲珑心；流影值满 100 时
    长按普攻触发「晓梦寻光」两段（玲珑心 +6，满 12 层）；二段大「镜映新生」
    100 能量 + 玲珑心，结束后蓝白球转回红黄。

形态切换会同时改变**资源池、键位坐标与 UI 语义**（潜梦态：普攻键偏移、
左上能量条被权杖条替代），因此状态机显式带 form 维度，键位与判据按形态取表。
"""

from __future__ import annotations

import time

from action.combat.actions.limpidity_vision import (
    FORM_P1,
    FORM_P2,
    LIMPIDITY_KEYS,
    detect_form,
    ult2_energy_ready,
    white_ball_count,
)
from action.combat.core.role import BaseRole

_CORE_BAR_NODE = "检查核心条_霁梦"

# 镜刃球：球栏右缘圆盘（2026-12-05 自动标定命中：点击后白球 3→2）
_MIRROR_XY = LIMPIDITY_KEYS["mirror"]
# 备用坐标（同样标定命中）：白双飞刃键 (1170, 511)
# 候选坐标表：UI 位置会随状态漂移，运行时按顺序试探，命中即缓存
_MIRROR_CANDIDATES = [
    LIMPIDITY_KEYS["mirror"],       # 球栏右缘圆盘 (1203, 449)
    LIMPIDITY_KEYS["mirror_alt"],   # 白双飞刃键 (1170, 511)
    (1207, 451),
    (1190, 500),
]
# 网格扫描兜底范围（x0, x1, y0, y1, 步长）与上限
_MIRROR_SCAN = (1000, 1283, 430, 560, 20)
_MIRROR_SCAN_MAX = 24
# 4 颗白球 = 流影值 100%（每颗 +25%）；长按普攻需满流影值才出两段
_WHITE_FOR_FLOW = 4
# 白球指示灯读数稳定时间（读数滞后一拍）
_WHITE_SETTLE_SEC = 0.9
# 镜刃球点完 → 长按普攻之间的结算等待（流影值结算）
_WHITE_TO_LONGATK_SEC = 0.2
# 连续无球可消多少 tick 后告警（普攻未回球 / 敌人可能已清场）
_EMPTY_BALL_WARN = 3
# 必杀能量（官方：单消 3 / 双消 7 / 三消 12；天闪霆光 +45；
# 镜刃球段 6/6/9/9；晓梦寻光 8/40；一段大 80、二段大 100）
_ENERGY_SINGLE = 3
_ENERGY_DOUBLE = 7
_ENERGY_TRIPLE = 12
_ENERGY_DODGE = 45
_ENERGY_MIRROR_SEGMENT = 9
_ENERGY_LONGATK = 48
# 一段大「潜梦」需要 80 必杀能量（官方）
_ULT1_ENERGY = 80
# 二段大演出后等待球转回红黄的最长时间（秒）——避免重复放大招
_ULT2_SETTLE_SEC = 8.0
# 等待阶段轮询间隔（秒）
_SETTLE_POLL_SEC = 0.8
# 飞刃：每次真三消 +2，上限 4（官方：消球三消获飞刃 2 枚，上限 4）
_FEATHER_PER_TRIPLE = 2
_FEATHER_MAX = 4
# 镜刃球连点：点完即读白球，清零即停（间隔过短会空按）
_MIRROR_TAP_INTERVAL_MS = 350
_MIRROR_TAP_COUNT = 8  # 连续快速点击次数（覆盖漏掉的最后一颗）
# P2 潜梦态羽刃键（长按=晓梦寻光）
_ATTACK_P2_XY = LIMPIDITY_KEYS["attack_p2"]
# 长按普攻时长：需按住不放才能打出晓梦寻光两段
_LONG_ATTACK_MS = 3000
# P2 消 2 组蓝三消 = 4 颗白球（上限 4）
_P2_TRIPLE_TARGET = 2
# 白球指示灯最多显示 3 颗（实际 4 颗时第 4 颗可能不亮），读数 ≥3 视为白球已够
_P2_WHITE_READY = 3
# 二段大所需能量
_ULT2_ENERGY = 100
# 连续普攻（保持连招，单次点击会断连招）；P2 蓝球不连续时需要多回几颗
_CONTINUOUS_ATTACK_COUNT = 6
_CONTINUOUS_ATTACK_COUNT_P2 = 8
_CONTINUOUS_ATTACK_INTERVAL_MS = 80
# 长按闪避时长（按住太短会被当成点按，天闪霆光不触发）
_LONG_DODGE_MS = 1800
# 玲珑心（官方：白球 4 颗 → +6 层；满流影值长按普攻 → +6 层；上限 12 层）
# 12 层 = 二段大满威力（每层 +7.5%，满层额外 +10%）
_LINGLONG_FROM_WHITE = 6
_LINGLONG_FROM_LONGATK = 6
_LINGLONG_MAX = 12
# 飞刃试探频率：每 N 个 tick 用能量跳变验证一次
_DODGE_PROBE_PERIOD = 3
# 天闪霆光/晓梦寻光的能量跳变阈值（+45 / +48）
_DODGE_ENERGY_JUMP = 30


class Limpidity(BaseRole):
    """霁梦：形态驱动的飞刃-白球-流影值-玲珑心循环。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._p2_triples = 0
        self._probe_ticks = 0
        self._form = FORM_P1
        self._mirror_consumed = 0  # 本轮镜刃球累计消耗白球数（= 流影值/25）
        self._mirror_taps = 0  # 镜刃球**有效段数**（每段 +25% 流影值）
        self._energy_est = 0  # 必杀能量累加估算（辅助；门槛以能量条读数为准）
        self._linglong = 0  # 玲珑心层数（满 12 = 二段大满威力）
        self._mirror_xy: tuple[int, int] | None = None  # 运行时标定的镜刃球键位
        self._longatk_done = False  # 本轮是否已成功长按普攻（玲珑心已叠层）
        self._empty_ball_ticks = 0  # 连续无球可消的 tick 数
        self._p1_triples = 0  # P1 真三消次数（每次 +2 飞刃）
        self._p1_dodge_count = 0  # 本轮长按闪避（天闪霆光）次数——每轮重置
        self._ult2_done = False  # 本轮是否已放二段大（防连放）
        self._settle_deadline = 0.0  # 二段大后等待形态回落的截止时间
        # 遥测（回归基线：零重试标准轮 = 二段大成功 1 次 / 资源回退 0 次）
        self._ult2_count = 0
        self._recycle_count = 0
        self._calibrate_count = 0

    def reset_state(self) -> None:
        super().reset_state()
        self._p2_triples = 0
        self._probe_ticks = 0
        self._form = FORM_P1
        self._mirror_consumed = 0
        self._mirror_xy = None
        self._longatk_done = False
        self._linglong = 0
        self._empty_ball_ticks = 0
        self._p1_triples = 0
        self._p1_dodge_count = 0
        self._ult2_done = False
        self._settle_deadline = 0.0
        self._ult2_count = 0
        self._recycle_count = 0
        self._calibrate_count = 0

    def do_perform(self) -> None:
        if self.combat.context.tasker.stopping:
            return

        if self.phase == "idle":
            self._phase_idle()
        elif self.phase == "p1_dodge":
            self._phase_p1_dodge()
        elif self.phase == "p1_ult":
            self._phase_p1_ult()
        elif self.phase == "p2_white":
            self._phase_p2_white()
        elif self.phase == "p2_mirror":
            self._phase_p2_mirror()
        elif self.phase == "p2_longatk":
            self._phase_p2_longatk()
        elif self.phase == "p2_ult":
            self._phase_p2_ult()
        elif self.phase == "p2_settle":
            self._phase_p2_settle()
        elif self.phase == "p2_energy":
            self._phase_p2_energy()
        else:
            self.phase = "idle"
            self._phase_idle()

    # ---------- 感知 ----------

    def _sense(self):
        """一次快照 + 形态判定（避免重复截屏）。"""
        snapshot = self.action.build_snapshot()
        form = detect_form(snapshot.ball_sequence)
        if form is not None:
            self._form = form
        elif not any(snapshot.ball_sequence):
            # 球池空（演出中/刚放大招）→ 形态未知，按常态处理，
            # 否则会误判「仍是 P2」而重复跑 P2 链、连放大招
            self._form = FORM_P1
        if not any(snapshot.ball_sequence):
            # 球池空：消球无从谈起，靠普攻回球（普攻不要求命中也给能量）
            self._empty_ball_ticks += 1
            if self._empty_ball_ticks == _EMPTY_BALL_WARN:
                self.action.logger.warning(
                    "霁梦: 连续 %d 次无球可消（普攻未回球？敌人可能已清场）",
                    self._empty_ball_ticks,
                )
        else:
            self._empty_ball_ticks = 0
        return snapshot, self._form

    def _white_balls(self) -> int:
        """当前白球数（指示灯计数；最多显示 3 颗，实际 4 颗）。"""
        try:
            image = self.action.vision_frame(fresh=True)
        except Exception:  # noqa: BLE001 - 截屏失败按 0 处理
            return 0
        return white_ball_count(image)

    # ---------- P1 ----------

    def _phase_idle(self) -> None:
        snapshot, form = self._sense()
        if form == FORM_P2:
            self.action.logger.info("霁梦: 识别到潜梦形态，进入 P2 资源循环")
            self._enter_p2()
            return

        self.action.lens_lock()
        # 已长按过一次（天闪霆光 +45 能量）且能量够放一段大 → **直接放**，
        # 不必再攒第二轮飞刃做第二次长按
        if self._p1_dodge_count >= 1 and snapshot.energy_value >= _ULT1_ENERGY:
            self.action.logger.info(
                "霁梦: 已长按过且能量够（%d/%d），直接放一段大",
                snapshot.energy_value,
                _ULT1_ENERGY,
            )
            self.phase = "p1_ult"
            return
        # 消球优先级（见 docs/信号球动态机制与角色手法调研.md §1.1）：
        #   正数 = 直接三消槽位（飞刃 +2）；负数 = 移球/双消/单消方案
        #   （不产飞刃，但有能量收益，且消掉旧球能让存储球补进可见槽）
        #   都没有 → 连续普攻回球
        plan = self.action.plan_signal_ball_elimination()
        if plan.target > 0:
            # 真三消：飞刃 +2（霁梦只有三消才给飞刃）
            self.action.ball_elimination_target(plan)
            self._p1_triples += 1
            self._energy_est += _ENERGY_TRIPLE  # 三消 +12 必杀能量
            if self._p1_triples * _FEATHER_PER_TRIPLE >= _FEATHER_MAX:
                self.action.logger.info(
                    "霁梦: 三消 %d 次，飞刃已满", self._p1_triples
                )
                self.phase = "p1_dodge"
                return
        elif plan.target < 0:
            self.action.ball_elimination_target(plan)
            self._energy_est += (
                _ENERGY_SINGLE if plan.target in (-1, -2) else _ENERGY_DOUBLE
            )
            self.action.logger.info("霁梦: 无三消，执行移球/双消（槽%d）", abs(plan.target))
        else:
            # 没有三消位（球不够）→ **连续普攻**回球，保持连招
            # 用 attack_burst（少识别版）：continuous_attack 每次普攻都做
            # 识别+自动闪避，会变成「点一下停一下」
            self.action.attack_burst(
                count=_CONTINUOUS_ATTACK_COUNT, interval=_CONTINUOUS_ATTACK_INTERVAL_MS
            )

        # 飞刃满 → 长按闪避触发天闪霆光（+45 能量）
        if self.action.check_status(_CORE_BAR_NODE):
            self.phase = "p1_dodge"
            return
        self._probe_ticks += 1
        if self._probe_ticks >= _DODGE_PROBE_PERIOD:
            self._probe_ticks = 0
            before = snapshot.energy_value
            self.action.long_press_dodge(_LONG_DODGE_MS)
            after = self.action.build_snapshot().energy_value
            if after - before >= _DODGE_ENERGY_JUMP:
                self.action.logger.info("霁梦: 飞刃已满（天闪霆光触发）")
                self.phase = "p1_dodge"

    def _phase_p1_dodge(self) -> None:
        """长按闪避：天闪霆光（超算 + 45 能量）。

        时长必须够长——按住太短会被判成「点按闪避」，天闪霆光不触发。
        """
        self.action.long_press_dodge(_LONG_DODGE_MS)
        self._energy_est += _ENERGY_DODGE  # 天闪霆光 +45 必杀能量
        self._p1_dodge_count += 1
        self.action.logger.info(
            "霁梦: 直面天闪（本轮第 %d 次长按）", self._p1_dodge_count
        )
        self._p1_triples = 0
        self.phase = "p1_ult"

    def _phase_p1_ult(self) -> None:
        """一段大「潜梦」：红黄球一比一转蓝球，进入潜梦形态。"""
        self.action.use_skill_until_empty()
        self.action.logger.info("霁梦: 潜梦")
        self._enter_p2()

    # ---------- P2 ----------

    def _enter_p2(self) -> None:
        self._form = FORM_P2
        self._p1_dodge_count = 0  # 新一轮潜梦，长按计数重置
        self._ult2_done = False
        self._p2_triples = 0
        self._mirror_consumed = 0
        self._longatk_done = False
        self._linglong = 0
        self.phase = "p2_white"

    def _phase_p2_white(self) -> None:
        """攒白球：有白球直接点镜刃球；没有才消 2 组蓝三消（每组 +2 白球）。"""
        snapshot, form = self._sense()
        if form == FORM_P1:
            # 二段大已放（球转回红黄）→ 回常态
            self.action.logger.info("霁梦: 已回到常态形态")
            self.phase = "idle"
            return
        # 白球没攒够（未消够 2 组蓝三消）→ 继续消蓝，**不要提前进镜刃球**
        # （白球上限 4 = 2 组蓝三消；指示灯最多显示 3 颗且滞后，读数不可作触发条件）
        # 白球指示灯读数 **0 是可靠的**（灯不亮=确实没有白球）；
        # 1/2/3 的具体值不可靠（最多显示 3 颗且滞后），故只用 0/非0 判断
        # 白球够不够 4 个只看「消够 2 组蓝三消」（每组 +2，确定计数）；
        # 指示灯最多显示 3 颗且滞后，读数**不能**用来判断够不够
        if self._p2_triples >= _P2_TRIPLE_TARGET:
            self.phase = "p2_mirror"
            return
        # P2 槽 1（索引 0）被镜刃球图标覆盖，HSV 会误判为蓝球 → 必须忽略，
        # 否则目标永远是槽 1（镜刃球），消蓝球永远不生效
        plan = self.action.plan_signal_ball_elimination("blue", ignore_slots={0})
        if plan.target > 0:
            # 蓝三消 → 白球 +2
            self.action.ball_elimination_target(plan)
            self._p2_triples += 1
            self._energy_est += _ENERGY_TRIPLE  # 三消 +12 必杀能量
        elif plan.target < 0:
            # 无蓝三连：消球（移球/双消/单消）——不产白球，但有能量收益，
            # 且消掉旧球能让存储球补进可见槽，为后续蓝三消创造条件
            self.action.ball_elimination_target(plan)
            self._energy_est += (
                _ENERGY_SINGLE if plan.target in (-1, -2) else _ENERGY_DOUBLE
            )
        else:
            # 蓝球不够（凑不出三连）→ 连续普攻回蓝球（同上，连打模式）
            self.action.attack_burst(
                count=_CONTINUOUS_ATTACK_COUNT_P2,
                interval=_CONTINUOUS_ATTACK_INTERVAL_MS,
            )

    def _calibrate_mirror(self) -> tuple[int, int] | None:
        """运行时标定镜刃球键位：点击候选直到白球减少，返回命中坐标。

        UI 位置会漂移（球栏圆盘 / 键位双飞刃 / 备用点），不能只信硬编码坐标。
        """
        for xy in _MIRROR_CANDIDATES:
            before = self._white_balls()
            if before <= 0:
                continue
            self.action.tap_xy(*xy, times=1, interval_ms=_MIRROR_TAP_INTERVAL_MS)
            time.sleep(_WHITE_SETTLE_SEC)
            after = self._white_balls()
            if after < before:
                self.action.logger.info("霁梦: 镜刃球键位标定 %s", xy)
                self._calibrate_count += 1
                return xy
        # 候选全不命中 → 网格扫描兜底
        x0, x1, y0, y1, step = _MIRROR_SCAN
        tried = 0
        for y in range(y0, y1, step):
            for x in range(x0, x1, step):
                if tried >= _MIRROR_SCAN_MAX:
                    return None
                tried += 1
                before = self._white_balls()
                if before <= 0:
                    return None
                self.action.tap_xy(x, y, times=1, interval_ms=_MIRROR_TAP_INTERVAL_MS)
                time.sleep(0.25)
                after = self._white_balls()
                if after < before:
                    self.action.logger.info("霁梦: 镜刃球键位扫描命中 (%d,%d)", x, y)
                    return (x, y)
        return None

    def _phase_p2_mirror(self) -> None:
        """镜刃球连点：每段耗 1 白球（+25 流影值）。

        白球指示灯读数有滞后，故用**累计消耗计数**判定流影值是否满
        （滞后只会低估，不会误判为满）；每次点击后留一拍稳定时间。
        """
        if self._mirror_xy is None:
            self._mirror_xy = self._calibrate_mirror()
            if self._mirror_xy is None:
                self.action.logger.warning("霁梦: 未标定到镜刃球键位，回白球阶段")
                self.phase = "p2_white"
                return
        # 连续快速多点几次（不留间隔）——用户反馈「最后一个有时点不到」，
        # 且白球有时 5 个。多点的空击无害（没白球就不消耗），
        # 但能保证每颗白球都被点到。流影值按「满 4 段」计（上限 100%）
        self.action.tap_xy(
            *self._mirror_xy, times=_MIRROR_TAP_COUNT, interval_ms=_MIRROR_TAP_INTERVAL_MS
        )
        self._mirror_taps = _WHITE_FOR_FLOW  # 连点覆盖后按满段计（流影值 100%）
        self._energy_est += _ENERGY_MIRROR_SEGMENT * _WHITE_FOR_FLOW
        self._linglong += _LINGLONG_FROM_WHITE  # 白球满 4 颗 → 玲珑心 +6
        self.action.logger.info(
            "霁梦: 镜刃球连点 %d 次（流影值≈100%%，玲珑心≈%d 层）",
            _MIRROR_TAP_COUNT,
            self._linglong,
        )
        self.phase = "p2_longatk"

    def _phase_p2_longatk(self) -> None:
        """长按普攻：晓梦寻光两段（消耗流影值 100，玲珑心 +6）。

        二段大需要玲珑心（长按普攻才叠层），故长按执行后即认为已叠层；
        流影值不足 50 时长按不会触发（资源回退重试即可）。
        """
        # 镜刃球点完 → 长按之间的结算等待：流影值/玲珑心需要时间结算，
        # 立即长按会打在「流影值未满」上，只出一段
        time.sleep(_WHITE_TO_LONGATK_SEC)
        self.action.long_press_xy(*_ATTACK_P2_XY, duration=_LONG_ATTACK_MS)
        self._longatk_done = True
        if self._mirror_taps >= _WHITE_FOR_FLOW:
            self._linglong += _LINGLONG_FROM_LONGATK  # 满流影值长按 → 玲珑心 +6
        self._energy_est += _ENERGY_LONGATK  # 晓梦寻光两段 +48 必杀能量
        self.action.logger.info(
            "霁梦: 终于梦醒时分（流影值消耗白球 %d）", self._mirror_consumed
        )
        self.phase = "p2_ult"

    def _cast_ult2(self, snapshot) -> None:
        """释放二段大「镜映新生」并进入演出等待态。"""
        self.action.use_skill_until_empty()
        self._ult2_count += 1
        self.action.logger.info(
            "霁梦: 映天地渡你新生（遥测: 二段大%d 资源回退%d 键位标定%d）",
            self._ult2_count,
            self._recycle_count,
            self._calibrate_count,
        )
        self._p2_triples = 0
        self._mirror_consumed = 0
        self._longatk_done = False
        self._mirror_taps = 0
        self._linglong = 0  # 二段大消耗所有玲珑心
        self._energy_est = 0  # 二段大消耗 100 必杀能量
        self._ult2_done = True  # 本轮已放二段大，形态未回落前不再放第二次
        # 演出期间球仍是蓝色——等球转回红黄再回常态，避免重复放大招
        self._settle_deadline = time.monotonic() + _ULT2_SETTLE_SEC
        self.phase = "p2_settle"

    def _phase_p2_energy(self) -> None:
        """只攒必杀能量：玲珑心已满（威力已到位），不必重跑镜刃球+长按。"""
        snapshot, form = self._sense()
        if form == FORM_P1:
            self.phase = "idle"
            return
        # 攒能量期间能量随时可能够 → **够就立刻放**（别只顾攒不放）
        # 注意：这里**不检查 _longatk_done**——回退时它会清零，
        # 但玲珑心满 12 层本身已证明「长按过且威力到位」
        if (
            ult2_energy_ready(self.action.vision_frame(fresh=True))
            and self._linglong >= _LINGLONG_MAX
            and not self._ult2_done
        ):
            self._cast_ult2(snapshot)
            return
        # P2 槽 1（索引 0）被镜刃球图标覆盖，HSV 会误判为蓝球 → 必须忽略，
        # 否则目标永远是槽 1（镜刃球），消蓝球永远不生效
        plan = self.action.plan_signal_ball_elimination("blue", ignore_slots={0})
        if plan.target > 0:
            self.action.ball_elimination_target(plan)
            self._energy_est += _ENERGY_TRIPLE
        else:
            self.action.attack_burst(
                count=_CONTINUOUS_ATTACK_COUNT_P2,
                interval=_CONTINUOUS_ATTACK_INTERVAL_MS,
            )
            self._energy_est += _CONTINUOUS_ATTACK_COUNT_P2  # 普攻 +1/次

    def _phase_p2_settle(self) -> None:
        """二段大演出后等待：球转回红黄才回常态；超时也回（避免卡死）。"""
        time.sleep(_SETTLE_POLL_SEC)
        snapshot, form = self._sense()
        if form == FORM_P1:
            self.action.logger.info("霁梦: 形态已回常态")
            self.phase = "idle"
            return
        if time.monotonic() >= self._settle_deadline:
            self.action.logger.info("霁梦: 演出后等待超时，按常态继续")
            self.phase = "idle"
            return

    def _phase_p2_ult(self) -> None:
        """二段大「镜映新生」：需能量 ≥100 且白球已耗尽（玲珑心已叠层）。"""
        snapshot, form = self._sense()
        if form == FORM_P1:
            self.phase = "idle"
            return
        white = self._white_balls()
        # 二段大前置（官方描述，**满威力优先**）：
        #   ① 玲珑心满 12 层 —— 白球 4 颗(+6) + 满流影值长按普攻(+6) = 满增伤
        #   ② 必杀能量 ≥100（左上血条下那条就是必杀能量条）
        #   ③ 镜刃球满 4 段（流影值 100%，长按才出两段）
        # 图标判据抗抖动：连续两帧都判「满」才算满（演出中间帧会短暂暗掉）
        energy_ok = ult2_energy_ready(
            self.action.vision_frame(fresh=True)
        ) and ult2_energy_ready(self.action.vision_frame(fresh=True))
        flow_ready = (
            self._longatk_done
            and self._mirror_taps >= _WHITE_FOR_FLOW
            and self._linglong >= _LINGLONG_MAX
        )
        if energy_ok and flow_ready and not self._ult2_done:
            self._cast_ult2(snapshot)
            return
        # 资源不足 → 回资源循环（玲珑心未叠满时二段大放不出）
        self._recycle_count += 1
        self.action.logger.info(
            "霁梦: 二段大条件不足（能量条%d 估算%d/%d 玲珑心%d/%d 已长按=%s "
            "镜刃球段数%d 白球读数%d，资源回退%d 次）",
            snapshot.energy_value,
            self._energy_est,
            _ULT2_ENERGY,
            self._linglong,
            _LINGLONG_MAX,
            self._longatk_done,
            self._mirror_taps,
            white,
            self._recycle_count,
        )
        # 先取当前状态（下面会把 _longatk_done 清零，再判断就晚了）
        power_ready = self._linglong >= _LINGLONG_MAX and self._longatk_done
        self._p2_triples = 0
        self._mirror_consumed = 0
        self._longatk_done = False
        self._mirror_taps = 0
        # 注意：**玲珑心不重置**——二段大才消耗它，攒能量回退不该丢已叠的层
        if power_ready:
            # 威力已到位（玲珑心满 + 已长按过），只差能量 → 只攒能量，
            # 不重跑镜刃球 + 长按
            self.phase = "p2_energy"
        else:
            # 玲珑心未满 → 继续攒白球 + 镜刃球 + 长按普攻
            self.phase = "p2_white"
