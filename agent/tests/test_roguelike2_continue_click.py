"""厄愿潮声的「点击继续」自己留一份，别再把通用节点改成潮噬结局那套。

2026-12-13 白天把通用「点击继续」（`Common/Roguelike.json`，矩阵循生和 `General` 的
兜底都在用）改成了潮噬结局的底部大区域 + 深色滤色，别的肉鸽跟着一起变。现在厄愿潮声
独占 `点击继续_厄愿潮声`（+ 滤色参照 `点击继续_厄愿潮声_颜色`，都写在 `Roguelike_2.jsonc`），
通用节点退回原来的底部小块 + `only_rec`，两边参数各管各的。
"""

from __future__ import annotations

import json
from pathlib import Path

from test_support.r2_pipeline import R2_DIR, locale_r2_nodes, r2_nodes

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource" / "base" / "pipeline"
COMMON = PIPELINE / "Common" / "Roguelike.json"
TASK = ROOT / "tasks" / "厄愿潮声.json"

NODE = "点击继续_厄愿潮声"
COLOR = "点击继续_厄愿潮声_颜色"
J = "[JumpBack]"


def _common() -> dict:
    return json.loads(COMMON.read_text(encoding="utf-8"))


def test_generic_node_keeps_original_params():
    # 原逻辑：底部中间 99x29 小块 + only_rec（按钮颜色浅，靠 only_rec 压掉旁边的误识别）
    node = _common()["点击继续"]
    param = node["recognition"]["param"]
    assert node["recognition"]["type"] == "OCR"
    assert param["roi"] == [591, 669, 99, 29]
    assert param["expected"] == "继续"
    assert param["only_rec"] is True
    assert "color_filter" not in param
    assert node["action"] == {"type": "Click"}


def test_other_tasks_still_use_generic_node():
    # 矩阵循生（Roguelike_3）和 General 的掉线兜底还挂在通用节点上，厄愿潮声不能把它们带走
    for name in ("Roguelike_3/Roguelike_3.jsonc", "General.jsonc"):
        text = (PIPELINE / name).read_text(encoding="utf-8")
        assert f'"{J}点击继续"' in text, name


def test_dedicated_node_keeps_chaoshi_params():
    nodes = r2_nodes()
    node = nodes[NODE]
    param = node["recognition"]["param"]
    assert node["recognition"]["type"] == "OCR"
    assert param["roi"] == [548, 631, 195, 89]
    assert param["expected"] == "继续"
    assert param["color_filter"] == COLOR
    assert node["action"] == {"type": "Click"}

    color = nodes[COLOR]
    color_param = color["recognition"]["param"]
    assert color["recognition"]["type"] == "ColorMatch"
    assert (color_param["method"], color_param["lower"], color_param["upper"]) == (
        40,
        [0, 0, 53],
        [165, 14, 74],
    )
    # 只做 color_filter 的参照，不进 next 自己跑，也不带动作
    assert "next" not in color and "action" not in color


def test_r2_references_are_all_dedicated():
    # 厄愿潮声的 pipeline（含 tasks 里三个下拉框抄的 next）不许再出现通用的「点击继续」
    shared = f'"{J}点击继续"'
    for path in [*sorted(R2_DIR.glob("*.jsonc")), TASK]:
        assert shared not in path.read_text(encoding="utf-8"), path.name
    # 主循环入口那一处确实换成了自己的节点
    assert f"{J}{NODE}" in (R2_DIR / "Roguelike_2.jsonc").read_text(encoding="utf-8")


def test_locale_packs_only_translate():
    # 译文照旧放同名文件：ja_JP / en_US 用 v2 写法，zh_TW 用根上 expected 的老写法
    base = set(r2_nodes())
    assert NODE in base and COLOR in base
    for locale in ("ja_JP", "zh_TW", "en_US"):
        override = locale_r2_nodes(locale)
        assert NODE in override, locale
        node = override[NODE]
        if "recognition" in node:
            assert set(node["recognition"]) == {"param"}, locale
            assert set(node["recognition"]["param"]) == {"expected"}, locale
            expected = node["recognition"]["param"]["expected"]
        else:
            assert set(node) == {"expected"}, locale
            expected = node["expected"]
        assert expected, locale
