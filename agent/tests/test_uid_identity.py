"""UID 身份派生：盐、硬件码、前缀。

前缀是"同一账号 → 同一份缓存"的唯一依据，所以这几条必须钉死：
同盐同硬件同 UID → 同前缀；换任一项 → 换前缀；前缀里不能出现裸 UID。
"""

from __future__ import annotations

import pytest
from action.basics.uid_identity import (
    IdentityError,
    derive_prefix,
    is_valid_prefix,
    load_or_create_salt,
    normalize_uid,
)

SALT = bytes.fromhex("11" * 32)


class TestSalt:
    def test_created_once_and_stable(self, tmp_path):
        path = tmp_path / "uid_salt"
        first = load_or_create_salt(path)
        second = load_or_create_salt(path)

        assert first == second
        assert len(first) == 32
        assert path.exists()

    def test_corrupted_salt_is_rebuilt(self, tmp_path):
        path = tmp_path / "uid_salt"
        path.write_text("not-hex", encoding="utf-8")

        salt = load_or_create_salt(path)

        assert len(salt) == 32
        # 重建后文件是合法 hex
        assert len(path.read_text(encoding="utf-8").strip()) == 64

    def test_truncated_salt_is_rebuilt(self, tmp_path):
        path = tmp_path / "uid_salt"
        path.write_text("ab" * 10, encoding="utf-8")

        assert len(load_or_create_salt(path)) == 32


class TestPrefix:
    def test_same_inputs_give_same_prefix(self):
        a = derive_prefix("123456789", SALT, "adb:emulator-5554")
        b = derive_prefix("123456789", SALT, "adb:emulator-5554")

        assert a == b

    def test_different_uid_gives_different_prefix(self):
        a = derive_prefix("123456789", SALT, "adb:emulator-5554")
        b = derive_prefix("987654321", SALT, "adb:emulator-5554")

        assert a != b

    def test_different_hardware_gives_different_prefix(self):
        a = derive_prefix("123456789", SALT, "adb:emulator-5554")
        b = derive_prefix("123456789", SALT, "adb:emulator-5556")

        assert a != b

    def test_different_salt_gives_different_prefix(self):
        a = derive_prefix("123456789", SALT, "adb:emulator-5554")
        b = derive_prefix("123456789", bytes.fromhex("22" * 32), "adb:emulator-5554")

        assert a != b

    def test_prefix_format(self):
        prefix = derive_prefix("123456789", SALT, "adb:x")

        assert prefix.startswith("u_")
        assert len(prefix) == 24
        assert is_valid_prefix(prefix)

    def test_prefix_does_not_contain_raw_uid(self):
        uid = "123456789"
        prefix = derive_prefix(uid, SALT, "adb:emulator-5554")

        assert uid not in prefix
        # 也不能是 uid 的简单变体（base64 片段）
        assert "MTIzNDU2Nzg5" not in prefix


class TestNormalizeUid:
    def test_accepts_plain_digits(self):
        assert normalize_uid("123456789") == "123456789"

    def test_strips_whitespace(self):
        assert normalize_uid("  123 456 789  ") == "123456789"

    @pytest.mark.parametrize("bad", ["", "   ", "12345", "1234567890123", "12345abc", "UID: 123456 等级: 70"])
    def test_rejects_invalid(self, bad):
        with pytest.raises(IdentityError):
            normalize_uid(bad)

    def test_extracts_single_digit_run_from_text(self):
        """OCR 读到带标签的文本时，提取其中唯一的数字串。"""
        assert normalize_uid("UID: 123456789") == "123456789"
        assert normalize_uid("123 456 789") == "123456789"
