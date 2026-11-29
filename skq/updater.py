"""一键更新：下载最新 Release 的 zip 并解压到暂存区。

只做「下载 + 解压 + 给路径」，不替换正在运行的文件——那一步容易把托盘自己写坏，
留给用户执行 install.ps1 覆盖。
"""

from __future__ import annotations

import json
import urllib.request
import zipfile
from pathlib import Path

from . import store, update

ASSET = "super-qoder.zip"


def update_dir() -> Path:
    path = store.app_dir() / "update"
    path.mkdir(parents=True, exist_ok=True)
    return path


def download(force: bool = False) -> dict:
    info = update.about()
    if info.get("error"):
        raise RuntimeError("检查版本失败：%s" % info["error"])
    if not info.get("update_available") and not force:
        return {"downloaded": False, "version": info.get("latest"),
                "reason": "already-latest", "current": info.get("version")}

    req = urllib.request.Request(update.API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "super-qoder/updater",
    })
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read(1 << 20).decode("utf-8"))

    url = None
    for asset in data.get("assets") or []:
        if asset.get("name") == ASSET:
            url = asset.get("browser_download_url")
            break
    if not url:
        raise RuntimeError("最新 Release 里没有 %s" % ASSET)

    target = update_dir() / ("super-qoder-%s.zip" % (data.get("tag_name") or "latest"))
    with urllib.request.urlopen(url, timeout=60) as resp, open(target, "wb") as fh:
        fh.write(resp.read())

    staged = update_dir() / "staged"
    if staged.exists():
        import shutil

        shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target) as zf:
        zf.extractall(staged)

    store.log_line("update downloaded %s -> %s" % (data.get("tag_name"), target))
    return {
        "downloaded": True,
        "version": data.get("tag_name"),
        "zip": str(target),
        "staged": str(staged),
        "size": target.stat().st_size,
        "hint": "退出托盘（右键 → 退出），把 staged 里的 super-qoder 覆盖到程序目录，再运行 install.ps1",
    }
