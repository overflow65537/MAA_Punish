"""战斗结束扣次数：一屏只扣一次，扣的是本场上场的那三个人。

真机口径（2026-12-03）：游戏只在**战斗完成后**才 -1，所以扣次挂在「战斗结束/保存分数」
那一屏上；点击重试时同一屏会被再次命中，``charged`` 开关挡住重复扣减。

扣谁：``战斗队伍色位.attach.names``（由 ``ReadTeamRoster`` 在战前读取时写）。
**不能拿 cls_name 反查**——``GeneralFight`` 是 17 个泛用手法角色共用的 cls。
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
GENERIC_NAME = "亚里莎·回音"  # cls 也是 GeneralFight，和占位撞名
GENERIC_CLS = "GeneralFight"


def _argv(node: str = NODE) -> SimpleNamespace:
    return SimpleNamespace(node_name=node, custom_action_param="")


def _run(context: FakeContext, node: str = NODE):
    return ConsumeCage().run(context, _argv(node))


def _roster(names: dict | None = None, cls: dict | None = None) -> dict:
    """默认给一套"选人链写出来的" roster：cls + names 都有。"""
    return {
        **(cls or {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}),
        "names": names
        if names is not None
        else {"R": R_NAME, "Y": Y_NAME, "B": B_NAME},
    }


def _context(
    tmp_path,
    monkeypatch,
    cards: list[Card],
    *,
    roster: dict | None = None,
    node_attach: dict | None = None,
    prefix_nodes: dict | None = None,
    cage: bool = True,
    prefix: str | None = "main",
) -> tuple[FakeContext, object]:
    path = tmp_path / "box_cache.json"
    save(path, BoxCache(elements={"ice": list(cards)}))
    monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)

    node_data: dict = {
        TEAM_ROSTER_NODE: {"attach": roster if roster is not None else _roster()},
        NODE: {"attach": dict(node_attach or {})},
    }
    # 缓存前缀现在由 UID 模块写进「检查UID」节点；默认给一份，模拟已识别。
    if prefix:
        node_data["检查UID"] = {"attach": {"cache_prefix": prefix}}
    for node, attach in (prefix_nodes or {}).items():
        node_data[node] = {"attach": attach}
    if cage:
        node_data.setdefault("选人_R", {"attach": {}})["attach"]["cage"] = True
    return FakeContext(node_data=node_data), path


class TestRosterNames:
    def test_reads_names_in_team_order(self):
        roster = {"R": R_CLS, "Y": Y_CLS, "B": B_CLS, "names": {"R": R_NAME, "Y": Y_NAME, "B": B_NAME}}

        assert roster_names(roster) == [R_NAME, Y_NAME, B_NAME]

    def test_skips_empty_slots(self):
        assert roster_names({"names": {"R": R_NAME, "Y": "", "B": B_NAME}}) == [
            R_NAME,
            B_NAME,
        ]

    def test_dedupes_same_person(self):
        assert roster_names({"names": {"R": R_NAME, "Y": R_NAME, "B": ""}}) == [R_NAME]

    def test_missing_names_field_is_empty(self):
        """预设编队路径只写 cls，没有 names → 不能猜。"""
        assert roster_names({"R": R_CLS, "Y": Y_CLS, "B": B_CLS}) == []

    def test_generic_cls_role_uses_its_real_name(self):
        """泛用手法角色（cls 撞 GeneralFight）照样按名字扣，不会被当成占位跳过。"""
        roster = {"R": GENERIC_CLS, "Y": "", "B": "", "names": {"R": GENERIC_NAME}}

        assert roster_names(roster) == [GENERIC_NAME]


class TestConsumeCage:
    def test_skipped_outside_cage_mode(self, tmp_path, monkeypatch):
        """战区/主线也会经过「战斗结束」，没有 cage 标记时绝不能动囚笼次数。"""
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, cage=3)],
            roster=_roster(names={"R": R_NAME}, cls={"R": R_CLS, "Y": "", "B": ""}),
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
            [Card(R_NAME, cage=3), Card(Y_NAME, cage=3), Card(B_NAME, cage=3)],
        )

        result = _run(context)

        assert result.success is True
        cards = {card.name: card.cage for card in box_cache.load(path).cards("ice")}
        assert cards == {R_NAME: 2, Y_NAME: 2, B_NAME: 2}

    def test_generic_cls_role_is_still_charged(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(GENERIC_NAME, cage=3)],
            roster=_roster(names={"R": GENERIC_NAME}, cls={"R": GENERIC_CLS, "Y": "", "B": ""}),
        )

        _run(context)

        assert box_cache.load(path).find(GENERIC_NAME).cage == 2

    def test_never_goes_below_zero(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, cage=0), Card(Y_NAME, cage=1)],
        )

        _run(context)

        cards = {card.name: card.cage for card in box_cache.load(path).cards("ice")}
        assert cards[R_NAME] == 0
        assert cards[Y_NAME] == 0

    def test_marks_charged_and_skips_second_time(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path, monkeypatch, [Card(R_NAME, cage=3)]
        )

        _run(context)
        _run(context)  # 同一屏重试：不该再扣

        assert box_cache.load(path).find(R_NAME).cage == 2
        assert context.get_node_data(NODE)["attach"]["charged"] is True

    def test_reset_flag_allows_next_round(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, cage=3)],
            roster=_roster(names={"R": R_NAME}, cls={"R": R_CLS, "Y": "", "B": ""}),
            node_attach={"charged": False},
        )

        _run(context)
        context.get_node_data(NODE)["attach"]["charged"] = False  # 清零队伍色位 复位
        _run(context)

        assert box_cache.load(path).find(R_NAME).cage == 1

    def test_role_missing_from_cache_is_skipped(self, tmp_path, monkeypatch):
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(Y_NAME, cage=3)],
            roster=_roster(names={"R": R_NAME, "Y": Y_NAME}, cls={"R": R_CLS, "Y": Y_CLS, "B": ""}),
        )

        result = _run(context)

        assert result.success is True
        assert box_cache.load(path).find(Y_NAME).cage == 2  # 认得的人照扣

    def test_preset_roster_is_noop(self, tmp_path, monkeypatch):
        """预设编队只写 cls、没有 names：不知道上场的是谁，宁可不扣。"""
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, cage=3)],
            roster={"R": GENERIC_CLS, "Y": GENERIC_CLS, "B": GENERIC_CLS},
        )

        result = _run(context)

        assert result.success is True
        assert box_cache.load(path).find(R_NAME).cage == 3
        assert context.get_node_data(NODE)["attach"]["charged"] is True

    def test_missing_cache_file_does_not_create_one(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)
        context = FakeContext(
            node_data={
                TEAM_ROSTER_NODE: {"attach": _roster(names={"R": R_NAME}, cls={"R": R_CLS, "Y": "", "B": ""})},
                NODE: {"attach": {}},
                "选人_R": {"attach": {"cage": True}},
            }
        )

        result = _run(context)

        assert result.success is True
        assert path.exists() is False

    def test_uses_cache_prefix(self, tmp_path, monkeypatch):
        seen: list[str | None] = []
        path = tmp_path / "main_box_cache.json"
        save(path, BoxCache(elements={"ice": [Card(R_NAME, cage=3)]}))
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None, **kw: (seen.append(prefix), path)[1]
        )
        context = FakeContext(
            node_data={
                TEAM_ROSTER_NODE: {"attach": _roster(names={"R": R_NAME}, cls={"R": R_CLS, "Y": "", "B": ""})},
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
        context, path = _context(
            tmp_path,
            monkeypatch,
            [Card(R_NAME, cage=2), Card(R_NAME + "[试用]", cage=2)],
            roster=_roster(names={"R": R_NAME}, cls={"R": R_CLS, "Y": "", "B": ""}),
        )

        _run(context)

        assert [card.cage for card in box_cache.load(path).cards("ice")] == [1, 1]
