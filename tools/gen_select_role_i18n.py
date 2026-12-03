"""从基础节点复制本地化 ``expected``，给新选人节点生成语言覆盖文件。

背景：``interface.json`` 里语言资源是 ``base + <lang>`` 叠加加载，所以
``resource/<lang>/pipeline/*.jsonc`` 只需要覆盖"和基础资源不同的字段"。新节点
（``Select_Role.jsonc``）的 OCR 文案必须跟它对应的基础节点保持一致：

    选人_R / 选人_Y / 选人_B        ← 选择角色程序
    进入选人_黄 / 进入选人_蓝        ← 确认进入选人界面
    编入_R / 编入_Y / 编入_B        ← 编入队伍
    肉鸽_编入 / 矩阵_编入_事件       ← 编入队伍

没有源可抄的（源节点已删除、或基础资源里根本没有对应文案）写在 ``EXTRA`` 里：
每加一个都必须有出处，不能现编。

用法：
    python tools/gen_select_role_i18n.py            # 只打印
    python tools/gen_select_role_i18n.py --write    # 写 resource/<lang>/pipeline/Select_Role.jsonc
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_PIPELINE = ROOT / "resource" / "base" / "pipeline"
LANGS = ("en_US", "ja_JP", "zh_TW")

# 新节点 → 提供本地化 expected 的基础节点（在 resource/<lang>/pipeline/Role_Selection.jsonc 里）
SOURCE_MAP = {
    "选人_R": "选择角色程序",
    "选人_Y": "选择角色程序",
    "选人_B": "选择角色程序",
    "进入选人_黄": "确认进入选人界面",
    "进入选人_蓝": "确认进入选人界面",
    "编入_R": "编入队伍",
    "编入_Y": "编入队伍",
    "编入_B": "编入队伍",
    "肉鸽_编入": "编入队伍",
    "矩阵_编入_事件": "编入队伍",
    "重开_R": "选择首发",
}

# 没有源节点的文案。耐力不足的源节点「角色耐力不足」在 P6 已删，三语文案沿用已
# 提交的值；识别精通标签是矩阵界面独有，只有繁中能由简体机械转换得出，英日没有
# 权威文案，**故意不覆盖**（英日客户端在矩阵里会走中文预期，属于已知缺口）。
EXTRA = {
    "en_US": {
        "耐力不足_R": ["Stamina of Construct"],
        "耐力不足_Y": ["Stamina of Construct"],
        "耐力不足_B": ["Stamina of Construct"],
    },
    "ja_JP": {
        "耐力不足_R": ["スタミナが不足しています"],
        "耐力不足_Y": ["スタミナが不足しています"],
        "耐力不足_B": ["スタミナが不足しています"],
    },
    "zh_TW": {
        "耐力不足_R": ["挑戰角色耐力不足"],
        "耐力不足_Y": ["挑戰角色耐力不足"],
        "耐力不足_B": ["挑戰角色耐力不足"],
        "识别精通标签": ["精通等級", "精通"],
    },
}


def strip_jsonc(text: str) -> str:
    """去掉 // 与 /* */ 注释（尊重字符串）。"""
    out: list[str] = []
    i, n = 0, len(text)
    in_str = escape = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def load_jsonc(path: Path) -> dict:
    return json.loads(strip_jsonc(path.read_text(encoding="utf-8")))


def expected_of(node: object) -> list[str] | None:
    """取节点上的 expected，嵌套写法与旧式顶层写法都认。"""
    if not isinstance(node, dict):
        return None
    recognition = node.get("recognition")
    if isinstance(recognition, dict):
        param = recognition.get("param")
        if isinstance(param, dict):
            value = param.get("expected")
            if isinstance(value, str):
                return [value]
            if isinstance(value, list) and value:
                return [str(v) for v in value]
    # zh_TW 里大量节点把 expected 直接写在节点上；实测框架会把它合并进 recognition.param
    value = node.get("expected")
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and value:
        return [str(v) for v in value]
    return None


def localized_expected(lang: str, source_node: str) -> list[str] | None:
    path = ROOT / "resource" / lang / "pipeline" / "Role_Selection.jsonc"
    if not path.is_file():
        return None
    return expected_of(load_jsonc(path).get(source_node))


def build_patch(lang: str) -> dict:
    patch: dict = {}
    for new_node, source_node in SOURCE_MAP.items():
        expected = localized_expected(lang, source_node)
        if expected is None:
            continue
        patch[new_node] = {"recognition": {"param": {"expected": expected}}}
    for node, expected in EXTRA.get(lang, {}).items():
        patch[node] = {"recognition": {"param": {"expected": list(expected)}}}
    return patch


def patch_path(lang: str) -> Path:
    return ROOT / "resource" / lang / "pipeline" / "Select_Role.jsonc"


def render(patch: dict) -> str:
    return json.dumps(patch, ensure_ascii=False, indent=4) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="写入语言覆盖文件")
    args = parser.parse_args()

    wrote = 0
    for lang in LANGS:
        patch = build_patch(lang)
        if not patch:
            print(f"{lang}: 没有可复制的本地化文案，跳过")
            continue
        text = render(patch)
        if args.write:
            target = patch_path(lang)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            print(f"{lang}: 写入 {target.relative_to(ROOT)}（{len(patch)} 个节点）")
            wrote += 1
        else:
            print(f"===== {lang}（{len(patch)} 个节点）=====")
            print(text)
    print(f"完成：写入 {wrote} 个文件" if args.write else "dry-run 结束")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
