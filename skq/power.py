"""防止电脑休眠（仿 WorkDaddy 的「电脑」页）。

用 SetThreadExecutionState 声明「系统/显示需要保持唤醒」，跑任务时不被睡眠打断。
开关状态存在设置里，托盘进程里常驻一个轻量线程按需续期。
"""

from __future__ import annotations

import ctypes
import threading
import time

from . import store

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

_lock = threading.Lock()
_thread = None
_active = False


def _apply(keep_awake: bool) -> bool:
    if not hasattr(ctypes, "windll"):
        return False
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if keep_awake else 0)
    result = ctypes.windll.kernel32.SetThreadExecutionState(flags)
    return bool(result)


def set_keep_awake(enabled: bool) -> bool:
    """开/关防休眠；状态写进设置。"""
    global _active, _thread
    with _lock:
        _active = bool(enabled)
        settings = store.load_settings()
        settings["keep_awake"] = _active
        store.save_settings(settings)
        _apply(_active)
        if _active and (_thread is None or not _thread.is_alive()):
            _thread = threading.Thread(target=_renew_loop, name="super-qoder-awake", daemon=True)
            _thread.start()
    store.log_line("keep_awake=%s" % _active)
    return _active


def status() -> dict:
    return {"keep_awake": bool(store.load_settings().get("keep_awake")), "active": _active}


def _renew_loop():
    # ES_CONTINUOUS 只需要设置一次，但客户端重启/线程切换可能失效，定时续一次
    while True:
        time.sleep(60)
        with _lock:
            if not _active:
                _apply(False)
                return
            _apply(True)
