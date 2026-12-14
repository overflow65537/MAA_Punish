"""厄愿潮声（Roguelike_2）pipeline 的读取帮手。

节点按功能分在同目录的多个文件里（入口 / 准备 / 招募 / 战斗 / 事件 / 商店 / 秘藏品），
见 ``resource/base/pipeline/Roguelike_2/README.md``。测试只关心「目录里的全部节点」，
所以统一从目录合并读，以后再加一个分文件也不用改测试。

节点名在同一个 bundle 里是全局唯一的，合并不会互相覆盖；真要是有重名，
``load_dir`` 会直接断言失败，比默默取最后一份更容易发现问题。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_ROOT = REPO_ROOT / "resource" / "base" / "pipeline"
R2_DIR = PIPELINE_ROOT / "Roguelike_2"
TOOL_PATH = REPO_ROOT / "tools" / "gen_select_role_i18n.py"


def strip_jsonc() -> Callable[[str], str]:
    """复用仓库自带的 JSONC 去注释实现（tools/gen_select_role_i18n.py）。"""
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.strip_jsonc


def load_dir(dir_path: Path) -> dict[str, dict]:
    """读一个 pipeline 目录下所有 *.jsonc，合并成节点表。"""
    strip = strip_jsonc()
    nodes: dict[str, dict] = {}
    for path in sorted(dir_path.glob("*.jsonc")):
        for name, node in json.loads(strip(path.read_text(encoding="utf-8"))).items():
            assert name not in nodes, f"节点重名: {name}（{path.name}）"
            nodes[name] = node
    return nodes


def r2_nodes() -> dict[str, dict]:
    """base 里厄愿潮声的全部节点。"""
    return load_dir(R2_DIR)


def r2_files() -> tuple[str, ...]:
    """目录里的文件名（相对 pipeline/），给需要逐个文件扫的测试用。"""
    return tuple(sorted(f"Roguelike_2/{path.name}" for path in R2_DIR.glob("*.jsonc")))


def locale_r2_nodes(locale: str) -> dict[str, dict]:
    """某个语言包对厄愿潮声节点的覆盖（只含该语言写了的节点）。"""
    return load_dir(REPO_ROOT / "resource" / locale / "pipeline" / "Roguelike_2")
