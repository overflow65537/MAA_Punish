#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用「全图 OCR 缓存」和「节点 ROI」对撞，找出被 ROI 内缘裁字导致零命中的节点。

用法:
    python clip_scan.py <events.json> <node_index.json> [-o clip_report.md]

判定思路（对应 SKILL.md 的三条硬判据第 1 条）：
    MaaFramework 的批量 OCR 会先对整帧（或候选并集）跑一次 OCR 得到 cache，
    再按节点 ROI 裁切后重认。如果 cache 里某个片段已经是正确的 expected 文本，
    但它跨出了节点 ROI 的内缘，那么重认必然拿到残字（如「挑战」→「兆战」）。

输出：
    clip_report.md  人读表格
    clips.json      每条证据（含 cache box / roi / 交集 / 裁剪侧）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

SIDES = ("left", "right", "top", "bottom")


def norm_expected(exp) -> list:
    if exp is None:
        return []
    if isinstance(exp, str):
        items = [exp]
    elif isinstance(exp, list):
        items = [e for e in exp if isinstance(e, str)]
    else:
        return []
    out = []
    for e in items:
        e = e.strip()
        if not e:
            continue
        # 去掉常见正则修饰，用于「cache 文本是否已经是目标」的判断
        e = e.strip("^$")
        out.append(e)
    return out


def text_matches(text: str, expected: list) -> bool:
    if not text:
        return False
    for e in expected:
        if not e:
            continue
        # 单字 case 噪声太大（"一" 会命中 "下一步"），要求至少 2 个字才做包含判断
        if len(e) >= 2 and len(text) >= 2:
            if e in text or text in e:
                return True
        elif e == text:
            return True
        # 允许 expected 是正则（如 严霜|极寒）
        try:
            if re.search(e, text):
                return True
        except re.error:
            pass
    return False


def inter(b, r):
    x, y, w, h = b
    rx, ry, rw, rh = r
    x0, y0 = max(x, rx), max(y, ry)
    x1, y1 = min(x + w, rx + rw), min(y + h, ry + rh)
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def clip_sides(b, i):
    sides = []
    if i[0] > b[0]:
        sides.append("left")
    if i[0] + i[2] < b[0] + b[2]:
        sides.append("right")
    if i[1] > b[1]:
        sides.append("top")
    if i[1] + i[3] < b[1] + b[3]:
        sides.append("bottom")
    return sides


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("events")
    ap.add_argument("node_index")
    ap.add_argument("-o", "--out", default="clip_report.md")
    ap.add_argument("--min-hits", type=int, default=1, help="至少失败多少次才进报告")
    args = ap.parse_args()

    with open(args.events, "r", encoding="utf-8") as f:
        events = json.load(f)
    with open(args.node_index, "r", encoding="utf-8") as f:
        index = json.load(f)

    # ---- 每个节点的命中统计 ----
    stats = defaultdict(lambda: {"n": 0, "ok": 0})
    for e in events:
        if e.get("kind") != "reco":
            continue
        s = stats[e.get("name") or ""]
        s["n"] += 1
        if e.get("box"):
            s["ok"] += 1

    # ---- 把 cache / analyze 归到节点 ----
    # ocr_analyze 行同时带 cache 和 all_results，优先用它；只有缺 analyze 的节点才回落到
    # ocr_cache 行，避免同一次识别被统计两遍。
    per_node_caches = defaultdict(list)
    nodes_with_analyze = {e["name"] for e in events
                          if e.get("kind") == "ocr_analyze" and isinstance(e.get("cache"), list)}
    for e in events:
        if e.get("kind") == "ocr_cache" and isinstance(e.get("cached"), list) \
                and e["name"] not in nodes_with_analyze:
            per_node_caches[e["name"]].append((e["ts"], e["cached"]))
    for e in events:
        if e.get("kind") == "ocr_analyze" and isinstance(e.get("cache"), list):
            per_node_caches[e["name"]].append((e["ts"], e["cache"]))

    per_node_results = defaultdict(list)
    for e in events:
        if e.get("kind") == "ocr_analyze" and isinstance(e.get("all"), list):
            per_node_results[e["name"]].append((e["ts"], e["all"]))

    clips = []
    seen = set()
    for node_name, caches in per_node_caches.items():
        entry = index.get(node_name)
        if not entry:
            continue
        reco = (entry["node"].get("recognition") or {})
        if reco.get("type") != "OCR":
            continue
        param = reco.get("param") or {}
        roi = param.get("roi")
        if not isinstance(roi, list) or len(roi) != 4:
            continue
        expected = norm_expected(param.get("expected"))
        if not expected:
            continue
        results = per_node_results.get(node_name, [])
        for ts, cached in caches:
            for c in cached:
                if not isinstance(c, dict):
                    continue
                text, box = c.get("text") or "", c.get("box")
                if not box or not text_matches(text, expected):
                    continue
                key = (ts, node_name, tuple(box))
                if key in seen:  # ocr_cache 与 ocr_analyze 会重复报告同一次
                    continue
                seen.add(key)
                ic = inter(box, roi)
                if ic is not None and ic[2] * ic[3] >= box[2] * box[3]:
                    continue  # 完整落在 ROI 内，不是裁字
                cropped = []
                for rts, allr in results:
                    if rts != ts:
                        continue
                    for it in allr:
                        if isinstance(it, dict) and it.get("box"):
                            ib = it["box"]
                            # 与 cache 框有交集即视为同一处文字的重认结果
                            if ic and inter(ib, ic) and (inter(ib, ic)[2] * inter(ib, ic)[3]) > 0:
                                cropped.append({"text": it.get("text"), "box": ib, "score": it.get("score")})
                clips.append({
                    "ts": ts,
                    "node": node_name,
                    "file": entry["file"],
                    "roi": roi,
                    "expected": expected,
                    "cache_text": text,
                    "cache_box": box,
                    "cache_score": c.get("score"),
                    "crop_box": ic,
                    "clip_sides": clip_sides(box, ic) if ic else ["all"],
                    "cropped_results": cropped,
                    "stats": dict(stats.get(node_name, {"n": 0, "ok": 0})),
                })

    # ---- 零命中 + 有裁剪证据 = 高置信 ----
    with open(os.path.splitext(args.out)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(clips, f, ensure_ascii=False, indent=1)

    agg = defaultdict(list)
    for c in clips:
        agg[c["node"]].append(c)

    rows = []
    for node, cs in agg.items():
        st = cs[0]["stats"]
        if st["n"] < args.min_hits:
            continue
        side_counter = Counter()
        for c in cs:
            side_counter[tuple(c["clip_sides"])] += 1
        first = cs[0]
        rows.append({
            "node": node,
            "file": first["file"],
            "roi": first["roi"],
            "expected": "/".join(first["expected"]),
            "hits": st["n"],
            "ok": st["ok"],
            "clips": len(cs),
            "sides": side_counter.most_common(1)[0][0],
            "sample": f'{first["cache_text"]}{first["cache_box"]} -> {first["crop_box"]}'
                      f'{" | " + str(first["cropped_results"][:2]) if first["cropped_results"] else ""}',
            "dead": st["ok"] == 0,
        })
    rows.sort(key=lambda r: (not r["dead"], -r["clips"]))

    dead = [r for r in rows if r["dead"]]
    weak = [r for r in rows if not r["dead"]]

    lines = []
    lines.append("# ROI 裁字扫描报告\n")
    lines.append(f"- 事件文件：`{args.events}`")
    lines.append(f"- 节点索引：`{args.node_index}`")
    lines.append(f"- 参与统计的节点：{len(agg)}，其中「零命中且有裁字证据」{len(dead)} 个\n")
    lines.append("## A. 零命中 + 裁字证据（优先修）\n")
    lines.append("| 节点 | 文件 | ROI | expected | 命中/尝试 | 裁字次数 | 裁剪侧 | 证据 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in dead:
        lines.append(f'| `{r["node"]}` | `{r["file"]}` | `{r["roi"]}` | `{r["expected"]}` | '
                     f'**{r["ok"]}/{r["hits"]}** | {r["clips"]} | {r["sides"]} | {r["sample"]} |')
    lines.append("\n## B. 有命中但仍在裁字（风险项，观察）\n")
    lines.append("| 节点 | 文件 | ROI | expected | 命中/尝试 | 裁字次数 | 裁剪侧 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for r in weak[:40]:
        lines.append(f'| `{r["node"]}` | `{r["file"]}` | `{r["roi"]}` | `{r["expected"]}` | '
                     f'{r["ok"]}/{r["hits"]} | {r["clips"]} | {r["sides"]} |')
    lines.append("\n## 说明\n")
    lines.append("- `裁剪侧` 指 cache 框被 ROI 切掉的方向；避让屏上通常是**朝屏幕中心的那一侧**（内缘）。")
    lines.append("- 修法见 SKILL.md「修复口径」：外缘贴屏幕边不动，内缘外扩并留白。")
    lines.append("- 零命中 ≠ 一定是裁字：还要用 on_error 截图确认目标确实在该界面（见 SKILL.md 假阳性清单）。")

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"[=] {len(clips)} 条裁剪证据，{len(dead)} 个零命中节点 -> {args.out}")
    for r in dead[:15]:
        print(f'    {r["node"]:24s} {r["ok"]}/{r["hits"]:<4d} clips={r["clips"]:<4d} roi={r["roi"]} {r["sides"]}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
