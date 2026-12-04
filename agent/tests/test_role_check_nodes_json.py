"""校验 `_Role_Check.jsonc` 与 `LoadSetting.attack_template` 一致。

`_Role_Check.jsonc` 是**手工维护**的静态识别节点（每个「有专属逻辑」的角色一个）。
战斗内识别按节点名直调，不再带 `pipeline_override`——因为带 override 的
`run_recognition` 每次都要重新解析节点（实测 ~28ms，而模板匹配本身只有 3~7ms）。

代价是这个文件与 `LoadSetting` 会漂移。本测试就是那条防线：改了
`LoadSetting.attack_template` 却忘了改 jsonc 时，这里会直接失败，并在报错里给出
期望的 JSON。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from action.combat.config.LoadSetting import ROLE_ACTIONS
from action.combat.core.team import GENERIC_CLS_NAME

ROOT = Path(__file__).resolve().parents[2]
JSONC = (
    ROOT
    / "resource"
    / "base"
    / "pipeline"
    / "Auto_Battle"
    / "Check_Characters_Skill"
    / "_Role_Check.jsonc"
)

# 与 tools 无关：这里只做校验，不生成
ROI = [1113, 556, 138, 142]
THRESHOLD = 0.8
NODE_PREFIX = "检查角色_"


def _strip_line_comments(raw: str) -> str:
    return re.sub(r"^\s*//.*$", "", raw, flags=re.M)


def _normalize(raw) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [raw]
    return [item for item in raw if isinstance(item, str)]


def _expected_nodes() -> dict[str, dict]:
    nodes: dict[str, dict] = {}
    for role_info in ROLE_ACTIONS.values():
        cls_name = str(role_info.get("cls_name") or "").strip()
        templates = _normalize(role_info.get("attack_template"))
        if not cls_name or cls_name == GENERIC_CLS_NAME or not templates:
            continue
        nodes[f"{NODE_PREFIX}{cls_name}"] = {
            "recognition": {
                "type": "TemplateMatch",
                "param": {
                    "roi": list(ROI),
                    "template": templates,
                    "threshold": [THRESHOLD] * len(templates),
                    "green_mask": True,
                },
            }
        }
    return dict(sorted(nodes.items()))


def _actual_nodes() -> dict[str, dict]:
    raw = JSONC.read_text(encoding="utf-8")
    return json.loads(_strip_line_comments(raw))


def test_jsonc_exists():
    assert JSONC.is_file(), f"缺少静态识别节点文件: {JSONC}"


def test_jsonc_matches_load_setting():
    expected = _expected_nodes()
    actual = _actual_nodes()
    assert actual == expected, (
        "`_Role_Check.jsonc` 与 LoadSetting.attack_template 不一致。"
        "期望内容:\n" + json.dumps(expected, ensure_ascii=False, indent=4, sort_keys=True)
    )


def test_generic_roles_have_no_node():
    """泛用角色不参与战斗内扫描，不应该有节点。"""
    actual = _actual_nodes()
    assert f"{NODE_PREFIX}{GENERIC_CLS_NAME}" not in actual


def test_every_dedicated_cls_has_a_node():
    actual = _actual_nodes()
    dedicated = {
        str(info.get("cls_name") or "").strip()
        for info in ROLE_ACTIONS.values()
        if str(info.get("cls_name") or "").strip() != GENERIC_CLS_NAME
    }
    missing = [cls for cls in dedicated if f"{NODE_PREFIX}{cls}" not in actual]
    assert not missing, f"以下 cls 缺少静态识别节点: {missing}"
