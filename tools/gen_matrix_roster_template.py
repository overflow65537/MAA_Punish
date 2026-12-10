#!/usr/bin/env python3
"""从「标准模板」生成矩阵读编队专用的头像模板，缩放比由 maafw 打分反解。

背景：``矩阵_*.png`` 这套模板是把标准头像（``人物索引/<角色>/<机体>/<机体>.png``）
**压成 82×82** 得到的。正方形标准模板只会被轻微压扁，非正方形的（例如 深痕 94×98）
压完横纵比例差 4%，队伍调整页上无论怎么挪都过不了 0.5 阈值。

本工具不再压成正方形，而是**等比缩放**；缩放比以 MaaFramework 的打分
（``cv::matchTemplate`` + ``TM_CCOEFF_NORMED`` + ``green_mask``）为目标函数，
在现场截图上搜到最高分为止。绿底按 maafw 的 green_mask 口径保留/重涂。

用法：
    # 用现场截图反解每个角色的最优缩放比（需要 opencv-python）
    python tools/gen_matrix_roster_template.py --image 现场.png -o _diag/new_matrix

    # 没有现场图时用固定缩放比（0.96 是 2026-12 实测最优），只需 Pillow
    python tools/gen_matrix_roster_template.py --scale 0.96 -o _diag/new_matrix

    # 只处理指定角色 / 只搜某块区域
    python tools/gen_matrix_roster_template.py --image 现场.png --role 比安卡/深痕
    python tools/gen_matrix_roster_template.py --image 现场.png --search 190,200,130,120

产物写到 --out-dir（默认不碰资源目录），确认后自行覆盖 resource。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

DEFAULT_IMAGE_ROOT = Path("resource/base/image/人物索引")
# 2026-12 两帧实测（深痕、深红囚影）反解结果都是 0.952~0.955：
# 队伍调整页把标准头像画成 0.955 倍，且这个比值与角色无关。
# 两套独立模板各自的最优比例（2026-12 实测，全部用正常头像验证）：
#   读编队 矩阵队伍_  标准 × 0.955 → 真值 0.911~0.919、次优 ≤0.55
#   选人卡面 矩阵_    标准 × 0.880 → 真值 0.924~0.928、次优 ≤0.55
# 差这么多是因为两个界面把同一张立绘画成了不同大小，不能共用一个数。
DEFAULT_SCALE = 0.955
DEFAULT_PREFIX = "矩阵队伍_"
# 所有产出物的文件名前缀：既是「不是源」的判据，也是备份/清理时的识别依据。
PRODUCT_PREFIXES = ("矩阵_", "矩阵队伍_", "肉鸽4_")
SCALE_RANGE = (0.80, 1.12)
SCALE_STEP = 0.0025
GREEN = (0, 255, 0)


# -- 与 maafw green_mask 等价的绿色判定 ---------------------------------


def green_mask(rgb: np.ndarray) -> np.ndarray:
    """True 表示「绿底、要忽略」，口径对齐 MaaFramework 的 green_mask。"""
    r = rgb[:, :, 0].astype(int)
    g = rgb[:, :, 1].astype(int)
    b = rgb[:, :, 2].astype(int)
    return (g > 150) & (g - r > 60) & (g - b > 60)


def score_template(window: np.ndarray, template: np.ndarray) -> tuple[float, int, int]:
    """用 OpenCV 复刻 maafw 的 masked TM_CCOEFF_NORMED，返回 (最高分, x, y)。"""
    import cv2  # 延迟导入：固定缩放比模式不需要它

    h, w = template.shape[:2]
    wh, ww = window.shape[:2]
    if h > wh or w > ww:
        return -1.0, -1, -1
    mask = (~green_mask(template)).astype(np.uint8) * 255
    if mask.max() == 0:
        return -1.0, -1, -1
    res = cv2.matchTemplate(
        window[:, :, ::-1].copy(),  # PIL 是 RGB，cv2 要 BGR
        template[:, :, ::-1].copy(),
        cv2.TM_CCOEFF_NORMED,
        mask=mask,
    )
    _min, maxv, _minloc, maxloc = cv2.minMaxLoc(res)
    return float(maxv), int(maxloc[0]), int(maxloc[1])


# -- 模板变换 -----------------------------------------------------------


def scale_template(img: Image.Image, scale: float) -> Image.Image:
    w = max(8, round(img.size[0] * scale))
    h = max(8, round(img.size[1] * scale))
    resample = Image.LANCZOS if scale < 1 else Image.BICUBIC
    return img.convert("RGB").resize((w, h), resample)


def green_rect_of(img: Image.Image) -> tuple[int, int]:
    """量出左上角那块绿底多大（没有就 0×0）。"""
    arr = np.array(img.convert("RGB"))
    g = green_mask(arr)
    if not g[0, 0]:
        return 0, 0
    w = 0
    while w < arr.shape[1] and g[0, w]:
        w += 1
    h = 0
    while h < arr.shape[0] and g[h, 0]:
        h += 1
    return w, h


def repaint_green_tl(
    img: Image.Image, ref_size: tuple[int, int], rect: tuple[int, int]
) -> Image.Image:
    """按比例重涂左上角绿块，保证缩放后仍是「纯绿」而不会被插值成灰绿。"""
    if rect[0] <= 0 or rect[1] <= 0:
        return img
    out = img.copy()
    rw = max(1, round(rect[0] * img.size[0] / ref_size[0]))
    rh = max(1, round(rect[1] * img.size[1] / ref_size[1]))
    ImageDraw.Draw(out).rectangle([0, 0, rw - 1, rh - 1], fill=GREEN)
    return out


def find_standard(role_dir: Path) -> Path | None:
    """角色基础皮肤的标准模板 = 文件名里没有下划线的那张。"""
    candidates = [p for p in sorted(role_dir.glob("*.png")) if "_" not in p.stem]
    return candidates[0] if candidates else None


def matrix_sources(role_dir: Path, prefix: str) -> list[tuple[Path, str]]:
    """一个角色要出的模板：[(源标准模板, 产出文件名)]。

    命名规则就一条：``前缀`` + 标准文件名，例如
    ``深痕_终解.png → 矩阵队伍_深痕_终解.png``。
    """
    out = []
    for src in sorted(role_dir.glob("*.png")):
        # 所有产出前缀都不是源；漏掉任何一条都会生成 前缀+前缀+xxx 的套娃文件。
        if src.stem.startswith(PRODUCT_PREFIXES):
            continue
        out.append((src, f"{prefix}{src.name}"))
    return out


def paint_badge_mask(img: Image.Image, card_ref: int = 95) -> Image.Image:
    """把「试玩」角标所在的左上角涂绿，交给 green_mask 忽略。

    角标是界面上固定大小的元素：以 95x95 的卡面为基准，实测占 (0,6) 起 52x17；
    这里按 55x27 涂（留 1~3px 余量），再按模板自身的尺寸等比换算。
    实测收益（2026-12 寒境曙光选人页）：比安卡·晖暮 0.6483 → 0.8557。
    """
    out = img.copy()
    rw = max(1, round(55 * img.size[0] / card_ref))
    rh = max(1, round(27 * img.size[1] / card_ref))
    ImageDraw.Draw(out).rectangle([0, 0, rw - 1, rh - 1], fill=GREEN)
    return out


def role_dirs(image_root: Path, all_roles: bool) -> list[tuple[str, Path]]:
    """[(角色/机体, 角色目录)]；默认只取已经有 矩阵_ 模板的角色。"""
    out: list[tuple[str, Path]] = []
    for role_dir in sorted(p for p in image_root.glob("*/*") if p.is_dir()):
        key = "/".join(role_dir.relative_to(image_root).parts)
        if find_standard(role_dir) is None:
            continue
        if not all_roles and not list(role_dir.glob("矩阵_*.png")):
            continue
        out.append((key, role_dir))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(
        description="从标准模板生成矩阵读编队使用的等比缩放头像模板"
    )
    ap.add_argument(
        "--image", type=Path, help="现场截图（1280x720），给了就逐角色反解最优缩放比"
    )
    ap.add_argument(
        "--scale",
        type=float,
        default=DEFAULT_SCALE,
        help=f"固定缩放比（默认 {DEFAULT_SCALE}）",
    )
    ap.add_argument(
        "--role", action="append", help="只处理指定角色，可重复，格式 比安卡/深痕"
    )
    ap.add_argument(
        "--all",
        action="store_true",
        help="给所有有标准模板的角色都生成（默认只补已有 矩阵_ 的那几个角色）",
    )
    ap.add_argument(
        "--prefix",
        default=DEFAULT_PREFIX,
        help=f"产出文件名前缀（默认 {DEFAULT_PREFIX}）",
    )
    ap.add_argument(
        "--only-existing",
        action="store_true",
        help="只给已经有 矩阵_ 卡面模板的皮肤出图（默认给该角色所有标准皮肤都出）",
    )
    ap.add_argument(
        "--skip-existing",
        action="store_true",
        help="目标文件已存在就跳过（给卡面补缺口时用，避免盖掉手裁的模板）",
    )
    ap.add_argument(
        "--badge-mask",
        action="store_true",
        help="左上角涂绿盖住「试玩」角标（卡面会带试玩标记的界面用这个）",
    )
    ap.add_argument("--image-root", type=Path, default=DEFAULT_IMAGE_ROOT)
    ap.add_argument(
        "-o", "--out-dir", type=Path, required=True, help="产物输出目录（不覆盖资源）"
    )
    ap.add_argument(
        "--search", default=None, help="现场截图里的搜索区 x,y,w,h；默认整图"
    )
    args = ap.parse_args()

    root: Path = args.image_root.resolve()
    if not root.is_dir():
        print(f"错误: 找不到图片根目录 {root}", file=sys.stderr)
        return 1
    out_dir: Path = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    frame = None
    if args.image is not None:
        frame = np.array(Image.open(args.image).convert("RGB"))
        if args.search:
            x, y, w, h = (int(v) for v in args.search.split(","))
            frame = frame[y : y + h, x : x + w]
            print(f"搜索区 x={x} y={y} w={w} h={h}")

    wanted = {r.replace("\\", "/") for r in args.role} if args.role else None
    roles = [
        (key, role_dir)
        for key, role_dir in role_dirs(root, args.all)
        if wanted is None or key in wanted
    ]
    if not roles:
        print("错误: 没有匹配到任何角色", file=sys.stderr)
        return 1

    report = []
    total_files = 0
    for key, role_dir in roles:
        std_path = find_standard(role_dir)
        assert std_path is not None
        std = Image.open(std_path).convert("RGB")

        # 只有点名要反解的角色才用截图搜比例；其余角色搜出来是拟合噪声，一律走固定比例
        calibrate = frame is not None and wanted is not None and key in wanted
        if calibrate:
            best = (-1.0, args.scale, (0, 0))
            for s in np.arange(SCALE_RANGE[0], SCALE_RANGE[1] + 1e-9, SCALE_STEP):
                cand = scale_template(std, float(s))
                score, _x, _y = score_template(frame, np.array(cand))
                if score > best[0]:
                    best = (score, float(s), cand.size)
            score, scale, size = best
            print(
                f"{key:<16} 标准 {std.size[0]}x{std.size[1]} → scale={scale:.4f} "
                f"{size[0]}x{size[1]}  score={score:.4f}"
            )
        else:
            scale = args.scale
            size, score = scale_template(std, scale).size, None
            print(
                f"{key:<16} 标准 {std.size[0]}x{std.size[1]} → 固定 scale={scale:.3f} {size[0]}x{size[1]}"
            )

        written = []
        for src, dest_name in matrix_sources(role_dir, args.prefix):
            if args.only_existing and not (role_dir / ("矩阵_" + src.name)).exists():
                continue
            dest = out_dir / Path(*role_dir.relative_to(root).parts) / dest_name
            if args.skip_existing and dest.exists():
                continue
            img = Image.open(src).convert("RGB")
            rect = green_rect_of(img)
            new = repaint_green_tl(scale_template(img, scale), img.size, rect)
            if args.badge_mask:
                new = paint_badge_mask(new)
            dest.parent.mkdir(parents=True, exist_ok=True)
            new.save(dest)
            written.append(dest_name)

        total_files += len(written)
        report.append(
            {
                "role": key,
                "standard": std_path.relative_to(root).as_posix(),
                "standard_size": list(std.size),
                "scale": round(scale, 4),
                "size": list(size),
                "score": None if score is None else round(score, 4),
                "templates": written,
            }
        )

    report_path = out_dir / "report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"\n{len(report)} 个角色 / {total_files} 张模板\n产物: {out_dir}\n报告: {report_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
