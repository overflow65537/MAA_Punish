"""端到端验证 UID 链路（本地调试用）。

从当前界面开始：
1. 若在个人主页 → 跑「个人主页_退出」验证退出链；
2. 跑「进入个人主页」验证进入链；
3. OCR 读 UID / 等级 / 勋阶（用 CheckUID 的标定常量）；
4. 再退出，确认回到主界面。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "agent"))
sys.path.insert(0, str(_REPO / "tools"))

import cv2  # noqa: E402
from maa.resource import Resource  # noqa: E402
from maa.tasker import Tasker  # noqa: E402

from probe_uid_roi import grab, make_controller  # noqa: E402

AGENT_DIR = _REPO / "agent"


def load_pipeline(res: Resource, path: Path) -> None:
    res.post_pipeline(path).wait()


def run_task(tasker: Tasker, entry: str):
    detail = tasker.post_task(entry).wait().get()
    print(f"[{entry}] status={detail.status}")
    for node in (detail.nodes or []):
        reco = getattr(node, "recognition", None)
        best = getattr(reco, "best_result", None) if reco else None
        text = getattr(best, "text", "")
        print(f"    {node.name}: hit={getattr(reco, 'hit', None)} text={text!r}")
    return detail


def main() -> None:
    controller = make_controller()

    res = Resource()
    res.post_bundle(_REPO / "resource" / "base").wait()
    res.post_ocr_model(_REPO / "resource" / "base" / "model" / "ocr").wait()
    load_pipeline(res, _REPO / "resource" / "base" / "pipeline" / "UID.jsonc")

    tasker = Tasker()
    tasker.bind(res, controller)

    # 1. 退出链（当前应该在个人主页；若已在主界面，识别会失败并超时退出）
    run_task(tasker, "个人主页_退出")

    # 2. 进入链
    run_task(tasker, "进入个人主页")

    # 3. 用 CheckUID 的 ROI 直接 OCR
    sys.path.insert(0, str(AGENT_DIR))
    from action.basics.CheckUID import LEVEL_ROI, RANK_ROI, UID_ROI  # noqa: E402

    from maa.pipeline import JOCR  # noqa: E402

    image = grab(controller)
    for name, roi in (("UID", UID_ROI), ("等级", LEVEL_ROI), ("勋阶", RANK_ROI)):
        d = tasker.post_recognition("OCR", JOCR(roi=list(roi)), image).wait().get()
        reco = getattr(d, "recognition", None)
        for item in (getattr(reco, "all_results", None) or [])[:3]:
            print(f"[{name}] roi={roi} -> {item.box} {item.text!r} score={round(item.score, 3)}")

    # 4. 再退出
    run_task(tasker, "个人主页_退出")


if __name__ == "__main__":
    main()
