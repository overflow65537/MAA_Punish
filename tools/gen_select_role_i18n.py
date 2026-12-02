"""从基础节点复制本地化 ``expected``，给新选人节点生成语言覆盖文件。

背景：``interface.json`` 里语言资源是 ``base + <lang>`` 叠加加载，
所以 ``resource/<lang>/pipeline/*.jsonc`` 只需要覆盖"和基础资源不同的字段"。
新节点（``Select_Role.jsonc``）的 OCR 文案必须跟它对应的基础节点保持一致：

    选人_R / 选人_Y / 选人_B        ← 选择角色程序
    进入选人_黄 / 进入选人_蓝        ← 确认进入选人界面
    耐力不足_终止                   ← 角色耐力不足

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

# 新节点 → 提供 expected 的基础节点
SOURCE_MAP = {
    "选人_R": "选择角色程序",
    "选人_Y": "选择角色程序",
    "选人_B": "选择角色程序",
    "进入选人_黄": "确认进入选人界面",
    "进入选人_蓝": "确认进入选人界面",
    "耐力不足_终止": "角色耐力不足",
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


def localized_expected(lang: str, source_node: str) -> list[str] | None:
    for name in ("Role_Selection.jsonc",):
        path = ROOT / "resource" / lang / "pipeline" / name
        if not path.is_file():
            continue
        data = load_jsonc(path)
        node = data.get(source_node)
        if not isinstance(node, dict):
            continue
        expected = (
            node.get("recognition", {}).get("param", {}).get("expected")
            if isinstance(node.get("recognition"), dict)
            else None
        )
        if expected:
            return expected if isinstance(expected, list) else [expected]
    return None


def build_patch(lang: str) -> dict:
    patch: dict = {}
    for new_node, source_node in SOURCE_MAP.items():
        expected = localized_expected(lang, source_node)
        if expected is None:
            continue
        patch[new_node] = {"recognition": {"param": {"expected": expected}}}
    return patch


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
        text = json.dumps(patch, ensure_ascii=False, indent=4) + "\n"
        if args.write:
            target = ROOT / "resource" / lang / "pipeline" / "Select_Role.jsonc"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            print(f"{lang}: 写入 {target.relative_to(ROOT)}（{len(patch)} 个节点）")
            wrote += 1
        else:
            print(f"===== {lang} =====")
            print(text)
    print(f"完成：写入 {wrote} 个文件" if args.write else "dry-run 结束")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
