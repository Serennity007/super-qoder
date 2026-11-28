"""把面板注入 Qoder 桌面端窗口（CDP 方式，仿 WorkDaddy）。

Qoder 是 Electron 应用，带 --remote-debugging-port 启动后用 CDP 的
Runtime.evaluate 往页面里插一个悬浮入口；入口展开后是本地面板的 iframe
（Qoder 的 CSP 允许 frame-src http://127.0.0.1:*，所以能直接嵌）。
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import time
from pathlib import Path

from . import cdp, panel, store

DEFAULT_SITES = {
    "global": {
        "label": "Qoder",
        "port": 9361,
        "app_dir": "Qoder",
        "exe_name": "Qoder.exe",
        "scheme": "qoder-app://",
    },
    "cn": {
        "label": "Qoder CN",
        "port": 9362,
        "app_dir": "Qoder CN",
        "exe_name": "Qoder CN.exe",
        "scheme": "qoder-cn-app://",
    },
}


def load_sites() -> dict:
    """内置目标 + %LOCALAPPDATA%\\super-qoder\\targets.json 里的自定义目标。

    加一个新产品只要往 targets.json 里写一条：
      "qwen-office": {"label": "千问办公", "port": 9363,
                      "app_dir": "Qwen Office", "exe_name": "Qwen Office.exe",
                      "scheme": "qwen-office://"}
    """
    merged = {k: dict(v) for k, v in DEFAULT_SITES.items()}
    path = store.app_dir() / "targets.json"
    try:
        custom = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        custom = None
    if isinstance(custom, dict):
        for key, value in custom.items():
            if not isinstance(value, dict):
                continue
            required = {"label", "port", "app_dir", "exe_name"}
            if not required.issubset(value):
                continue
            merged[str(key)] = {
                "label": str(value["label"]),
                "port": int(value["port"]),
                "app_dir": str(value["app_dir"]),
                "exe_name": str(value["exe_name"]),
                "scheme": str(value.get("scheme") or ""),
            }
    return merged


SITES = load_sites()

HOST_ID = "super-qoder-host"


# ---------------------------------------------------------------- 安装路径

def find_executable(site: str) -> Path | None:
    """返回真正跑 GUI 的 exe：<installDir>\\.qoder-versions\\<ver>\\Qoder.exe。"""
    meta = SITES[site]
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    install = base / "Programs" / meta["app_dir"]
    if not install.is_dir():
        return None

    versions = sorted(
        [p for p in (install / ".qoder-versions").glob("*") if (p / meta["exe_name"]).is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for version_dir in versions:
        return version_dir / meta["exe_name"]

    direct = install / meta["exe_name"]
    return direct if direct.is_file() else None


# ---------------------------------------------------------------- 进程状态

def _qoder_processes(site: str) -> list:
    meta = SITES[site]
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='%s'\" | "
             "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress" % meta["exe_name"]],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return []
    if not out:
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return []
    rows = data if isinstance(data, list) else [data]
    return [r for r in rows if isinstance(r, dict) and r.get("ProcessId")]


def detect_port(site: str) -> int | None:
    """已经带调试端口在跑就复用它。"""
    meta = SITES[site]
    if cdp.browser_version(meta["port"]):
        return meta["port"]
    # 用户可能自己带了别的端口，扫一下 Qoder 进程的命令行
    for proc in _qoder_processes(site):
        command = proc.get("CommandLine") or ""
        marker = "--remote-debugging-port="
        if marker in command:
            try:
                candidate = int(command.split(marker, 1)[1].split()[0].strip('"'))
            except (ValueError, IndexError):
                continue
            if cdp.browser_version(candidate):
                return candidate
    return None


def is_running(site: str) -> bool:
    return bool(_qoder_processes(site))


def _root_pids(site: str) -> list:
    """主进程（命令行不带 --type= 的那些）。"""
    meta = SITES[site]
    out = []
    for proc in _qoder_processes(site):
        command = proc.get("CommandLine") or ""
        if "--type=" in command:
            continue
        try:
            out.append(int(proc["ProcessId"]))
        except (TypeError, ValueError):
            continue
    return out


def _kill(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                   capture_output=True, timeout=25,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def close_site(site: str, wait: float = 10.0) -> bool:
    """先温和关闭有窗口的进程，再按进程树结束；Qoder 常常只留在托盘，没有主窗口。"""
    meta = SITES[site]
    roots = _root_pids(site)
    if not roots:
        return True

    script = (
        "Add-Type -Namespace W -Name U -MemberDefinition '[DllImport(\"user32.dll\")] "
        "public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);';"
        "Get-Process -Id %s -ErrorAction SilentlyContinue | ForEach-Object { "
        "if ($_.MainWindowHandle -ne 0) { [void][W.U]::PostMessage($_.MainWindowHandle, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) } }"
        % ",".join(str(i) for i in roots)
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script],
                   capture_output=True, timeout=25,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    deadline = time.time() + wait
    while time.time() < deadline:
        if not _qoder_processes(site):
            return True
        time.sleep(0.4)

    for pid in _root_pids(site):
        _kill(pid)
    time.sleep(1.5)
    # 残留的子进程（崩溃上报、插件宿主等）一并清掉，避免单实例锁没释放
    for proc in _qoder_processes(site):
        try:
            _kill(int(proc["ProcessId"]))
        except (TypeError, ValueError):
            continue
    time.sleep(0.5)
    return not _qoder_processes(site)


# ---------------------------------------------------------------- 启动

def launch(site: str, port: int | None = None) -> int:
    """带调试端口启动，返回实际端口。"""
    meta = SITES[site]
    exe = find_executable(site)
    if not exe:
        raise RuntimeError("没找到 %s 的安装目录" % meta["label"])
    port = port or meta["port"]

    env = {k: v for k, v in os.environ.items() if k.upper() != "ELECTRON_RUN_AS_NODE"}
    subprocess.Popen(
        [str(exe), "--remote-debugging-port=%d" % port],
        cwd=str(exe.parent),
        env=env,
        close_fds=True,
    )
    deadline = time.time() + 40
    while time.time() < deadline:
        if cdp.browser_version(port):
            return port
        time.sleep(0.5)
    raise RuntimeError("%s 已启动但调试端口 %d 没起来" % (meta["label"], port))


# ---------------------------------------------------------------- 注入

def _panel_endpoint() -> tuple:
    info = store.load_panel()
    if info and info.get("port") and panel._probe(int(info["port"])):
        return int(info["port"]), info.get("token", "")
    app = panel.Panel()
    url = app.start(open_browser=False, idle_minutes=0)
    return app.port, app.token


BUILD_SCRIPT = r"""
(function () {
  try {
    var url = %(url)s;
    var navHtml = %(nav)s;
    var cardHtml = %(card)s;
    var css = %(css)s;

    if (!document.body) { return 'no-body'; }

    var legacy = document.getElementById('super-qoder-host-style');
    if (legacy) { legacy.remove(); }

    if (!document.getElementById('super-qoder-style')) {
      var style = document.createElement('style');
      style.id = 'super-qoder-style';
      style.textContent = css;
      document.head.appendChild(style);
    }

    // ---------------------------------------------------------- 面板容器
    var host = document.getElementById('super-qoder-host');
    if (!host) {
      host = document.createElement('div');
      host.id = 'super-qoder-host';
      host.innerHTML = cardHtml;
      document.body.appendChild(host);
    }
    var card = host.querySelector('.sq-card');
    var closeBtn = host.querySelector('.sq-min');
    var frame = host.querySelector('.sq-frame');

    function cardOpen() { return card.style.display === 'flex'; }

    function place(anchor) {
      var r = anchor.getBoundingClientRect();
      var h = Math.min(604, window.innerHeight - 24);
      var top = Math.max(12, Math.min(r.top - 240, window.innerHeight - h - 12));
      host.style.left = Math.round(r.right + 10) + 'px';
      host.style.top = Math.round(top) + 'px';
      host.style.right = 'auto';
      host.style.bottom = 'auto';
    }

    // ---------------------------------------------------------- 侧边栏条目
    function mount() {
      var existing = document.getElementById('super-qoder-nav');
      if (existing) {
        if (existing.getAttribute('data-sq-ver') === '2') { return true; }
        existing.remove();   // 旧版条目：拆掉重建，保证图标样式更新
      }
      var nav = document.querySelector('nav.px-2.pb-2');
      if (!nav) { return false; }
      // Tailwind 的 space-y-0.5 带点号，只能用属性选择器
      var group = nav.querySelector('div[class~="space-y-0.5"]') || nav;

      var wrap = document.createElement('div');
      wrap.innerHTML = navHtml;
      var item = wrap.firstElementChild;
      var link = item.querySelector('#super-qoder-nav-link');

      link.addEventListener('click', function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        if (cardOpen()) {
          card.style.display = 'none';
          link.style.color = '';
        } else {
          card.style.display = 'flex';
          link.style.color = 'var(--q-primary, #7c5cff)';
          place(item);
        }
      });
      link.addEventListener('mousedown', function (ev) { ev.stopPropagation(); });

      group.insertBefore(item, group.firstChild);
      if (cardOpen()) { place(item); }
      return true;
    }

    closeBtn.addEventListener('click', function () {
      card.style.display = 'none';
      var link = document.getElementById('super-qoder-nav-link');
      if (link) { link.style.color = ''; }
    });

    // 拖动
    var head = host.querySelector('.sq-head');
    var drag = null;
    head.addEventListener('mousedown', function (ev) {
      if (ev.target === closeBtn) { return; }
      var r = host.getBoundingClientRect();
      drag = { x: ev.clientX - r.left, y: ev.clientY - r.top };
      ev.preventDefault();
    });
    window.addEventListener('mousemove', function (ev) {
      if (!drag) { return; }
      host.style.left = Math.max(0, ev.clientX - drag.x) + 'px';
      host.style.top = Math.max(0, ev.clientY - drag.y) + 'px';
      host.style.right = 'auto';
      host.style.bottom = 'auto';
    });
    window.addEventListener('mouseup', function () { drag = null; });

    mount();

    // 路由切换 / 重渲染后把条目补回来
    if (!window.__superQoderObserver) {
      var timer = null;
      window.__superQoderObserver = new MutationObserver(function () {
        if (timer) { return; }
        timer = setTimeout(function () { timer = null; mount(); mountComposer(); }, 350);
      });
      window.__superQoderObserver.observe(document.body, { childList: true, subtree: true });
    }

    // ---------------------------------------------------------- 输入框插件
    var phrases = %(phrases)s;
    var flags = %(flags)s;

    function insertText(ce, text) {
      if (!ce) { return; }
      ce.focus();
      var sel = window.getSelection();
      var range = document.createRange();
      range.selectNodeContents(ce);
      range.collapse(false);
      sel.removeAllRanges();
      sel.addRange(range);
      try { document.execCommand('insertText', false, text); } catch (e) {}
    }

    function readStash() {
      try { return JSON.parse(localStorage.getItem('super-qoder-stash') || '[]') || []; } catch (e) { return []; }
    }
    function writeStash(list) {
      try { localStorage.setItem('super-qoder-stash', JSON.stringify(list.slice(-30))); } catch (e) {}
      updateBadge();
    }
    function updateBadge() {
      var badge = document.querySelector('.sq-composer-tools .sq-badge');
      if (!badge) { return; }
      var n = readStash().length;
      badge.textContent = n ? String(n) : '';
      badge.style.display = n ? 'inline-flex' : 'none';
    }

    function showPop(pop, items) {
      pop.innerHTML = '';
      if (!items.length) { pop.innerHTML = '<div class="sq-pop-empty">没有内容</div>'; }
      pop.style.display = 'block';
      items.forEach(function (item) {
        var row = document.createElement('div');
        row.className = 'sq-pop-row';
        var label = document.createElement('span');
        label.className = 'sq-pop-text';
        label.textContent = item.label;
        row.appendChild(label);
        item.actions.forEach(function (act) {
          var b = document.createElement('button');
          b.className = 'sq-pop-btn';
          b.textContent = act.name;
          b.addEventListener('click', function (ev) {
            ev.stopPropagation();
            act.run();
            if (act.close !== false) { pop.style.display = 'none'; }
          });
          row.appendChild(b);
        });
        pop.appendChild(row);
      });
    }

    function mountComposer() {
      var ce = document.querySelector('.loop-rich-editor[contenteditable="true"]');
      if (!ce) { return false; }
      var box = ce.closest('[class*="chat-composer"]') || ce.parentElement;
      if (!box) { return false; }
      if (box.querySelector('.sq-composer-tools')) { updateBadge(); return true; }
      if (!(flags.phrases || flags.stash)) { return true; }

      var tools = document.createElement('div');
      tools.className = 'sq-composer-tools';
      var html = '';
      if (flags.phrases) { html += '<button class="sq-tool" data-act="phrases">短语</button>'; }
      if (flags.stash) { html += '<button class="sq-tool" data-act="stash">暂存<span class="sq-badge"></span></button>'; }
      tools.innerHTML = html;
      box.appendChild(tools);

      var pop = document.createElement('div');
      pop.className = 'sq-pop';
      box.appendChild(pop);

      tools.addEventListener('click', function (ev) {
        var btn = ev.target.closest('[data-act]');
        if (!btn) { return; }
        ev.preventDefault();
        ev.stopPropagation();
        if (btn.getAttribute('data-act') === 'phrases') {
          var items = phrases.map(function (p) {
            var text = typeof p === 'string' ? p : p.text;
            return { label: text, actions: [{ name: '插入', run: function () { insertText(ce, text); } }] };
          });
          showPop(pop, items);
        } else {
          var list = readStash();
          var items2 = [{ label: '＋ 暂存当前输入', actions: [{ name: '保存', run: function () {
            var text = (ce.innerText || '').trim();
            if (!text) { return; }
            list.push({ ts: Date.now(), text: text });
            writeStash(list);
            ce.innerHTML = '';
          } }] }];
          list.slice().reverse().forEach(function (entry, idx) {
            items2.push({
              label: entry.text.slice(0, 60),
              actions: [
                { name: '恢复', run: function () { insertText(ce, entry.text); } },
                { name: '删除', run: function () {
                    var all = readStash();
                    all.splice(all.length - 1 - idx, 1);
                    writeStash(all);
                  } }
              ]
            });
          });
          showPop(pop, items2);
        }
      });

      document.addEventListener('mousedown', function (ev) {
        if (!pop.contains(ev.target) && !tools.contains(ev.target)) { pop.style.display = 'none'; }
      });
      updateBadge();
      return true;
    }

    function startEnhanceObservers() {
      if (window.__sqAutoObserver) { return; }
      if (!(flags.auto_approve || flags.auto_continue)) { return; }
      window.__sqAutoStats = { approved: 0, continued: 0 };
      var approveRe = /^(允许|同意|允许一次|允许本次|确认|继续)$/;
      var retryRe = /^(重试|重新生成|继续生成|Retry)$/i;
      var pending = null;
      window.__sqAutoObserver = new MutationObserver(function () {
        if (pending) { return; }
        pending = setTimeout(function () {
          pending = null;
          var nodes = document.querySelectorAll('button,[role="button"]');
          for (var i = 0; i < nodes.length; i++) {
            var b = nodes[i];
            var text = (b.textContent || '').trim();
            if (b.disabled) { continue; }
            if (flags.auto_approve && approveRe.test(text)) {
              b.click();
              window.__sqAutoStats.approved++;
              return;
            }
            if (flags.auto_continue && retryRe.test(text)) {
              b.click();
              window.__sqAutoStats.continued++;
              return;
            }
          }
        }, 900);
      });
      window.__sqAutoObserver.observe(document.body, { childList: true, subtree: true });
    }

    // ------------------------------------------------------------ 主题
    var theme = %(theme)s;
    var THEMES = {
      aurora: 'hue-rotate(120deg) saturate(1.15)',
      ocean: 'hue-rotate(165deg) saturate(1.12)',
      amber: 'hue-rotate(-55deg) saturate(1.18)',
      mono: 'saturate(0) contrast(1.02)'
    };
    function applyTheme() {
      var root = document.getElementById('root') || document.querySelector('body > div');
      if (!root) { return false; }
      root.style.filter = THEMES[theme] || '';
      return true;
    }
    applyTheme();

    // ------------------------------------------------------------ 壁纸层
    var wallpaper = %(wallpaper)s;
    var WALLPAPERS = {
      aurora: 'linear-gradient(135deg, rgba(124,92,255,.30), rgba(34,211,238,.18), rgba(124,92,255,.05))',
      warm: 'linear-gradient(135deg, rgba(255,164,80,.26), rgba(255,92,122,.16), rgba(255,214,120,.06))',
      forest: 'linear-gradient(135deg, rgba(52,211,153,.24), rgba(34,140,180,.16), rgba(20,60,40,.04))'
    };
    function applyWallpaper() {
      var layer = document.getElementById('super-qoder-wallpaper');
      var bg = WALLPAPERS[wallpaper];
      if (!bg) { if (layer) { layer.remove(); } return true; }
      if (!layer) {
        layer = document.createElement('div');
        layer.id = 'super-qoder-wallpaper';
        layer.setAttribute('aria-hidden', 'true');
        layer.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483600;';
        document.body.appendChild(layer);
      }
      layer.style.background = bg;
      return true;
    }
    applyWallpaper();

    mountComposer();
    startEnhanceObservers();

    window.__superQoderInjected = true;
    return document.getElementById('super-qoder-nav') ? 'injected' : 'no-anchor';
  } catch (err) {
    return 'ERR:' + (err && err.message ? err.message : String(err));
  }
})()
"""

CSS = r"""
#super-qoder-host { position: fixed; right: 20px; bottom: 20px; z-index: 2147483647;
  font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; }
#super-qoder-host .sq-card { display: none; flex-direction: column; width: 398px; height: 604px;
  max-height: 88vh; border-radius: 16px; overflow: hidden; background: #0b0d13;
  border: 1px solid rgba(255,255,255,.1); box-shadow: 0 24px 64px -18px rgba(0,0,0,.85); }
#super-qoder-host .sq-head { display: flex; align-items: center; justify-content: space-between;
  padding: 9px 12px; background: #12141c; border-bottom: 1px solid rgba(255,255,255,.07);
  cursor: move; user-select: none; }
#super-qoder-host .sq-title { font-size: 12.5px; color: #dfe3f2; letter-spacing: .2px; }
#super-qoder-host .sq-min { width: 22px; height: 22px; border-radius: 7px; display: flex;
  align-items: center; justify-content: center; color: #8b91a7; cursor: pointer; font-size: 15px;
  line-height: 1; }
#super-qoder-host .sq-min:hover { background: rgba(255,255,255,.08); color: #fff; }
#super-qoder-host .sq-frame { flex: 1; width: 100%; border: 0; background: #080910; }

.sq-composer-tools { position: absolute; top: 6px; right: 8px; display: flex; gap: 6px; z-index: 30; }
.sq-composer-tools .sq-tool { display: inline-flex; align-items: center; gap: 4px; height: 22px;
  padding: 0 8px; border-radius: 7px; border: 1px solid rgba(255,255,255,.12);
  background: rgba(255,255,255,.05); color: #b9bfd4; font-size: 11.5px; cursor: pointer; font-family: inherit; }
.sq-composer-tools .sq-tool:hover { color: #fff; border-color: rgba(255,255,255,.22); }
.sq-composer-tools .sq-badge { display: none; align-items: center; justify-content: center;
  min-width: 14px; height: 14px; padding: 0 4px; border-radius: 999px; font-size: 10px;
  background: #7c5cff; color: #fff; }
.sq-pop { display: none; position: absolute; right: 8px; bottom: 34px; width: 320px; max-height: 260px;
  overflow: auto; padding: 6px; border-radius: 12px; z-index: 40;
  background: #14161f; border: 1px solid rgba(255,255,255,.12); box-shadow: 0 18px 40px -18px rgba(0,0,0,.9); }
.sq-pop-row { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border-radius: 8px; }
.sq-pop-row:hover { background: rgba(255,255,255,.05); }
.sq-pop-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  color: #d6dbea; font-size: 12px; }
.sq-pop-btn { height: 22px; padding: 0 8px; border-radius: 6px; font-size: 11px; cursor: pointer;
  border: 1px solid rgba(255,255,255,.12); background: rgba(255,255,255,.04); color: #b9bfd4; font-family: inherit; }
.sq-pop-btn:hover { color: #fff; border-color: rgba(255,255,255,.24); }
.sq-pop-empty { padding: 10px; color: #6b7186; font-size: 12px; text-align: center; }
"""

NAV_ITEM = """
<div class="group/sidebar-nav-item relative squircle-lg" id="super-qoder-nav" data-sq-ver="2">
  <span class="pointer-events-none absolute inset-0 rounded-[inherit] [corner-shape:inherit]" aria-hidden="true" style="background-color: var(--q161c53); opacity: 0; transform: scale(0.96);"></span>
  <a id="super-qoder-nav-link" role="button" tabindex="0" aria-label="super-qoder"
     class="relative z-[1] flex h-7 items-center gap-2 px-2 text-[13px] leading-4 text-text transition-colors hover:text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-border squircle-lg">
    <span class="grid size-4 shrink-0 place-items-center" aria-hidden="true">
      <span style="width:15px;height:15px;border-radius:4px;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#7c5cff,#4f6de5 55%,#22d3ee 140%);box-shadow:0 1px 4px rgba(124,92,255,.45)">
        <svg viewBox="0 0 24 24" width="9" height="9" fill="#fff" xmlns="http://www.w3.org/2000/svg"><path d="M13.2 2 4.8 13.4h5.6L10 22l9-12.1h-5.9L13.2 2Z"/></svg>
      </span>
    </span>
    <span class="min-w-0 flex-1 truncate">super-qoder</span>
  </a>
</div>
"""

CARD_HTML = """
<div class="sq-card">
  <div class="sq-head"><span class="sq-title">super-qoder</span><span class="sq-min" title="收起">—</span></div>
  <iframe class="sq-frame" src="__URL__" referrerpolicy="no-referrer"></iframe>
</div>
"""


def _script(url: str, phrases: list | None = None, flags: dict | None = None,
            theme: str = "default", wallpaper: str = "none") -> str:
    card = CARD_HTML.replace("__URL__", url.replace("&", "&amp;").replace('"', "&quot;"))
    return BUILD_SCRIPT % {
        "url": json.dumps(url),
        "nav": json.dumps(NAV_ITEM),
        "card": json.dumps(card),
        "css": json.dumps(CSS),
        "phrases": json.dumps(phrases or [], ensure_ascii=False),
        "flags": json.dumps(flags or {}, ensure_ascii=False),
        "theme": json.dumps(theme or "default"),
        "wallpaper": json.dumps(wallpaper or "none"),
    }


def _matching_pages(port: int, scheme: str | None = None) -> list:
    targets = cdp.targets(port)
    pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if scheme:
        pages = [p for p in pages if (p.get("url") or "").startswith(scheme)] or pages
    return pages


def _pick_page(port: int, scheme: str | None = None) -> dict | None:
    pages = _matching_pages(port, scheme)
    return pages[0] if pages else None


def _inject_page(page: dict, script: str) -> tuple:
    session = cdp.CDP(page["webSocketDebuggerUrl"], timeout=25)
    try:
        try:
            session.call("Page.enable")
            session.call("Runtime.enable")
            session.call("Page.addScriptToEvaluateOnNewDocument", {"source": script})
        except cdp.CdpError:
            pass
        result = session.eval(script)
        mounted = session.eval(
            "!!(document.getElementById('super-qoder-host') && document.getElementById('super-qoder-nav'))")
        return result, bool(mounted), None
    except Exception as exc:  # noqa: BLE001
        return None, False, exc
    finally:
        try:
            session.close()
        except Exception:  # noqa: BLE001
            pass


def current_script(url: str | None = None) -> str:
    """按当前设置（短语、增强开关）生成注入脚本。"""
    settings = store.load_settings()
    args = (settings.get("phrases") or [], settings.get("enhance") or {}, settings.get("theme") or "default", settings.get("wallpaper") or "none")
    if url is None:
        return _script("about:blank", *args)
    return _script(url, *args)


def _attach(port: int, url: str, scheme: str, attempts: int = 4) -> tuple:
    """给该端口上的每个窗口都注入；窗口可能多开，也可能刚启动还没就绪。"""
    script = current_script(url)
    last = None
    pages = []
    for _ in range(attempts):
        pages = _matching_pages(port, scheme)
        if pages:
            break
        time.sleep(1.5)

    mounted_count = 0
    result = None
    for page in pages:
        for attempt in range(2):
            res, mounted, err = _inject_page(page, script)
            result = res if res is not None else result
            if mounted:
                mounted_count += 1
                break
            last = err or res
            time.sleep(1.0)

    return {"pages": len(pages), "mounted": mounted_count, "result": result}, mounted_count > 0, last


def inject(site: str = "global", relaunch: bool = True, port: int | None = None) -> dict:
    """确保 Qoder 带调试端口运行并注入面板。"""
    meta = SITES[site]
    panel_port, token = _panel_endpoint()
    url = "http://127.0.0.1:%d/?t=%s&embed=1" % (panel_port, token)

    live_port = detect_port(site)
    relaunched = False
    if not live_port:
        if not relaunch:
            raise RuntimeError("%s 没有以调试端口运行（需要重启一次）" % meta["label"])
        if is_running(site):
            close_site(site)
        live_port = launch(site, port or meta["port"])
        relaunched = True

    info, mounted, error = _attach(live_port, url, meta.get("scheme", ""))
    if error and not mounted:
        raise RuntimeError("注入失败：%s" % error)

    store.log_line("inject %s port=%d panel=%d pages=%d mounted_windows=%d"
                   % (site, live_port, panel_port, info["pages"], info["mounted"]))
    return {
        "site": site,
        "label": meta["label"],
        "port": live_port,
        "panel_port": panel_port,
        "relaunched": relaunched,
        "result": info["result"],
        "mounted": bool(mounted),
        "pages": info["pages"],
        "windows": info["mounted"],
    }
