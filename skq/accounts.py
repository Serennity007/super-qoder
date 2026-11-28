"""多账号快照：把客户端登录态整份备份，随时点切即用（仿 WorkDaddy）。

Qoder 同一时刻只保存一个账号的登录态，所以做法是「快照 + 换文件 + 重启客户端」：
- bind   ：把当前登录态复制一份存到 accounts/<名字>.json
- use    ：关掉客户端 → 把快照写回 → 重新拉起
- export ：把全部快照用密码加密成一个文件，方便换电脑
- import ：解密后恢复快照

快照里的 auth.v1.dat 仍是 DPAPI 加密的原始字节，换台电脑导入后需要重新登录
（DPAPI 密钥跟 Windows 用户绑定），导出文件另有 AES-256-GCM 加密。
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

from . import auth, inject, store

FILES = ("auth.v1.dat", "Local State", "auth.machine-id")
EXPORT_FORMAT = "super-qoder-accounts"


def _dir() -> Path:
    path = store.app_dir() / "accounts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff.-]+", "-", str(name)).strip("-")
    if not cleaned:
        raise ValueError("账号名不能为空")
    return cleaned[:48]


def _snapshot_path(name: str) -> Path:
    return _dir() / ("%s.json" % _slug(name))


def current_dir(site: str) -> Path | None:
    for root in auth.find_app_dirs(site):
        if (root / "auth.v1.dat").is_file():
            return root
    return None


def bind(name: str, site: str = "cn") -> dict:
    """把客户端当前登录态存成一个快照。"""
    root = current_dir(site)
    if not root:
        raise RuntimeError("%s 没有可备份的登录态" % auth.SITES[site]["label"])
    files = {}
    for filename in FILES:
        path = root / filename
        if path.is_file():
            files[filename] = base64.b64encode(path.read_bytes()).decode("ascii")
    if "auth.v1.dat" not in files:
        raise RuntimeError("登录态文件缺失，先登录一次客户端")

    snapshot = {
        "name": name,
        "fingerprint": token_fingerprint(site),
        "site": site,
        "label": auth.SITES[site]["label"],
        "created": time.time(),
        "source": str(root),
        "files": files,
    }
    path = _snapshot_path(name)
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    store.log_line("account bind %s -> %s (%s)" % (name, path.name, site))
    return {"name": name, "site": site, "path": str(path), "created": snapshot["created"]}


def token_fingerprint(site: str) -> str:
    """当前登录态的指纹（只看 auth.v1.dat 的哈希，不解读内容）。"""
    root = current_dir(site)
    if not root:
        return ""
    try:
        raw = (root / "auth.v1.dat").read_bytes()
    except OSError:
        return ""
    import hashlib

    return hashlib.sha256(raw).hexdigest()[:16]


def watch_auto_bind(site: str = "cn", notify=None, interval: float = 15.0) -> None:
    """盯着登录态变化：检测到新 token 就自动存一份快照（免手动 bind）。

    WorkDaddy 的「无感登录新账号」就是这一步：用户在客户端登录新账号，
    这里捕获变化并加入账号列表。
    """
    import threading
    import time

    last = token_fingerprint(site)
    while True:
        time.sleep(interval)
        current = token_fingerprint(site)
        if not current or current == last:
            continue
        # 已经存过同一份登录态就别重复存
        known = {row.get("fingerprint") for row in list_accounts()}
        if current in known:
            last = current
            continue
        name = "auto-%s" % time.strftime("%m%d-%H%M")
        try:
            bind(name, site)
        except Exception as exc:  # noqa: BLE001
            if notify:
                notify("自动快照失败：%s" % exc)
            last = current
            continue
        if notify:
            notify("检测到新登录，已存为 %s" % name)
        store.log_line("auto-bind %s site=%s" % (name, site))
        last = current


def list_accounts() -> list:
    rows = []
    for path in sorted(_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or "files" not in data:
            continue
        rows.append({
            "name": data.get("name") or path.stem,
            "site": data.get("site") or "cn",
            "label": data.get("label") or "",
            "created": data.get("created"),
            "source": data.get("source"),
            "size": path.stat().st_size,
        })
    return rows


def unbind(name: str) -> bool:
    path = _snapshot_path(name)
    if not path.is_file():
        return False
    path.unlink()
    store.log_line("account unbind %s" % name)
    return True


def use(name: str, relaunch: bool = True) -> dict:
    """切到这个快照：关客户端 → 写回登录态 → 重新拉起。"""
    path = _snapshot_path(name)
    if not path.is_file():
        raise RuntimeError("没有这个账号快照：%s" % name)
    data = json.loads(path.read_text(encoding="utf-8"))
    site = data.get("site") or "cn"
    target = current_dir(site) or (auth.find_app_dirs(site) or [None])[0]
    if not target:
        raise RuntimeError("找不到 %s 的数据目录" % auth.SITES[site]["label"])

    closed = inject.close_site(site)
    if not closed:
        raise RuntimeError("客户端没关掉，先手动退出再切换")

    written = []
    for filename, blob in (data.get("files") or {}).items():
        if filename not in FILES:
            continue
        (target / filename).write_bytes(base64.b64decode(blob))
        written.append(filename)

    started = None
    if relaunch:
        try:
            started = inject.launch(site)
        except Exception as exc:  # noqa: BLE001 - 切换本身已成功，启动失败只提示
            store.log_line("account use relaunch failed: %s" % exc)

    store.log_line("account use %s site=%s files=%s" % (name, site, written))
    return {
        "name": name,
        "site": site,
        "written": written,
        "relaunched": bool(started),
        "port": started,
    }


# ------------------------------------------------------------------ 导入导出

def _derive(password: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=200_000).derive(password.encode("utf-8"))


def export_file(path: str | Path, password: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not password:
        raise ValueError("导出密码不能为空")
    payload = {
        "version": 1,
        "created": time.time(),
        "accounts": {
            row["name"]: json.loads(_snapshot_path(row["name"]).read_text(encoding="utf-8"))
            for row in list_accounts()
        },
    }
    if not payload["accounts"]:
        raise RuntimeError("还没有任何账号快照")

    salt, nonce = os.urandom(16), os.urandom(12)
    cipher = AESGCM(_derive(password, salt)).encrypt(
        nonce, json.dumps(payload, ensure_ascii=False).encode("utf-8"), None)
    bundle = {
        "format": EXPORT_FORMAT,
        "version": 1,
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "data": base64.b64encode(cipher).decode(),
    }
    Path(path).write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    store.log_line("account export %d accounts -> %s" % (len(payload["accounts"]), path))
    return {"path": str(path), "count": len(payload["accounts"])}


def import_file(path: str | Path, password: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    bundle = json.loads(Path(path).read_text(encoding="utf-8"))
    if bundle.get("format") != EXPORT_FORMAT:
        raise RuntimeError("不是 super-qoder 的账号导出文件")
    try:
        plain = AESGCM(_derive(password, base64.b64decode(bundle["salt"]))).decrypt(
            base64.b64decode(bundle["nonce"]), base64.b64decode(bundle["data"]), None)
    except Exception:  # noqa: BLE001
        raise RuntimeError("密码不对，或文件已损坏") from None

    payload = json.loads(plain.decode("utf-8"))
    saved = []
    for name, snapshot in (payload.get("accounts") or {}).items():
        if not isinstance(snapshot, dict) or "files" not in snapshot:
            continue
        _snapshot_path(name).write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        saved.append(name)
    store.log_line("account import %d accounts from %s" % (len(saved), path))
    return {"names": saved, "count": len(saved)}
