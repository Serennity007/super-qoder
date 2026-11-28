"""会话读取与导出（只读）。

Qoder 的会话在 `%APPDATA%\\com.<app>.stable\\main.sqlite`：
  chat_sessions           每个会话一行
  chat_session_messages   会话里的消息（payload_json 存正文）

跨账号迁移要往库里写，先把这个模块限制在只读：列出、看详情、导出成 JSON。
写回（导入）等确认账号归属字段后再做，避免把别人的会话写串。
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from . import auth, store

MAX_ROWS = 500


def db_path(site: str = "cn") -> Path | None:
    for root in auth.find_app_dirs(site):
        candidate = root / "main.sqlite"
        if candidate.is_file():
            return candidate
    return None


def _connect(path: Path):
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True, timeout=5)


def _title(row: dict) -> str:
    for key in ("title", "name", "summary", "display_name"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:80]
    return ""


def list_sessions(site: str = "cn", limit: int = 30) -> list:
    path = db_path(site)
    if not path:
        raise RuntimeError("找不到 main.sqlite")
    con = _connect(path)
    try:
        cur = con.cursor()
        cur.row_factory = sqlite3.Row
        rows = cur.execute(
            "select s.*, (select count(*) from chat_session_messages m where m.session_id = s.session_id) as msg_count "
            "from chat_sessions s order by rowid desc limit ?", (min(limit, MAX_ROWS),)
        ).fetchall()
    finally:
        con.close()

    out = []
    for row in rows:
        data = dict(row)
        out.append({
            "id": data.get("session_id"),
            "title": _title(data) or (data.get("session_id") or "")[:8],
            "messages": data.get("msg_count") or 0,
            "updated_at": data.get("updated_at") or data.get("created_at"),
            "keys": [k for k in data.keys() if k not in ("msg_count",)][:0],
        })
    return out


def export_session(session_id: str, site: str = "cn") -> dict:
    path = db_path(site)
    if not path:
        raise RuntimeError("找不到 main.sqlite")
    con = _connect(path)
    try:
        cur = con.cursor()
        cur.row_factory = sqlite3.Row
        session = cur.execute("select * from chat_sessions where session_id = ?", (session_id,)).fetchone()
        if not session:
            raise RuntimeError("没有这个会话：%s" % session_id)
        messages = cur.execute(
            "select * from chat_session_messages where session_id = ? order by sequence",
            (session_id,),
        ).fetchall()
    finally:
        con.close()

    return {
        "format": "super-qoder-session",
        "version": 1,
        "exported_at": time.time(),
        "site": site,
        "session": dict(session),
        "messages": [dict(m) for m in messages],
    }


def export_to_file(session_id: str, path: str | Path, site: str = "cn") -> dict:
    payload = export_session(session_id, site)
    target = Path(path)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    store.log_line("session export %s -> %s (%d messages)"
                   % (session_id, target.name, len(payload["messages"])))
    return {"path": str(target), "messages": len(payload["messages"]),
            "session": session_id}
