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

R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"

# 窗口横排：pos1=蓝，pos2=红，pos3=黄
WINDOW_ORDER = (B_NAME, R_NAME, Y_NAME)


@pytest.fixture(autouse=True)
def _no_close_settle(monkeypatch):
    import action.basics.ReadTeamRoster as module

    monkeypatch.setattr(module, "CLOSE_WINDOW_SETTLE", 0)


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
        context = _context(close=make_hit())

        _run(context)

        # 只点一次「更换」；关闭：认到「队长技设置」才执行节点的点击（右上角 ✕）
        assert context.tasker.controller.clicks == [(56, 636)]
        assert CLOSE_NODE in context.actions
        # 不能 run_task：节点继承 on_error=返回主菜单_err，识别超时会把任务带回主界面
        assert CLOSE_NODE not in context.tasks

    def test_retry_click_when_window_does_not_open_first_time(self, monkeypatch):
        """实测偶发：第一次点「更换」没弹窗。补点一次后打开，照常读名字。"""
        waits = iter([False, True])
        monkeypatch.setattr(ReadTeamRoster, "_wait_window", lambda self, ctx: next(waits))
        context = _context(close=make_hit())

        _run(context)

        assert context.tasker.controller.clicks == [(56, 636), (56, 636)]
        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}
        assert CLOSE_NODE in context.actions

    def test_close_clicked_again_when_window_still_open(self):
        """实测偶发：刚读完名字就点 ✕ 被忽略，窗口还在。确认没关就再点一次。"""
        context = _context(close=make_hit())
        context.result_seq[CLOSE_NODE] = [make_hit(), make_hit(), make_miss()]

        _run(context)

        assert context.actions.count(CLOSE_NODE) == 2

    def test_close_gives_up_after_limited_tries(self):
        context = _context(close=make_hit())  # 窗口一直关不掉

        _run(context)

        assert context.actions.count(CLOSE_NODE) == 3
        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}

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

    def test_window_never_opens_skips_name_reads(self, monkeypatch):
        monkeypatch.setattr("action.basics.ReadTeamRoster.WINDOW_WAIT_TIMEOUT", 0.05)
        monkeypatch.setattr("action.basics.ReadTeamRoster.WINDOW_POLL_INTERVAL", 0.01)
        context = _context(leader=make_miss())

        result = _run(context)

        assert result.success is True
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert not [c for c in context.recognition_calls if c["entry"] == ROLE_NODE]
        assert context.tasks, "失败要弹一条告警（走 focus 通道）"
        # 第一次没弹窗补点一次，仍没弹就放弃
        assert context.tasker.controller.clicks == [(56, 636), (56, 636)]
        # 窗口不在：只识别一次，不点 ✕；也绝不能 run_task（否则 on_error 会退回主界面）
        assert CLOSE_NODE not in context.tasks
        assert CLOSE_NODE not in context.actions
        assert any(c["entry"] == CLOSE_NODE for c in context.recognition_calls)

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


def _slot_context(results) -> FakeContext:
    return FakeContext(result_seq={TEMPLATE_NODE: list(results)})


def _run_slots(monkeypatch, context: FakeContext, params: dict | None = None):
    monkeypatch.setattr(
        "action.basics.ReadTeamRoster.ROLE_ACTIONS", MINI_MATRIX_ROLES
    )
    return ReadTeamRoster().run(context, _slot_argv(params))


class TestSlotsMode:
    def test_reads_first_row_as_red(self, monkeypatch):
        context = _slot_context(
            [make_hit((207, 217, 82, 82)), make_miss()]  # 只有第一行有人
        )

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert _slots(context) == {"R": "Pyroath", "B": "", "Y": ""}
        assert _attach(context)["names"]["R"] == "露西亚·誓焰"
        assert _attach(context)["source"] == "read"

    def test_only_roles_with_matrix_templates_are_scanned(self, monkeypatch):
        context = _slot_context([make_miss(), make_miss()])

        _run_slots(monkeypatch, context)

        # 三个 mini 角色里只有前两个带 矩阵_ 模板
        calls = [c for c in context.recognition_calls if c["entry"] == TEMPLATE_NODE]
        assert len(calls) == 2
        rois = [
            tuple(c["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]["roi"])
            for c in calls
        ]
        assert rois == [(205, 217, 82, 341), (205, 217, 82, 341)]
        templates = [
            c["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]["template"]
            for c in calls
        ]
        assert templates[0] == ["人物索引/露西亚/誓焰/矩阵_誓焰.png"]
        assert templates[1] == ["人物索引/布偶熊/骇影/矩阵_骇影.png"]

    def test_second_row_maps_to_blue(self, monkeypatch):
        context = _slot_context(
            [make_miss(), make_hit((207, 343, 82, 82))]
        )

        _run_slots(monkeypatch, context)

        # 第二行命中骇影 → B 位；R 位没人 → 占位通用 + 播报
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "Spectre", "Y": ""}
        assert context.tasks, "红位没认出来要播报"

    def test_hit_outside_any_row_is_ignored(self, monkeypatch):
        context = _slot_context(
            [make_hit((207, 900, 82, 82)), make_miss()]
        )

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data
        assert context.tasks, "一个都没认出来要播报"

    def test_existing_value_is_overwritten_by_read(self, monkeypatch):
        """矩阵页读到的新角色同样覆盖旧值（读取编队权威）。"""
        context = _slot_context([make_miss(), make_miss()])
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {
                "R": "InverseCrown",
                "B": "",
                "Y": "",
                "names": {"R": "露西亚·逆冕", "B": "", "Y": ""},
            }
        }
        # 第一行命中誓焰 → R 位从 逆冕 改成 誓焰
        context.result_seq[TEMPLATE_NODE] = [
            make_hit((207, 217, 82, 82)),
            make_miss(),
        ]

        _run_slots(monkeypatch, context)

        assert _slots(context)["R"] == "Pyroath"
        assert _attach(context)["names"]["R"] == "露西亚·誓焰"

    def test_score_below_threshold_is_rejected(self, monkeypatch):
        context = _slot_context(
            [make_hit((207, 217, 82, 82), score=0.31), make_miss()]
        )

        result = _run_slots(monkeypatch, context, {"threshold": 0.5})

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data
        assert context.tasks, "分数不够要播报"

    def test_close_scores_are_rejected(self, monkeypatch):
        context = _slot_context(
            [
                make_hit((207, 217, 82, 82), score=0.62),
                make_hit((207, 343, 82, 82), score=0.61),
            ]
        )

        result = _run_slots(monkeypatch, context, {"threshold": 0.5, "margin": 0.05})

        assert result.success is True
        assert TEAM_ROSTER_NODE not in context.node_data
        assert context.tasks, "最高分和次优太接近要播报"

    def test_score_picked_by_margin(self, monkeypatch):
        context = _slot_context(
            [
                make_hit((207, 217, 82, 82), score=0.62),
                make_miss(),
            ]
        )

        _run_slots(monkeypatch, context, {"threshold": 0.5, "margin": 0.05})

        # 只有一个人命中，次优为 0 → 正常写入
        assert _slots(context)["R"] == "Pyroath"

    def test_custom_rows_and_roi_are_passed_through(self, monkeypatch):
        context = _slot_context([make_miss(), make_miss()])
        params = {
            "mode": "slots",
            "roi": [10, 20, 30, 40],
            "rows": [{"slot": "R", "y": 25}],
            "threshold": 0.9,
        }

        _run_slots(monkeypatch, context, params)

        call = [c for c in context.recognition_calls if c["entry"] == TEMPLATE_NODE][0]
        param = call["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]
        assert param["roi"] == [10, 20, 30, 40]
        assert param["threshold"] == [0.9]
        assert param["green_mask"] is True
