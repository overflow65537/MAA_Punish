"""新选人节点的本地化覆盖（en_US / ja_JP / zh_TW）。

两个断言：

1. ``resource/<lang>/pipeline/Select_Role.jsonc`` 覆盖了所有"中文文案拿到非中文客户端
   直接失效"的 OCR 节点，且文案确实和基础节点不同；
2. 生成器重跑一遍的结果和提交的文件完全一致——否则下次 ``--write`` 会悄悄回退某条
   文案（之前就丢过「耐力不足_终止」）。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

AGENT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_ROOT.parent
BASE_FILES = (
    REPO_ROOT / "resource" / "base" / "pipeline" / "Select_Role.jsonc",
    REPO_ROOT / "resource" / "base" / "pipeline" / "Roguelike_3" / "Roguelike_3.jsonc",
)
LANGS = ("en_US", "ja_JP", "zh_TW")

# 这些节点的 OCR 文案写死在基础资源里，不覆盖就只在中文客户端能用。
REQUIRED = (
    "选人_R",
    "选人_Y",
    "选人_B",
    "进入选人_黄",
    "进入选人_蓝",
    "编入_R",
    "编入_Y",
    "编入_B",
    "肉鸽_编入",
    "矩阵_编入_事件",
    "重开_R",
    "耐力不足_R",
    "耐力不足_Y",
    "耐力不足_B",
)

# 只有繁中能由简体机械转换得出的节点；英日没有权威文案，故意不做覆盖。
EXTRA_REQUIRED = {"zh_TW": ("识别精通标签",)}


def _tool():
    path = REPO_ROOT / "tools" / "gen_select_role_i18n.py"
    spec = importlib.util.spec_from_file_location("gen_select_role_i18n", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _tool()


@pytest.fixture(scope="module")
def base_nodes(tool) -> dict:
    nodes: dict = {}
    for path in BASE_FILES:
        nodes.update(tool.load_jsonc(path))
    return nodes


def test_required_nodes_exist_in_base(base_nodes):
    missing = [name for name in REQUIRED if name not in base_nodes]

    assert missing == [], f"基础 Select_Role.jsonc 里没有这些节点: {missing}"


@pytest.mark.parametrize("lang", LANGS)
def test_patch_exists(lang, tool):
    assert tool.patch_path(lang).is_file(), f"{lang} 缺少 Select_Role.jsonc 覆盖"


@pytest.mark.parametrize("lang", LANGS)
def test_required_nodes_are_translated(lang, tool, base_nodes):
    patch = tool.load_jsonc(tool.patch_path(lang))
    required = REQUIRED + EXTRA_REQUIRED.get(lang, ())
    missing = [name for name in required if name not in patch]

    assert missing == [], f"{lang} 没覆盖: {missing}"
    for name in required:
        translated = tool.expected_of(patch[name])
        assert translated, f"{lang} 的 {name} 没有 expected"
        assert translated != tool.expected_of(base_nodes[name]), (
            f"{lang} 的 {name} 文案和基础资源一样，等于没覆盖: {translated}"
        )


@pytest.mark.parametrize("lang", LANGS)
def test_regeneration_matches_committed_file(lang, tool):
    """生成器必须和提交的文件同步：对不上就说明有人手改了文件或漏跑 --write。"""
    committed = json.loads(tool.patch_path(lang).read_text(encoding="utf-8"))

    assert tool.build_patch(lang) == committed, (
        f"{lang} 的 Select_Role.jsonc 与生成器不一致，请跑 "
        f"`python tools/gen_select_role_i18n.py --write`"
    )


def test_source_nodes_still_exist(tool):
    """SOURCE_MAP 指向的源节点一旦被删，生成器会静默少产出一批文案。"""
    broken: dict[str, list[str]] = {}
    for lang in LANGS:
        path = REPO_ROOT / "resource" / lang / "pipeline" / "Role_Selection.jsonc"
        nodes = tool.load_jsonc(path)
        missing = sorted(
            {
                source
                for source in tool.SOURCE_MAP.values()
                if tool.expected_of(nodes.get(source)) is None
            }
        )
        if missing:
            broken[lang] = missing

    assert broken == {}, f"这些源节点在某语言补丁里找不到 expected: {broken}"
