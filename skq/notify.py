"""失败推送：领取失败时发 Server 酱或自定义 Webhook。"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

from . import store

TIMEOUT = 8


def config() -> dict:
    cfg = (store.load_settings().get("notify") or {})
    return {
        "enabled": bool(cfg.get("enabled")),
        "webhook": str(cfg.get("webhook") or "").strip(),
        "serverchan": str(cfg.get("serverchan") or "").strip(),
    }


def _post(url: str, payload: dict | None = None, form: dict | None = None) -> str:
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
    else:
        data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
    req.add_header("User-Agent", "super-qoder/notify")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return "HTTP %s" % resp.status


def send_failure(title: str, message: str) -> dict:
    cfg = config()
    if not cfg["enabled"]:
        return {"sent": False, "reason": "disabled"}
    results = []
    if cfg["webhook"].startswith(("http://", "https://")):
        try:
            results.append({"webhook": _post(cfg["webhook"], {
                "source": "super-qoder", "level": "error",
                "title": title, "message": message,
                "ts": int(__import__("time").time()),
            })})
        except Exception as exc:  # noqa: BLE001
            results.append({"webhook": "ERR %s" % exc})
    key = cfg["serverchan"]
    if key:
        try:
            url = "https://sctapi.ftqq.com/%s.send" % key
            results.append({"serverchan": _post(url, form={"title": title, "desp": message})})
        except Exception as exc:  # noqa: BLE001
            results.append({"serverchan": "ERR %s" % exc})
    if not results:
        return {"sent": False, "reason": "no-channel"}
    store.log_line("notify %s -> %s" % (title, results))
    return {"sent": True, "results": results}
