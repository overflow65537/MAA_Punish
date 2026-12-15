"""作战开始前读编队：ReadTeamRoster 的落账、合并与失败语义。

契约要点：

- 界面导航在 Pipeline（点击更换 → 确认更换界面开启 → 读取编队 → 关闭编队窗口），
  本动作被调到就认为「窗口已经开着」，**只读不点**；
- 每帧一次读取整行名字，根据文字框的横坐标确定位置；
- 三张卡横排 = 左蓝(B) / 中红(R) / 右黄(Y)，缺位留空；
- 读取编队是权威：读到角色名就写入，哪怕与旧值不同（肉鸽局内换人靠这条跟上）；
- 名字和空位提示都没认出时，保留原名单；
- 任何异常都不许往上抛：读不到编队是正常结局，不能把任务链打断。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from action.basics.ReadTeamRoster import (
    TEMPLATE_NODE,
    ReadTeamRoster,
    match_role_name,
    merge_with_existing,
    normalize_name,
    slots_from_positions,
)
from action.combat.core.provider import CombatCheck
from action.combat.core.session import CombatTask
from recognition.exclusives.TeamRosterNeeded import roster_missing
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

ROLE_NODE = "识别角色名"
EMPTY_NODE = "识别未上阵成员"

R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"

# 窗口横排：pos1=蓝，pos2=红，pos3=黄
WINDOW_ORDER = (B_NAME, R_NAME, Y_NAME)


def _name_row(names) -> FakeRecognitionResult:
    hits = [
        FakeBestResult(box=(x - 60, 293, 120, 26), text=name)
        for x, name in zip((337, 640, 943), names) if name
    ]
    return FakeRecognitionResult(hit=bool(hits), filtered_results=hits)


def _context(names=WINDOW_ORDER) -> FakeContext:
    """每三个名字对应一帧，顺序是左、中、右。"""
    rows = [_name_row(names[i:i + 3]) for i in range(0, len(names), 3)]
    return FakeContext(result_seq={ROLE_NODE: rows})


def _run(context: FakeContext):
    return ReadTeamRoster().run(context, None)


def _run_preset(context: FakeContext):
    argv = SimpleNamespace(custom_action_param={"mode": "preset"})
    return ReadTeamRoster().run(context, argv)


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

    @pytest.mark.parametrize(
        "names, color, expected, name",
        [
            ((B_NAME, None, None), "B", B_CLS, B_NAME),
            ((None, None, Y_NAME), "Y", Y_CLS, Y_NAME),
        ],
    )
    def test_preset_keeps_lone_teammate_in_place(self, names, color, expected, name):
        context = _context(names)
        preset = dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME)
        context.node_data[TEAM_ROSTER_NODE] = {"attach": {**preset, "source": "preset"}}

        _run(context)

        assert _slots(context) == {**preset, color: expected}
        assert _attach(context)["names"] == {"R": "", "B": "", "Y": "", color: name}
        assert context.tasker.controller.screencap_count == 1

    def test_partial_reread_keeps_known_red_and_other_teammate(self):
        context = _context((*WINDOW_ORDER, None, None, "露娜·终焉"))
        _run(context)
        _run(context)

        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": "Oblivion"}
        assert _attach(context)["names"] == {"R": R_NAME, "B": B_NAME, "Y": "露娜·终焉"}

    def test_empty_first_frame_retries_all_three_positions_once(self):
        context = _context((None, None, None, *WINDOW_ORDER))

        _run(context)

        assert context.tasker.controller.screencap_count == 2
        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}

    def test_two_empty_frames_keep_existing_team(self):
        context = _context((*WINDOW_ORDER, *([None] * 6)))
        _run(context)
        _run(context)

        assert context.tasker.controller.screencap_count == 3
        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}

    def test_reads_names_in_one_pass_even_when_ocr_order_changes(self):
        context = _context()
        context.result_seq[ROLE_NODE][0].filtered_results.reverse()

        _run(context)

        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}
        assert context.tasker.controller.screencap_count == 1
        assert [call["entry"] for call in context.recognition_calls] == [ROLE_NODE]
        assert not context.tasker.controller.clicks, "读数不该再自己点按钮"
        assert context.tasks == [], "关窗交给 Pipeline 节点，不该 run_task"

    def test_conflicting_and_off_center_names_do_not_replace_teammates(self):
        context = _context((*WINDOW_ORDER, R_NAME, R_NAME, None))
        _run(context)
        hits = context.result_seq[ROLE_NODE][0].filtered_results
        hits.append(FakeBestResult(box=(277, 293, 120, 26), text=Y_NAME))
        hits.append(FakeBestResult(box=(730, 293, 120, 26), text=B_NAME))

        _run(context)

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


def _empty_result(colors, *, preset=False):
    centers = {"B": 445, "R": 772, "Y": 1098} if preset else {"B": 337, "R": 640, "Y": 943}
    hits = [
        FakeBestResult(
            box=(centers[color] - 50, 357, 100, 26),
            text="选择成员" if preset else "当前未上阵成员",
        )
        for color in colors
    ]
    return FakeRecognitionResult(hit=bool(hits), filtered_results=hits)


class TestEmptyMembers:
    @staticmethod
    def _preset(names, *empty_frames):
        context = _context(names)
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {**dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME), "source": "preset"}
        }
        context.result_seq[EMPTY_NODE] = [_empty_result(colors) for colors in empty_frames]
        return context

    @pytest.mark.parametrize(
        "names, color, cls_name",
        [
            ((None, R_NAME, None), "R", R_CLS),
            ((B_NAME, None, None), "B", B_CLS),
            ((None, None, Y_NAME), "Y", Y_CLS),
        ],
    )
    def test_solo_keeps_actual_color_and_skips_qte(self, names, color, cls_name):
        context = self._preset(names, set(TEAM_COLORS) - {color})
        _run(context)
        assert context.tasker.controller.screencap_count == 1
        assert not roster_missing(context)
        combat = CombatTask(context, CombatCheck())
        assert combat.load_team()
        assert combat.team.filled_colors() == (color,)
        assert combat.team.current == color
        assert combat.get_current_role().cls_name == cls_name
        assert _attach(context)["names"][color] == next(n for n in names if n)
        before = len(context.recognition_calls)
        assert combat.choose_switch_color(combat.get_current_role()) is None
        assert len(context.recognition_calls) == before

    @pytest.mark.parametrize(
        "names, expected",
        [
            ((B_NAME, R_NAME, None), {"R": R_CLS, "B": B_CLS, "Y": ""}),
            ((None, R_NAME, Y_NAME), {"R": R_CLS, "B": "", "Y": Y_CLS}),
            ((B_NAME, None, Y_NAME), {"R": "", "B": B_CLS, "Y": Y_CLS}),
        ],
    )
    def test_two_members_drop_only_confirmed_empty(self, names, expected):
        context = self._preset(names, [c for c in TEAM_COLORS if not expected[c]])
        _run(context)
        assert _slots(context) == expected
        team = CombatCheck().detect_team(context, CombatTask(context, CombatCheck()))
        assert len(team.filled_colors()) == 2
        assert team.current in team.filled_colors()

    def test_empty_clears_old_name_but_miss_keeps_previous_member(self):
        context = self._preset((*WINDOW_ORDER, None, R_NAME, None), "B")
        _run(context)
        _run(context)
        assert _slots(context) == {"R": R_CLS, "B": "", "Y": Y_CLS}
        assert _attach(context)["names"] == {"R": R_NAME, "B": "", "Y": Y_NAME}

    def test_unknown_solo_after_retry_keeps_only_one_placeholder(self):
        context = self._preset((None, "未收录角色", None) * 2, "BY", "BY")
        _run(context)
        assert context.tasker.controller.screencap_count == 2
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}

    def test_new_names_replace_previous_empty_slots(self):
        context = self._preset((B_NAME, None, None, *WINDOW_ORDER), "RY")
        _run(context)
        assert _slots(context) == {"R": "", "B": B_CLS, "Y": ""}
        _run(context)
        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}

    def test_all_three_empty_is_inconsistent_and_keeps_roster(self):
        context = self._preset((None,) * 6, "RBY", "RBY")
        _run(context)
        assert _slots(context) == dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME)
        assert _attach(context)["source"] == "preset"

    def test_preset_then_window_uses_cached_frames_and_keeps_empty_slots(self):
        context = _context((None, R_NAME, None))
        image = np.full((720, 1280, 3), 250, dtype=np.uint8)
        image[296:306, 402:488] = 180
        image[296:306, 1055:1141] = 180
        context.tasker.controller.cached_image = image
        context.result_seq["识别预设空位"] = [_empty_result("BY", preset=True)]
        _run_preset(context)
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}

        context.tasker.controller.cached_image = b"window"
        _run(context)
        assert _slots(context) == {"R": R_CLS, "B": "", "Y": ""}
        assert context.tasker.controller.screencap_count == 0
        assert not any(c["entry"] == EMPTY_NODE for c in context.recognition_calls)

    def test_switching_to_full_preset_clears_solo_state(self):
        context = self._preset((None, R_NAME, None), "BY")
        _run(context)
        assert _attach(context)["empty_colors"] == ["B", "Y"]
        context.tasker.controller.cached_image = np.full((720, 1280, 3), 245, dtype=np.uint8)
        _run_preset(context)
        assert _attach(context)["empty_colors"] == []
        assert not any(_attach(context)["names"].values())
        assert _slots(context) == dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME)

    def test_full_preset_skips_ocr(self):
        context = _context()
        context.tasker.controller.cached_image = np.full((720, 1280, 3), 245, dtype=np.uint8)
        _run_preset(context)
        assert not context.recognition_calls
        assert _slots(context) == dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME)

    def test_plus_without_selection_text_cannot_clear_a_slot(self):
        context = _context()
        image = np.full((720, 1280, 3), 255, dtype=np.uint8)
        image[295:305, 401:489] = 168
        context.tasker.controller.cached_image = image
        _run_preset(context)
        assert [c["entry"] for c in context.recognition_calls] == ["识别预设空位"]
        assert _slots(context) == dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME)

    def test_preset_without_cache_resets_stale_team_without_screenshot(self):
        context = _context()
        _run(context)
        _run_preset(context)
        assert _slots(context) == dict.fromkeys(TEAM_COLORS, GENERIC_CLS_NAME)
        assert not any(_attach(context)["names"].values())
        assert context.tasker.controller.screencap_count == 1

    def test_full_window_skips_empty_ocr(self):
        context = _context()
        context.tasker.controller.cached_image = b"window"
        _run(context)
        assert context.tasker.controller.screencap_count == 0
        assert [call["entry"] for call in context.recognition_calls] == [ROLE_NODE]

    def test_only_retry_needs_new_frame(self):
        context = _context((None, None, None, *WINDOW_ORDER))
        context.tasker.controller.cached_image = b"opening"
        _run(context)
        assert context.tasker.controller.screencap_count == 1
        assert _slots(context) == {"R": R_CLS, "B": B_CLS, "Y": Y_CLS}


class TestRunKeepsNodeOnFailure:
    def test_empty_window_reads_but_writes_nothing(self):
        """窗口开着但一个名字都没读到（空位/全是干扰字）：只告警，不碰节点。"""
        context = _context((None, None, None))

        result = _run(context)

        assert result.success is True
        assert context.get_node_data(TEAM_ROSTER_NODE) is None
        assert context.tasker.controller.clicks == [], "读数不该再自己点按钮"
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
            module.ROLE_NAME_NODE, module.EMPTY_SLOT_NODE,
            module.PRESET_EMPTY_NODE, module.TEMPLATE_NODE,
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


class TestPipelineChainWiring:
    """读编队链的界面导航全在 JSON 里，接线错了 Python 侧一点也发现不了。

    四个入口各一条独立链（``_战区`` / ``_速通`` / ``_拟战场域`` / ``_拟真围剿``），
    链内四段固定，末端各自接本入口的「点击开战」节点；不许用 anchor 这类共享终点。
    """

    CHAINS = [
        ("_战区", "点击作战开始"),
        ("_速通", "点击作战开始_速通_执行"),
        ("_拟战场域", "作战开始_拟战场域_执行"),
        ("_拟真围剿", "开始作战_拟真围剿_执行"),
    ]

    @pytest.mark.parametrize(("suffix", "button"), CHAINS)
    def test_roster_chain_is_wired(self, suffix, button):
        nodes = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")

        assert nodes[f"点击更换{suffix}"]["next"] == [
            f"确认更换界面开启{suffix}",
            f"点击更换{suffix}",
        ], "窗口没弹出来要能补点"
        assert nodes[f"确认更换界面开启{suffix}"]["next"] == [f"读取编队{suffix}"]
        assert nodes[f"读取编队{suffix}"]["next"] == [f"关闭编队窗口{suffix}"]
        close_next = nodes[f"关闭编队窗口{suffix}"]["next"]
        # 本地：允许先认自己（✕ 没点上就再点，2026-12-11 厄愿潮声 BOSS 战前丢局），其余仍只能是本入口的开战节点
        assert close_next[-1] == button and set(close_next) <= {f"关闭编队窗口{suffix}", button}, (
            f"{suffix} 链的末端必须直接接本入口的开战节点，不能靠共享列表碰运气"
        )

    def test_only_flow_specific_nodes_exist(self):
        """链上不许留旧的共享节点名：四段都在，且没有不带后缀的 ``点击更换`` 之类残留。"""
        nodes = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")

        for bare in ("点击更换", "确认更换界面开启", "读取编队", "关闭编队窗口"):
            assert bare not in nodes, f"Team_Roster.jsonc 里还留着共享节点 {bare}"

    def test_click_node_has_no_per_task_cap(self):
        """每场战斗都会命中一次；max_hit 这类按 task 累计的上限会在第 N 场后静默跳过读编队。

        补点靠 next 里指回自己实现（点不出来就再点一次），不用 max_hit 限次。
        """
        nodes = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")

        for suffix, _ in self.CHAINS:
            click = nodes[f"点击更换{suffix}"]
            assert "max_hit" not in click

    @pytest.mark.parametrize(
        ("relative", "gate", "entry"),
        [
            ("War_Zone.jsonc", "作战开始", "点击更换_战区"),
            ("Auto_Battle/Auto_Battle.jsonc", "点击作战开始_速通", "点击更换_速通"),
            ("daily_battle/Manual_Battle.jsonc", "作战开始_拟战场域", "点击更换_拟战场域"),
            ("Simulated_Siege.jsonc", "开始作战_拟真围剿", "点击更换_拟真围剿"),
        ],
    )
    def test_gate_enters_its_own_chain(self, relative, gate, entry):
        nodes = _pipeline_nodes(relative)

        assert nodes[gate]["next"][0] == entry, (
            f"{relative} 的 {gate} 还没挂上自己那条读编队链"
        )
        assert "anchor" not in nodes[gate], "门节点不写 anchor，入口靠 next 区分"


class TestHighRankMappingRosterRoute:
    """历战映射：任务开始时已经停在关卡信息页，也要能读一次编队（2026-12-12 加）。

    现场：``开始挑战`` 先命中 → 直接开打，``作战开始 → 点击更换 → 读取编队`` 整条链
    都轮不到 → 整场 R=通用作战（Boss 血条 45 秒没动过）。这条路由是
    「名单还空着 → 退回作战准备页 → 走 作战开始 读编队 → 再回去开战」，
    且**绝不能**顺手点「清除队伍」——那是重建队伍的路，会把这一轮的配队洗掉。
    """

    GATE = "历战_战前读编队"
    BACK = "历战_退回作战准备"
    ENTRY = "成员整备_读编队"

    def test_gate_is_checked_before_start_challenge(self):
        nodes = _pipeline_nodes("HighRankMapping.jsonc")
        nxt = nodes["历战映射"]["next"]

        assert f"[JumpBack]{self.GATE}" in nxt
        assert nxt.index(f"[JumpBack]{self.GATE}") < nxt.index("[JumpBack]开始挑战"), (
            "读编队入口必须排在「开始挑战」前面，否则还是被 开始挑战 抢先命中"
        )

    def test_gate_uses_roster_needed_recognition(self):
        gate = _pipeline_nodes("HighRankMapping.jsonc")[self.GATE]

        assert gate["recognition"]["type"] == "Custom"
        assert (
            gate["recognition"]["param"]["custom_recognition"] == "TeamRosterNeeded"
        )
        assert "max_hit" in gate, "读失败要有次数上限，否则会来回绕圈"
        assert self.BACK in gate["next"] and "作战开始" in gate["next"]

    def test_back_step_only_clicks_from_stage_info_page(self):
        back = _pipeline_nodes("HighRankMapping.jsonc")[self.BACK]

        assert back["recognition"]["param"]["expected"] == "开始挑战", (
            "只允许在关卡信息页点「返回」，别在别的页面乱退"
        )
        assert back["action"]["type"] == "Click"

    def test_route_never_clicks_clear_team(self):
        nodes = _pipeline_nodes("HighRankMapping.jsonc")

        for name in (self.GATE, self.BACK, self.ENTRY):
            nexts = nodes[name].get("next", [])
            assert "清除队伍" not in nexts, f"{name} 不能接「清除队伍」：读编队是只读路由"
            assert "清零队伍色位" not in nexts, f"{name} 不能接「清零队伍色位」"

    def test_entry_goes_through_shared_read_chain(self):
        nodes = _pipeline_nodes("HighRankMapping.jsonc")

        assert nodes[self.ENTRY]["next"] == ["作战开始"], (
            "作战开始（War_Zone.jsonc）自带 点击更换 → 读取编队 → 关闭窗口"
        )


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
        "template": ["人物索引/露西亚/誓焰/矩阵队伍_誓焰.png"],
    },
    "布偶熊·骇影": {
        "name": "骇影",
        "cls_name": "Spectre",
        "template": ["人物索引/布偶熊/骇影/矩阵队伍_骇影.png"],
    },
    "没有矩阵图的角色": {
        "name": "无图",
        "cls_name": "Aeternion",
        "template": ["人物索引/无图/普通.png"],
    },
}


def _slot_argv(params: dict | None = None):
    """slots 模式的 custom_action_param；默认带 mode=slots。"""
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

        # 三个 mini 角色里只有前两个带 矩阵队伍_ 模板
        calls = [c for c in context.recognition_calls if c["entry"] == TEMPLATE_NODE]
        assert len(calls) == 2
        rois = [
            tuple(c["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]["roi"])
            for c in calls
        ]
        assert rois == [(190, 195, 120, 380), (190, 195, 120, 380)]
        templates = [
            c["pipeline_override"][TEMPLATE_NODE]["recognition"]["param"]["template"]
            for c in calls
        ]
        assert templates[0] == ["人物索引/露西亚/誓焰/矩阵队伍_誓焰.png"]
        assert templates[1] == ["人物索引/布偶熊/骇影/矩阵队伍_骇影.png"]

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
