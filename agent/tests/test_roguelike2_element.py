"""厄愿潮声：读编队红位 → 「属性_<元素>」节点 → 秘藏品「本属性」档 + 局内同属性招募目标。

名单（谁算什么属性）在 ``agent/action/basics/roguelike2_roster.py``，这里校验流水线跟它一致：
改名单只改那份 Python 表，再按表更新 pipeline，对不上就红。
"""

from __future__ import annotations

import json

from test_support.r2_pipeline import REPO_ROOT, r2_nodes

from action.basics import roguelike2_roster as roster

RELIC_NODES = tuple(f"藏品文字_本属性_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
ELEMENT_NODES = tuple(f"属性_{element}_厄愿潮声" for element in roster.ELEMENTS)
TARGET_NODES = tuple(f"招募目标_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
# 名字格单独成节点，Override 改的是它（改不了 And 里的内联识别）
TARGET_TEXT_NODES = tuple(f"招募目标_{pos}_文字_厄愿潮声" for pos in ("左", "中", "右"))
# 只认红位（中格）：ReadTeamRoster window 模式三条名字 ROI 里 pos2 = 510..780，纵向 288..330
NAME_ROI = [510, 288, 270, 42]
SENTINEL = ["^招募目标未设置$"]
CN_TO_EN = {"物理": "physical", "火": "fire", "冰": "ice", "雷": "lightning", "暗": "dark"}
# 一局只开一次窗的开关节点：局内第 1 场读完编队后被关掉，任务入口「厄愿潮声」每局开头再打开。
SET_RED = "设置红位首发_厄愿潮声"
ONCE_NODE = "点击更换_厄愿潮声"


def _nodes() -> dict:
    return r2_nodes()


def _relic_override(element: str) -> dict:
    expected = list(roster.RELIC_EXPECTED[element])
    return {node: {"recognition": {"param": {"expected": list(expected)}}} for node in RELIC_NODES}


def _element_patch(element: str) -> dict:
    """「属性_<元素>」节点应该写进 Override 的那份参数。"""
    names = list(roster.ocr_names(element))
    return {
        **_relic_override(element),
        **{
            node: {"recognition": {"param": {"expected": names}}}
            for node in TARGET_TEXT_NODES
        },
        "刷新找同属性_厄愿潮声": {"enabled": True},
    }


def _sentinel_patch() -> dict:
    """秘藏品「本属性」档 + 招募目标清回哨兵，刷新关掉。"""
    return {
        **{
            node: {"recognition": {"param": {"expected": ["^本属性未设置$"]}}}
            for node in RELIC_NODES
        },
        **{
            node: {"recognition": {"param": {"expected": list(SENTINEL)}}}
            for node in TARGET_TEXT_NODES
        },
        "刷新找同属性_厄愿潮声": {"enabled": False},
    }


def _reset_patch() -> dict:
    """局内第 1 场：哨兵档 + 关掉开窗入口（这一局不用再读编队了）。"""
    return {**_sentinel_patch(), SET_RED: {"enabled": False}, ONCE_NODE: {"enabled": False}}


def _entry_patch() -> dict:
    """任务 / 新一局开头：同一份哨兵值，再把开窗入口重新打开。"""
    return {**_sentinel_patch(), SET_RED: {"enabled": True}, ONCE_NODE: {"enabled": True}}


# ---------- 名单本身 ----------


def test_roster_names_are_unique_across_elements():
    """同一个短名不能同时挂在两个属性里：否则招募时两侧都会把同一张卡算成目标。"""
    seen: dict[str, str] = {}
    for element, names in roster.roster_by_element().items():
        for name in names:
            assert name not in seen, (name, seen.get(name), element)
            seen[name] = element
    assert set(seen) == set(roster.ROLE_ELEMENT)


def test_roster_covers_every_role_action_with_an_element():
    """仓库角色表（ROLE_ACTIONS）里有属性的机体都得在名单里，属性也要对得上。

    ROLE_ACTIONS 只收自动战斗支持的 39 个，肉鸽里还有一堆老机体只在 WIKI 名单里；
    这里只反向校验「角色表有的，名单必须覆盖且属性一致」。
    """
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    for full, info in ROLE_ACTIONS.items():
        element = element_of(info)
        if element not in CN_TO_EN.values():
            continue  # 空属性 / nihil（终焉、幻日、亡歌）不进名单
        short = info.get("name") or ""
        assert roster.element_of_role(short) == next(
            cn for cn, en in CN_TO_EN.items() if en == element
        ), full
        assert roster.full_name(short) == full, full


def test_roster_has_no_nihil_roles():
    """空属性机体（露娜·终焉 等）没有「矩阵-X / 战刃」羁绊，不该被当成目标属性。"""
    for names in roster.roster_by_element().values():
        for name in names:
            assert roster.element_of_role(name) in CN_TO_EN, name


# ---------- 属性节点 ----------


def test_element_node_sets_relic_and_recruit_target():
    """每个属性一个节点：OCR 红位名字 → Override 同时改秘藏品「本属性」档和招募目标名单。"""
    nodes = _nodes()
    for element in roster.ELEMENTS:
        node = nodes[f"属性_{element}_厄愿潮声"]
        assert node["recognition"]["type"] == "OCR"
        assert node["recognition"]["param"]["roi"] == NAME_ROI
        assert node["recognition"]["param"]["expected"] == list(roster.ocr_names(element))
        assert node["action"]["param"]["custom_action"] == "Override"
        assert node["action"]["param"]["custom_action_param"] == {
            "patch": _element_patch(element)
        }
        assert node["next"] == ["关闭编队窗口_进战_厄愿潮声"]
    # 按角色建的老节点已经换成按属性
    assert not [k for k in nodes if k.startswith("属性_") and k not in ELEMENT_NODES]


def test_element_judgement_hangs_off_roster_read():
    """读完编队就直接按属性路由：读取编队 → 属性_<元素> → 关窗开战。"""
    nodes = _nodes()
    read = nodes["读取编队_厄愿潮声"]
    # 识别复用「读取编队_战区」：窗口标题的 OCR 只写一份，语言包改了那边这里自动跟上
    assert read["recognition"]["param"]["all_of"] == ["读取编队_战区"]
    assert read["action"]["param"]["custom_action"] == "ReadTeamRoster"
    assert read["post_delay"] == 300
    assert read["next"] == [*ELEMENT_NODES, "关闭编队窗口_进战_厄愿潮声"]
    assert set(read["next"]).isdisjoint(read["on_error"])
    assert read["on_error"] == ["读取编队失败_厄愿潮声"]
    assert nodes["读取编队失败_厄愿潮声"]["next"] == ["关闭编队窗口_进战_厄愿潮声"]
    assert not [k for k in nodes if k.startswith("主属性_")]


def test_battle_gate_owns_the_team_window():
    """开战必须走厄愿潮声自己的门。

    通用「作战开始」走「点击更换_战区」：窗口它开、它读、它关，一条龙做完；
    等「读取编队_厄愿潮声」轮到时「队长技设置」早没了，属性_<元素> 一次都不命中
    （2026-12-13 22:48 实测 data.name=属性_* 命中 0 次）。
    """
    nodes = _nodes()
    gate = nodes["作战开始_厄愿潮声"]
    assert gate["recognition"]["param"]["all_of"] == ["作战开始识别", "作战开始背景颜色识别"]
    assert gate["next"][:2] == [SET_RED, ONCE_NODE]
    assert nodes[SET_RED]["recognition"]["param"]["all_of"] == ["清除队伍", ONCE_NODE]
    assert nodes[SET_RED]["action"] == {"type": "Click"}
    assert nodes[SET_RED]["next"] == [ONCE_NODE]
    assert "点击作战开始" in gate["next"]
    assert nodes["点击更换_厄愿潮声"]["next"] == [
        "确认更换界面开启_厄愿潮声",
        "点击更换_厄愿潮声",
    ]
    assert nodes["确认更换界面开启_厄愿潮声"]["next"] == ["读取编队_厄愿潮声"]
    # 识别复用战区那两条（语言包自带），别把「更换」「队长技设置」字面量再抄一份
    for name, ref in (
        ("点击更换_厄愿潮声", "点击更换_战区"),
        ("确认更换界面开启_厄愿潮声", "确认更换界面开启_战区"),
    ):
        assert nodes[name]["recognition"]["param"]["all_of"] == [ref]

    for name in (
        "BOSS战_继续作战_厄愿潮声",
        "战斗事件_厄愿潮声",
        "困难战斗事件_厄愿潮声",
        "未知事件_厄愿潮声",
    ):
        nxt = [str(x).removeprefix("[JumpBack]") for x in nodes[name]["next"]]
        assert "作战开始_厄愿潮声" in nxt, name
        assert "作战开始" not in nxt, f"{name} 还在走通用作战开始，属性节点会被饿死"


def test_close_before_battle_continues_to_start():
    """关窗之后必须接「点击作战开始」：叶子节点会让整条任务链在这里结束。"""
    nodes = _nodes()
    closer = nodes["关闭编队窗口_进战_厄愿潮声"]
    assert closer["recognition"]["param"]["all_of"] == ["关闭编队窗口_战区"]
    assert closer["next"] == ["关闭编队窗口_进战_厄愿潮声", "点击作战开始"]
    assert closer["pre_delay"] >= 500
    # 未知事件用的那个仍然是只关窗、不开战的叶子
    assert "next" not in nodes["关闭编队窗口_厄愿潮声"]


def test_battle_entries_read_roster_first():
    """两条战斗链都必须先走「读取编队」，否则属性拿不到名单。"""
    nodes = _nodes()
    for name in ("战斗事件_厄愿潮声", "困难战斗事件_厄愿潮声"):
        nxt = [str(x).replace("[JumpBack]", "") for x in nodes[name]["next"]]
        assert "读取编队_厄愿潮声" in nxt, name


def test_task_override_routes_rogue_writeback_to_own_gate():
    """选完人回编队页那条（``肉鸽_写色位`` 在共享的 Select_Role.jsonc）也必须走自己的门。

    2026-12-13 23:05 实测：这条路直连通用「作战开始」，编队被 ``读取编队_战区`` 读走，
    ``属性_*`` 命中 0 次，秘藏品「本属性」档没生效。共享节点只能按任务 override，
    不能改 Select_Role.jsonc（寒境曙光 / 宣叙妄响还要用通用那条）。
    """
    task = json.loads((REPO_ROOT / "tasks" / "厄愿潮声.json").read_text(encoding="utf-8"))
    overrides = task["task"][0]["pipeline_override"]
    assert task["task"][0]["name"] == "厄愿潮声"
    assert overrides["肉鸽_写色位"]["next"] == ["作战开始_厄愿潮声"]

    for other in ("寒境曙光", "宣叙妄响"):
        data = json.loads((REPO_ROOT / "tasks" / f"{other}.json").read_text(encoding="utf-8"))
        assert "肉鸽_写色位" not in (data["task"][0].get("pipeline_override") or {}), other


def test_element_patch_only_hits_standalone_recognitions():
    """Override 只能改「整个节点」的字段：名单必须写在独立的 OCR 节点上。

    2026-12-14 21:14 实测踩过：名单写进 And 节点的 param.expected，MaaFramework 只是把这个
    不存在的字段存下来，And 里内联 OCR 的 expected 还是哨兵——招募目标 36 次检查零命中。
    所以这里要求：属性节点 patch 的每个带 expected 的节点，本身必须是 OCR/ColorMatch 这类
    「参数就在自己身上」的节点，不能是 And / Or。
    """
    nodes = _nodes()
    for element in roster.ELEMENTS:
        patch = nodes[f"属性_{element}_厄愿潮声"]["action"]["param"][
            "custom_action_param"
        ]["patch"]
        for key, data in patch.items():
            assert key in nodes, (element, key)
            if "expected" not in data.get("recognition", {}).get("param", {}):
                continue
            assert nodes[key]["recognition"]["type"] == "OCR", (
                f"{key} 不是独立 OCR 节点，Override 改不动它",
                nodes[key]["recognition"]["type"],
            )


def test_element_tier_resets_once_per_run():
    """一局只开一次窗读编队：第 1 场清档 + 设档，之后每场直接开战。

    清档必须留着（2026-12-14 实测）：Override 在同一个任务里是累积的，不清的话上一场的属性
    会留下来继续挑藏品、继续按上一场的属性招人——拿错档比「没有本属性档」更糟。

    「一局一次」的接法（2026-12-15）：这一局的出战人物开局选完就定了，局内不会换，所以第 1 场的
    ``确认更换界面开启_厄愿潮声`` 清完档顺手把开窗入口 ``点击更换_厄愿潮声`` 关掉
    （``enabled: false``）。作战开始门的 next 头部就是它，关掉后扫描会跳过它、直接落到
    「点击作战开始」。任务入口「厄愿潮声」（任务开头 + 结局回到入口时）再把它打开，第二局照样读一次。
    """
    nodes = _nodes()
    reset = nodes["确认更换界面开启_厄愿潮声"]["action"]
    assert reset["param"]["custom_action"] == "Override"
    assert reset["param"]["custom_action_param"] == {"patch": _reset_patch()}

    # 链路顺序：点更换 → 确认窗口开启（清档 + 关入口）→ 读取编队 → 属性_<元素>（设档）
    assert nodes[ONCE_NODE]["next"][0] == "确认更换界面开启_厄愿潮声"
    assert nodes["确认更换界面开启_厄愿潮声"]["next"] == ["读取编队_厄愿潮声"]

    # 关掉首发和开窗两个入口：关掉后扫描落到「点击作战开始」
    gate_next = nodes["作战开始_厄愿潮声"]["next"]
    assert gate_next[:2] == [SET_RED, ONCE_NODE]
    assert "点击作战开始" in gate_next

    # 入口节点每局开头重新打开，否则第二局起再也不会读编队
    entry = nodes["厄愿潮声"]["action"]["param"]
    assert entry["custom_action"] == "Override"
    assert entry["custom_action_param"] == {"patch": _entry_patch()}

    # 清完不命中 属性_<元素> 就等于"没有本属性档"：默认 expected 就是哨兵
    for relic in RELIC_NODES:
        assert nodes[relic]["recognition"]["param"]["expected"] == ["^本属性未设置$"]


def test_only_roster_route_closes_window():
    """关窗入口收敛：未知事件那个只认兜底叶子，开战链只认「关闭编队窗口_进战_厄愿潮声」。"""
    nodes = _nodes()
    for name, node in nodes.items():
        nxt = [str(x).removeprefix("[JumpBack]") for x in node.get("next") or []]
        if "关闭编队窗口_厄愿潮声" in nxt:
            assert name == "未知事件_厄愿潮声", f"{name} 不该直连只关窗的叶子"

    closer_users = {
        "读取编队_厄愿潮声",
        "读取编队失败_厄愿潮声",
        "关闭编队窗口_进战_厄愿潮声",
    } | set(ELEMENT_NODES)
    for name, node in nodes.items():
        nxt = [str(x).removeprefix("[JumpBack]") for x in node.get("next") or []]
        if "关闭编队窗口_进战_厄愿潮声" in nxt:
            assert name in closer_users, f"{name} 不该关窗后直接开战"


def test_bond_recruit_action_is_gone():
    """按羁绊挑人的自定义动作已删，招募入口回到「领取人物」的优先级规则。"""
    nodes = _nodes()
    assert not [k for k in nodes if "羁绊招募" in k]
    assert not [
        k for k, v in nodes.items() if "Roguelike2BondRecruit" in json.dumps(v, ensure_ascii=False)
    ]
    for name in ("剩余招募_厄愿潮声", "购买邀约确认_厄愿潮声"):
        nxt = [str(x).replace("[JumpBack]", "") for x in nodes[name]["next"]]
        assert "领取人物_厄愿潮声" in nxt, name
    nxt = [str(x).replace("[JumpBack]", "") for x in nodes["领取人物_厄愿潮声"]["next"]]
    assert "确认招募" in nxt
