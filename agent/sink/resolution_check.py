"""
分辨率检查器

在任务开始时检查画面比例，停止任务前向宿主说明原因。
"""

import json
import os
import sys
from pathlib import Path

from logger_component import LoggerComponent
from maa.event_sink import NotificationType
from maa.tasker import Tasker, TaskerEventSink

logger_component = LoggerComponent(__name__)
logger = logger_component.logger


def _report_resolution_error(resolution: str = "") -> None:
    # Starting 时还没有可发送 focus 的节点，宿主会直接显示 Agent 的标准输出。
    key = "agent.分辨率比例不匹配" if resolution else "agent.无法获取分辨率"
    language = os.getenv("PI_CLIENT_LANGUAGE", "zh_cn").lower().replace("-", "_")
    if language not in {"zh_cn", "zh_tw", "en_us", "ja_jp"}:
        language = "zh_cn"
    try:
        path = Path(__file__).resolve().parents[2] / "i18n" / f"{language}.json"
        message = json.loads(path.read_text(encoding="utf-8"))[key]
        if not isinstance(message, str) or not message.strip():
            raise ValueError(key)
        message = message.replace("{resolution}", resolution)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # 翻译资源缺失时也要说明原因并继续原有的停止流程。
        logger.warning("读取分辨率提示失败: %s", exc)
        reason = f"画面分辨率 {resolution} 不符合 16:9" if resolution else "无法获取有效的画面分辨率"
        message = f"{reason}，请检查游戏窗口或模拟器的分辨率并调整为 16:9 后重试。"
    logger.error(message, extra={"user_visible": True})


class AspectRatioChecker(TaskerEventSink):
    """
    分辨率检查器
    在任务开始时检查设备分辨率是否为 16:9
    """

    SWITCH_ACCOUNT_REQUIRED_RESOLUTION = (1280, 720)
    # 允许常见分辨率四舍五入带来的 1 像素误差，例如 1366x768。
    MAX_ASPECT_RATIO_PIXEL_ERROR = 1

    def __init__(self):
        super().__init__()

    def on_tasker_task(
        self,
        tasker: Tasker,
        noti_type: NotificationType,
        detail: TaskerEventSink.TaskerTaskDetail,
    ):
        IS_ANDROID = hasattr(sys, "getandroidapilevel")
        if IS_ANDROID:
            return

        if noti_type != NotificationType.Starting:
            return

        if detail.entry == "MaaTaskerPostStop":
            logger.debug("收到 PostStop 事件，跳过分辨率检查")
            return

        logger.debug(
            f"任务开始前检查分辨率 - task_id: {detail.task_id}, entry: {detail.entry}"
        )

        controller = tasker.controller
        if controller is None:
            logger.debug("无法获取控制器")
            _report_resolution_error()
            return

        width, height = self.get_controller_resolution(
            controller, ensure_screencap=True
        )
        if width <= 0 or height <= 0:
            _report_resolution_error()
            tasker.post_stop()
            return

        logger.debug(f"实际未缩放分辨率: {self.format_resolution(width, height)}")

        if not self.is_aspect_ratio_16x9(width, height):
            logger.debug(
                "分辨率比例不匹配，实际比例: %.4f",
                self.calculate_aspect_ratio(width, height),
            )
            _report_resolution_error(self.format_resolution(width, height))
            tasker.post_stop()
        else:
            logger.debug(
                f"分辨率检查通过: {self.format_resolution(width, height)} (16:9)"
            )

    @staticmethod
    def get_controller_resolution(
        controller, ensure_screencap: bool = True
    ) -> tuple[int, int]:
        if controller is None:
            return (0, 0)

        if ensure_screencap:
            try:
                img = controller.cached_image
                if img is None:
                    controller.post_screencap().wait().get()
            except Exception as exc:
                # Agent 通道下 cached_image 可能直接抛（而非返回 None），
                # 补拍一次截图再取分辨率，别让这一步直接判 0x0。
                logger.warning(f"读取缓存截图失败，改为主动截图: {exc}")
                try:
                    controller.post_screencap().wait().get()
                except Exception as exc2:
                    logger.warning(f"主动截图也失败: {exc2}")

        try:
            width, height = controller.resolution
            return (int(width), int(height))
        except Exception as exc:
            logger.warning(f"获取控制器分辨率失败: {exc}")
            return (0, 0)

    @staticmethod
    def format_resolution(width: int, height: int) -> str:
        return f"{width}x{height}"

    @classmethod
    def is_aspect_ratio_16x9(cls, width: int, height: int) -> bool:
        """检查尺寸是否约为 16:9（含横屏与竖屏）。"""
        if width <= 0 or height <= 0:
            return False

        long_side = max(width, height)
        short_side = min(width, height)
        error = abs(long_side * 9 - short_side * 16)

        return error <= 16 * cls.MAX_ASPECT_RATIO_PIXEL_ERROR

    @staticmethod
    def calculate_aspect_ratio(width: int, height: int) -> float:
        """返回较大边与较小边的比值，统一横竖屏方向。"""
        w = float(width)
        h = float(height)
        if w > h:
            return w / h
        return h / w
