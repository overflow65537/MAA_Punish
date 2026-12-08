"""作战开始前读编队：ReadTeamRoster 的落账、合并与失败语义。

契约要点：

- 读名字沿用旧 IdentifyRoles 的老办法：一张卡一条 ROI，各读一次；
- 三张卡横排 = 左蓝(B) / 中红(R) / 右黄(Y)，缺位留空；
- 读取编队是权威：读到角色名就写入，哪怕与旧值不同（肉鸽局内换人靠这条跟上）；
- 一个都没认出 / 认不到「更换」 → 不改名单，只告警（框架退回缺省值/通用作战）；
- 任何异常都不许往上抛：读不到编队是正常结局，不能把任务链打断。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from action.basics.ReadTeamRoster import (
    POS_TO_COLOR,
    SLOT_NAME_ROIS,
    TEMPLATE_NODE,
    ReadTeamRoster,
    match_role_name,
    merge_with_existing,
    normalize_name,
    slots_from_positions,
)
from action.combat.core.team import (
    GENERIC_CLS_NAME,
    TEAM_COLORS,
    TEAM_ROSTER_NODE,
)
from test_support.fakes import (
    FakeBestResult,
    FakeContext,
    FakeRecognitionResult,
    make_hit,
    make_miss,
)

BUTTON_BOX = (20, 600, 72, 72)
BUTTON_NODE = "读取编队"
ROLE_NODE = "识别角色名"
LEADER_NODE = "识别队长位置"
CLOSE_NODE = "关闭编队窗口"
# 选人链写身份用的节点（attach.picked）
PICKED_NODE = "选择角色程序_矩阵循生"

R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"

# 窗口横排：pos1=蓝，pos2=红，pos3=黄
WINDOW_ORDER = (B_NAME, R_NAME, Y_NAME)


def _text(text: str) -> FakeRecognitionResult:
    best = FakeBestResult(box=(100, 300, 200, 40), text=text)
    return FakeRecognitionResult(hit=True, best_result=best, filtered_results=[best])


def _context(names=WINDOW_ORDER, *, button=None, leader=None, close=None) -> FakeContext:
    """搭一个「编队页 → 点更换 → 窗口 → 三张卡」的上下文。"""
    return FakeContext(
        recognition_map={
            BUTTON_NODE: make_hit(BUTTON_BOX) if button is None else button,
            LEADER_NODE: make_hit() if leader is None else leader,
            CLOSE_NODE: make_miss() if close is None else close,
        },
        result_seq={
            ROLE_NODE: [_text(name) if name else make_miss() for name in names]
        },
    )


def _run(context: FakeContext):
    return ReadTeamRoster().run(context, None)


def _attach(context: FakeContext) -> dict:
    node = context.get_node_data(TEAM_ROSTER_NODE)
    assert node is not None, f"没有写入 {TEAM_ROSTER_NODE}"
    return node["attach"]


def _slots(context: FakeContext) -> dict[str, str]:
    attach = _attach(context)
    return {color: attach[color] for color in TEAM_COLORS}


REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_ROOT = REPO_ROOT / "resource" / "base" / "pipeline"


def _pipeline_nodes(relative: str) -> dict[str, dict]:
    """读一个 pipeline JSONC 的节点表（复用仓库自带的 JSONC 去注释实现）。"""
    path = REPO_ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return json.loads(
        module.strip_jsonc((PIPELINE_ROOT / relative).read_text(encoding="utf-8"))
    )


# -- 纯函数：归一化与匹配 ---------------------------------------------


class TestMatchRoleName:
    @pytest.mark.parametrize(
        "text",
        [R_NAME, " 露西亚 · 逆冕 ", "露西亚·逆冕[试用]", "露西亚逆冕"],
    )
    def test_full_name_variants(self, text):
        """空格、间隔号、试用标记都不该影响全名识别。"""
        assert match_role_name(text) == R_NAME

    def test_short_name(self):
        """短名（角色库的 name 字段）也能认，39 个角色无重名。"""
        assert match_role_name("逆冕") == R_NAME

    def test_noise_is_rejected(self):
        assert match_role_name("等级提升") == ""
        assert match_role_name("战力") == ""
        assert match_role_name("") == ""

    def test_ambiguous_containment_is_rejected(self, monkeypatch):
        """包含命中多义时按认不出处理——猜错角色等于用错手法。"""
        monkeypatch.setattr(
            "action.basics.ReadTeamRoster.ROLE_ACTIONS",
            {"甲·霜刃": {"name": "霜刃"}, "乙·霜刃改": {"name": "霜刃改"}},
        )
        assert match_role_name("某队霜刃") == ""

    def test_normalize_strips_interpunct_and_trial(self):
        assert normalize_name(" 露西亚 · 逆冕 [试用] ") == "露西亚逆冕"


class TestSlotsFromPositions:
    """横排 = 左蓝(B) / 中红(R) / 右黄(Y)，缺位留空、卡片不挪位。"""

    def test_three_positions_fill_all_slots(self):
        assert slots_from_positions(
            {"pos1": B_NAME, "pos2": R_NAME, "pos3": Y_NAME}
        ) == {"B": B_NAME, "R": R_NAME, "Y": Y_NAME}

    def test_two_person_team_missing_yellow(self):
        assert slots_from_positions({"pos1": B_NAME, "pos2": R_NAME}) == {
            "B": B_NAME,
            "R": R_NAME,
            "Y": "",
        }

    def test_two_person_team_missing_blue(self):
        assert slots_from_positions({"pos2": R_NAME, "pos3": Y_NAME}) == {
            "B": "",
            "R": R_NAME,
            "Y": Y_NAME,
        }

    def test_single_name_in_red_slot(self):
        # 单人队：卡在中间红位
        assert slots_from_positions({"pos2": R_NAME}) == {
            "R": R_NAME,
            "B": "",
            "Y": "",
        }

    def test_single_name_outside_red_slot_falls_back_to_red(self):
        # 唯一成员必然是首发红色，位置映射成其它色位时兜底回 R
        assert slots_from_positions({"pos1": R_NAME}) == {
            "R": R_NAME,
            "B": "",
            "Y": "",
        }

    def test_unknown_position_is_ignored(self):
        assert slots_from_positions({"pos9": R_NAME, "pos2": Y_NAME}) == {
            "R": Y_NAME,
            "B": "",
            "Y": "",
        }

    def test_position_to_color_table(self):
        assert POS_TO_COLOR == {"pos1": "B", "pos2": "R", "pos3": "Y"}


# -- 动作：落账 -------------------------------------------------------


class TestRunSuccess:
    def test_three_names_are_written(self):
        context = _context()

        result = _run(context)

        assert result.success is True
        assert _slots(context) == {"R": R_CLS, "Y": Y_CLS, "B": B_CLS}
        attach = _attach(context)
        assert attach["names"] == {"R": R_NAME, "Y": Y_NAME, "B": B_NAME}
        assert attach["source"] == "read"

    def test_each_card_is_read_with_its_own_roi(self):
        context = _context()

        _run(context)

        calls = [
            call for call in context.recognition_calls if call["entry"] == ROLE_NODE
        ]
        assert len(calls) == 3
        rois = [
            tuple(call["pipeline_override"][ROLE_NODE]["recognition"]["param"]["roi"])
            for call in calls
        ]
        assert rois == [SLOT_NAME_ROIS[pos] for pos in ("pos1", "pos2", "pos3")]

    def test_unreadable_yb_leave_empty_strings(self):
        context = _context((None, R_NAME, "不是角色"))

        result = _run(context)

        assert result.success is True
        assert _slots(context) == {"R": R_CLS, "B": "", "Y": ""}
        assert _attach(context)["names"] == {"R": R_NAME, "B": "", "Y": ""}

    def test_single_name_fills_only_red(self):
        context = _context((None, R_NAME, None))

        _run(context)

        assert _slots(context) == {"R": R_CLS, "B": "", "Y": ""}

    def test_clicks_change_button_then_closes_via_node(self):
        context = _context()

        _run(context)

        # 只点一次「更换」；关闭交给「关闭编队窗口」节点（认到标题才点 ✕）
        assert context.tasker.controller.clicks == [(56, 636)]
        assert CLOSE_NODE in context.tasks

    def test_overwrites_stale_value_with_read(self):
        """读取编队是权威：读到别的角色就覆盖旧值（肉鸽局内换人靠这条跟上）。"""
        context = _context((B_NAME, R_NAME, Y_NAME))
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {
                "R": "Oblivion",
                "B": "",
                "Y": "",
                "names": {"R": "露娜·终焉", "B": "", "Y": ""},
            }
        }

        _run(context)

        assert _slots(context)["R"] == R_CLS
        assert _attach(context)["names"]["R"] == R_NAME
        # 空位仍然由读取补上
        assert _slots(context)["B"] == B_CLS
        assert _slots(context)["Y"] == Y_CLS

    def test_general_fight_placeholder_is_filled_from_read(self):
        """预设编队写的 GeneralFight 占位位可以被读到的真实角色替换。"""
        context = _context((B_NAME, R_NAME, Y_NAME))
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {
                "R": GENERIC_CLS_NAME,
                "B": "",
                "Y": "",
                "names": {"R": "", "B": "", "Y": ""},
                "source": "preset",
            }
        }

        _run(context)

        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}


class TestRunKeepsNodeOnFailure:
    def test_no_change_button_does_nothing(self):
        context = FakeContext(recognition_map={BUTTON_NODE: make_miss()})

        result = _run(context)

        assert result.success is True
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert context.tasker.controller.clicks == []
        assert context.tasks == []

    def test_window_never_opens_skips_name_reads(self):
        context = _context(leader=make_miss())

        result = _run(context)

        assert result.success is True
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert not [c for c in context.recognition_calls if c["entry"] == ROLE_NODE]
        assert context.tasks, "失败要弹一条告警（走 focus 通道）"
        assert CLOSE_NODE in context.tasks

    def test_no_role_recognized_warns_without_writing(self):
        context = _context((None, None, None))

        result = _run(context)

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data
        assert context.tasks, "失败要弹一条告警（走 focus 通道）"

    def test_red_missing_keeps_teammates_with_generic_placeholder(self):
        """中卡认不出＝不知道在场上的是谁，红位占位通用作战，但队友不丢。"""
        context = _context((B_NAME, None, Y_NAME))

        result = _run(context)

        assert result.success is True
        assert _slots(context)["R"] == GENERIC_CLS_NAME
        assert _slots(context)["B"] == B_CLS
        assert _slots(context)["Y"] == Y_CLS
        assert _attach(context)["names"] == {"R": "", "B": B_NAME, "Y": Y_NAME}
        assert context.tasks, "红位认不出也要弹告警，不能静默退化"


class TestRunNeverRaises:
    def test_recognition_exception_is_swallowed(self):
        class BoomContext(FakeContext):
            def run_recognition(self, entry, image=None, pipeline_override=None):
                raise RuntimeError("controller 掉线")

        context = BoomContext()

        result = _run(context)

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data

    def test_pipeline_node_names_match_constants(self):
        """节点名只写过一次的地方就是这里：JSONC 里没有的话整条链路是死代码。"""
        import action.basics.ReadTeamRoster as module

        nodes = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")
        for constant in (
            module.SWITCH_BUTTON_NODE,
            module.ROLE_NAME_NODE,
            module.LEADER_FLAG_NODE,
            module.CLOSE_WINDOW_NODE,
            module.TEMPLATE_NODE,
        ):
            assert constant in nodes, f"Team_Roster.jsonc 里没有节点 {constant}"

    def test_template_node_keeps_score_order(self):
        """`best_result` = sorted(filtered)[result_index]：节点不写 order_by 就按坐标取。

        这条守护 override 不再重复写 order_by 的假设——节点自己必须是 Score，否则
        「最高分」会悄悄变成「最上面那个」。
        """
        import action.basics.ReadTeamRoster as module

        nodes = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")
        param = nodes[module.TEMPLATE_NODE]["recognition"]["param"]
        assert param["order_by"] == "Score"
        assert not param.get("index") or param["index"] == 0
        assert param["threshold"] == [0.7]

    def test_screencap_exception_is_swallowed(self):
        class BoomController:
            def post_screencap(self):
                raise RuntimeError("截图失败")

        context = FakeContext()
        context.tasker.controller = BoomController()  # type: ignore[assignment]

        result = _run(context)

        assert result.success is True


# -- 合并策略（纯函数） -----------------------------------------------


class TestMergeWithExisting:
    def test_empty_node_takes_read_values(self):
        context = FakeContext()
        roster, names, changed = merge_with_existing(
            context, {"R": R_NAME, "B": B_NAME, "Y": Y_NAME}
        )
        assert roster == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}
        assert names == {"R": R_NAME, "B": B_NAME, "Y": Y_NAME}
        assert changed == []

    def test_dedicated_slot_is_overwritten_and_reported(self):
        """旧值专属角色被读到的新角色覆盖，并报告变化。"""
        context = FakeContext(
            node_data={
                TEAM_ROSTER_NODE: {
                    "attach": {
                        "R": "Oblivion",
                        "B": "",
                        "Y": "",
                        "names": {"R": "露娜·终焉", "B": "", "Y": ""},
                    }
                }
            }
        )
        roster, names, changed = merge_with_existing(
            context, {"R": R_NAME, "B": B_NAME, "Y": ""}
        )
        assert roster["R"] == R_CLS
        assert names["R"] == R_NAME
        assert roster["B"] == B_CLS
        assert changed == ["R"]

    def test_unread_slot_keeps_old_value(self):
        context = FakeContext(
            node_data={
                TEAM_ROSTER_NODE: {
                    "attach": {
                        "R": "",
                        "B": "",
                        "Y": "",
                        "names": {"R": "", "B": "", "Y": ""},
                    }
                }
            }
        )
        roster, names, _ = merge_with_existing(
            context, {"R": R_NAME, "B": "", "Y": ""}
        )
        assert roster == {"R": R_CLS, "B": "", "Y": ""}
        assert names == {"R": R_NAME, "B": "", "Y": ""}

# -- slots 模式（矩阵队伍调整页） --------------------------------------

MINI_MATRIX_ROLES = {
    "露西亚·誓焰": {
        "name": "誓焰",
        "cls_name": "Pyroath",
        "template": ["人物索引/露西亚/誓焰/矩阵_誓焰.png"],
    },
    "布偶熊·骇影": {
        "name": "骇影",
        "cls_name": "Spectre",
        "template": ["人物索引/布偶熊/骇影/矩阵_骇影.png"],
    },
    "没有矩阵图的角色": {
        "name": "无图",
        "cls_name": "Aeternion",
        "template": ["人物索引/无图/普通.png"],
    },
}


def _slot_argv(params: dict | None = None):
    """slots 模式的 custom_action_param；默认带 mode=slots。"""
    from types import SimpleNamespace

    payload = {"mode": "slots"}
    payload.update(params or {})
    return SimpleNamespace(custom_action_param=json.dumps(payload, ensure_ascii=False))


def _slot_context(best, picked: str | None = "露西亚·誓焰") -> FakeContext:
    """slots 模式的上下文：一次模板识别 + 选人链已经写好的 ``attach.picked``。"""
    context = FakeContext(result_seq={TEMPLATE_NODE: [best]})
    if picked is not None:
        context.node_data[PICKED_NODE] = {"attach": {"picked": picked}}
    return context


def _run_slots(monkeypatch, context: FakeContext, params: dict | None = None):
    monkeypatch.setattr(
        "action.basics.ReadTeamRoster.ROLE_ACTIONS", MINI_MATRIX_ROLES
    )
    return ReadTeamRoster().run(context, _slot_argv(params))


class TestSlotsMode:
    """矩阵「队伍调整」页：只确认页面，身份取选人链的 attach.picked。

    这一页的头像和「矩阵_」卡面模板不是同一幅画（同一角色实测卡面 0.99、这页
    0.50~0.56），所以模板匹配只回答"有没有头像位"，不再拿它认人。
    """

    def test_reads_first_row_as_red(self, monkeypatch):
        context = _slot_context(make_hit((207, 217, 82, 82)))

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert _slots(context) == {"R": "Pyroath", "B": "", "Y": ""}
        assert _attach(context)["names"]["R"] == "露西亚·誓焰"
        assert _attach(context)["source"] == "read"

    def test_identity_comes_from_picker_not_from_template(self, monkeypatch):
        """模板 best 落在第一行，但身份是选人链给的骇影 → 不能写成誓焰。"""
        context = _slot_context(make_hit((207, 217, 82, 82)), picked="布偶熊·骇影")

        _run_slots(monkeypatch, context)

        assert _slots(context)["R"] == "Spectre"
        assert _attach(context)["names"]["R"] == "布偶熊·骇影"

    def test_all_matrix_templates_in_one_recognition(self, monkeypatch):
        """全部模板一次性识别，直接取框架的 best_result（不再逐角色跑 + 比分）。"""
        context = _slot_context(make_hit((207, 217, 82, 82)))

        _run_slots(monkeypatch, context)

        calls = [c for c in context.recognition_calls if c["entry"] == TEMPLATE_NODE]
        assert len(calls) == 1
        param = calls[0]["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]
        assert param["roi"] == [205, 217, 82, 341]
        # 三个 mini 角色里只有前两个带 矩阵_ 模板
        assert param["template"] == [
            "人物索引/露西亚/誓焰/矩阵_誓焰.png",
            "人物索引/布偶熊/骇影/矩阵_骇影.png",
        ]
        assert param["green_mask"] is True
        assert len(param["threshold"]) == 2

    def test_second_row_maps_to_blue(self, monkeypatch):
        context = _slot_context(make_hit((207, 343, 82, 82)), picked="布偶熊·骇影")

        _run_slots(monkeypatch, context)

        # 第二行命中 → B 位；R 位没人 → 占位通用 + 播报
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "Spectre", "Y": ""}
        assert context.tasks, "红位没认出来要播报"

    def test_no_hit_on_page_keeps_node_values(self, monkeypatch):
        context = _slot_context(make_miss())

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data

    def test_hit_outside_any_row_falls_back_to_red(self, monkeypatch):
        context = _slot_context(make_hit((207, 900, 82, 82)))

        _run_slots(monkeypatch, context)

        assert _slots(context)["R"] == "Pyroath"

    def test_missing_picked_keeps_values_and_warns(self, monkeypatch):
        context = _slot_context(make_hit((207, 217, 82, 82)), picked=None)

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data
        assert context.tasks, "选人链没给身份要播报"

    def test_trial_suffix_is_stripped_for_cls(self, monkeypatch):
        context = _slot_context(make_hit((207, 217, 82, 82)), picked="露西亚·誓焰[试用]")

        _run_slots(monkeypatch, context)

        assert _slots(context)["R"] == "Pyroath"
        assert _attach(context)["names"]["R"] == "露西亚·誓焰[试用]"

    def test_existing_value_is_overwritten_by_picked(self, monkeypatch):
        context = _slot_context(make_hit((207, 217, 82, 82)))
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {
                "R": "InverseCrown",
                "B": "",
                "Y": "",
                "names": {"R": "露西亚·逆冕", "B": "", "Y": ""},
            }
        }

        _run_slots(monkeypatch, context)

        assert _slots(context)["R"] == "Pyroath"
        assert _attach(context)["names"]["R"] == "露西亚·誓焰"

    def test_custom_rows_and_roi_are_passed_through(self, monkeypatch):
        context = _slot_context(make_hit((207, 25, 82, 82)))
        params = {
            "mode": "slots",
            "roi": [10, 20, 30, 40],
            "rows": [{"slot": "R", "y": 25}],
            "threshold": 0.9,
        }

        _run_slots(monkeypatch, context, params)

        call = next(
            c for c in context.recognition_calls if c["entry"] == TEMPLATE_NODE
        )
        param = call["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]
        assert param["roi"] == [10, 20, 30, 40]
        assert param["threshold"] == [0.9, 0.9]
        assert param["green_mask"] is True
