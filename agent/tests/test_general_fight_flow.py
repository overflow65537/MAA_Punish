"""GeneralFight 流程：大招就绪不该把消球整拍吃掉。

回归背景：``energy_ready`` 在某些角色上会长时间常驻（能量条开大后不消失），
旧写法是「命中就 return」，于是 ``_farm_ball()`` 整场都轮不到——
实测某场 25 个 tick 里 0 次消球。现在改成同一拍先过球决策、再把大招
排到下一拍，所以这里断言两个东西：**球决策发生了** 且 **phase 仍然进 ult**。
"""

from __future__ import annotations

from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.roles.general_fight import GeneralFight
from test_support.fakes import FakeContext


class FakeCombat:
    """只提供 BaseRole / GeneralFight 用到的那几项。"""

    def __init__(self, snapshot: BattleSnapshot | None = None) -> None:
        self.context = FakeContext()
        self.snapshot = snapshot
        self.switch_requests: list[object] = []
        self.phase = "idle"

    def request_role_switch(self, role: object) -> None:
        self.switch_requests.append(role)


def _make_role(snapshot: BattleSnapshot | None) -> tuple[GeneralFight, list[str]]:
    """造一个 farm 相位的通用作战，并把两条动作换成纯记录。"""
    combat = FakeCombat(snapshot)
    role = GeneralFight(combat, "R", "GeneralFight")  # type: ignore[arg-type]
    role.phase = "farm"
    calls: list[str] = []
    role.action.continuous_attack = lambda *a, **k: calls.append("attack") or True  # type: ignore[method-assign]
    role.action.ball_elimination_target = lambda *a, **k: calls.append("ball") or True  # type: ignore[method-assign]
    return role, calls


class TestEnergyReadyDoesNotStarveFarm:
    def test_ball_decision_runs_even_when_energy_ready(self) -> None:
        """能量就绪 + 有三消 → 这一拍仍然消球，并把大招排到下一拍。"""
        snapshot = BattleSnapshot(
            ball_sequence=("red", "red", "red", None, None, None, None, None),
            ball_count=3,
            energy_ready=True,
        )
        role, calls = _make_role(snapshot)

        role.do_perform()

        assert calls == ["ball"], "大招就绪时消球仍必须执行"
        assert role.phase == "ult", "同一拍里要把大招排上"

    def test_attack_fallback_when_no_triple(self) -> None:
        """能量就绪 + 球栏没有可消目标 → 走普攻，同样进 ult。"""
        snapshot = BattleSnapshot(
            ball_sequence=("red", "blue", None, None, None, None, None, None),
            ball_count=2,
            energy_ready=True,
        )
        role, calls = _make_role(snapshot)

        role.do_perform()

        assert calls == ["attack"]
        assert role.phase == "ult"

    def test_energy_not_ready_keeps_farm_phase(self) -> None:
        """能量没就绪 → 行为不变：消球、留在 farm。"""
        snapshot = BattleSnapshot(
            ball_sequence=("red", "red", "red", None, None, None, None, None),
            ball_count=3,
            energy_ready=False,
        )
        role, calls = _make_role(snapshot)

        role.do_perform()

        assert calls == ["ball"]
        assert role.phase == "farm"

    def test_farm_ball_runs_without_snapshot(self) -> None:
        """没有快照（专属角色未接入）时走旧路径，也不能因为能量就绪被跳过。"""
        role, calls = _make_role(None)
        role.action.check_Skill_energy_bar = lambda *a, **k: True  # type: ignore[method-assign]
        role.action.count_signal_balls = lambda *a, **k: 0  # type: ignore[method-assign]
        role.action.plan_signal_ball_elimination = (  # type: ignore[method-assign]
            lambda *a, **k: type("Plan", (), {"target": 0})()
        )

        role.do_perform()

        assert calls == ["attack"]
        assert role.phase == "ult"


def _triple_snapshot(*, ball_count: int, energy_ready: bool = False) -> BattleSnapshot:
    """球栏一直有三消、球数也够：纯看消球/普攻怎么交替。"""
    return BattleSnapshot(
        ball_sequence=("red", "red", "red", None, None, None, None, None),
        ball_count=ball_count,
        energy_ready=energy_ready,
    )


class TestEliminateAndAttackInterleave:
    """消球穿插普攻：只点球不普攻 = 角色原地站着（历战映射 45 秒零输出的现场）。"""

    def test_three_balls_then_one_attack(self) -> None:
        role, calls = _make_role(_triple_snapshot(ball_count=8))

        for _ in range(4):
            role.do_perform()

        assert calls == ["ball", "ball", "ball", "attack"]

    def test_attack_resets_the_streak(self) -> None:
        role, calls = _make_role(_triple_snapshot(ball_count=8))

        for _ in range(8):
            role.do_perform()

        assert calls == ["ball", "ball", "ball", "attack"] * 2

    def test_empty_ball_bar_attacks_instead_of_pinging(self) -> None:
        """球数为 0 还去点球就是空点（历战映射 0/16 那 24 秒）。"""
        role, calls = _make_role(_triple_snapshot(ball_count=0))

        role.do_perform()

        assert calls == ["attack"]

    def test_first_tick_still_pings(self) -> None:
        """刚进 farm 的第一拍不该被普攻吃掉。"""
        role, calls = _make_role(_triple_snapshot(ball_count=8))

        role.do_perform()

        assert calls == ["ball"]

    def test_reset_state_clears_streak(self) -> None:
        role, _calls = _make_role(_triple_snapshot(ball_count=8))
        for _ in range(3):
            role.do_perform()
        assert role._elim_streak == 3

        role.reset_state()

        assert role._elim_streak == 0
