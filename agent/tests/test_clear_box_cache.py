"""手动清空 box 缓存。"""

from __future__ import annotations

import json

import pytest

from action.basics import ClearBoxCache as module
from action.basics.ClearBoxCache import ClearBoxCache


class TestClearBoxCache:
    def test_deletes_file(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        path.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(module, "cache_path", lambda prefix=None: path)

        result = ClearBoxCache().run(None, None)

        assert result.success is True
        assert path.exists() is False

    def test_missing_file_is_still_success(self, tmp_path, monkeypatch):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(module, "cache_path", lambda prefix=None: path)

        result = ClearBoxCache().run(None, None)

        assert result.success is True
