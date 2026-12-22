"""进入战斗节点时的全屏首帧快照。

每次进入「战斗中」节点（CombatRunner）时调用一次，固定写到
``debug/battle/battle.png``，后一次覆盖前一次，因此最多只保留一张。
"""

from __future__ import annotations

import logging
import os
import struct
import zlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from maa.context import Context

logger = logging.getLogger(__name__)

BATTLE_DEBUG_DIR = os.path.join("debug", "battle")
BATTLE_FIRST_FRAME = "battle.png"


def _write_png(path: str, image: Any) -> None:
    height, width = image.shape[:2]
    rgb = image[:, :, [2, 1, 0]]
    raw = b"".join(b"\x00" + rgb[row].tobytes() for row in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return (
            struct.pack("!I", len(data))
            + body
            + struct.pack("!I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    ihdr = struct.pack("!2I5B", width, height, 8, 2, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", ihdr))
        f.write(chunk(b"IDAT", zlib.compress(raw, level=9)))
        f.write(chunk(b"IEND", b""))


def capture_battle_first_frame(context: Context, log: Any = None) -> str | None:
    """截当前全屏保存为 debug/battle/battle.png（覆盖旧图）。

    保存失败只记日志、返回 None，不影响战斗流程。
    """
    log = log or logger
    path = os.path.join(BATTLE_DEBUG_DIR, BATTLE_FIRST_FRAME)
    try:
        image = context.tasker.controller.post_screencap().wait().get()
        os.makedirs(BATTLE_DEBUG_DIR, exist_ok=True)
        _write_png(path, image)
        return path
    except (RuntimeError, OSError):  # 调试截图失败不能打断战斗
        log.exception("战斗首帧截图保存失败：%s", path)
        return None
