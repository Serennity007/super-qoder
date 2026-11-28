"""常驻守护：定期确认 Qoder 各窗口里还有 super-qoder 条目，丢了就补注入。

为什么需要它：注入是往渲染进程的 DOM 里塞节点，窗口刷新、路由重载、多开新窗口
都不会自动带上；托盘常驻时每 20 秒扫一遍，发现缺就补，用户不用管。

只处理「已经带调试端口在跑」的客户端，不会为了注入去重启应用。
"""

from __future__ import annotations

import threading
import time

from . import cdp, inject, store

_last: dict = {}
_thread = None
_lock = threading.Lock()


def sweep() -> dict:
    """检查并补注入一轮，返回每个目标的概况。"""
    try:
        panel_port, token = inject._panel_endpoint()
    except Exception as exc:  # noqa: BLE001 - 面板没起来就跳过这一轮
        return {"error": str(exc)}

    url = "http://127.0.0.1:%d/?t=%s&embed=1" % (panel_port, token)
    script = inject.current_script(url)
    summary = {}

    for site, meta in inject.SITES.items():
        try:
            port = inject.detect_port(site)
        except Exception:  # noqa: BLE001
            port = None
        if not port:
            summary[site] = {"alive": False}
            continue

        pages = inject._matching_pages(port, meta.get("scheme", ""))
        fixed = 0
        failed = 0
        for page in pages:
            try:
                session = cdp.CDP(page["webSocketDebuggerUrl"], timeout=10)
            except Exception:  # noqa: BLE001
                failed += 1
                continue
            try:
                if not session.eval("(document.getElementById('super-qoder-nav')||{}).dataset?.sqVer === '2'"):
                    session.eval(script)
                    fixed += 1
            except Exception:  # noqa: BLE001
                failed += 1
            finally:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    pass
        summary[site] = {"alive": True, "pages": len(pages), "fixed": fixed, "failed": failed}

    with _lock:
        _last.clear()
        _last.update(summary)
    if any(info.get("fixed") for info in summary.values() if isinstance(info, dict)):
        store.log_line("watch re-injected: %s" % summary)
    return summary


def status() -> dict:
    with _lock:
        return dict(_last)


def start(interval: float = 20.0):
    """启动守护线程（幂等）。"""
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return _thread
    _thread = threading.Thread(target=_loop, args=(interval,),
                               name="super-qoder-watch", daemon=True)
    _thread.start()
    return _thread


def _loop(interval: float):
    time.sleep(3.0)  # 让托盘先把面板起好
    while True:
        try:
            sweep()
        except Exception as exc:  # noqa: BLE001 - 守护线程不能死
            store.log_line("watch error: %s" % exc)
        time.sleep(interval)
