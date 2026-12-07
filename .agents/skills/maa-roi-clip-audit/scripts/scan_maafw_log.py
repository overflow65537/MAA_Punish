#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描 maafw 运行日志，抽出 ROI 裁字审计需要的四类事件。

用法:
    python scan_maafw_log.py <log_dir> [-o events.json]

输入目录里可以同时存在轮转日志（maafw.log、maafw.bak.2026.xx.xx-xx.xx.xx.log）。
输出 events.json::

    [
      {"kind":"save_on_error","ts":"2026-12-07 21:50:51.159","path":".../on_error/xxx.png"},
      {"kind":"bad_next","ts":"...","node":"寒境曙光","candidates":["打开挑战",...]},
      {"kind":"reco","ts":"...","name":"打开挑战","algo":"OCR","box":[...],"detail":{...}},
      {"kind":"ocr_cache","ts":"...","name":"打开挑战","cached":[...]},
      {"kind":"ocr_analyze","ts":"...","name":"打开挑战","cache":[...],"all":[...],"filtered":[...]}
    ]

只依赖标准库。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

TS_RE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\]\[(\w+)\]")
DEC = json.JSONDecoder()


def _decode_after(line: str, marker: str):
    """从 marker 之后解出第一个 JSON 值；失败返回 None。"""
    i = line.find(marker)
    if i < 0:
        return None
    try:
        val, _ = DEC.raw_decode(line[i + len(marker):])
        return val
    except Exception:
        return None


def iter_logs(log_dir: str):
    pats = ["maafw*.log", os.path.join("**", "maafw*.log")]
    seen = set()
    for pat in pats:
        for p in glob.glob(os.path.join(log_dir, pat), recursive=True):
            ap = os.path.abspath(p)
            if ap in seen or not os.path.isfile(ap):
                continue
            seen.add(ap)
            yield ap


def scan_file(path: str, events: list) -> None:
    cur_ts = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = TS_RE.match(line)
            if m:
                cur_ts = m.group(1)

            if "save on error to " in line:
                events.append({
                    "kind": "save_on_error",
                    "ts": cur_ts,
                    "path": line.split("save on error to ", 1)[1].strip(),
                })
                continue

            if "PipelineTask bad next" in line:
                # 该行只有汇总信息；真正的候选表在更早的 Node.NextList.Failed 里
                val = _decode_after(line, "[result=")
                events.append({
                    "kind": "bad_next",
                    "ts": cur_ts,
                    "node": (val or {}).get("name", ""),
                })
                continue

            if "msg=Node.NextList.Failed" in line:
                val = _decode_after(line, "[details=")
                cand = [i.get("name") for i in (val or {}).get("list", []) if isinstance(i, dict)]
                events.append({
                    "kind": "nextlist_failed",
                    "ts": cur_ts,
                    "node": (val or {}).get("name", ""),
                    "candidates": cand,
                })
                continue

            if "[Recognizer.cpp][L103]" in line:
                val = _decode_after(line, "[result=")
                if not isinstance(val, dict):
                    continue
                events.append({
                    "kind": "reco",
                    "ts": cur_ts,
                    "name": val.get("name"),
                    "algo": val.get("algorithm"),
                    "box": val.get("box"),
                    "detail": val.get("detail"),
                })
                continue

            if "OCR using batch cache" in line:
                m2 = re.search(r"OCR using batch cache \[name=([^\]]*)\]", line)
                if not m2:
                    continue
                events.append({
                    "kind": "ocr_cache",
                    "ts": cur_ts,
                    "name": m2.group(1),
                    "cached": _decode_after(line, "[cached="),
                })
                continue

            if "[OCRer.cpp][L90]" in line:
                m2 = re.search(r"\[OCRer\.cpp\]\[L90\][^\]]*\] (\S+) \[cache_=", line)
                if not m2:
                    continue
                events.append({
                    "kind": "ocr_analyze",
                    "ts": cur_ts,
                    "name": m2.group(1),
                    "cache": _decode_after(line, "[cache_="),
                    "all": _decode_after(line, "[all_results_="),
                    "filtered": _decode_after(line, "[filtered_results_="),
                })


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args()

    logs = list(iter_logs(args.log_dir))
    if not logs:
        print(f"[!] {args.log_dir} 下没有 maafw*.log")
        return 2

    events: list = []
    for p in sorted(logs):
        before = len(events)
        scan_file(p, events)
        print(f"[+] {os.path.basename(p)}: {len(events) - before} events")

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.log_dir)), "events.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False)

    kinds: dict = {}
    for e in events:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    print(f"[=] 共 {len(events)} events -> {out}")
    for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]):
        print(f"      {k:16s} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
