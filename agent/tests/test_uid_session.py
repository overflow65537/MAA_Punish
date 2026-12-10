"""UID 运行会话：同一轮队列内复用，队列结束清空。"""

from __future__ import annotations

from action.basics.uid_session import clear_session, get_session, store


def _store():
    store(
        uid="123456789",
        cache_prefix="u_abcdefghijklmnopqrstuv",
        hardware_id="adb:emulator-5554",
        level=70,
        rank="S",
    )


class TestSession:
    def test_starts_empty(self):
        clear_session()
        session = get_session()

        assert session.has_prefix() is False
        assert session.uid == ""

    def test_store_then_read(self):
        clear_session()
        _store()
        session = get_session()

        assert session.has_prefix() is True
        assert session.uid == "123456789"
        assert session.cache_prefix == "u_abcdefghijklmnopqrstuv"
        assert session.level == 70
        assert session.rank == "S"

    def test_clear_resets_everything(self):
        clear_session()
        _store()
        clear_session()
        session = get_session()

        assert session.has_prefix() is False
        assert session.uid == ""
        assert session.level is None
        assert session.rank is None
        assert session.hardware_id == ""
