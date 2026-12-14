"""厄愿潮声 pipeline 的识别参数体检。

2026-12-14 CI 报过：`结局_告别_厄愿潮声` 的 `recognition.type` 写成 `And`，param 里却还是
`roi` / `expected`，MaaFramework 直接判整份 `Roguelike_2_Battle.jsonc` 解析失败——
`And recognition requires non-empty 'all_of' array field`。仓库的 schema 校验只查字段类型，
查不出「哪个 type 该配哪个字段」，所以在这里补一条：结构不对立刻红，不用等 CI 跑起来。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from test_support.r2_pipeline import REPO_ROOT, r2_nodes

BASE_PIPELINE = REPO_ROOT / "resource" / "base" / "pipeline"

# 这几种识别必须带自己的 param 字段，缺了 MaaFramework 会拒掉整份 pipeline
REQUIRED_PARAM = {
    "And": "all_of",
    "Or": "any_of",
}
# 这些字段只属于某一种识别：写在别的类型下面会被解析器忽略（等于没写），而且往往就是写错了类型
EXCLUSIVE_PARAM = {
    "all_of": "And",
    "any_of": "Or",
}


def _strip_jsonc():
    path = REPO_ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.strip_jsonc


def _base_nodes() -> dict[str, dict]:
    """整个 base bundle 的节点表：all_of 里引用的通用节点（返回_文字 …）在别的文件里。"""
    strip = _strip_jsonc()
    nodes: dict[str, dict] = {}
    for path in sorted(BASE_PIPELINE.rglob("*.jsonc")) + sorted(BASE_PIPELINE.rglob("*.json")):
        data = json.loads(strip(path.read_text(encoding="utf-8")))
        assert isinstance(data, dict), f"{path} 不是节点字典"
        nodes.update(data)
    return nodes


def test_and_or_params_are_well_formed():
    problems: list[str] = []
    for name, node in r2_nodes().items():
        rec = node.get("recognition")
        if not isinstance(rec, dict):
            continue  # 没有 recognition = 默认 DirectHit
        kind = rec.get("type")
        param = rec.get("param") or {}
        required = REQUIRED_PARAM.get(kind)
        if required and not param.get(required):
            problems.append(f"{name}: type={kind} 缺少 param.{required}")
        for field, owner in EXCLUSIVE_PARAM.items():
            if field in param and kind != owner:
                problems.append(f"{name}: type={kind} 却写了 param.{field}（那是 {owner} 的）")
    assert problems == [], problems


def test_and_or_reference_existing_nodes():
    """And / Or 里引用节点名时不能打错字：拼错的名字运行时才炸，这里先拦。"""
    nodes = _base_nodes()
    missing: list[str] = []
    for name, node in r2_nodes().items():
        rec = node.get("recognition")
        if not isinstance(rec, dict):
            continue
        param = rec.get("param") or {}
        for field in ("all_of", "any_of"):
            for item in param.get(field) or []:
                if isinstance(item, str) and item not in nodes:
                    missing.append(f"{name}.{field} -> {item}")
    assert missing == [], missing
