"""一键更新：下载最新 Release 的 zip 并解压到暂存区。

只做「下载 + 解压 + 给路径」，不替换正在运行的文件——那一步容易把托盘自己写坏，
留给用户执行 install.ps1 覆盖。
"""

from __future__ import annotations

import json
import os
import urllib.request
import zipfile
from pathlib import Path

from . import store, update

ASSET = "super-qoder.zip"


APPLY_HELPER = r"""
import os, shutil, subprocess, sys, time, traceback

tray_pid, src, dst, exe, entry = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "apply.log")

def note(msg):
    try:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass

def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False

note("start pid=%s" % tray_pid)
time.sleep(2)
for _ in range(20):
    if not alive(tray_pid):
        break
    time.sleep(0.5)
if alive(tray_pid):
    subprocess.run(["taskkill", "/PID", str(tray_pid), "/F", "/T"],
                   capture_output=True, creationflags=0x08000000)
    time.sleep(1)

copied = 0
for name in os.listdir(src):
    s = os.path.join(src, name)
    d = os.path.join(dst, name)
    try:
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)
        copied += 1
    except Exception as exc:
        note("copy fail %s: %s" % (name, exc))
note("copied %d entries" % copied)

try:
    subprocess.Popen([exe, entry, "tray"], cwd=os.path.dirname(entry),
                     creationflags=0x00000008, close_fds=True)
    note("tray restarted")
except Exception as exc:
    note("restart fail: %s" % exc)
time.sleep(1)
try:
    os.remove(os.path.abspath(__file__))
except Exception:
    pass
"""


def read_version(root: Path) -> str:
    try:
        for line in (root / "skq" / "__init__.py").read_text(encoding="utf-8").splitlines():
            if line.startswith("__version__"):
                return line.split("=", 1)[1].strip().strip('"\'')
    except OSError:
        pass
    return "0.0.0"


def _dirty(root: Path) -> bool:
    import subprocess

    try:
        res = subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                             capture_output=True, text=True, timeout=10)
        return bool(res.stdout.strip())
    except Exception:  # noqa: BLE001
        return False


def apply(staged: str) -> dict:
    """覆盖安装并重启托盘。防护：只允许升级，且程序目录必须没有未提交改动。"""
    import subprocess
    import sys as _sys
    import tempfile

    staged_root = Path(staged)
    source = staged_root / "super-qoder"
    if not source.is_dir():
        source = staged_root
    target = Path(__file__).resolve().parent.parent

    current = read_version(target)
    incoming = read_version(source)
    if not incoming or update._parse(incoming) <= update._parse(current):
        raise RuntimeError("拒绝：暂存版本 %s 不比当前 %s 新" % (incoming or "?", current))
    if _dirty(target):
        raise RuntimeError("拒绝：程序目录有未提交的改动，先提交再更新")

    pythonw = Path(_sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        pythonw = Path(_sys.executable)

    helper_dir = Path(tempfile.gettempdir())
    helper = helper_dir / ("super-qoder-apply-%d.py" % os.getpid())
    helper.write_text(APPLY_HELPER, encoding="utf-8")

    subprocess.Popen(
        [str(pythonw), str(helper), str(os.getpid()), str(source), str(target),
         str(pythonw), str(target / "super_qoder.py")],
        close_fds=True, creationflags=0x00000008,
    )
    store.log_line("update apply scheduled: %s -> %s" % (source, target))
    return {"scheduled": True, "from": str(source), "to": str(target),
            "from_version": current, "to_version": incoming,
            "log": str(helper_dir / "apply.log"),
            "hint": "托盘会退出并在几秒后自动重启"}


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
