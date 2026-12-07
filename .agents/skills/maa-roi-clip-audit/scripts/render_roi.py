#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 ROI / OCR 框画到 on_error 截图上，出「管线看到的画面 vs 真实画面」对比图。

用法:
    # 单图标注（红=ROI，绿=OCR 框）
    python render_roi.py shot.png --roi 850,510,430,210 --box 867,559,40,37 -o out.png --zoom 4

    # 左右对比：左边从 truth-x 开始裁（真实），右边从 ROI 左边开始裁（管线视图）
    python render_roi.py shot.png --roi 850,510,430,210 --compare-y 540,625 --truth-x 800 -o cmp.png

为什么需要它：日志只能证明「OCR 读到残字」，要证明「字是被 ROI 裁掉的」，
必须把 ROI 的内缘画在同一帧上给人看。这一张图就是 issue / PR 里最有力的现场证据。
"""

from __future__ import annotations

import argparse
import os
import sys

import cv2
import numpy as np


def parse_box(s: str):
    parts = [p for p in s.replace(" ", "").replace("[", "").replace("]", "").split(",") if p]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError(f"需要 4 个整数: {s}")
    return [int(float(p)) for p in parts]


def parse_pair(s: str):
    parts = [p for p in s.replace(" ", "").replace("[", "").replace("]", "").split(",") if p]
    if len(parts) not in (2, 4):
        raise argparse.ArgumentTypeError(f"需要 y0,y1 或 x,y,w,h: {s}")
    return [int(float(p)) for p in parts]


def imread_unicode(path: str):
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path: str, img) -> bool:
    ext = os.path.splitext(path)[1] or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        return False
    buf.tofile(path)  # cv2.imwrite 在非 ASCII 路径下会静默失败
    return True


def draw(img, roi, box, zoom, pad):
    x, y, w, h = roi
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(img.shape[1], x + w + pad), min(img.shape[0], y + h + pad)
    c = img[y0:y1, x0:x1].copy()
    c = cv2.resize(c, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST)
    cv2.rectangle(c, ((x - x0) * zoom, (y - y0) * zoom),
                  ((x + w - x0) * zoom - 1, (y + h - y0) * zoom - 1), (0, 0, 255), 2)
    if box:
        bx, by, bw, bh = box
        cv2.rectangle(c, ((bx - x0) * zoom, (by - y0) * zoom),
                      ((bx + bw - x0) * zoom - 1, (by + bh - y0) * zoom - 1), (0, 255, 0), 2)
    return c


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--roi", required=True, type=parse_box, help="节点 ROI: x,y,w,h")
    ap.add_argument("--box", type=parse_box, default=None, help="OCR 结果框: x,y,w,h")
    ap.add_argument("--zoom", type=int, default=3)
    ap.add_argument("--pad", type=int, default=30)
    ap.add_argument("--compare-y", type=parse_pair, default=None, help="对比模式：y0,y1 或 y0,y1,_,_")
    ap.add_argument("--truth-x", type=int, default=None, help="对比模式：真实视图左边界")
    ap.add_argument("-o", "--out", default="roi_render.png")
    args = ap.parse_args()

    img = imread_unicode(args.image)
    if img is None:
        print(f"[!] 读不到图片 {args.image}")
        return 2

    if args.compare_y is not None and args.truth_x is not None:
        ry = args.compare_y
        y0, y1 = (ry[0], ry[1]) if len(ry) >= 2 else (0, img.shape[0])
        x_roi = args.roi[0]
        left = img[y0:y1, args.truth_x:args.truth_x + args.roi[2]].copy()
        right = img[y0:y1, x_roi:x_roi + args.roi[2]].copy()
        z = args.zoom
        left = cv2.resize(left, None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
        right = cv2.resize(right, None, fx=z, fy=z, interpolation=cv2.INTER_NEAREST)
        h = max(left.shape[0], right.shape[0])
        w = left.shape[1]
        canvas = np.full((h + 70, w * 2 + 40, 3), 255, np.uint8)
        canvas[50:50 + left.shape[0], 0:w] = left
        canvas[50:50 + right.shape[0], w + 40:w + 40 + right.shape[1]] = right
        cv2.putText(canvas, f"truth: crop from x={args.truth_x}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
        cv2.putText(canvas, f"ROI view: crop from x={x_roi}", (w + 50, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
        out_img = canvas
    else:
        out_img = draw(img, args.roi, args.box, args.zoom, args.pad)

    if imwrite_unicode(args.out, out_img):
        print(f"[+] {args.out}  {out_img.shape[1]}x{out_img.shape[0]}")
        return 0
    print("[!] 写文件失败")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
