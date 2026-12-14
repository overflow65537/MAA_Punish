"""厄愿潮声秘藏品「本属性」档：进战斗前读编队 → 按**红位角色名**路由 → PPOverride（纯流水线）。

只给厄愿潮声会出现的角色建节点（角色池来自招募页 `选择人物1/2/3_厄愿潮声` 的名单）。
按羁绊挑人招募的自定义动作已经删掉，招募回到「领取人物_厄愿潮声」的颜色规则。
"""

from __future__ import annotations

import json

from test_support.r2_pipeline import REPO_ROOT, r2_nodes

RELIC_NODES = tuple(f"藏品文字_本属性_{pos}_厄愿潮声" for pos in ("左", "中", "右"))
ELEMENT_EXPECTED = {
    "物理": ["物理(属性|额外)"],  # 物理秘藏品写「物理额外伤害加成」，没有「属性」二字
    "火": ["火属性"],
    "雷": ["雷属性"],
    "冰": ["冰属性"],
    "暗": ["暗属性"],
}
# 肉鸽2 会出现的角色：短名 → 属性（由 ROLE_ACTIONS 反查得到，测试里会校验）
CHARACTERS = {
    "囚影": "雷",
    "誓焰": "火",
    "超刻": "火",
    "深谣": "暗",
    "深痕": "物理",
    "启明": "冰",
}
POOL_NODES = ("选择人物1_厄愿潮声", "选择人物2_厄愿潮声", "选择人物3_厄愿潮声")
# 只认红位（中格）：ReadTeamRoster window 模式三条名字 ROI 里 pos2 = 510..780，纵向 288..330
NAME_ROI = [510, 288, 270, 42]


def _nodes() -> dict:
    return r2_nodes()


def _relic_override(element: str) -> dict:
    expected = ELEMENT_EXPECTED[element]
    return {node: {"recognition": {"param": {"expected": list(expected)}}} for node in RELIC_NODES}


def _pool_roles() -> set[str]:
    """招募页候选名单 → ROLE_ACTIONS 全名（认不出的残读如「红网」「深红内」跳过）。"""
    from action.basics.ReadTeamRoster import match_role_name

    names: set[str] = set()
    for node in POOL_NODES:
        for text in _nodes()[node]["recognition"]["param"]["expected"]:
            full = match_role_name(text)
            if full:
                names.add(full)
    return names


def test_character_nodes_have_own_override():
    """每个角色一个节点：OCR 自己的名字，命中后把秘藏品「本属性」档改成自己的属性。"""
    nodes = _nodes()
    for short, element in CHARACTERS.items():
        node = nodes[f"属性_{short}_厄愿潮声"]
        assert node["recognition"]["type"] == "OCR"
        assert node["recognition"]["param"]["roi"] == NAME_ROI
        assert len(node["recognition"]["param"]["expected"]) == 2  # 全名 + 短名
        assert short in node["recognition"]["param"]["expected"]
        assert node["action"]["param"]["custom_action"] == "PPOverride"
        assert node["action"]["param"]["custom_action_param"] == _relic_override(element)
        assert node["next"] == ["关闭编队窗口_进战_厄愿潮声"]
    for relic in RELIC_NODES:
        assert relic in nodes  # 三格文字节点都在（默认 ^本属性未设置$，不会误命中）


def test_character_nodes_cover_exactly_the_roguelike2_pool():
    """节点里的角色必须正好是肉鸽2 角色池里「有属性秘藏品」的那些，多一个少一个都红。"""
    from action.basics.ReadTeamRoster import match_role_name
    from action.basics.selection.types import element_of
    from action.combat.config.LoadSetting import ROLE_ACTIONS

    nodes = _nodes()
    pool = _pool_roles()
    assert pool  # 招募页名单至少能认出人

    node_short = {name.removeprefix("属性_").removesuffix("_厄愿潮声") for name in nodes if name.startswith("属性_")}
    assert node_short == set(CHARACTERS)

    cn_to_en = {"物理": "physical", "火": "fire", "冰": "ice", "雷": "lightning", "暗": "dark"}
    for short, element in CHARACTERS.items():
        full = match_role_name(short)
        assert full, short
        assert full in pool, (short, full)
        assert element_of(ROLE_ACTIONS[full]) == cn_to_en[element]
        assert nodes[f"属性_{short}_厄愿潮声"]["recognition"]["param"]["expected"] == [full, short]

    # 池子里没有属性秘藏品文字的角色（nihil，如露娜·终焉）不建节点
    covered = {match_role_name(short) for short in CHARACTERS}
    for full in pool - covered:
        assert element_of(ROLE_ACTIONS[full]) not in cn_to_en.values(), full


def test_element_judgement_hangs_off_roster_read():
    """读完编队就直接按角色路由：读取编队 → 属性_<角色> → 关窗开战。"""
    nodes = _nodes()
    read = nodes["读取编队_厄愿潮声"]
    # 识别复用「读取编队_战区」：窗口标题的 OCR 只写一份，语言包改了那边这里自动跟上
    assert read["recognition"]["param"]["all_of"] == ["读取编队_战区"]
    assert read["action"]["param"]["custom_action"] == "ReadTeamRoster"
    assert read["post_delay"] == 300
    assert read["next"] == [
        *(f"属性_{short}_厄愿潮声" for short in CHARACTERS),
        "关闭编队窗口_进战_厄愿潮声",
    ]
    assert not [k for k in nodes if k.startswith("主属性_")]  # 按属性的老节点已经换成按角色


def test_battle_gate_owns_the_team_window():
    """开战必须走厄愿潮声自己的门。

    通用「作战开始」的 next 头是「点击更换_战区」：窗口它开、它读、它关，一条龙做完；
    等「读取编队_厄愿潮声」轮到时「队长技设置」早没了，属性_<角色> 一次都不命中
    （2026-12-13 22:48 实测 data.name=属性_* 命中 0 次）。
    """
    nodes = _nodes()
    gate = nodes["作战开始_厄愿潮声"]
    assert gate["recognition"]["param"]["all_of"] == ["作战开始识别", "作战开始背景颜色识别"]
    assert gate["next"][0] == "点击更换_厄愿潮声"
    assert "点击作战开始" in gate["next"]
    assert nodes["点击更换_厄愿潮声"]["next"] == [
        "确认更换界面开启_厄愿潮声",
        "点击更换_厄愿潮声",
    ]
    assert nodes["确认更换界面开启_厄愿潮声"]["next"] == ["读取编队_厄愿潮声"]
    # 识别复用战区那三条（语言包自带），别把「更换」「队长技设置」字面量再抄一份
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


def _sentinel_patch() -> dict:
    """把三格「本属性」档清回哨兵值的那份 PPOverride 参数。"""
    return {
        node: {"recognition": {"param": {"expected": ["^本属性未设置$"]}}}
        for node in RELIC_NODES
    }


def test_element_tier_resets_every_battle():
    """每场进战前先把「本属性」档清回哨兵值。

    不清的话：同一局第 N 场红位认不出（角色不在 属性_<角色> 名单里 / OCR 读残），
    上一场的属性会留下来继续按它挑秘藏品——拿错档比"没有本属性档"更糟。
    """
    nodes = _nodes()
    reset = nodes["确认更换界面开启_厄愿潮声"]["action"]
    assert reset["param"]["custom_action"] == "PPOverride"
    assert reset["param"]["custom_action_param"] == _sentinel_patch()

    # 链路顺序：点更换 → 确认窗口开启（清档）→ 读取编队 → 属性_<角色>（设档）
    assert nodes["点击更换_厄愿潮声"]["next"][0] == "确认更换界面开启_厄愿潮声"
    assert nodes["确认更换界面开启_厄愿潮声"]["next"] == ["读取编队_厄愿潮声"]

    # 入口节点开局也兜一遍（它一局只跑一次，管不到局内第 N 场）
    entry = nodes["厄愿潮声"]["action"]["param"]
    assert entry["custom_action"] == "PPOverride"
    assert entry["custom_action_param"] == _sentinel_patch()

    # 清完不命中 属性_<角色> 就等于"没有本属性档"：默认 expected 就是哨兵
    for relic in RELIC_NODES:
        assert nodes[relic]["recognition"]["param"]["expected"] == ["^本属性未设置$"]


def test_only_roster_route_closes_window():
    """关窗入口收敛：未知事件那个只认兜底叶子，开战链只认「关闭编队窗口_进战_厄愿潮声」。"""
    nodes = _nodes()
    for name, node in nodes.items():
        nxt = [str(x).removeprefix("[JumpBack]") for x in node.get("next") or []]
        if "关闭编队窗口_厄愿潮声" in nxt:
            assert name == "未知事件_厄愿潮声", f"{name} 不该直连只关窗的叶子"

    closer_users = {"读取编队_厄愿潮声", "关闭编队窗口_进战_厄愿潮声"} | {
        f"属性_{short}_厄愿潮声" for short in CHARACTERS
    }
    for name, node in nodes.items():
        nxt = [str(x).removeprefix("[JumpBack]") for x in node.get("next") or []]
        if "关闭编队窗口_进战_厄愿潮声" in nxt:
            assert name in closer_users, f"{name} 不该关窗后直接开战"


def test_bond_recruit_action_is_gone():
    """按羁绊挑人的自定义动作已删，招募入口回到「领取人物」的颜色规则。"""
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
