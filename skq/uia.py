"""模型管理：通过 CDP 操作 Qoder 的模型选择器（列表 / 切换）。

Qoder 的模型菜单是 React 弹层，必须发完整指针事件才会展开；而且它不在
body 的固定位置，只能按「点击后新增的、高度超过 150px 的子节点」来认。
"""

from __future__ import annotations

import json
import re
import time

from . import cdp, inject

SEND_JS = (
    '(function(){var b=Array.from(document.querySelectorAll("button")).filter(function(x){'
    'return /Qwen|Max|Auto|Flash/i.test(x.textContent||"")})[0];'
    'if(!b)return "no-model-button";'
    'window.__sqBefore=document.body.children.length;'
    'window.__sqMenuEl=null;'
    '["pointerdown","mousedown","pointerup","mouseup","click"].forEach(function(t){'
    'b.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window}))});'
    'return "sent"})()'
)

FIND_JS = (
    '(function(){var before=window.__sqBefore||0;'
    'for(var i=before;i<document.body.children.length;i++){'
    'var el=document.body.children[i];'
    'if(el.getBoundingClientRect().height>150){window.__sqMenuEl=el;return "opened"}}'
    'return "no-menu"})()'
)

LIST_JS = '(function(){var m=window.__sqMenuEl;return m?(m.innerText||""):""})()'
CURRENT_JS = (
    '(function(){var b=Array.from(document.querySelectorAll("button")).filter(function(x){'
    'return /Qwen|Max|Auto|Flash/i.test(x.textContent||"")})[0];'
    'return b?(b.textContent||"").trim():""})()'
)
CLICK_JS = (
    '(function(name){var m=window.__sqMenuEl;if(!m)return "no-menu";'
    'var items=m.querySelectorAll("[role=menuitem]");'
    'for(var i=0;i<items.length;i++){'
    'var label=items[i].querySelector("[data-model-label=true]");'
    'if(label&&(label.textContent||"").trim()===name){'
    '["pointerdown","mousedown","pointerup","mouseup","click"].forEach(function(t){'
    'items[i].dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window}))});'
    'return "clicked"}}'
    'return "not-found"})'
)

CLOSE_JS = (
    '(function(){document.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true}));'
    'window.__sqMenuEl=null;return "closed"})()'
)

SKIP = {"new", "free", "auto", "pro", "max", "beta"}
BADGE = re.compile(r"^(\d+(\.\d+)?[x×]|new|free|auto|beta)$", re.I)


def _session(site: str):
    meta = inject.SITES[site]
    port = inject.detect_port(site)
    if not port:
        raise RuntimeError("%s 没有以调试端口运行" % meta["label"])
    page = inject._pick_page(port, meta.get("scheme", ""))
    if not page:
        raise RuntimeError("找不到可操作的页面")
    session = cdp.CDP(page["webSocketDebuggerUrl"], timeout=20)
    return session, meta


def parse_models(text: str) -> list:
    """菜单 innerText 里混着时间、倍率、New/Free 标签，这里挑出模型名。"""
    names, seen = [], set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or BADGE.match(line) or len(line) > 40:
            continue
        if not re.match(r"^[A-Za-z][A-Za-z0-9._\- ]*$", line):
            continue
        if line.lower() in SKIP or re.match(r"^\d", line):
            continue
        if line not in seen:
            seen.add(line)
            names.append(line)
    return names


def list_models(site: str = "cn") -> dict:
    session, meta = _session(site)
    try:
        current = session.eval(CURRENT_JS)
        session.eval(CLOSE_JS)   # 上一次可能没关干净，先收起来
        time.sleep(0.3)
        sent = session.eval(SEND_JS)
        if sent != "sent":
            return {"site": site, "label": meta["label"], "current": current,
                    "models": [], "error": sent}
        time.sleep(1.0)
        opened = session.eval(FIND_JS)
        if opened != "opened":
            return {"site": site, "label": meta["label"], "current": current,
                    "models": [], "error": opened}
        text = session.eval(LIST_JS)
        session.eval(CLOSE_JS)
    finally:
        session.close()
    models = parse_models(text)
    return {"site": site, "label": meta["label"], "current": current,
            "models": models, "raw": (text or "").strip()[:800]}


def switch_model(site: str, name: str) -> dict:
    session, meta = _session(site)
    try:
        before = session.eval(CURRENT_JS)
        session.eval(CLOSE_JS)
        time.sleep(0.3)
        if name and name in before:
            return {"site": site, "switched": False, "current": before, "note": "已经是这个模型"}
        sent = session.eval(SEND_JS)
        if sent != "sent":
            raise RuntimeError("找不到模型按钮：%s" % sent)
        time.sleep(1.0)
        opened = session.eval(FIND_JS)
        if opened != "opened":
            raise RuntimeError("模型菜单没打开：%s" % opened)
        result = session.eval(CLICK_JS + "(%s)" % json.dumps(name, ensure_ascii=False))
        time.sleep(1.2)
        session.eval(CLOSE_JS)
        after = session.eval(CURRENT_JS)
    finally:
        session.close()
    return {"site": site, "label": meta["label"], "clicked": result,
            "before": before, "current": after, "switched": name in (after or "")}
