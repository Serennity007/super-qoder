"""本地存储：设置、领取历史、日志、面板会话。"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

APP_NAME = "super-qoder"

DEFAULT_SETTINGS = {
    "auto_claim": True,
    "sites": ["cn", "global"],
    "claim_times": ["10:05", "10:35", "13:05", "17:05", "21:05", "23:55"],
    "phrases": [],
    "keep_awake": False,
    "theme": "default",
    "wallpaper": "none",
    "notify": {"enabled": False, "webhook": "", "serverchan": ""},
    "enhance": {"phrases": True, "stash": True, "auto_approve": False, "auto_continue": False},
}


def app_dir() -> Path:
    """数据目录：SUPER_QODER_HOME > %LOCALAPPDATA%\\super-qoder > 脚本旁的 .data。

    写不进去时退回到脚本目录，保证在受限环境里也能跑。
    """
    override = os.environ.get("SUPER_QODER_HOME")
    if override:
        path = Path(override).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path

    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    for candidate in (Path(base) / APP_NAME, Path(__file__).resolve().parent.parent / ".data"):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    raise RuntimeError("找不到可写的数据目录，请设置 SUPER_QODER_HOME")


def _path(name: str) -> Path:
    return app_dir() / name


def _read_json(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------- 设置

def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    stored = _read_json(_path("state.json"), {})
    if isinstance(stored, dict):
        settings.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    return settings


def save_settings(settings: dict) -> dict:
    merged = dict(DEFAULT_SETTINGS)
    merged.update({k: v for k, v in settings.items() if k in DEFAULT_SETTINGS})
    _write_json(_path("state.json"), merged)
    return merged


# --------------------------------------------------------------- 领取历史

MAX_HISTORY = 300


def load_history() -> list:
    rows = _read_json(_path("history.json"), [])
    return rows if isinstance(rows, list) else []


def append_history(entry: dict) -> dict:
    entry = dict(entry)
    entry.setdefault("ts", time.time())
    rows = load_history()
    rows.append(entry)
    _write_json(_path("history.json"), rows[-MAX_HISTORY:])
    return entry


def last_claim(site: str) -> dict | None:
    for row in reversed(load_history()):
        if row.get("site") == site and row.get("ok"):
            return row
    return None


def today_claimed(site: str) -> dict | None:
    """今天（本地日）是否已成功领到过。"""
    start = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    for row in reversed(load_history()):
        if row.get("site") != site or not row.get("ok") or (row.get("credits") or 0) <= 0:
            continue
        if (row.get("ts") or 0) >= start:
            return row
    return None


# ------------------------------------------------------------------- 日志

MAX_LOG_BYTES = 512 * 1024


def log_line(line: str) -> None:
    path = _path("claim.log")
    try:
        if path.is_file() and path.stat().st_size > MAX_LOG_BYTES:
            path.write_text("", encoding="utf-8")
        with path.open("a", encoding="utf-8") as handle:
            handle.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except OSError:
        pass


def tail_log(limit: int = 40) -> list:
    try:
        lines = _path("claim.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-limit:]


# ------------------------------------------------------------- 面板会话

def save_panel(port: int, token: str) -> None:
    _write_json(_path("panel.json"), {"port": port, "token": token, "pid": os.getpid()})


def load_panel() -> dict | None:
    data = _read_json(_path("panel.json"), {})
    return data if isinstance(data, dict) and data.get("port") else None
