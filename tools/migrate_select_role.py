"""把囚笼/战区的「选择人物」（排他单选）迁移到新选人链。

只做四类改写，全部可 dry-run：

1. PPOverride 参数里 ``选择角色程序`` → ``选人_R``；``选择角色程序_onlyNode`` 删除；
2. attach 里的 ``pick: ["名字"]`` → ``pick: "名字"``；``weight_mode`` 删除（新代码不认）；
3. 三个「选择人物」case 补上链路开关：``选择首发.next`` 指向 ``选人_R``、
   ``写色位_R.next`` 指向 ``作战开始``（单人链，不经过黄/蓝位）；
4. 统计所有 ``pick`` 长度 ≠ 1 的条目（迁移后只支持单人排他）。

用法：
    python tools/migrate_select_role.py            # dry-run
    python tools/migrate_select_role.py --write    # 落盘
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TASK_FILES = ("tasks/幻痛囚笼.json", "tasks/纷争战区.json")

OLD_NODE = "选择角色程序"
OLD_ONLY_NODE = "选择角色程序_onlyNode"
NEW_NODE = "选人_R"

# 单人链：从首发直接进 R，编入记账后直接开战
SINGLE_CHAIN_OVERRIDE = {
    "选择首发": {"next": [NEW_NODE, "选择首发"]},
    "写色位_R": {"next": ["作战开始"]},
}

dropped_keys = {"weight_mode"}
report: dict[str, Any] = {
    "files": {},
    "bad_pick": [],
    "cases": [],
    "conflicts": [],
}


def convert_attach(attach: Any) -> dict[str, Any]:
    if not isinstance(attach, dict):
        return {}
    out = dict(attach)
    for key in list(out):
        if key in dropped_keys:
            out.pop(key)
    pick = out.get("pick")
    if isinstance(pick, list):
        if len(pick) != 1:
            report["bad_pick"].append({"pick": pick})
        out["pick"] = str(pick[0]).strip() if pick else ""
    elif isinstance(pick, str):
        out["pick"] = pick.strip()
    return out


def convert_override_block(block: dict[str, Any]) -> dict[str, Any]:
    """处理一个 PPOverride 参数（可能同时含两个旧节点键）。"""
    out: dict[str, Any] = {}
    old_attach = block.get(OLD_NODE)
    only_attach = block.get(OLD_ONLY_NODE)
    if old_attach is not None and only_attach is not None:
        if json.dumps(old_attach, sort_keys=True) != json.dumps(
            only_attach, sort_keys=True
        ):
            report["conflicts"].append(
                {"node": OLD_NODE, "old": old_attach, "only": only_attach}
            )
    for key, value in block.items():
        if key == OLD_ONLY_NODE:
            continue
        if key == OLD_NODE:
            new_value = dict(value) if isinstance(value, dict) else {}
            if "attach" in new_value:
                new_value["attach"] = convert_attach(new_value["attach"])
            out[NEW_NODE] = new_value
            continue
        out[key] = value
    return out


def walk(node: Any, stats: dict[str, int]) -> Any:
    """递归改写；返回新结构（不原地改，便于 dry-run）。"""
    if isinstance(node, dict):
        result: dict[str, Any] = {}
        for key, value in node.items():
            if key in ("custom_action_param", "pipeline_override") and isinstance(
                value, dict
            ) and (OLD_NODE in value or OLD_ONLY_NODE in value):
                result[key] = convert_override_block(value)
                stats["blocks"] += 1
                continue
            result[key] = walk(value, stats)
        return result
    if isinstance(node, list):
        return [walk(item, stats) for item in node]
    return node


def patch_choice_cases(data: dict[str, Any], stats: dict[str, int]) -> None:
    """给所有名为「选择人物」的 option case 补链路开关。"""
    options = data.get("option")
    if not isinstance(options, dict):
        return
    for option_name, option in options.items():
        if not isinstance(option, dict):
            continue
        for case in option.get("cases", []) or []:
            if not isinstance(case, dict) or case.get("name") != "选择人物":
                continue
            override = case.get("pipeline_override")
            if not isinstance(override, dict):
                override = {}
            merged = json.loads(json.dumps(SINGLE_CHAIN_OVERRIDE))
            for node, patch in override.items():
                merged.setdefault(node, {}).update(patch)
            case["pipeline_override"] = merged
            stats["cases"] += 1
            report["cases"].append({"option": option_name, "case": "选择人物"})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    total = {"blocks": 0, "cases": 0}
    for rel in TASK_FILES:
        path = ROOT / rel
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        stats = {"blocks": 0, "cases": 0}
        data = walk(data, stats)
        patch_choice_cases(data, stats)

        report["files"][rel] = dict(stats)
        total["blocks"] += stats["blocks"]
        total["cases"] += stats["cases"]

        if args.write:
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=4) + "\n",
                encoding="utf-8",
            )

    print(json.dumps({"total": total, **report}, ensure_ascii=False, indent=2))
    if args.write:
        print("已写回 tasks 文件")
    else:
        print("dry-run：未改动任何文件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
