"""版本与更新检查（仿 WorkDaddy 的「关于」页）。"""

from __future__ import annotations

import json
import urllib.request

from . import __version__

REPO = "Serennity007/super-qoder"
API = "https://api.github.com/repos/%s/releases/latest" % REPO


def _parse(tag: str) -> tuple:
    parts = (tag or "").lstrip("vV").split(".")
    out = []
    for part in parts[:3]:
        try:
            out.append(int("".join(ch for ch in part if ch.isdigit()) or 0))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out)


def about() -> dict:
    info = {
        "version": __version__,
        "repo": REPO,
        "url": "https://github.com/%s" % REPO,
    }
    try:
        req = urllib.request.Request(API, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "super-qoder/%s" % __version__,
        })
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read(1 << 20).decode("utf-8"))
        latest = str(data.get("tag_name") or "")
        info["latest"] = latest
        info["release_url"] = data.get("html_url")
        info["update_available"] = _parse(latest) > _parse(__version__)
    except Exception as exc:  # noqa: BLE001 - 离线也要能用
        info["error"] = "%s: %s" % (type(exc).__name__, exc)
        info["update_available"] = False
    return info
