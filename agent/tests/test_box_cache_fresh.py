"""BoxCacheFresh：缓存过期判定（命中 = 需要扫描）。"""

from __future__ import annotations

import datetime
import json
from types import SimpleNamespace

from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.types import Card
from recognition.exclusives.BoxCacheFresh import BoxCacheFresh, is_stale

from test_support.fakes import FakeContext


def _date(y, m, d, h=12):
    return datetime.datetime(y, m, d, h, 0, 0)


class TestIsStale:
    def test_invalid_timestamp_counts_as_stale(self):
        assert is_stale("", update_frequency="weekly", refresh_hour=5) is True
        assert is_stale("not a date", update_frequency="weekly", refresh_hour=5) is True

    def test_weekly_same_week_is_fresh(self):
        now = _date(2026, 12, 2)  # 周三
        scanned = _date(2026, 11, 30)  # 同周周一

        assert (
            is_stale(
                scanned.isoformat(),
                update_frequency="weekly",
                refresh_hour=5,
                now=now,
            )
            is False
        )

    def test_weekly_previous_week_is_stale(self):
        now = _date(2026, 12, 2)
        scanned = _date(2026, 11, 24)

        assert (
            is_stale(
                scanned.isoformat(),
                update_frequency="weekly",
                refresh_hour=5,
                now=now,
            )
            is True
        )

    def test_monthly_same_month_is_fresh(self):
        now = _date(2026, 12, 31)
        scanned = _date(2026, 12, 1)

        assert (
            is_stale(
                scanned.isoformat(),
                update_frequency="monthly",
                refresh_hour=5,
                now=now,
            )
            is False
        )

    def test_monthly_previous_month_is_stale(self):
        now = _date(2026, 12, 2)
        scanned = _date(2026, 11, 30)

        assert (
            is_stale(
                scanned.isoformat(),
                update_frequency="monthly",
                refresh_hour=5,
                now=now,
            )
            is True
        )

    def test_never_is_always_fresh(self):
        now = _date(2026, 12, 2)
        scanned = _date(2025, 1, 1)

        assert (
            is_stale(
                scanned.isoformat(),
                update_frequency="never",
                refresh_hour=5,
                now=now,
            )
            is False
        )

    def test_refresh_hour_shifts_the_week_boundary(self):
        """周一 03:00 还没到 5 点日切，仍算上一周。"""
        now = _date(2026, 12, 7, 3)  # 周一凌晨
        scanned = _date(2026, 12, 6, 12)  # 周日下午

        assert (
            is_stale(
                scanned.isoformat(),
                update_frequency="weekly",
                refresh_hour=5,
                now=now,
            )
            is False
        )

    def test_default_frequency_is_weekly(self):
        now = _date(2026, 12, 2)
        scanned = _date(2026, 11, 24)

        assert (
            is_stale(scanned.isoformat(), update_frequency="", refresh_hour=5, now=now)
            is True
        )


class _Arg(SimpleNamespace):
    pass


class TestAnalyze:
    def _ctx(self, tmp_path, monkeypatch, attach=None) -> FakeContext:
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None, **kw: tmp_path / "box_cache.json"
        )
        return FakeContext(node_data={"检查box缓存": {"attach": attach or {}}})

    def test_empty_cache_needs_scan(self, tmp_path, monkeypatch):
        ctx = self._ctx(tmp_path, monkeypatch)

        result = BoxCacheFresh().analyze(ctx, _Arg(node_name="检查box缓存", custom_recognition_param=""))

        assert result is not None
        assert result.detail["reason"] == "empty"

    def test_fresh_cache_returns_none(self, tmp_path, monkeypatch):
        ctx = self._ctx(tmp_path, monkeypatch, {"update_frequency": "never"})
        save(
            tmp_path / "box_cache.json",
            BoxCache(elements={"ice": [Card("露西亚·逆冕")]}, scanned_at="2020-01-01T00:00:00"),
        )

        result = BoxCacheFresh().analyze(ctx, _Arg(node_name="检查box缓存", custom_recognition_param=""))

        assert result is None

    def test_stale_cache_needs_scan(self, tmp_path, monkeypatch):
        ctx = self._ctx(tmp_path, monkeypatch, {"update_frequency": "weekly"})
        save(
            tmp_path / "box_cache.json",
            BoxCache(elements={"ice": [Card("露西亚·逆冕")]}, scanned_at="2020-01-01T00:00:00"),
        )

        result = BoxCacheFresh().analyze(ctx, _Arg(node_name="检查box缓存", custom_recognition_param=""))

        assert result is not None
        assert result.detail["reason"] == "stale"

    def test_cache_prefix_comes_from_uid_node(self, tmp_path, monkeypatch):
        """前缀只认 UID 模块写的「UID信息」节点。"""
        seen: dict[str, str | None] = {}

        def fake_path(prefix=None, **kw):
            seen["prefix"] = prefix
            return tmp_path / "box_cache.json"

        monkeypatch.setattr(box_cache, "cache_path", fake_path)
        ctx = FakeContext(uid_prefix="u_test")

        BoxCacheFresh().analyze(
            ctx, _Arg(node_name="检查box缓存", custom_recognition_param=json.dumps({}))
        )

        assert seen["prefix"] == "u_test"

    def test_prefix_on_business_node_is_ignored(self):
        """别的节点 attach 上写着 cache_prefix 也不认——那不是 UID 写的。"""
        ctx = FakeContext(
            node_data={"检查box缓存": {"attach": {"cache_prefix": "账号1"}}},
            uid_prefix="",
        )

        result = BoxCacheFresh().analyze(
            ctx, _Arg(node_name="检查box缓存", custom_recognition_param=json.dumps({}))
        )

        assert result is None
