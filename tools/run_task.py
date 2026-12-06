"""在 Python 里驱动 MAA 跑真实任务，用于验证 pipeline 节点。

为什么需要它：写完 pipeline 节点后，只有**真机跑一遍**才能证明
「节点会被求值并命中」「链路能正常收尾」。GUI（FOS）不暴露命令行入口，
本脚本直接用 MAA 的 Tasker 跑指定任务，并打印每个节点的命中情况与耗时。

用法：
    python tools/run_task.py 纷争战区                     # 跑一个任务
    python tools/run_task.py 拟真围剿 纷争战区             # 按顺序跑多个
    python tools/run_task.py --bundle <资源目录> 纷争战区   # 指定资源目录
    python tools/run_task.py --timeout 300 纷争战区        # 单任务超时（秒）

前置条件：
1. 资源目录完整（含 pipeline/ image/ model/）——通常是仓库根目录的
   ``resource/base``，或已构建的发布包里的同名目录；
2. 游戏已启动并登录到可操作界面（脚本只做识别与点击，不负责登录）；
3. 已安装 ``maa`` 包（pip install maa）。

注意：任务入口名 = tasks/<任务名>.json 里的 ``entry`` 字段
（**不是**任务显示名）。例如 tasks/纷争战区.json 的 entry 是「纷争战区」，
但 tasks/进入游戏.json 的 entry 是「启动」。

退出码：0 = 全部任务正常结束；1 = 有任务超时/失败。
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

from maa.controller import Win32Controller
from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
from maa.resource import Resource
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[1]
WINDOW_TITLE = "战双帕弥什"
WINDOW_CLASS = "UnityWndClass"


def find_game_window(title: str = WINDOW_TITLE, window_class: str = WINDOW_CLASS) -> int:
    """按标题 + 窗口类找游戏窗口。"""
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found: list[int] = []

    def callback(hwnd: int, _: int) -> bool:
        class_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buf, 256)
        if window_class not in class_buf.value:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if title in buf.value:
            found.append(hwnd)
        return True

    user32.EnumWindows(proc(callback), 0)
    if not found:
        raise RuntimeError(f"未找到游戏窗口（标题含「{title}」、类含「{window_class}」）")
    return found[0]


def _is_bundle(path: Path) -> bool:
    """是否是可用的资源目录：有 pipeline/ 与 image/。"""
    return (path / "pipeline").is_dir() and (path / "image").is_dir()


def _has_ocr_model(path: Path) -> bool:
    """是否带 OCR 模型（仓库里 resource/base/model 是空的，模型是构建产物）。"""
    return (path / "model" / "ocr" / "det.onnx").is_file()


def resolve_bundle(bundle: str | None) -> Path:
    """定位资源目录：显式指定 > 仓库 resource/base > 附近发布包。

    优先挑**带 OCR 模型**的目录：没模型时 OCR 会全量失败
    （all_results_=[]、cost=0ms），表现为任务在原地不动。
    """
    if bundle:
        path = Path(bundle).expanduser().resolve()
        if not path.is_dir():
            raise RuntimeError(f"资源目录不存在：{path}")
        return path

    candidates: list[Path] = [ROOT / "resource" / "base"]
    # 附近目录里找构建好的发布包（<任意目录>/resource/base）。
    # 按 pipeline 目录的修改时间**新的优先**——机器上常有多个历史版本，
    # 不排序会挑到旧包（实测挑到过 v4.8.4 的旧包，缺「指挥局」任务）。
    found: list[Path] = []
    for parent in (ROOT.parent, ROOT.parent.parent):
        if not parent.is_dir():
            continue
        for child in sorted(parent.iterdir()):
            if not child.is_dir():
                continue
            cand = child / "resource" / "base"
            if _is_bundle(cand):
                found.append(cand)
    found.sort(key=lambda p: (p / "pipeline").stat().st_mtime, reverse=True)
    candidates.extend(found)

    # 第一轮：带 OCR 模型的候选（按候选顺序，仓库优先）
    for c in candidates:
        if _is_bundle(c) and _has_ocr_model(c):
            return c
    # 第二轮：没有模型但结构完整的，提示用户
    for c in candidates:
        if _is_bundle(c):
            print(
                f"[警告] {c} 没有 OCR 模型（model/ocr/det.onnx），识别会失败；"
                "请用 --bundle 指定带模型的资源目录",
                file=sys.stderr,
            )
            return c
    raise RuntimeError(
        "未找到资源目录，请用 --bundle 指定（含 pipeline/ image/ model/ 的目录）\n"
        f"尝试过：{', '.join(str(c) for c in candidates) or '(无)'}"
    )


def make_tasker(
    bundle: Path,
    log_dir: Path | None,
    title: str = WINDOW_TITLE,
    window_class: str = WINDOW_CLASS,
) -> Tasker:
    """建 Tasker：加载资源 → 连窗口 → 绑定。

    关键点（都是实测踩出来的）：
    - OCR 模型要显式 post（收的是**目录**），否则识别报 det=0000000000000000；
    - pipeline 必须**整目录** post：单文件 post 会因跨文件节点引用校验失败，
      把整个 resource 置为未加载（loaded=False）；
    - ``post_connection()`` 返回 Job，**必须 wait**，否则 connected=False、
      screencap_ 为 null，Tasker 初始化失败。
    """
    res = Resource()
    ocr_dir = bundle / "model" / "ocr"
    if ocr_dir.is_dir():
        res.post_ocr_model(ocr_dir).wait()
    image_dir = bundle / "image"
    if image_dir.is_dir():
        res.post_image(image_dir).wait()
    res.post_pipeline(bundle / "pipeline").wait()
    if not res.loaded:
        raise RuntimeError(f"资源加载后 loaded 仍为 False：{bundle}")

    hwnd = find_game_window(title, window_class)
    # 截屏用 PrintWindow 而非 ScreenDC：ScreenDC 抓的是屏幕 DC，窗口不在前台
    # （被遮挡/最小化）时拿不到画面，会报「Invalid window size width=0」，
    # 导致识别全失败、任务在原地不动。PrintWindow 直接抓窗口内容，不吃前台状态。
    ctl = Win32Controller(
        hwnd,
        screencap_method=MaaWin32ScreencapMethodEnum.PrintWindow,
        mouse_method=MaaWin32InputMethodEnum.Seize,
        keyboard_method=MaaWin32InputMethodEnum.Seize,
    )
    ctl.post_connection().wait()

    tasker = Tasker()
    tasker.bind(res, ctl)
    if not tasker.inited:
        raise RuntimeError("Tasker 未初始化（inited=False）")
    if log_dir:
        tasker.set_log_dir(str(log_dir))
    return tasker


def run_one(tasker: Tasker, entry: str, timeout: int) -> bool:
    """跑一个任务入口，打印节点命中序列。返回是否正常结束。"""
    print(f">>> 任务：{entry}", flush=True)
    job = tasker.post_task(entry)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if job.done:
            break
        time.sleep(0.5)
    elapsed = time.time() - t0
    print(f"<<< 结束 done={job.done} 用时 {elapsed:.0f}s", flush=True)

    detail = tasker.get_task_detail(job.job_id)
    if detail:
        print(f"    节点数：{len(detail.nodes or [])}", flush=True)
        for node in detail.nodes or []:
            reco = getattr(node, "recognition", None)
            name = getattr(reco, "name", None) if reco else None
            hit = getattr(reco, "hit", None) if reco else None
            label = name or getattr(node, "name", "?")
            print(f"    - {label}  hit={hit}", flush=True)
    if not job.done:
        print(f"    !! 超时（>{timeout}s）", flush=True)
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="在 Python 里驱动 MAA 跑真实任务")
    parser.add_argument("entries", nargs="+", help="任务入口名（= tasks/*.json 的 entry 字段）")
    parser.add_argument("--bundle", help="资源目录（含 pipeline/ model/），默认自动探测")
    parser.add_argument("--timeout", type=int, default=180, help="单任务超时秒数（默认 180）")
    parser.add_argument("--log-dir", help="MAA 日志输出目录（默认 docs/img-tmp/maa_log/<时间戳>）")
    parser.add_argument("--window-title", default=WINDOW_TITLE, help="游戏窗口标题（包含匹配）")
    parser.add_argument("--window-class", default=WINDOW_CLASS, help="游戏窗口类（包含匹配）")
    args = parser.parse_args()

    bundle = resolve_bundle(args.bundle)
    log_dir = (
        Path(args.log_dir)
        if args.log_dir
        else ROOT / "docs" / "img-tmp" / "maa_log" / time.strftime("%H%M%S")
    )
    log_dir.mkdir(parents=True, exist_ok=True)

    print(f"资源目录：{bundle}", flush=True)
    print(f"日志目录：{log_dir}", flush=True)
    tasker = make_tasker(bundle, log_dir, args.window_title, args.window_class)
    print(f"资源就绪：nodes={len(tasker.resource.node_list)}", flush=True)

    ok = True
    for entry in args.entries:
        if not run_one(tasker, entry, args.timeout):
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
