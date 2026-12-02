"""SelectRole 的参数解析：attach 优先，pick 允许字符串/单元素数组。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from action.basics.SelectRole import normalize_pick, resolve_params

from test_support.fakes import FakeContext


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
