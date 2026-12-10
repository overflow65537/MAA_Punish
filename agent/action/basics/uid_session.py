"""UID 运行会话：同一轮队列内复用已读到的 UID。

为什么不落盘：UID 只在一次队列运行内有用。落盘会变成"上次读到的账号"，
切号后容易串——下一次运行重新读一次更安全。

什么时候清空：
- 队列结束（收到 ``MaaTaskerPostStop`` 通知）；
- 进程重启 / 资源重载（内存自然没了）。

用法::

    from action.basics.uid_session import get_session, clear_session

    session = get_session()
    if session.has_prefix():
        prefix = session.cache_prefix
"""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass
class UidSession:
    """一次队列运行内读到的 UID 及其派生结果。"""

    uid: str = ""
    cache_prefix: str = ""
    level: int | None = None
    rank: str | None = None
    hardware_id: str = ""

    def has_prefix(self) -> bool:
        return bool(self.cache_prefix)


# 进程级单例：agent 进程里只有一个队列在跑。
_lock = threading.Lock()
_session = UidSession()


def get_session() -> UidSession:
    """取当前会话（单例对象，直接改它的字段）。"""
    return _session


def clear_session() -> None:
    """清空会话（队列结束 / 资源重载时调用）。"""
    with _lock:
        _session.uid = ""
        _session.cache_prefix = ""
        _session.level = None
        _session.rank = None
        _session.hardware_id = ""


def store(
    *,
    uid: str,
    cache_prefix: str,
    hardware_id: str,
    level: int | None = None,
    rank: str | None = None,
) -> None:
    """记下一次成功的读取结果。"""
    with _lock:
        _session.uid = uid
        _session.cache_prefix = cache_prefix
        _session.hardware_id = hardware_id
        _session.level = level
        _session.rank = rank
