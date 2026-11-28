"""Qoder 本机登录态读取。

两个客户端各自保存一份 auth.v1.dat：
  v10 + 12 字节 nonce + AES-256-GCM(密文+tag)
密钥 = DPAPI(Local State -> os_crypt.encrypted_key 去掉前缀 "DPAPI")

本模块只读，不写回、不打印 token。
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import time
from pathlib import Path

# 站点 -> (APPDATA 目录 glob, 默认 API 根)
SITES = {
    "cn": {
        "label": "Qoder CN",
        "app_glob": "com.qodercn.app*",
        "api_base": "https://openapi.qoder.com.cn",
    },
    "global": {
        "label": "Qoder",
        "app_glob": "com.qoder.app*",
        "api_base": "https://openapi.qoder.sh",
    },
}

AUTH_FILE = "auth.v1.dat"
STATE_FILE = "Local State"
MACHINE_ID_FILE = "auth.machine-id"


class AuthError(Exception):
    """登录态不可用；message 可直接展示给用户。"""


# --------------------------------------------------------------------- DPAPI

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_unprotect(data: bytes) -> bytes:
    src = _Blob(len(data), ctypes.create_string_buffer(data, len(data)))
    dst = _Blob()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(src), None, None, None, None, 0x01, ctypes.byref(dst)
    )
    if not ok:
        raise AuthError("DPAPI 解密失败，请用同一个 Windows 账户运行")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


# ------------------------------------------------------------------ AES-GCM

def _aes_gcm_decrypt(key: bytes, nonce: bytes, blob: bytes) -> bytes:
    """先试 cryptography，没有就走系统 CNG。"""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        return _cng_decrypt(key, nonce, blob)
    try:
        return AESGCM(key).decrypt(nonce, blob, None)
    except Exception as exc:  # noqa: BLE001 - 统一转成可读错误
        raise AuthError("凭据解密失败（%s）" % type(exc).__name__) from None


def _cng_decrypt(key: bytes, nonce: bytes, blob: bytes) -> bytes:
    """不依赖第三方包时，用 Windows 自带的 bcrypt 解 AES-GCM。"""
    bcrypt = ctypes.WinDLL("bcrypt.dll")
    ct, tag = blob[:-16], blob[-16:]

    class AeadInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.ULONG), ("dwInfoVersion", wt.ULONG),
            ("pbNonce", ctypes.POINTER(ctypes.c_ubyte)), ("cbNonce", wt.ULONG),
            ("pbAuthData", ctypes.POINTER(ctypes.c_ubyte)), ("cbAuthData", wt.ULONG),
            ("pbTag", ctypes.POINTER(ctypes.c_ubyte)), ("cbTag", wt.ULONG),
            ("pbMacContext", ctypes.POINTER(ctypes.c_ubyte)), ("cbMacContext", wt.ULONG),
            ("cbAAD", wt.ULONG), ("cbData", ctypes.c_ulonglong), ("dwFlags", wt.ULONG),
        ]

    h_alg, h_key = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(h_alg), "AES", None, 0):
            raise AuthError("系统 AES 组件不可用")
        mode = "ChainingModeGCM"
        bcrypt.BCryptSetProperty(h_alg, "ChainingMode", mode, (len(mode) + 1) * 2, 0)
        bcrypt.BCryptGenerateSymmetricKey(
            h_alg, ctypes.byref(h_key), None, 0,
            ctypes.create_string_buffer(key, len(key)), len(key), 0,
        )
        nbuf = (ctypes.c_ubyte * len(nonce)).from_buffer_copy(nonce)
        tbuf = (ctypes.c_ubyte * len(tag)).from_buffer_copy(tag)
        info = AeadInfo()
        info.cbSize, info.dwInfoVersion = ctypes.sizeof(AeadInfo), 1
        info.pbNonce, info.cbNonce = ctypes.cast(nbuf, ctypes.POINTER(ctypes.c_ubyte)), len(nonce)
        info.pbTag, info.cbTag = ctypes.cast(tbuf, ctypes.POINTER(ctypes.c_ubyte)), len(tag)
        out = ctypes.create_string_buffer(len(ct))
        done = ctypes.c_ulong()
        rc = bcrypt.BCryptDecrypt(
            h_key, ctypes.create_string_buffer(ct, len(ct)), len(ct),
            ctypes.byref(info), None, 0, out, len(ct), ctypes.byref(done), 0,
        )
        if rc:
            raise AuthError("凭据解密失败（CNG 0x%08x）" % (rc & 0xFFFFFFFF))
        return out.raw[: done.value]
    finally:
        if h_key:
            bcrypt.BCryptDestroyKey(h_key)
        if h_alg:
            bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)


# ------------------------------------------------------------------- 读取

def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def find_app_dirs(site: str) -> list[Path]:
    """按最近修改排序，返回该站点所有候选数据目录。"""
    override = os.environ.get("SUPER_QODER_%s_DIR" % site.upper())
    if override:
        return [Path(override).expanduser()]
    pattern = str(_appdata() / SITES[site]["app_glob"])
    try:
        dirs = [Path(p) for p in glob.glob(pattern)]
    except OSError:
        return []
    return sorted(dirs, key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)


def _state_key(root: Path) -> bytes:
    state_path = root / STATE_FILE
    auth_path = root / AUTH_FILE
    if not auth_path.is_file():
        raise AuthError("尚未登录（找不到 auth.v1.dat）")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AuthError("Local State 读取失败，请重新登录客户端") from None
    crypt = state.get("os_crypt") if isinstance(state, dict) else None
    blob = base64.b64decode((crypt or {}).get("encrypted_key") or "")
    if blob[:5] != b"DPAPI":
        raise AuthError("Local State 结构无法识别（客户端版本可能已变）")
    return _dpapi_unprotect(blob[5:])


def _read_session(root: Path) -> dict:
    raw = (root / AUTH_FILE).read_bytes()
    if raw[:3] != b"v10":
        raise AuthError("凭据格式无法识别（客户端版本可能已变）")
    if len(raw) < 3 + 12 + 16:
        raise AuthError("凭据文件不完整，客户端可能正在写入，稍后重试")
    plain = _aes_gcm_decrypt(_state_key(root), raw[3:15], raw[15:])
    try:
        session = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AuthError("凭据内容不是合法 JSON") from None
    token = session.get("token") if isinstance(session, dict) else None
    if not isinstance(token, str) or not token.strip():
        raise AuthError("凭据中没有 token，请重新登录客户端")
    return session


def _machine_id(root: Path) -> str:
    for extra in [root] + find_app_dirs("cn") + find_app_dirs("global"):
        try:
            value = (extra / MACHINE_ID_FILE).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return ""


def _decode_jwt(token: str) -> dict:
    """只取载荷用于展示，不校验签名，不外传。"""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - 展示用，失败就留空
        return {}


def load_session(site: str) -> dict:
    """返回 {site, token, expires_at, user, uid, dir, machine_id}。"""
    dirs = find_app_dirs(site)
    if not dirs:
        raise AuthError("没找到 %s 数据目录，请先安装并登录客户端" % SITES[site]["label"])

    errors = []
    for root in dirs:
        try:
            session = _read_session(root)
        except AuthError as exc:
            errors.append("%s: %s" % (root.name, exc))
            continue
        except OSError as exc:
            errors.append("%s: %s" % (root.name, type(exc).__name__))
            continue

        token = session["token"]
        claims = _decode_jwt(token)
        return {
            "site": site,
            "label": SITES[site]["label"],
            "token": token,
            "expires_at": session.get("expiresAt") or claims.get("exp"),
            "uid": str(claims.get("uid") or claims.get("sub") or claims.get("userId") or ""),
            "user": claims.get("email") or claims.get("name") or claims.get("nickname") or "",
            "dir": str(root),
            "machine_id": _machine_id(root),
        }
    raise AuthError("%s 登录态不可用（%s）" % (SITES[site]["label"], "；".join(errors)))


def token_expired(session: dict) -> bool:
    exp = session.get("expires_at")
    if isinstance(exp, str) and exp.strip():
        try:
            exp = time.mktime(time.strptime(exp[:19], "%Y-%m-%dT%H:%M:%S"))
        except (ValueError, TypeError):
            return False
    if not isinstance(exp, (int, float)):
        return False
    # JWT 的 exp 是秒；ISO 字符串已转成时间戳
    return exp > 0 and exp < time.time()
