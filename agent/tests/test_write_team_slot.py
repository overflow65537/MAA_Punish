"""P4 记账：WriteTeamSlot 落账 + 扣次数（§7.3 / R9 / R15）。

契约要点：
- attach 优先，其次 custom_action_param（D5）；
- 每次写入都返回/提交写满 R/Y/B 的三键 attach，避免 dict merge 留旧值；
- 角色名解析不到 cls_name 时返回 False，绝不写假账；
- cage 且 use_box_cache 时把角色剩余次数写 0；角色不在缓存里只 warning。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from action.basics.WriteTeamSlot import WriteTeamSlot
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.roster import merge_slot
from action.basics.selection.types import Card
from action.combat.core.team import TEAM_COLORS, TEAM_ROSTER_NODE
from test_support.fakes import FakeContext

LOGGER_NAME = "action.basics.WriteTeamSlot"
SLOT_NODE = "写色位_R"

R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"


# -- 测试辅助 ---------------------------------------------------------


def _argv(param: dict | None = None, *, node_name: str = SLOT_NODE) -> SimpleNamespace:
    raw = "" if param is None else json.dumps(param, ensure_ascii=False)
    return SimpleNamespace(node_name=node_name, custom_action_param=raw)


def _run(
    context: FakeContext,
    param: dict | None = None,
    *,
    node_name: str = SLOT_NODE,
):
    return WriteTeamSlot().run(context, _argv(param, node_name=node_name))


def _roster(context: FakeContext) -> dict[str, str]:
    node = context.get_node_data(TEAM_ROSTER_NODE)
    assert node is not None, f"没有写入 {TEAM_ROSTER_NODE}"
    return node["attach"]


def _write_cache(tmp_path: Path, elements: dict[str, list[Card]]) -> Path:
    path = tmp_path / "box_cache.json"
    save(path, BoxCache(elements=elements))
    return path


def _patch_cache_path(monkeypatch, path: Path) -> Path:
    monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
    return path


def _forbid_cache(monkeypatch) -> None:
    def _fail(prefix=None):
        raise AssertionError("这组参数不应读写 box 缓存")

    monkeypatch.setattr(box_cache, "cache_path", _fail)


# -- merge_slot 纯函数 -------------------------------------------------


class TestMergeSlot:
    def test_fills_all_three_colors_from_empty(self):
        roster = merge_slot(None, "R", R_CLS)

        assert roster == {"R": R_CLS, "Y": "", "B": ""}
        assert set(roster) == set(TEAM_COLORS)

    def test_preserves_other_slots(self):
        roster = merge_slot({"R": R_CLS, "Y": Y_CLS, "B": B_CLS}, "Y", "Other")

        assert roster == {"R": R_CLS, "Y": "Other", "B": B_CLS}

    def test_overwrites_the_same_slot(self):
        assert merge_slot({"R": "Old"}, "R", R_CLS)["R"] == R_CLS

    def test_partial_attach_still_gets_three_keys(self):
        roster = merge_slot({"R": R_CLS}, "B", B_CLS)

        assert roster == {"R": R_CLS, "Y": "", "B": B_CLS}

    def test_slot_is_case_insensitive_and_values_are_stripped(self):
        roster = merge_slot({"R": "  " + R_CLS + "  "}, " y ", "  " + Y_CLS + "  ")

        assert roster["R"] == R_CLS
        assert roster["Y"] == Y_CLS

    @pytest.mark.parametrize("slot", ["G", "", "RB", "red", None])
    def test_invalid_slot_raises_key_error(self, slot):
        with pytest.raises(KeyError):
            merge_slot(None, slot, R_CLS)

    def test_does_not_mutate_input_attach(self):
        attach = {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}
        merge_slot(attach, "Y", "Other")

        assert attach == {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}

    def test_drops_unknown_keys(self):
        roster = merge_slot({"R": R_CLS, "X": "bogus"}, "Y", Y_CLS)

        assert set(roster) == set(TEAM_COLORS)
        assert roster == {"R": R_CLS, "Y": Y_CLS, "B": ""}

    def test_empty_cls_name_clears_the_slot(self):
        roster = merge_slot({"R": R_CLS, "Y": Y_CLS, "B": B_CLS}, "Y", "")

        assert roster["Y"] == ""


# -- WriteTeamSlot 落账 ------------------------------------------------


class TestWriteTeamSlotLedger:
    def test_writes_successful_r_slot(self):
        context = FakeContext()

        result = _run(context, {"slot": "R", "name": R_NAME})

        assert result.success is True
        assert _roster(context) == {"R": R_CLS, "Y": "", "B": ""}
        assert context.pipeline_overrides[-1] == {
            TEAM_ROSTER_NODE: {"attach": {"R": R_CLS, "Y": "", "B": ""}}
        }

    def test_does_not_touch_ui_or_teardown(self):
        context = FakeContext()

        _run(context, {"slot": "R", "name": R_NAME})

        assert context.actions == []  # 不点界面、不播报、不收场
        assert context.check_role_calls == []

    def test_trial_suffix_maps_to_same_cls(self):
        context = FakeContext()

        result = _run(context, {"slot": "R", "name": R_NAME + "[试用]"})

        assert result.success is True
        assert _roster(context)["R"] == R_CLS

    def test_lowercase_slot_is_accepted(self):
        context = FakeContext()

        result = _run(context, {"slot": "y", "name": Y_NAME})

        assert result.success is True
        assert _roster(context) == {"R": "", "Y": Y_CLS, "B": ""}

    def test_sequential_r_y_b_writes_keep_every_slot(self):
        """连续写三个色位：每次只改自己的位，前面的键不能丢（dict merge 陷阱）。"""
        context = FakeContext()

        for slot, name, expected in (
            ("R", R_NAME, R_CLS),
            ("Y", Y_NAME, Y_CLS),
            ("B", B_NAME, B_CLS),
        ):
            assert _run(context, {"slot": slot, "name": name}).success is True
            assert _roster(context)[slot] == expected

        assert _roster(context) == {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}

    def test_keeps_slots_already_present_in_node_attach(self):
        """同一节点被上一次运行写过：没被本次指定的色位原样保留。"""
        context = FakeContext(
            node_data={TEAM_ROSTER_NODE: {"attach": {"R": R_CLS, "B": B_CLS}}}
        )

        result = _run(context, {"slot": "Y", "name": Y_NAME})

        assert result.success is True
        assert _roster(context) == {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}

    def test_attach_wins_over_custom_action_param(self):
        context = FakeContext(
            node_data={SLOT_NODE: {"attach": {"slot": "Y", "name": Y_NAME}}}
        )

        result = _run(context, {"slot": "R", "name": R_NAME})

        assert result.success is True
        assert _roster(context) == {"R": "", "Y": Y_CLS, "B": ""}

    def test_falls_back_to_custom_action_param(self):
        context = FakeContext()

        result = _run(context, {"slot": "B", "name": B_NAME})

        assert result.success is True
        assert _roster(context) == {"R": "", "Y": "", "B": B_CLS}

    def test_logs_the_slot_line(self, caplog):
        with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
            _run(FakeContext(), {"slot": "R", "name": R_NAME})

        assert f"色位 R 记为 {R_CLS}（{R_NAME}）" in caplog.messages

    def test_invalid_slot_fails_without_writing(self, caplog):
        context = FakeContext()

        with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
            result = _run(context, {"slot": "G", "name": R_NAME})

        assert result.success is False
        assert context.pipeline_overrides == []
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert "非法色位" in caplog.text

    def test_unknown_role_fails_without_writing(self, caplog):
        context = FakeContext()

        with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
            result = _run(context, {"slot": "R", "name": "不存在的角色"})

        assert result.success is False
        assert context.pipeline_overrides == []
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert "不存在的角色" in caplog.text
        assert "拒绝写假账" in caplog.text

    @pytest.mark.parametrize(
        ("param", "missing"),
        [
            ({"name": R_NAME}, "slot"),
            ({"slot": "R"}, "name"),
            ({}, "slot"),
        ],
    )
    def test_missing_required_param_fails(self, param, missing, caplog):
        context = FakeContext()

        with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
            result = _run(context, param)

        assert result.success is False
        assert context.pipeline_overrides == []
        assert missing in caplog.text


# -- WriteTeamSlot 扣次数 ----------------------------------------------


class TestWriteTeamSlotCage:
    def test_cage_writes_zero_to_box_cache(self, tmp_path, monkeypatch):
        path = _write_cache(tmp_path, {"ice": [Card(R_NAME, 1, cage=3)]})
        _patch_cache_path(monkeypatch, path)
        context = FakeContext()

        result = _run(
            context,
            {"slot": "R", "name": R_NAME, "cage": True, "use_box_cache": True},
        )

        assert result.success is True
        assert _roster(context)["R"] == R_CLS
        assert box_cache.load(path).find(R_NAME).cage == 0

    def test_cage_zeroes_owned_and_trial_cards(self, tmp_path, monkeypatch):
        path = _write_cache(
            tmp_path,
            {"ice": [Card(R_NAME, 1, cage=3), Card(R_NAME + "[试用]", 2, cage=3)]},
        )
        _patch_cache_path(monkeypatch, path)

        result = _run(
            FakeContext(),
            {
                "slot": "R",
                "name": R_NAME + "[试用]",
                "cage": True,
                "use_box_cache": True,
            },
        )

        assert result.success is True
        assert [card.cage for card in box_cache.load(path).cards("ice")] == [0, 0]

    @pytest.mark.parametrize(
        ("cage", "use_box_cache"),
        [(False, True), (True, False), (False, False)],
    )
    def test_cage_needs_both_switches(self, monkeypatch, cage, use_box_cache):
        _forbid_cache(monkeypatch)

        result = _run(
            FakeContext(),
            {
                "slot": "R",
                "name": R_NAME,
                "cage": cage,
                "use_box_cache": use_box_cache,
            },
        )

        assert result.success is True

    def test_attach_false_cage_wins_over_param(self, monkeypatch):
        """attach 里显式 cage=false 必须压过 param 的 cage=true（D5）。"""
        _forbid_cache(monkeypatch)
        context = FakeContext(
            node_data={
                SLOT_NODE: {
                    "attach": {"slot": "R", "name": R_NAME, "cage": False}
                }
            }
        )

        result = _run(
            context,
            {"slot": "Y", "name": Y_NAME, "cage": True, "use_box_cache": True},
        )

        assert result.success is True
        assert _roster(context)["R"] == R_CLS

    def test_cache_prefix_is_passed_to_cache_path(self, tmp_path, monkeypatch):
        seen: list[str | None] = []
        missing = tmp_path / "box_cache.json"

        def _record(prefix=None):
            seen.append(prefix)
            return missing

        monkeypatch.setattr(box_cache, "cache_path", _record)

        result = _run(
            FakeContext(),
            {
                "slot": "R",
                "name": R_NAME,
                "cage": True,
                "use_box_cache": True,
                "cache_prefix": "账号1",
            },
        )

        assert result.success is True
        assert seen == ["账号1"]

    def test_role_missing_from_cache_only_warns(self, tmp_path, monkeypatch, caplog):
        path = _write_cache(tmp_path, {"fire": [Card("里·超刻", 1, cage=3)]})
        _patch_cache_path(monkeypatch, path)
        context = FakeContext()

        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            result = _run(
                context,
                {"slot": "R", "name": R_NAME, "cage": True, "use_box_cache": True},
            )

        assert result.success is True
        assert _roster(context)["R"] == R_CLS
        assert "不在 box 缓存" in caplog.text
        assert box_cache.load(path).find("里·超刻").cage == 3  # 其它角色不受影响

    def test_missing_cache_file_only_warns(self, tmp_path, monkeypatch, caplog):
        path = tmp_path / "box_cache.json"
        _patch_cache_path(monkeypatch, path)

        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            result = _run(
                FakeContext(),
                {"slot": "R", "name": R_NAME, "cage": True, "use_box_cache": True},
            )

        assert result.success is True
        assert "不在 box 缓存" in caplog.text
        assert path.exists() is False  # 找不到角色不回写空缓存


class TestSourceNode:
    """pipeline 只传 ``{slot, source}``：名字从选人节点上取（单一事实来源）。"""

    def test_reads_picked_from_source(self):
        context = FakeContext(node_data={"选人_R": {"attach": {"picked": R_NAME}}})

        result = _run(context, {"slot": "R", "source": "选人_R"})

        assert result.success is True
        assert _roster(context)["R"] == R_CLS

    def test_falls_back_to_pick_string(self):
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": Y_NAME}}})

        result = _run(context, {"slot": "Y", "source": "选人_R"})

        assert result.success is True
        assert _roster(context)["Y"] == Y_CLS

    def test_falls_back_to_pick_list(self):
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": [B_NAME]}}})

        result = _run(context, {"slot": "B", "source": "选人_R"})

        assert result.success is True
        assert _roster(context)["B"] == B_CLS

    def test_explicit_name_wins_over_source(self):
        context = FakeContext(node_data={"选人_R": {"attach": {"picked": Y_NAME}}})

        result = _run(
            context, {"slot": "R", "source": "选人_R", "name": R_NAME}
        )

        assert result.success is True
        assert _roster(context)["R"] == R_CLS

    def test_missing_source_name_fails_loudly(self, caplog):
        context = FakeContext(node_data={"选人_R": {"attach": {}}})

        with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
            result = _run(context, {"slot": "R", "source": "选人_R"})

        assert result.success is False
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert "缺少必填参数 name" in caplog.text

    def test_missing_source_node_fails_loudly(self, caplog):
        """source 指向的节点不存在：同样失败，不能写空色位。"""
        context = FakeContext()

        with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
            result = _run(context, {"slot": "R", "source": "选人_R"})

        assert result.success is False
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert "缺少必填参数 name" in caplog.text

    def test_blank_picked_falls_back_to_pick(self):
        """picked 写了空串（没点中/被清空）时继续回退到 pick，而不是拿空名记账。"""
        context = FakeContext(
            node_data={"选人_R": {"attach": {"picked": "  ", "pick": B_NAME}}}
        )

        result = _run(context, {"slot": "B", "source": "选人_R"})

        assert result.success is True
        assert _roster(context)["B"] == B_CLS

    def test_explicit_unknown_name_does_not_fall_back(self, caplog):
        """name 显式给了就优先用 name：解析失败要报错，不能悄悄改用 source 的名字。"""
        context = FakeContext(
            node_data={"选人_R": {"attach": {"picked": Y_NAME}}}
        )

        with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
            result = _run(
                context,
                {"slot": "R", "source": "选人_R", "name": "不存在的角色"},
            )

        assert result.success is False
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert "找不到 cls_name" in caplog.text

    def test_cage_inherited_from_source(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        _patch_cache_path(monkeypatch, path)
        save(path, BoxCache(elements={"ice": [Card(R_NAME, 1, cage=3)]}))
        context = FakeContext(
            node_data={"选人_R": {"attach": {"picked": R_NAME, "cage": True}}}
        )

        result = _run(context, {"slot": "R", "source": "选人_R"})

        assert result.success is True
        assert box_cache.load(path).find(R_NAME).cage == 0
