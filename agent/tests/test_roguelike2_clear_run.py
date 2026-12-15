"""厄愿潮声「刷取策略」下拉框：两条 BOSS 路都写在 pipeline 里，下拉框只翻 enabled。

v3.14.1 起「进入战斗_厄愿潮声」点完「确认选择」后只等「确认进入作战界面」（5 秒），
等不到就走 on_error → 返回主菜单 → 放弃整局。BOSS 战在作战开始前先有剧情对话
（面对她 / 继续 / 准备战斗！），终局 BOSS 还先有「遵从柯蕾多尔」选项，所以尝试通关时
「进入战斗」要能同时接住这两种画面（2026-12-11 13:04 实测：第三章 BOSS 因此被放弃）。

按 #226 评审意见重构：原来开关把 BOSS 战 / 进入战斗的 next 整段复制进
tasks/厄愿潮声.json，拓扑散落在 interface 侧。现在两条路都写在 pipeline 里
（`Roguelike_2_Battle.jsonc`，入口/主循环在 `Roguelike_2.jsonc`），下拉框只翻三个节点的
enabled —— 这样 next 只有一份，关掉时被 next 跳过，等于没挂。

默认档「尝试通关」（打 BOSS）：pipeline 里三个节点 enabled=true，
选「只刷第一幕」时这一档才显式把它们关掉。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from test_support.r2_pipeline import R2_DIR, r2_nodes

ROOT = Path(__file__).resolve().parents[2]
TASK = ROOT / "tasks" / "厄愿潮声.json"
PIPELINE_DIR = R2_DIR.parent
I18N = ("zh_cn", "zh_tw", "en_us", "ja_jp")

OPTION = "厄愿潮声刷取策略"
FARM_CASE = "只刷第一幕"
CLEAR_CASE = "尝试通关"

# 尝试通关那一条路用到的节点：BOSS 战 + 进战前的两种画面
GATE_NODES = {"BOSS战_继续作战_厄愿潮声", "终局_遵从_厄愿潮声", "BOSS对话_厄愿潮声"}


def _nodes() -> dict:
    return r2_nodes()


def _option() -> dict:
    return json.loads(TASK.read_text(encoding="utf-8"))["option"][OPTION]


def _cases() -> dict:
    return {case["name"]: case for case in _option()["cases"]}


@lru_cache(maxsize=1)
def _pipeline_text() -> str:
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(PIPELINE_DIR.rglob("*.json*"))
    )


@lru_cache(maxsize=1)
def _node_names() -> set[str]:
    """管道目录里所有节点名（跨文件引用的节点如「重启_寒境曙光」不在本文件里）。"""
    names: set[str] = set()
    for path in sorted(PIPELINE_DIR.rglob("*.json*")):
        text = path.read_text(encoding="utf-8")
        try:
            names |= set(json.loads(text))
        except ValueError:  # 带注释 / 尾逗号的 jsonc
            names |= set(re.findall(r'"([^"\n]+)"\s*:\s*\{', text))
    return names


def test_option_is_a_select_named_farm_strategy():
    option = _option()
    assert option["type"] == "select"
    assert option["label"] == f"$option.{OPTION}.label"
    assert option["description"] == f"$option.{OPTION}.description"
    assert list(_cases()) == [FARM_CASE, CLEAR_CASE]


def test_clear_case_is_empty_and_default():
    # 默认尝试通关：pipeline 里已经开好了，选项不用改任何东西
    assert _option()["default_case"] == CLEAR_CASE
    assert _cases()[CLEAR_CASE].get("pipeline_override") is None
    # 每一档都要有本地化文案
    for name, case in _cases().items():
        assert case["label"] == f"$case.{OPTION}.{name}", name


def test_switch_only_flips_enabled():
    # 拓扑在 pipeline 里；选项里只允许出现 enabled，不许再抄 next / action / timeout
    for name, case in _cases().items():
        for node, override in case.get("pipeline_override", {}).items():
            assert set(override) == {"enabled"}, (name, node, override)
            assert isinstance(override["enabled"], bool), (name, node, override)
        assert set(case.get("pipeline_override", {})) <= GATE_NODES, name


def test_farm_case_disables_exactly_the_gate_nodes():
    farm = _cases()[FARM_CASE]["pipeline_override"]
    assert set(farm) == GATE_NODES
    assert all(override["enabled"] is False for override in farm.values())


def test_gate_nodes_are_on_in_pipeline():
    # 默认打 BOSS：三个节点在 pipeline 里就是开的，「只刷第一幕」靠选项显式关
    nodes = _nodes()
    for name in GATE_NODES:
        assert nodes[name]["enabled"] is True, name


def test_i18n_has_label_and_case_texts():
    for lang in I18N:
        data = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        keys = [
            f"option.{OPTION}.label",
            f"option.{OPTION}.description",
            *(f"case.{OPTION}.{name}" for name in _cases()),
        ]
        for key in keys:
            assert key in data, (lang, key)
        # 旧开关的文案已经没人引用了
        assert not [k for k in data if "厄愿潮声打通关" in k], lang


def test_boss_card_branches_in_pipeline():
    # 两条路都挂在 BOSS 卡的 next 上，继续作战那条在前；关档时它被 next 跳过，落到原来的返回
    boss = _nodes()["BOSS战_厄愿潮声"]
    assert boss["next"] == ["BOSS战_继续作战_厄愿潮声", "返回_厄愿潮声"]

    gate = _nodes()["BOSS战_继续作战_厄愿潮声"]
    # 点和超时都在这条路上；识别照抄 BOSS 卡那张，点的是同一个框、同样的 order_by
    assert gate["action"] == {"type": "Click"}
    assert gate["recognition"] == boss["recognition"]
    assert (gate["timeout"], gate["rate_limit"]) == (300000, 0)


def test_boss_chain_recognises_the_clear_page():
    # 打通关后停在「告别」页：BOSS 链路里挂识别用的「肉鸽通关_告别_厄愿潮声」，
    # 免得被后面的 [JumpBack] 点击继续 当普通过场点掉。
    nxt = _nodes()["BOSS战_继续作战_厄愿潮声"]["next"]
    assert "肉鸽通关_告别_厄愿潮声" in nxt
    # 打赢 / 打输的常规出口都在
    assert "战斗完成_厄愿潮声" in nxt and "战斗失败_厄愿潮声" in nxt


def test_ending_pages_are_handled_by_the_map_loop():
    # 潮噬 / 告别两种结局挂在「肉鸽内部」的 next 上，排在通用「点击继续」之前：
    # 结局页由各自节点点掉，不能交给点击继续。
    nxt = _nodes()["肉鸽内部_厄愿潮声"]["next"]
    for node in ("结局_潮噬_厄愿潮声", "结局_告别_厄愿潮声"):
        assert node in nxt, node
        assert nxt.index(node) < nxt.index("[JumpBack]点击继续_厄愿潮声"), node


def test_enter_battle_waits_for_prep_and_handles_boss_dialogue():
    node = _nodes()["进入战斗_厄愿潮声"]
    nxt = node["next"]
    # 作者的到位确认保留在第一位，普通战斗不受影响
    assert nxt[0] == "确认进入作战界面"
    # 对话 / 终局选项点完要回来继续等作战开始，所以必须是 JumpBack
    assert "[JumpBack]BOSS对话_厄愿潮声" in nxt
    assert "[JumpBack]终局_遵从_厄愿潮声" in nxt
    # 作者的识别、超时、失败处理原样保留（到位失败时回主菜单）
    assert node["timeout"] == 5000
    assert node["on_error"] == ["进入战斗_厄愿潮声", "返回主菜单_err"]
    assert node["max_hit"] == 3


def test_referenced_nodes_exist():
    nodes = _nodes()
    known = set(nodes) | _node_names()
    text = _pipeline_text()
    for name in ("BOSS战_厄愿潮声", "进入战斗_厄愿潮声") + tuple(GATE_NODES):
        for ref in nodes[name].get("next", []):
            plain = ref.removeprefix("[JumpBack]")
            assert plain in known, (name, plain)
            assert f'"{plain}": {{' in text, (name, plain)


def test_boss_battle_chain_reads_roster_like_other_battles():
    # 编队窗口不直接关：和另外两条战斗链一样先「读取编队」，关窗只留给读编队 / 属性节点 / 未知事件
    nxt = [str(x).removeprefix("[JumpBack]") for x in _nodes()["BOSS战_继续作战_厄愿潮声"]["next"]]
    assert "读取编队_厄愿潮声" in nxt
    assert "关闭编队窗口_厄愿潮声" not in nxt
