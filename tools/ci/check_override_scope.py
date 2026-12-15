#!/usr/bin/env python3
"""检查 pipeline / interface 里 Override 动作的参数。

运行时（``agent/action/basics/Override.py``）只能看见「动作被跑到的那一刻」的参数，
很多错配要到真机跑进那条分支才暴露。这里把所有调用点静态扫一遍：

- **error**：参数形状不合法——旧写法（节点名直接平铺在 ``custom_action_param`` 里）、
  ``patch`` 为空、``resource`` 不是 bool、同一节点里混用 v1/v2。这些在运行时也会失败，
  提前到 CI 只是让它们不要等到真机。
- **warning**：覆盖不生效——``patch`` 里的节点名在合并后的资源里不存在；节点对象用
  v1 平铺写法（``"expected": "x"``），但目标节点是 v2（``recognition: {type, param}``），
  平铺的字段会落在节点根上被忽略。这是「JSON 合法、schema 过、跑起来没反应」那一类，
  只能靠这里抓。

用法::

    python tools/ci/check_override_scope.py [--strict]

``--strict`` 让 warning 也判失败（存量 16 处 v1 平铺待清理时用）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

ACTION_NAME = "Override"
OLD_ACTION_NAMES = ("PPOverride", "ResPPOverride")

RESOURCE_DIRS = (
    "resource/base",
    "resource/pgr_win32",
    "resource/playcover",
    "resource/zh_TW",
    "resource/ja_JP",
    "resource/en_US",
)
TASK_DIRS = ("tasks",)

# Override 参数认的键，与 agent/action/basics/Override.py 对齐
PARAM_KEYS = {"patch", "resource"}
# v1 平铺写法里属于识别 / 动作的参数
V1_NODE_FIELDS = {
    "roi",
    "roi_offset",
    "template",
    "threshold",
    "method",
    "green_mask",
    "index",
    "order_by",
    "count",
    "connected",
    "lower",
    "upper",
    "expected",
    "replace",
    "only_rec",
    "model",
    "labels",
    "all_of",
    "any_of",
    "box_index",
    "custom_recognition",
    "custom_recognition_param",
    "target",
    "target_offset",
    "begin",
    "end",
    "duration",
    "starting",
    "contact",
    "pressure",
    "dx",
    "dy",
    "key",
    "input_text",
    "package",
    "exec",
    "args",
    "cmd",
    "swipes",
    "filename",
}


def strip_jsonc(text: str) -> str:
    """去掉 // 与 /* */ 注释，保留字符串与换行。"""
    out: list[str] = []
    i = 0
    state = 0  # 0 普通 / 1 字符串 / 2 转义
    while i < len(text):
        char = text[i]
        if state == 0:
            if char == '"':
                out.append(char)
                state = 1
                i += 1
            elif text[i : i + 2] == "//":
                while i < len(text) and text[i] != "\n":
                    i += 1
            elif text[i : i + 2] == "/*":
                i += 2
                while i + 1 < len(text) and text[i : i + 2] != "*/":
                    if text[i] == "\n":
                        out.append("\n")
                    i += 1
                i += 2
            else:
                out.append(char)
                i += 1
        elif state == 1:
            out.append(char)
            if char == "\\":
                state = 2
            elif char == '"':
                state = 0
            i += 1
        else:
            out.append(char)
            state = 1
            i += 1
    return "".join(out)


def load(path: Path) -> dict:
    return json.loads(strip_jsonc(path.read_text(encoding="utf-8")))


def iter_action_params(node: Any):
    """遍历一个节点里的 Custom 动作参数。

    三种嵌套都要进：``next`` / ``on_error`` 里内联的节点对象，以及 patch 里被覆盖的
    节点片段（``pipeline_override`` 常常「覆盖一个节点、那个节点的动作又是一次覆盖」）。
    """
    if not isinstance(node, dict):
        return
    action = node.get("action")
    if isinstance(action, dict):
        param = action.get("param") or {}
        if isinstance(param, dict) and param.get("custom_action") in (
            ACTION_NAME,
            *OLD_ACTION_NAMES,
        ):
            yield param
            patch = param.get("custom_action_param")
            if isinstance(patch, dict) and isinstance(patch.get("patch"), dict):
                for fragment in patch["patch"].values():
                    yield from iter_action_params(fragment)
    for key in ("next", "on_error"):
        for item in node.get(key) or []:
            if isinstance(item, dict):
                yield from iter_action_params(item)


def load_nodes() -> dict[str, dict]:
    """合并后的节点表：base 优先，语言包只做补充。

    语言包里的同名条目是**部分覆盖片段**（只写 ``expected`` 之类），拿它整个替换掉
    base 定义会把 v2 节点看成 v1，所以先到的（base）留下。
    """
    nodes: dict[str, dict] = {}
    for folder in RESOURCE_DIRS:
        root = REPO_ROOT / folder
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.json")) + sorted(root.rglob("*.jsonc")):
            if "image" in path.parts:
                continue
            try:
                data = load(path)
            except Exception:  # noqa: BLE001 - 解析失败交给 schema/check_resource
                continue
            if isinstance(data, dict):
                for name, node in data.items():
                    nodes.setdefault(name, node)
    return nodes


def node_is_v2(node: dict) -> bool:
    """节点用 v2 写法：recognition / action 是带 type 的对象。"""
    for key in ("recognition", "action"):
        value = node.get(key)
        if isinstance(value, dict) and "type" in value:
            return True
    return False


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")

    def warn(self, where: str, message: str) -> None:
        self.warnings.append(f"{where}: {message}")


def check_param(where: str, param: dict, nodes: dict[str, dict], report: Report) -> None:
    name = param.get("custom_action")
    if name in OLD_ACTION_NAMES:
        report.error(where, f"动作名还是旧名字 {name}，应为 {ACTION_NAME}")
        return

    raw = param.get("custom_action_param")
    if not isinstance(raw, dict):
        report.error(where, f"custom_action_param 必须是对象，实际是 {type(raw).__name__}")
        return

    unknown = sorted(set(raw) - PARAM_KEYS)
    if unknown:
        report.error(
            where,
            f"custom_action_param 有不认识的键 {unknown}（只认 {sorted(PARAM_KEYS)}）；"
            "覆盖内容要放进 patch 里",
        )
        return

    if "resource" in raw and not isinstance(raw["resource"], bool):
        report.error(where, f"resource 必须是 bool，实际是 {raw['resource']!r}")

    patch = raw.get("patch")
    if not isinstance(patch, dict) or not patch:
        report.error(where, "patch 缺失或为空：空的覆盖动作什么也不做")
        return

    for node_name, node_patch in patch.items():
        spot = f"{where} -> {node_name}"
        if not isinstance(node_patch, dict):
            report.error(spot, f"节点片段必须是对象，实际是 {type(node_patch).__name__}")
            continue

        # 同一节点里混用 v1 平铺与 v2 外壳：平铺那份会被 v2 覆盖掉
        for shell in ("recognition", "action"):
            if isinstance(node_patch.get(shell), dict):
                mixed = sorted(key for key in node_patch if key in V1_NODE_FIELDS)
                if mixed:
                    report.error(
                        spot,
                        f"同一节点里混用 v1 和 v2 写法：既有 {shell} 对象，"
                        f"又有平铺的 {mixed}",
                    )

        target = nodes.get(node_name)
        if target is None:
            report.warn(spot, "资源里没有这个节点名，覆盖不会生效")
            continue

        flat = sorted(key for key in node_patch if key in V1_NODE_FIELDS)
        if flat and node_is_v2(target):
            report.warn(
                spot,
                f"目标是 v2 节点，平铺的 {flat} 会落在节点根上被忽略；"
                f"应写成 \"{flat[0]}\" 所在的 recognition.param / action.param",
            )


def iter_override_params():
    """产出 (位置描述, 参数 dict)。"""
    for folder in RESOURCE_DIRS:
        root = REPO_ROOT / folder
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.json")) + sorted(root.rglob("*.jsonc")):
            if "image" in path.parts:
                continue
            try:
                data = load(path)
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(data, dict):
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            for node_name, node in data.items():
                for param in iter_action_params(node):
                    yield f"{rel}[{node_name}]", param

    for folder in TASK_DIRS:
        root = REPO_ROOT / folder
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.json")):
            rel = path.relative_to(REPO_ROOT).as_posix()
            try:
                data = load(path)
            except Exception:  # noqa: BLE001
                continue
            for task in data.get("task") or []:
                for key, node in (task.get("pipeline_override") or {}).items():
                    for param in iter_action_params(node):
                        yield f"{rel}[task:{task.get('name')}/{key}]", param
            for opt_name, option in (data.get("option") or {}).items():
                blocks = [("*", option.get("pipeline_override"))] + [
                    (case.get("name"), case.get("pipeline_override"))
                    for case in option.get("cases") or []
                ]
                for case_name, override in blocks:
                    for key, node in (override or {}).items():
                        for param in iter_action_params(node):
                            yield f"{rel}[option:{opt_name}/{case_name}/{key}]", param


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="warning 也判失败（清完存量 v1 平铺后用）",
    )
    args = parser.parse_args(argv)

    nodes = load_nodes()
    report = Report()
    count = 0
    for where, param in iter_override_params():
        count += 1
        check_param(where, param, nodes, report)

    print(f"扫到 {ACTION_NAME} 动作 {count} 个")
    for message in report.errors:
        print(f"::error title=Override 参数错配::{message}")
    for message in report.warnings:
        print(f"::warning title=Override 覆盖不生效::{message}")

    print(f"error {len(report.errors)} / warning {len(report.warnings)}")
    if report.errors:
        return 1
    if args.strict and report.warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
