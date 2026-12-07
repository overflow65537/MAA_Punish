#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把资源目录下所有 pipeline JSON/JSONC 的节点拍平成 name -> 定义 的索引。

用法:
    python node_index.py <pipeline_root> [-o node_index.json]

默认 <pipeline_root> = <repo>/resource/base/pipeline。
节点名在 MaaFramework 里全局唯一，因此同名冲突会打印 warning（后写的覆盖前写的）。
只依赖标准库。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys


def strip_jsonc(s: str) -> str:
    """去掉 // 行注释、/* */ 块注释和尾逗号，字符串内的内容保持原样。"""
    out = []
    i, n = 0, len(s)
    in_str = in_line = in_block = False
    esc = False
    while i < n:
        c = s[i]
        if in_line:
            if c == "\n":
                in_line = False
                out.append(c)
            i += 1
            continue
        if in_block:
            if c == "*" and i + 1 < n and s[i + 1] == "/":
                in_block = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            in_line = True
            i += 2
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "*":
            in_block = True
            i += 2
            continue
        out.append(c)
        i += 1
    text = "".join(out)
    # 去掉 } , 和 ] , 形式的尾逗号
    import re
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    return text


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("pipeline_root", nargs="?", default=None)
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args()

    root = args.pipeline_root
    if root is None:
        here = os.path.dirname(os.path.abspath(__file__))
        repo = os.path.abspath(os.path.join(here, "..", "..", "..", ".."))
        for cand in ("resource/base/pipeline", "assets/resource/base/pipeline", "assets/resource/pipeline"):
            p = os.path.join(repo, cand)
            if os.path.isdir(p):
                root = p
                break
    if not root or not os.path.isdir(root):
        print("[!] 找不到 pipeline 目录，请显式传入")
        return 2

    files = sorted(glob.glob(os.path.join(root, "**", "*.json*"), recursive=True))
    index: dict = {}
    dups: dict = {}
    bad = []
    for p in files:
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                data = json.loads(strip_jsonc(f.read()))
        except Exception as e:  # noqa: BLE001
            bad.append((p, str(e)))
            continue
        if not isinstance(data, dict):
            continue
        rel = os.path.relpath(p, root)
        for k, v in data.items():
            if not isinstance(v, dict):
                continue
            if k in index:
                dups.setdefault(k, [index[k]["file"]]).append(rel)
            index[k] = {"file": rel, "node": v}

    out = args.out or os.path.join(os.getcwd(), "node_index.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False)

    print(f"[=] {len(files)} files -> {len(index)} nodes -> {out}")
    if dups:
        print(f"[!] {len(dups)} 个重名节点（后者覆盖前者），示例：")
        for k, v in list(dups.items())[:5]:
            print(f"      {k}: {v}")
    if bad:
        print(f"[!] {len(bad)} 个文件解析失败：")
        for p, e in bad[:5]:
            print(f"      {os.path.basename(p)}: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
