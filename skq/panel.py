"""本地面板：127.0.0.1 上的小型 HTTP 服务 + 静态页面。

只监听回环地址；所有 /api 请求都要带启动时生成的随机 token，
避免本机其它网页顺手触发领取。
"""

from __future__ import annotations

import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import service, store

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
HOST = "127.0.0.1"
PORT_RANGE = range(47821, 47841)

# 用「应用模式」开一个没有地址栏的小窗口，比浏览器标签页更像独立面板
BROWSERS = (
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
)


class Handler(BaseHTTPRequestHandler):
    server_version = "super-qoder"
    token = ""

    # ---------------------------------------------------------- 基础

    def log_message(self, fmt, *args):  # 静默：面板不需要访问日志
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, code: int = 200):
        self._send(code, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"))

    def _error(self, code: int, message: str):
        self._json({"ok": False, "error": message}, code)

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_address[1]
        return origin in ("http://%s:%d" % (HOST, port), "http://localhost:%d" % port)

    def _auth_ok(self) -> bool:
        given = self.headers.get("X-SQ-Token") or ""
        return bool(given) and secrets.compare_digest(given, self.token)

    # ---------------------------------------------------------- 路由

    def do_GET(self):
        self.server.last_activity = time.time()
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            if not self._origin_ok():
                return self._error(403, "origin not allowed")
            if path == "/api/health":
                return self._json({"ok": True, "app": "super-qoder"})
            if not self._auth_ok():
                return self._error(401, "token required")
            if path == "/api/state":
                return self._json(service.state())
            if path == "/api/settings":
                return self._json({"ok": True, "settings": store.load_settings()})
            if path == "/api/accounts":
                from . import accounts as acc

                return self._json({"ok": True, "accounts": acc.list_accounts()})
            return self._error(404, "not found")
        return self._static(path)

    def do_POST(self):
        self.server.last_activity = time.time()
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._error(404, "not found")
        if not self._origin_ok():
            return self._error(403, "origin not allowed")
        if not self._auth_ok():
            return self._error(401, "token required")

        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return self._error(400, "invalid json")
        body = body if isinstance(body, dict) else {}

        if path == "/api/claim":
            site = body.get("site")
            if site == "all":
                return self._json({"ok": True, "results": service.claim_all()})
            if site not in ("cn", "global"):
                return self._error(400, "site must be cn / global / all")
            return self._json({"ok": True, "result": service.claim_site(site)})

        if path == "/api/settings":
            return self._json({"ok": True, "settings": store.save_settings(body)})

        if path == "/api/accounts":
            from . import accounts as acc

            action = body.get("action") or "list"
            try:
                if action == "list":
                    return self._json({"ok": True, "accounts": acc.list_accounts()})
                if action == "bind":
                    site = body.get("site") or "cn"
                    return self._json({"ok": True, "result": acc.bind(body.get("name") or "", site)})
                if action == "use":
                    return self._json({"ok": True, "result": acc.use(body.get("name") or "")})
                if action == "unbind":
                    return self._json({"ok": True, "removed": acc.unbind(body.get("name") or "")})
                if action == "export":
                    return self._json({"ok": True, "result": acc.export_file(
                        body.get("path") or "", body.get("password") or "")})
                if action == "import":
                    return self._json({"ok": True, "result": acc.import_file(
                        body.get("path") or "", body.get("password") or "")})
            except Exception as exc:  # noqa: BLE001
                return self._error(400, str(exc))
            return self._error(400, "unknown action")

        if path == "/api/phrases":
            settings = store.load_settings()
            rows = body.get("phrases")
            if isinstance(rows, list):
                cleaned = []
                for row in rows:
                    text = str(row).strip() if not isinstance(row, dict) else str(row.get("text", "")).strip()
                    if text:
                        cleaned.append({"text": text[:200]})
                settings["phrases"] = cleaned[:50]
                store.save_settings(settings)
            return self._json({"ok": True, "phrases": settings.get("phrases") or []})

        if path == "/api/enhance":
            settings = store.load_settings()
            incoming = body.get("enhance")
            if isinstance(incoming, dict):
                current = dict(settings.get("enhance") or {})
                for key in ("phrases", "stash", "auto_approve", "auto_continue"):
                    if key in incoming:
                        current[key] = bool(incoming[key])
                settings["enhance"] = current
                store.save_settings(settings)
                threading.Thread(target=_refresh_injects, daemon=True).start()
            return self._json({"ok": True, "enhance": settings.get("enhance")})


        if path == "/api/keep-awake":
            from . import power

            enabled = power.set_keep_awake(bool(body.get("enabled")))
            return self._json({"ok": True, "keep_awake": enabled})

        if path == "/api/update":
            from . import updater

            action = str(body.get("action") or "check")
            try:
                if action == "check":
                    return self._json({"ok": True, "about": update_about()})
                if action == "apply":
                    result = updater.apply(str(body.get("staged") or ""))
                    hook = getattr(self.server, "on_quit", None)

                    def _quit_soon():
                        import time as _t

                        _t.sleep(1.2)
                        if hook:
                            hook()

                    threading.Thread(target=_quit_soon, daemon=True).start()
                    return self._json({"ok": True, "result": result})
                if action == "download":
                    return self._json({"ok": True, "result": updater.download(force=bool(body.get("force")))})
            except Exception as exc:  # noqa: BLE001
                return self._error(400, str(exc))
            return self._error(400, "unknown action")

        if path == "/api/notify":
            action = str(body.get("action") or "get")
            settings = store.load_settings()
            if action == "save":
                incoming = body.get("config") if isinstance(body.get("config"), dict) else {}
                current = dict(settings.get("notify") or {})
                for key in ("enabled", "webhook", "serverchan"):
                    if key in incoming:
                        current[key] = bool(incoming[key]) if key == "enabled" else str(incoming[key]).strip()
                settings["notify"] = current
                store.save_settings(settings)
                return self._json({"ok": True, "config": current})
            return self._json({"ok": True, "config": settings.get("notify") or {}})

        if path == "/api/about":
            from . import update

            return self._json({"ok": True, "about": update.about(), "data_dir": str(store.app_dir())})

        if path == "/api/sessions":
            from . import sessions as sess

            site = str(body.get("site") or "cn")
            action = str(body.get("action") or "list")
            try:
                if action == "list":
                    return self._json({"ok": True, "sessions": sess.list_sessions(site, int(body.get("limit") or 20))})
                if action == "export":
                    sid = str(body.get("id") or "")
                    target = store.app_dir() / ("session-%s.json" % sid[:8])
                    return self._json({"ok": True, "result": sess.export_to_file(sid, target, site)})
            except Exception as exc:  # noqa: BLE001
                return self._error(400, str(exc))
            return self._error(400, "unknown action")

        if path == "/api/models":
            from . import uia

            site = str(body.get("site") or "cn")
            action = str(body.get("action") or "list")
            try:
                if action == "list":
                    return self._json({"ok": True, "result": uia.list_models(site)})
                if action == "switch":
                    return self._json({"ok": True, "result": uia.switch_model(site, str(body.get("name") or ""))})
            except Exception as exc:  # noqa: BLE001
                return self._error(400, str(exc))
            return self._error(400, "unknown action")

        if path == "/api/wallpaper":
            wp = str(body.get("wallpaper") or "none")
            if wp not in ("none", "aurora", "warm", "forest"):
                return self._error(400, "unknown wallpaper")
            settings = store.load_settings()
            settings["wallpaper"] = wp
            store.save_settings(settings)
            threading.Thread(target=_refresh_injects, daemon=True).start()
            return self._json({"ok": True, "wallpaper": wp})

        if path == "/api/theme":
            theme = str(body.get("theme") or "default")
            if theme not in ("default", "aurora", "ocean", "amber", "mono"):
                return self._error(400, "unknown theme")
            settings = store.load_settings()
            settings["theme"] = theme
            store.save_settings(settings)
            threading.Thread(target=_refresh_injects, daemon=True).start()
            return self._json({"ok": True, "theme": theme})

        if path == "/api/quit":
            self._json({"ok": True})
            hook = getattr(self.server, "on_quit", None)
            if hook:
                hook()
            else:
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        return self._error(404, "not found")

    def _static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            return self._send(404, b"not found", "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        return self._send(200, target.read_bytes(), ctype)



def update_about():
    from . import update

    return update.about()


def _refresh_injects():
    """设置变了以后，把运行中的客户端重新注入一遍。"""
    from . import inject

    for site in list(inject.SITES):
        try:
            if inject.detect_port(site):
                inject.inject(site, relaunch=False)
        except Exception:  # noqa: BLE001
            continue


class Panel:
    def __init__(self):
        self.token = secrets.token_urlsafe(18)
        self.httpd = None
        self.port = 0
        self._serving = False

    def start(self, open_browser: bool = True, window: bool = False,
              idle_minutes: float = 30) -> str:
        Handler.token = self.token
        last_error = None
        for port in PORT_RANGE:
            try:
                self.httpd = ThreadingHTTPServer((HOST, port), Handler)
            except OSError as exc:
                last_error = exc
                continue
            self.port = port
            break
        if not self.httpd:
            raise RuntimeError("端口 %s 都不可用：%s" % (PORT_RANGE, last_error))

        # 托盘模式会接管退出逻辑（关面板 ≠ 关托盘），默认仍然是直接停服务
        self.httpd.on_quit = getattr(self, "on_quit", None)
        self.httpd.last_activity = time.time()
        store.save_panel(self.port, self.token)
        if idle_minutes:
            self.start_idle_watchdog(idle_minutes)
        url = self.url()
        if open_browser:
            opener = open_window if window else webbrowser.open
            threading.Timer(0.4, lambda: opener(url)).start()
        return url

    def start_idle_watchdog(self, minutes: float):
        if not minutes:
            return
        threading.Thread(target=self._watchdog, args=(minutes * 60,),
                         name="super-qoder-idle", daemon=True).start()

    def _watchdog(self, limit: float):
        """没人再用面板就自己退出，别留一个常驻进程。"""
        poll = min(20.0, max(1.0, limit / 3))
        while True:
            time.sleep(poll)
            idle = time.time() - getattr(self.httpd, "last_activity", time.time())
            if idle > limit:
                try:
                    self.httpd.shutdown()
                except Exception:  # noqa: BLE001
                    pass
                return

    def serve_in_thread(self) -> threading.Thread:
        self._serving = True
        thread = threading.Thread(target=self.httpd.serve_forever, name="super-qoder-http", daemon=True)
        thread.start()
        return thread

    def stop(self):
        if not self.httpd:
            return
        if self._serving:
            # shutdown() 会一直等到 serve_forever 退出，必须保证它真的在跑
            try:
                self.httpd.shutdown()
            except Exception:  # noqa: BLE001
                pass
            self._serving = False
        try:
            self.httpd.server_close()
        except Exception:  # noqa: BLE001
            pass

    def url(self) -> str:
        return "http://%s:%d/?t=%s" % (HOST, self.port, self.token)

    def serve_forever(self):
        self._serving = True
        try:
            self.httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self._serving = False
            self.httpd.server_close()


def _probe(port: int) -> bool:
    try:
        with urllib.request.urlopen("http://%s:%d/api/health" % (HOST, port), timeout=1.2) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def _browser_exe() -> str | None:
    for raw in BROWSERS:
        path = os.path.expandvars(raw)
        if os.path.isfile(path):
            return path
    return None


def _panel_windows(title: str = "super-qoder") -> dict:
    """枚举标题恰好是 super-qoder 的顶层窗口（避免误伤别的窗口）。"""
    try:
        import ctypes
        import ctypes.wintypes as wt
    except ImportError:  # 非 Windows
        return {}
    user32 = ctypes.windll.user32
    found = {}

    def collect(hwnd, _param):
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value.strip().lower() == title:
                found[int(hwnd)] = buf.value
        return True

    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(collect)
    user32.EnumWindows(proc, 0)
    return found


def _place_window(hwnd: int, width: int, height: int) -> None:
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.windll.user32
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wt.UINT]
    screen_w = user32.GetSystemMetrics(0)
    screen_h = user32.GetSystemMetrics(1)
    w = max(360, min(width, screen_w - 40))
    h = max(480, min(height, screen_h - 80))
    x = max(0, (screen_w - w) // 2)
    y = max(0, (screen_h - h) // 2 - 24)
    user32.SetWindowPos(wt.HWND(hwnd), None, x, y, w, h, 0x0004 | 0x0010)


def _window_size(hwnd: int) -> tuple | None:
    try:
        import ctypes
        import ctypes.wintypes as wt

        rect = wt.RECT()
        if not ctypes.windll.user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(rect)):
            return None
        return (rect.right - rect.left, rect.bottom - rect.top)
    except Exception:  # noqa: BLE001
        return None


def _fit_new_window(before: dict, width: int, height: int, timeout: float = 6.0) -> None:
    """Chrome 已有实例时会忽略 --window-size，还会用记忆的窗口尺寸覆盖，
    所以等窗口出来后反复摆正，直到尺寸稳定。"""
    import time as _time

    hwnd = None
    deadline = _time.time() + timeout
    while _time.time() < deadline and hwnd is None:
        fresh = [h for h in _panel_windows() if h not in before]
        if fresh:
            hwnd = fresh[-1]
        else:
            _time.sleep(0.15)
    if not hwnd:
        return

    for _ in range(8):
        try:
            _place_window(hwnd, width, height)
        except Exception:  # noqa: BLE001
            return
        _time.sleep(0.45)
        size = _window_size(hwnd)
        if size and abs(size[0] - width) <= 12 and abs(size[1] - height) <= 12:
            return


def open_window(url: str, width: int = 470, height: int = 880,
                blocking_fit: bool = False) -> bool:
    """优先用 Chrome / Edge 的应用模式开小窗，不行就退回默认浏览器。

    blocking_fit=True 用于「开完窗口就退出」的 CLI 路径——摆正要同步做完，
    否则进程一退，后台线程就被带走了；托盘进程是常驻的，用后台线程即可。
    """
    exe = _browser_exe()
    if exe:
        try:
            before = _panel_windows()
            subprocess.Popen(
                [exe, "--app=%s" % url, "--window-size=%d,%d" % (width, height),
                 "--no-first-run", "--no-default-browser-check"],
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                close_fds=True,
            )
            if blocking_fit:
                _fit_new_window(before, width, height)
            else:
                threading.Thread(target=_fit_new_window, args=(before, width, height),
                                 name="super-qoder-fit", daemon=True).start()
            return True
        except OSError:
            pass
    return bool(webbrowser.open(url))


def open_existing(window: bool = False) -> bool:
    """已有面板在跑就直接打开，返回 True。"""
    info = store.load_panel()
    if not info or not _probe(int(info.get("port") or 0)):
        return False
    url = "http://%s:%s/?t=%s" % (HOST, info["port"], info.get("token", ""))
    if window:
        open_window(url, blocking_fit=True)
    else:
        webbrowser.open(url)
    return True


def main(argv: list | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    window = "--window" in argv
    if "--new" not in argv and open_existing(window=window):
        print("super-qoder 面板已在运行，已打开。")
        return 0
    panel = Panel()
    url = panel.start(open_browser="--no-browser" not in argv, window=window)
    print("super-qoder 面板：%s" % url)
    print("按 Ctrl+C 结束。")
    panel.serve_forever()
    return 0
