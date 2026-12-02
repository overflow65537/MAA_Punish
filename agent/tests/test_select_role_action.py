"""SelectRole 的参数解析与"点中即清"次数（R9）。

- attach 优先，pick 允许字符串/单元素数组；
- ``cage: true`` 时点中即把该角色在 box 缓存里的剩余次数写 0（本体/试用同一张卡）。
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

from action.basics.SelectRole import SelectRole, normalize_pick, resolve_params
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.pick_role import PickResult
from action.basics.selection.types import Card

from test_support.fakes import FakeContext

LOGGER_NAME = "action.basics.SelectRole"
R_NAME = "露西亚·逆冕"


def _argv(node_name: str = "选人_R", param: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        node_name=node_name,
        custom_action_param=json.dumps(param) if param is not None else "",
    )


class TestNormalizePick:
    def test_string(self):
        assert normalize_pick("  露西亚·逆冕 ") == "露西亚·逆冕"

    def test_single_element_list(self):
        assert normalize_pick(["布偶熊·骇影"]) == "布偶熊·骇影"

    def test_multi_element_list_takes_first(self):
        assert normalize_pick(["A", "B"]) == "A"

    def test_empty_values(self):
        assert normalize_pick("") == ""
        assert normalize_pick([]) == ""
        assert normalize_pick(None) == ""
        assert normalize_pick(123) == ""

    def test_list_with_junk(self):
        assert normalize_pick([None, "  ", "C"]) == "C"


class TestResolveParams:
    def test_attach_wins_over_param(self):
        context = FakeContext(
            node_data={"选人_R": {"attach": {"pick": "attach名", "element": "ice"}}}
        )
        argv = _argv(param={"pick": "param名", "max_pages": 3})

        params = resolve_params(context, argv)

        assert params["pick"] == "attach名"
        assert params["element"] == "ice"
        assert params["max_pages"] == 3  # 只在 param 里，保留

    def test_missing_attach_falls_back_to_param(self):
        context = FakeContext(node_data={})
        argv = _argv(param={"pick": "param名"})

        assert resolve_params(context, argv)["pick"] == "param名"

    def test_broken_json_does_not_crash(self):
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "A"}}})
        argv = SimpleNamespace(node_name="选人_R", custom_action_param="{oops")

        assert resolve_params(context, argv)["pick"] == "A"

    def test_empty_all(self):
        context = FakeContext(node_data={})
        argv = _argv(param=None)

        assert resolve_params(context, argv) == {}


# -- 点中即清囚笼次数（R9） -------------------------------------------


def _cache(tmp_path, elements: dict[str, list[Card]]):
    path = tmp_path / "box_cache.json"
    save(path, BoxCache(elements=elements))
    return path


class TestConsumeCage:
    def test_does_nothing_when_cage_is_off(self, monkeypatch):
        touched: list[str | None] = []
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None: touched.append(prefix)
        )

        SelectRole._consume_cage({}, PickResult(True, R_NAME))

        assert touched == []

    def test_zeroes_owned_and_trial_cards(self, tmp_path, monkeypatch):
        path = _cache(
            tmp_path,
            {"ice": [Card(R_NAME, 1, cage=3), Card(R_NAME + "[试用]", 2, cage=3)]},
        )
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)

        SelectRole._consume_cage({"cage": True}, PickResult(True, R_NAME + "[试用]"))

        assert [card.cage for card in box_cache.load(path).cards("ice")] == [0, 0]

    def test_uses_cache_prefix_of_the_account(self, tmp_path, monkeypatch):
        seen: list[str | None] = []
        path = _cache(tmp_path, {"ice": [Card(R_NAME, 1, cage=3)]})
        monkeypatch.setattr(
            box_cache,
            "cache_path",
            lambda prefix=None: (seen.append(prefix), path)[1],
        )

        SelectRole._consume_cage(
            {"cage": True, "cache_prefix": "main"}, PickResult(True, R_NAME)
        )

        assert seen == ["main"]
        assert box_cache.load(path).find(R_NAME).cage == 0

    def test_role_missing_from_cache_only_warns(self, tmp_path, monkeypatch, caplog):
        path = _cache(tmp_path, {"fire": [Card("里·超刻", 1, cage=3)]})
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)

        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            SelectRole._consume_cage({"cage": True}, PickResult(True, R_NAME))

        assert "不在 box 缓存" in caplog.text
        assert box_cache.load(path).find("里·超刻").cage == 3  # 其它角色不受影响

    def test_missing_cache_file_does_not_create_one(self, tmp_path, monkeypatch, caplog):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)

        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            SelectRole._consume_cage({"cage": True}, PickResult(True, R_NAME))

        assert "不在 box 缓存" in caplog.text
        assert path.exists() is False

    def test_empty_name_skips(self, tmp_path, monkeypatch, caplog):
        """矩阵界面读不到角色名（require_name=False）：不猜名字，只记一条警告。"""
        touched: list[str | None] = []
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None: touched.append(prefix)
        )

        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            SelectRole._consume_cage({"cage": True}, PickResult(True, ""))

        assert touched == []
        assert "没读到角色名" in caplog.text
