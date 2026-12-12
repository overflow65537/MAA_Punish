"""UID 身份派生：盐、硬件码、缓存前缀。

三件事，纯函数为主，方便单测：

1. **盐**：随机生成一次后固定落盘（``uid_salt``），保证同一台机器上同一 UID
   每次派生出同一个缓存前缀。
2. **硬件码**：设备标识。ADB 取 ``adb_serial``（重启稳定），Win32 取注册表
   ``MachineGuid``，其余取 ``controller.uuid``。只参与哈希，不落盘、不打印。
3. **前缀**：``u_`` + base64url(sha256(版本串|盐|硬件码|UID)) 截断 22 字符。
   不可逆、不含裸 UID，满足现有 ``normalize_cache_prefix`` 的字符集约束。

为什么硬件码要参与：只对 UID 加盐的话，同一 UID 在不同设备上会生成相同前缀，
跨设备同步缓存时可能串号；盐和硬件码一起进哈希后，不同设备的同一账号各用各的缓存。
"""

from __future__ import annotations

import base64
import hashlib
import os
import platform
import re
import secrets
import tempfile
from pathlib import Path

# 前缀版本：换算法时显式升版本，旧缓存自然失效重扫（不自动迁移）。
PREFIX_VERSION = b"MAA_Punish.uid.v1"

# 前缀格式：u_ + 22 个 base64url 字符（132 bit 熵，够区分多账号）。
PREFIX_PREFIX = "u_"
PREFIX_BODY_LEN = 22

# 盐文件内容：32 字节随机数的十六进制表示（64 个 hex 字符）。
SALT_HEX_LEN = 64
SALT_BYTES = 32

# UID 形态：游戏内 UID 是 6~12 位纯数字。
UID_MIN_LEN = 6
UID_MAX_LEN = 12

_DIGITS = re.compile(r"^\d+$")
# 数字串候选：一段连续数字（UID 是 6~12 位，但候选先按任意长度抓，再校验长度）
_DIGIT_RUN = re.compile(r"\d+")

# 数据目录：统一放仓库根目录下的 .maa_punish/（与现有 box_cache.json 同级区域）。
# 发行形态是解压即用的压缩包，不是写固定安装目录的安装包，所以统一跟着程序目录走。
# 想换位置可以设 MAA_PUNISH_DATA_DIR。
DATA_DIR_ENV = "MAA_PUNISH_DATA_DIR"
DATA_DIR_NAME = ".maa_punish"
SALT_FILE_NAME = "uid_salt"


class IdentityError(RuntimeError):
    """盐不可用、硬件码取不到等"身份基础设施缺失"的情况。"""


# -- 数据目录与盐 -------------------------------------------------------


def data_dir() -> Path:
    """数据目录：仓库根目录下的 ``.maa_punish``（可用环境变量改）。

    仓库根目录 = 本文件上溯三层（``agent/action/basics/uid_identity.py`` → 仓库根）。
    压缩包解压即用，程序目录跟着用户走，所以默认落在程序旁边而不是用户主目录。
    """
    env = os.environ.get(DATA_DIR_ENV, "").strip()
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[3] / DATA_DIR_NAME


def salt_path() -> Path:
    return data_dir() / SALT_FILE_NAME


def _valid_salt(text: str) -> bool:
    return len(text) == SALT_HEX_LEN and all(c in "0123456789abcdef" for c in text)


def load_or_create_salt(path: Path | None = None) -> bytes:
    """读盐；不存在或损坏则重建。返回盐字节。

    损坏时重建会让旧前缀失效（首次重扫一次），这是可接受的——宁可重扫一次，
    也不能因为盐文件写坏就识别不出账号。
    """
    target = path or salt_path()
    try:
        raw = target.read_text(encoding="utf-8").strip().lower()
        if _valid_salt(raw):
            return bytes.fromhex(raw)
    except FileNotFoundError:
        pass
    except OSError:
        pass

    salt = secrets.token_bytes(SALT_BYTES)
    _write_salt(target, salt)
    return salt


def _write_salt(path: Path, salt: bytes) -> None:
    """写盐：同目录临时文件 + os.replace，避免半截文件被当成有效盐。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = salt.hex()
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".uid_salt.")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass  # Windows 忽略权限位
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise IdentityError(f"无法写入盐文件 {path}: {exc}") from exc


# -- 硬件码 -------------------------------------------------------------


def hardware_id(controller: object | None) -> str:
    """按控制器类型取稳定的设备标识。

    - ``adb``：用 ``controller.info["adb_serial"]``（MAA 配置里的设备地址，
      跨重启稳定）。MaaFramework 的 ADB UUID 默认取 Android ID，读取失败会退回
      随机 UUID，会导致前缀漂移，所以不作为首选。
    - ``win32``：用注册表 ``MachineGuid``；``controller.uuid`` 在 Win32 下是
      HWND，重启就变，不能用。读不到注册表时退回 ``platform.node()``。
    - 其它：用 ``controller.uuid``。
    """
    if controller is None:
        raise IdentityError("没有控制器，无法取硬件码")

    kind = _controller_kind(controller)

    if kind == "adb":
        serial = _info_value(controller, "adb_serial")
        if serial:
            return f"adb:{serial}"
        fallback = _controller_uuid(controller)
        if fallback:
            return f"adb:{fallback}"
        raise IdentityError("ADB 控制器没有 adb_serial 也拿不到 uuid")

    if kind == "win32":
        guid = _windows_machine_guid()
        if guid:
            return f"win32:{guid}"
        node = platform.node()
        if node:
            return f"win32:{node}"
        raise IdentityError("Win32 取不到 MachineGuid 也没有 hostname")

    uuid = _controller_uuid(controller)
    if uuid:
        return f"{kind or 'other'}:{uuid}"
    raise IdentityError("控制器没有可用的 uuid")


def _controller_kind(controller: object) -> str:
    info = getattr(controller, "info", None)
    if isinstance(info, dict):
        kind = info.get("type")
        if isinstance(kind, str) and kind:
            return kind.lower()
    return ""


def _info_value(controller: object, key: str) -> str:
    info = getattr(controller, "info", None)
    if not isinstance(info, dict):
        return ""
    value = info.get(key)
    return value.strip() if isinstance(value, str) else ""


def _controller_uuid(controller: object) -> str:
    uuid = getattr(controller, "uuid", None)
    return uuid.strip() if isinstance(uuid, str) else ""


def _windows_machine_guid() -> str:
    """读 Windows 的 MachineGuid（非 Windows 返回空串）。"""
    if platform.system() != "Windows":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as key:
            value, _ = winreg.QueryValueEx(key, "MachineGuid")
            return value.strip() if isinstance(value, str) else ""
    except OSError:
        return ""


# -- 前缀派生 ------------------------------------------------------------


def derive_prefix(uid: str, salt: bytes, hardware: str) -> str:
    """由 UID + 盐 + 硬件码派生缓存前缀（``u_`` + 22 字符 base64url）。"""
    material = (
        PREFIX_VERSION
        + b"\0"
        + salt
        + b"\0"
        + hardware.encode("utf-8")
        + b"\0"
        + uid.encode("utf-8")
    )
    digest = hashlib.sha256(material).digest()
    body = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:PREFIX_BODY_LEN]
    return PREFIX_PREFIX + body


def normalize_uid(raw: str) -> str:
    """校验并归一 UID。

    规则（见 issue §3.1 步骤 4）：ROI 内去掉空白后，必须**恰好一个** 6~12 位纯数字串。

    - 0 个候选（没读到数字）→ 失败；
    - 多个候选（比如 OCR 读到"UID: 123456 等级: 70"）→ 失败，不能猜；
    - 唯一的候选长度不在 6~12 → 失败；
    - 其余非数字字符（如"UID:"标签）不算候选，忽略即可。

    宁可失败也不要用错账号——串号比不识别更糟。
    """
    text = "".join(str(raw or "").split())
    if not text:
        raise IdentityError("UID 为空")

    candidates = _DIGIT_RUN.findall(text)
    if not candidates:
        raise IdentityError(f"UID 里没有数字: {text!r}")
    if len(candidates) > 1:
        raise IdentityError(
            f"UID 里有多个数字串（{candidates}），不确定哪个是 UID: {text!r}"
        )

    value = candidates[0]
    if not UID_MIN_LEN <= len(value) <= UID_MAX_LEN:
        raise IdentityError(f"UID 长度 {len(value)} 不在 {UID_MIN_LEN}~{UID_MAX_LEN} 之间")
    return value


def is_valid_prefix(prefix: str) -> bool:
    """前缀是否形如 ``u_`` + 22 个 base64url 字符。"""
    if not isinstance(prefix, str) or not prefix.startswith(PREFIX_PREFIX):
        return False
    body = prefix[len(PREFIX_PREFIX) :]
    if len(body) != PREFIX_BODY_LEN:
        return False
    return all(c.isalnum() or c in "-_" for c in body)
