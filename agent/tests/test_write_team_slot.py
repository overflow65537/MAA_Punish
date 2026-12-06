"""P4 记账：WriteTeamSlot 落账（§7.3 / R15）。

契约要点：
- attach 优先，其次 custom_action_param（D5）；
- 每次写入都返回/提交写满 R/Y/B 的三键 attach，避免 dict merge 留旧值；
- 角色名解析不到 cls_name 时返回 False，绝不写假账；
- 这里**不碰缓存**：囚笼次数由 SelectRole「点中即清」（R9）。
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from action.basics.WriteTeamSlot import WriteTeamSlot
from action.basics.selection.roster import merge_slot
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


def _attach(context: FakeContext) -> dict:
    node = context.get_node_data(TEAM_ROSTER_NODE)
    assert node is not None, f"没有写入 {TEAM_ROSTER_NODE}"
    return node["attach"]


def _roster(context: FakeContext) -> dict[str, str]:
    """只看三个色位；``names`` 由单独的用例验。"""
    attach = _attach(context)
    return {color: attach[color] for color in TEAM_COLORS}


def _names(context: FakeContext) -> dict[str, str]:
    return _attach(context)["names"]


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
        assert _names(context) == {"R": R_NAME, "Y": "", "B": ""}
        assert context.pipeline_overrides[-1] == {
            TEAM_ROSTER_NODE: {
                "attach": {
                    "R": R_CLS,
                    "Y": "",
                    "B": "",
                    "names": {"R": R_NAME, "Y": "", "B": ""},
                    "source": "select",
                    "consumed": False,
                }
            }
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


# -- WriteTeamSlot 落账 ------------------------------------------------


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
