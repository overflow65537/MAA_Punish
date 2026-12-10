"""UID ROI 标定探针（本地调试用，不参与正式任务）。

用法（仓库根目录）：
    .venv\\Scripts\\python.exe tools/probe_uid_roi.py shot out.png          截图
    .venv\\Scripts\\python.exe tools/probe_uid_roi.py click X Y           点击
    .venv\\Scripts\\python.exe tools/probe_uid_roi.py scan_ocr            全屏 OCR 找关键词
    .venv\\Scripts\\python.exe tools/probe_uid_roi.py ocr x y w h         局部 OCR

用 Tasker 跑一个临时 OCR 节点，从 TaskDetail 读识别结果。
坐标系：与仓库管线一致（1280x720 基准）。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_AGENT_DIR = _REPO / "agent"
if str(_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2  # noqa: E402
from maa.controller import Win32Controller  # noqa: E402
from maa.define import (  # noqa: E402
    MaaWin32InputMethodEnum,
    MaaWin32ScreencapMethodEnum,
)
from maa.pipeline import JOCR  # noqa: E402
from maa.resource import Resource  # noqa: E402
from maa.tasker import Tasker  # noqa: E402

from probe_game import find_game_window  # noqa: E402

KEYWORDS = ("等级", "勋阶", "ID", "id", "识别码", "UID")


def make_controller() -> Win32Controller:
    controller = Win32Controller(
        find_game_window(),
        screencap_method=MaaWin32ScreencapMethodEnum.ScreenDC,
        mouse_method=MaaWin32InputMethodEnum.Seize,
        keyboard_method=MaaWin32InputMethodEnum.Seize,
    )
    if not controller.post_connection().wait().succeeded:
        raise RuntimeError("连接游戏窗口失败")
    return controller


def grab(controller):
    image = controller.post_screencap().wait().get()
    if image is None:
        raise RuntimeError("截图失败")
    return image  # MAA 的 Win32 screencap 直接给 numpy 数组


def run_ocr(controller, roi: list[int]) -> list[tuple]:
    """跑一次 OCR 识别，返回 [(box, text, score)]。

    用 Tasker 跑一个临时 OCR 节点（post_recognition 的 detail 不带节点详情，
    只有 post_task 的 TaskDetail.nodes 才有）。
    """
    with tempfile.TemporaryDirectory() as tmp:
        node_file = Path(tmp) / "probe_ocr.json"
        node_file.write_text(
            json.dumps(
                {
                    "probe_ocr": {
                        "recognition": {
                            "type": "OCR",
                            "param": {"roi": roi},
                        },
                        "action": {"type": "DoNothing"},
                    }
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        res = Resource()
        res.post_bundle(_REPO / "resource" / "base").wait()
        res.post_ocr_model(_REPO / "resource" / "base" / "model" / "ocr").wait()
        res.post_pipeline(node_file).wait()

        tasker = Tasker()
        tasker.bind(res, controller)
        detail = tasker.post_task("probe_ocr").wait().get()

        out: list[tuple] = []
        for node in (detail.nodes or []):
            reco = getattr(node, "recognition", None)
            for item in (getattr(reco, "all_results", None) or []):
                out.append((item.box, str(item.text or ""), item.score))
        return out


def main() -> None:
    args = sys.argv[1:]
    command = args[0] if args else "shot"
    controller = make_controller()

    if command == "shot":
        out = args[1] if len(args) > 1 else "uid_shot.png"
        image = grab(controller)
        cv2.imwrite(out, image)
        print(f"截图已保存: {out} shape={image.shape}")

    elif command == "click":
        x, y = int(args[1]), int(args[2])
        controller.post_click(x, y).wait()
        print(f"已点击 ({x}, {y})")

    elif command == "scan_ocr":
        for box, text, score in run_ocr(controller, [0, 0, 0, 0]):
            if any(k in text for k in KEYWORDS):
                print(f"  box={box} text={text!r} score={score}")

    elif command == "ocr":
        x, y, w, h = (int(v) for v in args[1:5])
        results = run_ocr(controller, [x, y, w, h])
        if not results:
            print(f"无结果 roi=[{x},{y},{w},{h}]")
            return
        for box, text, score in results:
            print(f"  box={box} text={text!r} score={score}")


if __name__ == "__main__":
    main()
