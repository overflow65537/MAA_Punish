"""厄愿潮声秘藏品分档（纯流水线）：点击顺序、伤害 / 其他档关键词、别属性与移动速度最后、无色档要认到藏品界面。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

_R2_DIR = Path(__file__).resolve().parents[2] / "resource" / "base" / "pipeline" / "Roguelike_2"


def _r2_nodes() -> dict:
    nodes: dict = {}
    for name in ("Roguelike_2.jsonc", "Roguelike_2_Collectible.jsonc"):
        nodes.update(json.loads((_R2_DIR / name).read_text(encoding="utf-8")))
    return nodes


def test_pipeline_relic_order():
    nodes = _r2_nodes()
    main = nodes["点击藏品_厄愿潮声"]
    order = main["next"]
    assert main["recognition"]["param"]["any_of"] == order
    expected = [f"点击藏品_{c}_{cat}_{pos}_厄愿潮声"
                for c in ("金", "紫", "蓝", "无色") for cat in ("本属性", "伤害", "其他") for pos in ("左", "中", "右")]
    expected += ["点击藏品_姜饼_厄愿潮声", "点击藏品_兜底_厄愿潮声", "点击藏品_异属性_厄愿潮声"]
    assert order == expected
    assert all(name in nodes for name in order)


@pytest.mark.parametrize(
    "text, off",
    [
        ("火属性额外伤害加成+30", True),
        ("物理额外伤害加成+30%", True),  # 2026-12-10 漏网：没有「属性」二字
        ("全队雷属性伤害增加10%", True),
        ("技能球额外伤害加成+30", False),
        ("QTE冷却-15%", False),
    ],
)
def test_pipeline_damage_tier_excludes_off_element(text, off):
    import re

    nodes = _r2_nodes()
    damage = nodes["藏品文字_伤害_左_厄愿潮声"]["recognition"]["param"]["expected"][0]
    other = nodes["藏品文字_其他_左_厄愿潮声"]["recognition"]["param"]["expected"][0]
    hit = bool(re.search(damage, text)) or bool(re.search(other, text))
    assert hit is (not off)


@pytest.mark.parametrize(
    "text, tier",
    [
        # 12-11 日志：自身减伤、必杀能量原来被当成伤害
        ("额外伤害减免+50%；移", "其他"),
        ("额外伤害减免+20%", "其他"),
        ("每秒回复1点必杀能量", "其他"),
        ("必杀能量上限+100", "其他"),
        ("释放必杀后，获得2组3消", "其他"),
        # 真正的伤害
        ("敌人额外伤害减免-30%", "伤害"),
        ("必杀额外伤害加成+40%", "伤害"),
        ("技能球额外伤害加成+15", "伤害"),
        ("辅助、增幅型伤害+40%", "伤害"),
    ],
)
def test_pipeline_damage_tier_is_real_damage_only(text, tier):
    import re

    nodes = _r2_nodes()
    damage = nodes["藏品文字_伤害_左_厄愿潮声"]["recognition"]["param"]["expected"][0]
    other = nodes["藏品文字_其他_左_厄愿潮声"]["recognition"]["param"]["expected"][0]
    got = "伤害" if re.search(damage, text) else ("其他" if re.search(other, text) else "无")
    assert got == tier


@pytest.mark.parametrize(
    "text, hit",
    [
        ("仿·合力之纹LV.2", True),
        ("瞬杀之纹", True),
        ("仿·烈焰之纹LV.2", False),
        ("仿·砾锋之纹LV.2", False),
        ("火属性额外伤害加成+30", False),
        ("物理额外伤害加成+30%", False),
        ("仿·速移之纹LV.1", False),
        ("移动速度+50%", False),
        ("仿·捷力之纹LV.1", True),
    ],
)
def test_pipeline_fallback_skips_off_element_relics(text, hit):
    import re

    nodes = _r2_nodes()
    patterns = nodes["点击藏品_兜底_厄愿潮声"]["recognition"]["param"]["expected"]
    assert any(re.search(p, text) for p in patterns) is hit


@pytest.mark.parametrize(
    "text, tier",
    [
        ("仿·速移之纹LV.1移动速度+50%", "别属性"),
        ("移动速度+100%", "别属性"),
        ("仿·捷力之纹LV.1闪避恢复速度+20%", "其他"),
        ("所有角色必杀技充能速度提升25%", "其他"),
    ],
)
def test_pipeline_move_speed_is_off_tier(text, tier):
    # 2026-12-11 用户：移动速度也属于无效属性，归到最后的别属性档
    import re

    nodes = _r2_nodes()
    other = nodes["藏品文字_其他_左_厄愿潮声"]["recognition"]["param"]["expected"][0]
    off = nodes["点击藏品_异属性_厄愿潮声"]["recognition"]["param"]["expected"]
    got = "其他" if re.search(other, text) else ("别属性" if any(re.search(p, text) for p in off) else "无")
    assert got == tier


def test_pipeline_colorless_tier_needs_relic_screen():
    # 无色档只看文字：事件选项「使用3瓶秘血补全画作」也含「秘血」，必须先认到藏品界面
    nodes = _r2_nodes()
    assert nodes["藏品界面_厄愿潮声"]["recognition"]["param"]["expected"] == ["秘藏品"]
    for tier in ("本属性", "伤害", "其他"):
        for pos in "左中右":
            param = nodes[f"点击藏品_无色_{tier}_{pos}_厄愿潮声"]["recognition"]["param"]
            assert param["all_of"] == ["藏品界面_厄愿潮声", f"藏品文字_{tier}_{pos}_厄愿潮声"]
            assert param["box_index"] == 1
