"""Windows 托盘图标（零依赖，ctypes 直接调 Shell_NotifyIcon）。

托盘只是入口：HTTP 面板服务跑在同一个进程里，左键 / 菜单都能打开小窗；
领取放后台线程，结果用气泡通知回显。

托盘不可用时（比如没有资源管理器会话）不硬撑：降级成"常驻服务 + 开小窗"，
领取本身由计划任务兜底，不受影响。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import threading

from . import icons, panel, service, store

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_NULL = 0x0000
WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
WM_TRAY = WM_APP + 1

NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO, NIF_SHOWTIP = 0x1, 0x2, 0x4, 0x10, 0x80
NIIF_INFO, NIIF_WARNING = 0x1, 0x2

MF_STRING, MF_SEPARATOR, MF_CHECKED = 0x0, 0x800, 0x8
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100

ID_OPEN, ID_CLAIM, ID_AUTO, ID_QUIT, ID_INJECT, ID_UPDATE, ID_SYNC, ID_STATS = 1001, 1002, 1003, 1004, 1005, 1006, 1007, 1008

ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = "Local\\super-qoder-tray"
CLASS_NAME = "SuperQoderTrayWindow"

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class GUID(ctypes.Structure):
    _fields_ = [("data1", wt.DWORD), ("data2", wt.WORD), ("data3", wt.WORD),
                ("data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wt.HICON),
    ]


class WNDCLASSEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


def _bind() -> None:
    user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    user32.CreateWindowExW.restype = wt.HWND
    user32.DestroyWindow.argtypes = [wt.HWND]
    user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
                                  ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadImageW.restype = wt.HANDLE
    user32.LoadIconW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
    user32.LoadIconW.restype = wt.HICON
    user32.CreatePopupMenu.restype = wt.HMENU
    user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    user32.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, wt.HWND, ctypes.c_void_p]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [wt.HMENU]
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEX)]
    user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
    user32.DestroyIcon.argtypes = [wt.HICON]
    shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
    shell32.Shell_NotifyIconW.restype = wt.BOOL
    kernel32.GetModuleHandleW.restype = wt.HINSTANCE
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    kernel32.CreateMutexW.restype = wt.HANDLE


_bind()


class TrayApp:
    def __init__(self, server: panel.Panel, url: str):
        self.server = server
        self.url = url
        self.hwnd = None
        self.hicon = None
        self.hinst = None
        self._proc = None
        self._icon_path = None
        self._claiming = False
        self._quitting = False
        self._icon_added = False

    # ------------------------------------------------------------ 生命周期

    def start(self) -> bool:
        self._icon_path = icons.ensure_icon(store.app_dir())
        self.hinst = kernel32.GetModuleHandleW(None)

        self._proc = WNDPROC(self._wndproc)
        wc = WNDCLASSEX()
        wc.cbSize = ctypes.sizeof(WNDCLASSEX)
        wc.lpfnWndProc = self._proc
        wc.hInstance = self.hinst
        wc.lpszClassName = CLASS_NAME
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            return False

        # 普通窗口但不显示：TrackPopupMenu 需要能成为前台窗口的 hwnd
        self.hwnd = user32.CreateWindowExW(
            0, CLASS_NAME, "super-qoder", 0, 0, 0, 0, 0, None, None, self.hinst, None)
        if not self.hwnd:
            user32.UnregisterClassW(CLASS_NAME, self.hinst)
            return False

        self.hicon = user32.LoadImageW(None, str(self._icon_path), 1, 32, 32, 0x10)
        if not self.hicon:
            default_icon = ctypes.cast(ctypes.c_void_p(32512), wt.LPCWSTR)  # IDI_APPLICATION
            self.hicon = user32.LoadIconW(None, default_icon)

        nid = self._nid(tip=self._tip())
        if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            self._cleanup()
            return False
        self._icon_added = True
        version = self._nid()
        version.uVersion = 4
        shell32.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(version))
        return True

    def run(self) -> int:
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._cleanup()
        return 0

    def _remove_icon(self):
        if self._icon_added and self.hwnd:
            nid = self._nid()
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        self._icon_added = False

    def _cleanup(self):
        self._remove_icon()
        if self.hicon:
            user32.DestroyIcon(self.hicon)
            self.hicon = None
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.hinst:
            user32.UnregisterClassW(CLASS_NAME, self.hinst)
            self.hinst = None

    def request_quit(self):
        """给面板 /api/quit 用：关掉整个托盘进程，而不是只停 HTTP。"""
        if self.hwnd and not self._quitting:
            self._quitting = True
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    # -------------------------------------------------------------- 通知

    def _nid(self, tip: str = "", info: str | None = None,
             title: str = "", flags: int = NIIF_INFO) -> NOTIFYICONDATA:
        nid = NOTIFYICONDATA()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATA)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = tip[:127] if tip else self._tip()
        if info:
            nid.uFlags |= NIF_INFO
            nid.szInfo = info[:255]
            nid.szInfoTitle = (title or "super-qoder")[:63]
            nid.dwInfoFlags = flags
        return nid

    def _tip(self) -> str:
        state = "自动领取开" if store.load_settings().get("auto_claim") else "自动领取关"
        return ("super-qoder · %s" % state)[:127]

    def notify(self, message: str, title: str = "super-qoder", flags: int = NIIF_INFO):
        nid = self._nid(info=message, title=title, flags=flags)
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def refresh_tip(self):
        if not self.hwnd:
            return
        nid = self._nid(tip=self._tip())
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    # -------------------------------------------------------------- 动作

    def open_panel(self):
        panel.open_window(self.url)

    def claim_async(self):
        if self._claiming:
            return
        self._claiming = True

        def worker():
            try:
                results = service.claim_all()
                total = sum((r.get("credits") or 0) for r in results)
                ok = all(r.get("ok") for r in results)
                if total > 0:
                    message = "已领取 %d Credits" % total
                elif ok:
                    message = "本轮没有可领取的额度"
                else:
                    message = "；".join(r.get("message", "") for r in results if not r.get("ok"))[:180]
                self.notify(message, flags=NIIF_INFO if ok else NIIF_WARNING)
            except Exception as exc:  # noqa: BLE001 - 托盘不能因为异常消失
                self.notify("领取出错：%s" % exc, flags=NIIF_WARNING)
            finally:
                self._claiming = False
                self.refresh_tip()

        threading.Thread(target=worker, name="super-qoder-claim", daemon=True).start()

    def toggle_auto(self):
        settings = store.load_settings()
        settings["auto_claim"] = not settings.get("auto_claim", True)
        store.save_settings(settings)
        self.refresh_tip()
        self.notify("自动领取已%s" % ("开启" if settings["auto_claim"] else "关闭"))

    def show_stats_async(self):
        def worker():
            try:
                from . import service

                st = service.state().get("stats") or {}
                sites = "、".join("%s %s" % (x["label"], x["credits"]) for x in st.get("by_site") or [])
                self.notify("近 14 天 %s 次成功，共 %s Credits%s"
                            % (st.get("total_claims", 0), st.get("total_credits", 0),
                               ("（" + sites + "）") if sites else ""))
            except Exception as exc:  # noqa: BLE001
                self.notify("统计读取失败：%s" % exc, flags=NIIF_WARNING)

        threading.Thread(target=worker, name="super-qoder-stats", daemon=True).start()

    def check_update_async(self):
        def worker():
            try:
                from . import update

                info = update.about()
                if info.get("error"):
                    self.notify("检查更新失败：%s" % info["error"], flags=NIIF_WARNING)
                elif info.get("update_available"):
                    self.notify("发现新版本 %s，可在面板「关于」里下载" % info.get("latest"))
                else:
                    self.notify("已是最新版本 v%s" % info.get("version"))
            except Exception as exc:  # noqa: BLE001
                self.notify("检查更新失败：%s" % exc, flags=NIIF_WARNING)

        threading.Thread(target=worker, name="super-qoder-update", daemon=True).start()

    def inject_async(self):
        """把面板挂进 Qoder 窗口；没带调试端口时会重启一次客户端。"""
        if getattr(self, "_injecting", False):
            self.notify("正在注入，请稍候…")
            return
        self._injecting = True

        def worker():
            try:
                from . import inject as inject_mod

                done, skipped = [], []
                for site in inject_mod.SITES:
                    if not inject_mod.find_executable(site):
                        skipped.append(site)
                        continue
                    result = inject_mod.inject(site, relaunch=True)
                    if result["mounted"]:
                        done.append(result["label"])
                    else:
                        skipped.append(result["label"])
                if done:
                    self.notify("已注入 %s" % "、".join(done))
                else:
                    self.notify("没有可注入的 Qoder 客户端", flags=NIIF_WARNING)
            except Exception as exc:  # noqa: BLE001 - 托盘不能因为异常消失
                self.notify("注入失败：%s" % exc, flags=NIIF_WARNING)
            finally:
                self._injecting = False

        threading.Thread(target=worker, name="super-qoder-inject", daemon=True).start()

    def _show_menu(self):
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        auto = store.load_settings().get("auto_claim", True)
        user32.AppendMenuW(hmenu, MF_STRING, ID_OPEN, "打开面板")
        user32.AppendMenuW(hmenu, MF_STRING, ID_INJECT, "注入到 Qoder 界面")
        user32.AppendMenuW(hmenu, MF_STRING, ID_UPDATE, "检查更新")
        user32.AppendMenuW(hmenu, MF_STRING, ID_SYNC, "立即同步界面")
        user32.AppendMenuW(hmenu, MF_STRING, ID_STATS, "查看统计")
        user32.AppendMenuW(hmenu, MF_STRING, ID_CLAIM, "立即领取")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING | (MF_CHECKED if auto else 0), ID_AUTO, "自动领取")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING, ID_QUIT, "退出")

        point = wt.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(self.hwnd)
        command = user32.TrackPopupMenu(
            hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD, point.x, point.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)

        if command == ID_OPEN:
            self.open_panel()
        elif command == ID_INJECT:
            self.inject_async()
        elif command == ID_SYNC:
            self.inject_async()
        elif command == ID_STATS:
            self.show_stats_async()
        elif command == ID_UPDATE:
            self.check_update_async()
        elif command == ID_CLAIM:
            self.claim_async()
        elif command == ID_AUTO:
            self.toggle_auto()
        elif command == ID_QUIT:
            self.request_quit()

    # ------------------------------------------------------------ 窗口过程

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.open_panel()
                elif event == WM_RBUTTONUP:
                    self._show_menu()
                return 0
            if msg == WM_COMMAND:
                command = wparam & 0xFFFF
                if command == ID_QUIT:
                    self.request_quit()
                return 0
            if msg == WM_CLOSE:
                self._remove_icon()
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001 - 回调里不能把异常抛回 Win32
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _single_instance() -> bool:
    """返回 True 表示已经有实例在跑。"""
    kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def main(argv: list | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    open_on_start = "--open" in argv
    self_test = "--test" in argv

    if _single_instance():
        panel.open_existing(window=True)
        if self_test:
            print("已经有 super-qoder 托盘在运行，本次只是打开面板。")
        return 0

    app = panel.Panel()
    holder: dict = {}

    def quit_hook():
        tray = holder.get("tray")
        if tray:
            tray.request_quit()
        else:
            threading.Thread(target=app.httpd.shutdown, daemon=True).start()

    app.on_quit = quit_hook
    try:
        url = app.start(open_browser=False, idle_minutes=0)
    except RuntimeError as exc:
        print("面板端口被占满：%s" % exc)
        panel.open_existing(window=True)
        return 0

    tray = TrayApp(app, url)
    started = tray.start()

    if self_test:
        if started:
            print("托盘自检通过：图标已注册到通知区域，2 秒后自动退出。")
            tray.notify("托盘自检通过", title="super-qoder")
            threading.Timer(2.0, tray.request_quit).start()
            code = tray.run()
        else:
            print("托盘不可用：Shell_NotifyIcon 注册失败（受限会话，或资源管理器未运行）。")
            print("自动领取不受影响——计划任务照常跑，也可用 run_panel.cmd 打开面板。")
            code = 3
        app.stop()
        return code

    if not started:
        # 托盘不可用：退化成常驻服务 + 小窗，领取仍由计划任务兜底
        store.log_line("tray unavailable, running panel-only")
        app.start_idle_watchdog(30)
        panel.open_window(url)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
        return 3

    holder["tray"] = tray
    app.serve_in_thread()
    try:
        from . import accounts, watcher

        threading.Thread(
            target=accounts.watch_auto_bind,
            args=("cn", self.notify),
            name="super-qoder-autobind",
            daemon=True,
        ).start()
        watcher.start()
    except Exception as exc:  # noqa: BLE001 - 守护失败不影响托盘
        store.log_line("watcher start failed: %s" % exc)
    if open_on_start:
        threading.Timer(0.6, tray.open_panel).start()
    code = tray.run()
    app.stop()
    return code
