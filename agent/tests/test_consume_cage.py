"""战斗结束扣次数：一屏只扣一次，扣的是本场上场的那三个人。

真机口径（2026-12-03）：游戏只在**战斗完成后**才 -1，所以扣次挂在「战斗结束/保存分数」
那一屏上；点击重试时同一屏会被再次命中，``charged`` 开关挡住重复扣减。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from action.basics.ConsumeCage import ConsumeCage, roster_names
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.types import Card
from action.combat.core.team import TEAM_ROSTER_NODE

from test_support.fakes import FakeContext

NODE = "战斗结束_扣次数"
R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"


def _argv(node: str = NODE) -> SimpleNamespace:
    return SimpleNamespace(node_name=node, custom_action_param="")


def _run(context: FakeContext, node: str = NODE):
    return ConsumeCage().run(context, _argv(node))


def _context(
    tmp_path,
    monkeypatch,
    cards: list[Card],
    *,
    roster: dict | None = None,
    node_attach: dict | None = None,
    prefix_nodes: dict | None = None,
    cage: bool = True,
) -> tuple[FakeContext, object]:
    path = tmp_path / "box_cache.json"
    save(path, BoxCache(elements={"ice": list(cards)}))
    monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)

    node_data: dict = {
        TEAM_ROSTER_NODE: {
            "attach": roster
            if roster is not None
            else {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}
        },
        NODE: {"attach": dict(node_attach or {})},
    }
    for node, attach in (prefix_nodes or {}).items():
        node_data[node] = {"attach": attach}
    if cage:
        node_data.setdefault("选人_R", {"attach": {}})["attach"]["cage"] = True
    return FakeContext(node_data=node_data), path


class TestRosterNames:
    def test_maps_cls_to_display_name(self):
        assert roster_names({"R": R_CLS, "Y": Y_CLS, "B": B_CLS}) == [
            R_NAME,
            Y_NAME,
            B_NAME,
        ]

    def test_skips_empty_and_placeholder(self):
        assert roster_names({"R": R_CLS, "Y": "", "B": "GeneralFight"}) == [R_NAME]

    def test_dedupes(self):
        assert roster_names({"R": R_CLS, "Y": R_CLS, "B": ""}) == [R_NAME]


class TestConsumeCage:
    def test_skipped_outside_cage_mode(self, tmp_path, monkeypatch):
        """战区/主线也会经过「战斗结束」，没有 cage 标记时绝不能动囚笼次数。"""
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, 1, cage=3)],
            roster={"R": R_CLS, "Y": "", "B": ""},
            cage=False,
        )

        result = _run(context)

        assert result.success is True
        assert box_cache.load(path).find(R_NAME).cage == 3
        assert context.get_node_data(NODE)["attach"]["charged"] is True

    def test_decrements_every_slot(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, 1, cage=3), Card(Y_NAME, 2, cage=3), Card(B_NAME, 3, cage=3)],
        )

        result = _run(context)

        assert result.success is True
        cards = {card.name: card.cage for card in box_cache.load(path).cards("ice")}
        assert cards == {R_NAME: 2, Y_NAME: 2, B_NAME: 2}

    def test_never_goes_below_zero(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path, monkeypatch, [Card(R_NAME, 1, cage=0), Card(Y_NAME, 2, cage=1)]
        )

        _run(context)

        cards = {card.name: card.cage for card in box_cache.load(path).cards("ice")}
        assert cards[R_NAME] == 0
        assert cards[Y_NAME] == 0

    def test_marks_charged_and_skips_second_time(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path, monkeypatch, [Card(R_NAME, 1, cage=3)]
        )

        _run(context)
        _run(context)  # 同一屏重试：不该再扣

        assert box_cache.load(path).find(R_NAME).cage == 2
        assert context.get_node_data(NODE)["attach"]["charged"] is True

    def test_reset_flag_allows_next_round(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, 1, cage=3)],
            roster={"R": R_CLS, "Y": "", "B": ""},
            node_attach={"charged": False},
        )

        _run(context)
        context.get_node_data(NODE)["attach"]["charged"] = False  # 清零队伍色位 复位
        _run(context)

        assert box_cache.load(path).find(R_NAME).cage == 1

    def test_unknown_role_is_skipped(self, tmp_path, monkeypatch):
        context, path = _context(tmp_path, monkeypatch, [Card(Y_NAME, 1, cage=3)])

        result = _run(context)

        assert result.success is True
        assert box_cache.load(path).find(Y_NAME).cage == 2  # 认得的人照扣

    def test_empty_roster_is_noop(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, 1, cage=3)],
            roster={"R": "", "Y": "", "B": ""},
        )

        result = _run(context)

        assert result.success is True
        assert box_cache.load(path).find(R_NAME).cage == 3
        assert context.get_node_data(NODE)["attach"]["charged"] is True

    def test_missing_cache_file_does_not_create_one(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
        context = FakeContext(
            node_data={
                TEAM_ROSTER_NODE: {"attach": {"R": R_CLS, "Y": "", "B": ""}},
                NODE: {"attach": {}},
            }
        )

        result = _run(context)

        assert result.success is True
        assert path.exists() is False

    def test_uses_cache_prefix(self, tmp_path, monkeypatch):
        seen: list[str | None] = []
        path = tmp_path / "main_box_cache.json"
        save(path, BoxCache(elements={"ice": [Card(R_NAME, 1, cage=3)]}))
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None: (seen.append(prefix), path)[1]
        )
        context = FakeContext(
            node_data={
                TEAM_ROSTER_NODE: {"attach": {"R": R_CLS, "Y": "", "B": ""}},
                NODE: {"attach": {}},
                "选人_R": {"attach": {"cache_prefix": "main", "cage": True}},
            }
        )

        _run(context)

        assert seen == ["main"]
        assert box_cache.load(path).find(R_NAME).cage == 2

    @pytest.mark.parametrize("trial", [False, True])
    def test_trial_and_owned_share_the_count(self, tmp_path, monkeypatch, trial):
        """本体 / 试用在缓存里是两条，扣的时候一起扣（同一张卡）。"""
        name = R_NAME + ("[试用]" if trial else "")
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, 1, cage=2), Card(R_NAME + "[试用]", 2, cage=2)],
            roster={"R": R_CLS, "Y": "", "B": ""},
        )

        _run(context)

        assert [card.cage for card in box_cache.load(path).cards("ice")] == [1, 1]
