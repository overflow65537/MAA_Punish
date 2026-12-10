"""手动清空 box 缓存（多账号只删本账号那一份）。"""

from __future__ import annotations

from test_support.fakes import FakeContext

from action.basics import ClearBoxCache as module
from action.basics.ClearBoxCache import ClearBoxCache


def _run(context: FakeContext | None = None):
    return ClearBoxCache().run(context or FakeContext(), None)


class TestClearBoxCache:
    def test_deletes_file(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        path.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(module, "cache_path", lambda prefix=None, **kw: path)

        result = _run()

        assert result.success is True
        assert path.exists() is False

    def test_missing_file_is_still_success(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(module, "cache_path", lambda prefix=None, **kw: path)

        assert _run().success is True

    def test_deletes_the_prefixed_cache_of_current_account(self, tmp_path, monkeypatch):
        """多账号：删的是 `main_box_cache.json`，不是默认的那份。"""
        deleted = tmp_path / "main_box_cache.json"
        default = tmp_path / "box_cache.json"
        for path in (deleted, default):
            path.write_text("{}", encoding="utf-8")
        seen: list[str | None] = []

        def _path(prefix=None):
            seen.append(prefix)
            return deleted if prefix else default

        monkeypatch.setattr(module, "cache_path", _path)
        context = FakeContext(
            node_data={"检查box缓存": {"attach": {"cache_prefix": "main"}}}
        )

        assert _run(context).success is True
        assert seen == ["main"]
        assert deleted.exists() is False
        assert default.exists() is True  # 别的账号不动

    def test_prefix_falls_back_to_scan_node(self, tmp_path, monkeypatch):
        """前缀优先从「检查UID」读；没有就按消费节点顺序兜底。"""
        seen: list[str | None] = []
        path = tmp_path / "x_box_cache.json"
        monkeypatch.setattr(
            module,
            "cache_path",
            lambda prefix=None, **kw: (seen.append(prefix), path)[1],
        )
        context = FakeContext(
            node_data={"扫描角色": {"attach": {"cache_prefix": "x"}}},
            uid_prefix="",
        )

        assert _run(context).success is True
        assert seen == ["x"]

    def test_no_prefix_fails_instead_of_touching_default_file(self, tmp_path, monkeypatch):
        """取不到前缀就失败——不知道当前账号时不能删公共缓存。"""
        seen: list[str | None] = []
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(
            module,
            "cache_path",
            lambda prefix=None, **kw: (seen.append(prefix), path)[1],
        )

        assert _run(FakeContext(uid_prefix="")).success is False
        assert seen == []  # 根本没走到 cache_path
