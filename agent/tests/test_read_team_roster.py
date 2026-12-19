"""作战开始前读编队：ReadTeamRoster 的落账、合并与失败语义。

契约要点：

- 界面导航在 Pipeline（点击更换 → 确认更换界面开启 → 读取编队 → 关闭编队窗口），
  本动作被调到就认为「窗口已经开着」，**只读不点**；
- 读名字沿用旧 IdentifyRoles 的老办法：一张卡一条 ROI，各读一次，三条共用一次截图；
- 三张卡横排 = 左蓝(B) / 中红(R) / 右黄(Y)，缺位留空；
- 读取编队是权威：读到角色名就写入，哪怕与旧值不同（肉鸽局内换人靠这条跟上）；
- 窗口里一个都没认出 → 不改名单，返回失败，交给已有节点恢复；
- 任何异常都不许往上抛：读不到编队是正常结局，不能把任务链打断。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from action.basics.ReadTeamRoster import (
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

ROLE_NODE = "识别角色名"

R_NAME, R_CLS = "露西亚·逆冕", "InverseCrown"
Y_NAME, Y_CLS = "神威·不落日", "Aeternion"
B_NAME, B_CLS = "布偶熊·骇影", "Spectre"

# 窗口横排：pos1=蓝，pos2=红，pos3=黄
WINDOW_ORDER = (B_NAME, R_NAME, Y_NAME)


def _text(text: str) -> FakeRecognitionResult:
    best = FakeBestResult(box=(100, 300, 200, 40), text=text)
    return FakeRecognitionResult(hit=True, best_result=best, filtered_results=[best])


def _context(names=WINDOW_ORDER) -> FakeContext:
    """搭一个「窗口已开、三张卡各读一次」的上下文（点开/关窗都不归本动作管）。"""
    return FakeContext(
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

    @pytest.mark.parametrize(("pos", "color"), [("pos1", "B"), ("pos3", "Y")])
    def test_single_side_name_stays_in_its_slot(self, pos, color):
        slots = slots_from_positions({pos: B_NAME})
        assert slots[color] == B_NAME
        assert slots["R"] == ""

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

    def test_unknown_name_falls_back_to_generic(self):
        """不在角色库里的名字（主线剧情试用）按通用作战，不拦截流程。"""
        context = _context((None, R_NAME, "库洛姆·荣光"))

        result = _run(context)

        assert result.success is True
        assert _slots(context) == {
            "R": R_CLS,
            "B": "",
            "Y": GENERIC_CLS_NAME,
        }
        assert _attach(context)["names"] == {
            "R": R_NAME,
            "B": "",
            "Y": "库洛姆·荣光",
        }

    def test_all_unknown_names_fall_back_to_generic(self):
        """三个位置都读到名字但都不在库里时，全部按通用作战继续。"""
        context = _context(("里·乱数", "露西亚·鸦羽", None))

        result = _run(context)

        assert result.success is True
        assert _slots(context) == {
            "R": GENERIC_CLS_NAME,
            "B": GENERIC_CLS_NAME,
            "Y": "",
        }
        assert _attach(context)["names"] == {
            "R": "露西亚·鸦羽",
            "B": "里·乱数",
            "Y": "",
        }

    def test_unknown_name_strips_trial_mark(self):
        context = _context((None, R_NAME, "库洛姆·荣光[试用]"))

        _run(context)

        assert _slots(context)["Y"] == GENERIC_CLS_NAME
        assert _attach(context)["names"]["Y"] == "库洛姆·荣光"

    def test_single_name_fills_only_red(self):
        context = _context((None, R_NAME, None))

        _run(context)

        assert _slots(context) == {"R": R_CLS, "B": "", "Y": ""}

    @pytest.mark.parametrize("color", ["B", "Y"])
    def test_only_one_teammate_read_does_not_replace_red(self, color):
        context = _context((B_NAME, None, None) if color == "B" else (None, None, Y_NAME))
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {"R": R_CLS, "names": {"R": R_NAME}}
        }

        assert _run(context).success is True
        assert _slots(context)["R"] == R_CLS
        assert _attach(context)["names"]["R"] == R_NAME
        assert _slots(context)[color] == (B_CLS if color == "B" else Y_CLS)

    def test_reads_three_rois_from_one_screencap(self):
        """三条 ROI 各读一次，但只截一次图（三张卡必须来自同一帧）。"""
        context = _context()

        _run(context)

        assert context.tasker.controller.screencap_count == 1, "三条 ROI 必须共用同一次截图"
        rois = [
            tuple(call["pipeline_override"][ROLE_NODE]["recognition"]["param"]["roi"])
            for call in context.recognition_calls
            if call["entry"] == ROLE_NODE
        ]
        assert rois == [SLOT_NAME_ROIS[pos] for pos in ("pos1", "pos2", "pos3")]
        assert not context.tasker.controller.clicks, "读数不该再自己点按钮"
        assert context.tasks == [], "关窗交给 Pipeline 节点，不该 run_task"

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
    def test_empty_window_reads_but_writes_nothing(self):
        context = _context((None, None, None))
        previous = {"attach": {"R": R_CLS, "names": {"R": R_NAME}}}
        context.node_data[TEAM_ROSTER_NODE] = previous

        assert _run(context).success is False
        assert context.get_node_data(TEAM_ROSTER_NODE) == previous
        assert context.tasker.controller.clicks == []
        assert context.tasks == []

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

        assert result.success is False
        assert TEAM_ROSTER_NODE not in context.node_data

    def test_pipeline_node_names_match_constants(self):
        """节点名只写过一次的地方就是这里：JSONC 里没有的话整条链路是死代码。"""
        import action.basics.ReadTeamRoster as module

        nodes = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")
        for constant in (module.ROLE_NAME_NODE, module.TEMPLATE_NODE):
            assert constant in nodes, f"Team_Roster.jsonc 里没有节点 {constant}"

    def test_screencap_exception_is_swallowed(self):
        class BoomController:
            def post_screencap(self):
                raise RuntimeError("截图失败")

        context = FakeContext()
        context.tasker.controller = BoomController()  # type: ignore[assignment]

        result = _run(context)

        assert result.success is False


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

        if entry in ("点击更换_战区", "点击更换_速通"):
            setup = entry.replace("点击更换", "设置红位首发")
            assert nodes[gate]["next"][:2] == [setup, entry]
            node = _pipeline_nodes("Auto_Battle/Team_Roster.jsonc")[setup]
            assert node["recognition"]["param"]["all_of"] == ["清除队伍", entry]
            assert node["action"] == {"type": "Click"}
            assert node["next"] == [entry]
        else:
            assert nodes[gate]["next"][0] == entry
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

    def test_unknown_name_maps_to_generic(self):
        """读到名字但不在角色库：写通用作战，覆盖旧专属角色，不改空位。"""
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
            context, {"R": "库洛姆·荣光", "B": "", "Y": ""}
        )
        assert roster == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}
        assert names == {"R": "库洛姆·荣光", "B": "", "Y": ""}
        assert changed == ["R"]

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
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}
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
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}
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
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}
        assert context.tasks, "最高分和次优太接近要播报"

    def test_no_match_drops_stale_role_to_generic(self, monkeypatch):
        """认不出就按通用作战，不能沿用上一局读到的角色（#249）。"""
        context = _slot_context([make_miss(), make_miss()])
        context.node_data[TEAM_ROSTER_NODE] = {
            "attach": {
                "R": "Pyroath",
                "B": "Spectre",
                "Y": "",
                "names": {"R": "露西亚·誓焰", "B": "布偶熊·骇影", "Y": ""},
            }
        }

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}
        assert _attach(context)["names"] == {"R": "", "B": "", "Y": ""}

    def test_exception_also_falls_back_to_generic(self, monkeypatch):
        """矩阵页没有关窗分支，异常时也按通用作战继续，同样清掉旧角色。"""
        class BoomController:
            def post_screencap(self):
                raise RuntimeError("截图失败")

        context = FakeContext()
        context.tasker.controller = BoomController()  # type: ignore[assignment]
        context.node_data[TEAM_ROSTER_NODE] = {"attach": {"R": "Pyroath", "B": "", "Y": ""}}

        result = _run_slots(monkeypatch, context)

        assert result.success is True
        assert _slots(context) == {"R": GENERIC_CLS_NAME, "B": "", "Y": ""}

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
