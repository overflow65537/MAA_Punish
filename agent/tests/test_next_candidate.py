"""耐力不足换人：把一个色位换成候选池里的下一个角色。

口径（2026-12-03 定）：游戏只在战斗结束才扣次数，检测不到；所以仍然"点中即清"，
但耐力不足（游戏侧=0）发生时不再整体失败，而是换下一个候选，``max_tries`` 兜底。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from action.basics.NextCandidate import NextCandidate
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.types import Card

from test_support.fakes import FakeContext

ATTACKER_ICE = "露西亚·逆冕"  # Attacker / ice 100 / gen3
ATTACKER_FIRE = "里·超刻"  # Attacker / fire 100 / gen2
TANK = "神威·不落日"  # Tank / fire 100 / gen3
TANK2 = "七实·芒星之迹"  # Tank / gen2
SUPPORT = "布偶熊·骇影"  # Support / ice 100 / gen3
SUPPORT2 = "维罗妮卡·铮骨"  # Support / physical 100 / gen2


def _argv(param: dict, node: str = "换人_R") -> SimpleNamespace:
    return SimpleNamespace(node_name=node, custom_action_param=json.dumps(param))


def _context(
    tmp_path,
    monkeypatch,
    cards: list[Card],
    *,
    source: str = "选人_R",
    source_attach: dict | None = None,
    plan: dict | None = None,
    others: dict | None = None,
) -> FakeContext:
    path = tmp_path / "box_cache.json"
    save(path, BoxCache(elements={"ice": list(cards)}))
    monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)

    node_data: dict = {
        "计划队伍": {
            "attach": dict(
                plan
                if plan is not None
                else {"element": "ice", "need_cage": True, "size": 3},
                planned=True,
            )
        }
    }
    node_data[source] = {"attach": dict(source_attach or {})}
    for node, attach in (others or {}).items():
        node_data[node] = {"attach": dict(attach)}
    return FakeContext(node_data=node_data)


def _attach(context: FakeContext, node: str) -> dict:
    return context.get_node_data(node)["attach"]


class TestNextCandidate:
    def test_picks_next_attacker_in_ranking_order(self, tmp_path, monkeypatch):
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(ATTACKER_ICE), Card(ATTACKER_FIRE), Card(TANK), Card(SUPPORT)],
            source_attach={"pick": ATTACKER_ICE, "picked": ATTACKER_ICE, "tried": [ATTACKER_ICE]},
        )

        result = NextCandidate().run(context, _argv({"slot": "R", "source": "选人_R"}))

        assert result.success is True
        attach = _attach(context, "选人_R")
        assert attach["pick"] == ATTACKER_FIRE
        assert attach["tried"] == [ATTACKER_ICE, ATTACKER_FIRE]
        assert attach["tries"] == 1

    def test_r_wildcard_takes_best_of_tank_and_support(self, tmp_path, monkeypatch):
        """R 是万能位：没有进攻型时，按排名取装甲/辅助里最优的那个（与 plan_team 一致）。"""
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(ATTACKER_ICE), Card(TANK), Card(SUPPORT)],
            source_attach={"pick": ATTACKER_ICE, "picked": ATTACKER_ICE},
        )

        result = NextCandidate().run(context, _argv({"slot": "R", "source": "选人_R"}))

        assert result.success is True
        # 布偶熊（ice 100 / gen3）排名在神威·不落日（ice 0 / gen3）之前
        assert _attach(context, "选人_R")["pick"] == SUPPORT

    def test_y_only_takes_tank(self, tmp_path, monkeypatch):
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(TANK), Card(TANK2), Card(SUPPORT)],
            source="选人_Y",
            source_attach={"pick": TANK, "picked": TANK},
        )

        result = NextCandidate().run(
            context, _argv({"slot": "Y", "source": "选人_Y"}, node="换人_Y")
        )

        assert result.success is True
        assert _attach(context, "选人_Y")["pick"] == TANK2

    def test_b_only_takes_support(self, tmp_path, monkeypatch):
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(SUPPORT), Card(SUPPORT2), Card(TANK)],
            source="选人_B",
            source_attach={"pick": SUPPORT, "picked": SUPPORT},
        )

        result = NextCandidate().run(
            context, _argv({"slot": "B", "source": "选人_B"}, node="换人_B")
        )

        assert result.success is True
        assert _attach(context, "选人_B")["pick"] == SUPPORT2

    def test_excludes_roles_already_used_by_other_slots(self, tmp_path, monkeypatch):
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(SUPPORT), Card(SUPPORT2)],
            source="选人_B",
            source_attach={"pick": SUPPORT, "picked": SUPPORT},
            others={"选人_R": {"picked": SUPPORT2}},
        )

        result = NextCandidate().run(
            context, _argv({"slot": "B", "source": "选人_B"}, node="换人_B")
        )

        assert result.success is False
        assert context.pipeline_overrides == []

    def test_stops_after_max_tries(self, tmp_path, monkeypatch):
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(TANK), Card(TANK2)],
            source="选人_Y",
            source_attach={"pick": TANK, "picked": TANK, "tries": 2},
        )

        result = NextCandidate().run(
            context,
            _argv({"slot": "Y", "source": "选人_Y", "max_tries": 2}, node="换人_Y"),
        )

        assert result.success is False
        assert context.pipeline_overrides == []

    def test_zero_cage_roles_are_filtered_out(self, tmp_path, monkeypatch):
        """缓存里次数=0 的人不该再被换上来（耐力不足的往往就是这种）。"""
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(TANK, cage=0), Card(TANK2, cage=3)],
            source="选人_Y",
            source_attach={"pick": TANK, "picked": TANK},
        )

        result = NextCandidate().run(
            context, _argv({"slot": "Y", "source": "选人_Y"}, node="换人_Y")
        )

        assert result.success is True
        assert _attach(context, "选人_Y")["pick"] == TANK2

    def test_empty_cache_fails(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)
        context = FakeContext(node_data={"选人_R": {"attach": {"picked": ATTACKER_ICE}}})

        result = NextCandidate().run(context, _argv({"slot": "R", "source": "选人_R"}))

        assert result.success is False

    def test_no_recognized_role_fails(self, tmp_path, monkeypatch):
        """缓存里有卡但一个都认不出：等于没有候选，失败且不写回 ``pick``。"""
        context = _context(
            tmp_path,
            monkeypatch,
            [Card("疑似角色甲"), Card("疑似角色乙")],
            source_attach={"pick": "疑似角色甲", "picked": "疑似角色甲"},
        )

        result = NextCandidate().run(context, _argv({"slot": "R", "source": "选人_R"}))

        assert result.success is False
        assert context.pipeline_overrides == []
        assert _attach(context, "选人_R")["pick"] == "疑似角色甲"  # 原值不动

    @pytest.mark.parametrize("slot", ["G", "", None])
    def test_invalid_slot_fails(self, tmp_path, monkeypatch, slot):
        context = _context(tmp_path, monkeypatch, [Card(TANK)])

        result = NextCandidate().run(
            context, _argv({"slot": slot, "source": "选人_R"})
        )

        assert result.success is False

    def test_manual_pick_is_never_swapped(self, tmp_path, monkeypatch):
        """手动「选择人物」：计划队伍没跑过，不能把玩家指定的角色换成别人。"""
        context = _context(
            tmp_path,
            monkeypatch,
            [Card(TANK), Card(TANK2)],
            source="选人_Y",
            source_attach={"pick": TANK, "picked": TANK},
            plan={"element": "", "need_cage": True, "size": 3},
        )
        context.get_node_data("计划队伍")["attach"].pop("planned")  # 手动模式没有这个标记

        result = NextCandidate().run(
            context, _argv({"slot": "Y", "source": "选人_Y"}, node="换人_Y")
        )

        assert result.success is False
        assert context.pipeline_overrides == []

    def test_missing_source_fails(self, tmp_path, monkeypatch):
        context = _context(tmp_path, monkeypatch, [Card(TANK)])

        result = NextCandidate().run(context, _argv({"slot": "R"}))

        assert result.success is False

    def test_uses_cache_prefix(self, tmp_path, monkeypatch):
        """多账号：前缀从选人节点兜底，别读成默认缓存。"""
        seen: list[str | None] = []
        path = tmp_path / "main_box_cache.json"
        save(path, BoxCache(elements={"ice": [Card(TANK), Card(TANK2)]}))
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None, **kw: (seen.append(prefix), path)[1]
        )
        context = FakeContext(
            node_data={
                "计划队伍": {
                    "attach": {"element": "ice", "need_cage": True, "planned": True}
                },
                "选人_Y": {
                    "attach": {
                        "pick": TANK,
                        "picked": TANK,
                        "cache_prefix": "main",
                    }
                },
            }
        )

        result = NextCandidate().run(
            context, _argv({"slot": "Y", "source": "选人_Y"}, node="换人_Y")
        )

        assert result.success is True
        assert seen == ["main"]
