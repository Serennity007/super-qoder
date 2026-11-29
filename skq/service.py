"""业务层：把登录态、活动接口、历史记录拼成面板要的数据。"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from . import api, auth, store

SITE_ORDER = ("cn", "global")
TZ_CN = timezone(timedelta(hours=8))


def _next_window_start(now: float | None = None) -> float:
    """下一个活动刷新点：UTC+8 每天 10:00。"""
    moment = datetime.now(TZ_CN) if now is None else datetime.fromtimestamp(now, TZ_CN)
    target = moment.replace(hour=10, minute=0, second=0, microsecond=0)
    if moment >= target:
        target += timedelta(days=1)
    return target.timestamp()


def _status_text(status: str, claimable: int, claimed: int) -> str:
    if status == "claimed":
        return "本轮已领取 %s Credits" % (claimed or "")
    if status == "claimable":
        return "可领取 %s Credits" % (claimable or "")
    if status == "none":
        return "本轮服务端未下发活动"
    if status == "expired":
        return "登录态已过期，请重新登录客户端"
    if status == "offline":
        return "未检测到客户端登录态"
    return "查询失败"


def site_state(site: str) -> dict:
    """单个站点状态，永不抛异常——失败也返回可展示的结构。"""
    label = auth.SITES[site]["label"]
    base = {
        "site": site,
        "label": label,
        "ok": False,
        "status": "error",
        "user": "",
        "uid": "",
        "dir": "",
        "expires_at": "",
        "token_expired": False,
        "claimable_credits": 0,
        "claimed_credits": 0,
        "window": "",
        "window_end": None,
        "next_window": _next_window_start(),
        "error": "",
        "checked_at": time.time(),
    }
    try:
        info = api.status(site)
    except auth.AuthError as exc:
        base.update(status="offline", error=str(exc))
        base["status_text"] = _status_text("offline", 0, 0)
        return base
    except api.ApiError as exc:
        status = "expired" if exc.status == 401 else "error"
        base.update(status=status, error=str(exc), token_expired=exc.status == 401)
        base["status_text"] = _status_text(status, 0, 0)
        return base
    except Exception as exc:  # noqa: BLE001 - 面板不能因为一个站点崩掉
        base.update(error="%s: %s" % (type(exc).__name__, exc))
        base["status_text"] = _status_text("error", 0, 0)
        return base

    if info["claimable"]:
        status = "claimable"
    elif info["claimed"]:
        status = "claimed"
    else:
        status = "none"

    base.update(
        ok=True,
        status=status,
        user=info.get("user") or "",
        uid=info.get("uid") or "",
        dir=info.get("dir") or "",
        expires_at=info.get("expires_at") or "",
        token_expired=bool(info.get("token_expired")),
        claimable_credits=info.get("claimable_credits") or 0,
        claimed_credits=info.get("claimed_credits") or 0,
        window=info.get("window") or "",
        window_end=info.get("window_end"),
        campaigns=info.get("campaigns") or 0,
    )
    base["status_text"] = _status_text(status, base["claimable_credits"], base["claimed_credits"])

    today = store.today_claimed(site)
    base["today_credits"] = (today or {}).get("credits") or 0
    base["today_ts"] = (today or {}).get("ts")
    return base


def state() -> dict:
    settings = store.load_settings()
    sites = [site_state(s) for s in settings.get("sites", SITE_ORDER)]
    from . import accounts, power, stats

    return {
        "app": "super-qoder",
        "now": time.time(),
        "settings": settings,
        "sites": sites,
        "history": list(reversed(store.load_history()[-40:])),
        "log": store.tail_log(30),
        "next_window": _next_window_start(),
        "accounts": accounts.list_accounts(),
        "keep_awake": power.status(),
        "phrases": settings.get("phrases") or [],
        "stats": stats.daily(14),
    }


def _record(site: str, label: str, ok: bool, credits: float, message: str,
            campaign: str = "", status: str = "", keep: bool = True) -> dict:
    """写一条结果。keep=False 只写运行日志，不进"领取记录"（空跑不占版面）。"""
    entry = {
        "ts": time.time(),
        "site": site,
        "label": label,
        "ok": ok,
        "credits": credits,
        "message": message,
        "campaign": campaign,
        "status": status,
    }
    if keep:
        store.append_history(entry)
    if not ok:
        try:
            from . import notify

            notify.send_failure("super-qoder 领取失败", message[:300])
        except Exception:  # noqa: BLE001 - 推送失败不影响领取结果
            pass
    store.log_line("%s %s %s" % (site, "OK" if ok else "FAIL", message))
    return entry


def claim_site(site: str) -> dict:
    """领取单个站点本轮可领的活动（幂等）。"""
    label = auth.SITES[site]["label"]
    try:
        session = auth.load_session(site)
    except auth.AuthError as exc:
        return _record(site, label, False, 0, str(exc), status="offline")

    if auth.token_expired(session):
        return _record(site, label, False, 0,
                       "登录态已过期，请打开 %s 重新登录" % label, status="expired")

    try:
        info = api.analyze(api.campaigns(session))
    except api.ApiError as exc:
        return _record(site, label, False, 0, str(exc), status="expired" if exc.status == 401 else "error")

    todo = info["claimable"]
    if not todo:
        if info["claimed"]:
            row = info["claimed"][0]
            return _record(site, label, True, 0,
                           "本轮已领取 %s Credits（无需重复领取）" % info["claimed_credits"],
                           campaign=row.get("campaignKey") or "", status="claimed", keep=False)
        return _record(site, label, True, 0, "本轮没有可领取的活动（服务端未下发）",
                       status="none", keep=False)

    total, done = 0, []
    for campaign in todo:
        cid = campaign.get("campaignId") or campaign.get("campaignKey")
        try:
            result = api.claim(session, cid)
        except api.ApiError as exc:
            msg = "领取失败：%s" % exc
            if done:
                msg += "（已领到 %s Credits）" % total
            return _record(site, label, False, total, msg,
                           campaign=str(cid), status="error")
        amount = result.get("amount")
        if amount is None:
            benefit = campaign.get("benefit") if isinstance(campaign.get("benefit"), dict) else {}
            amount = benefit.get("amount") or 0
        total += amount or 0
        done.append(campaign.get("campaignKey") or str(cid))

    return _record(site, label, True, total,
                   "成功领取 %s Credits（%s）" % (total, "、".join(done)),
                   campaign=", ".join(done), status="claimable")


def claim_all() -> list:
    """两个站点并发领（不同客户端，互不影响）。"""
    from concurrent.futures import ThreadPoolExecutor

    settings = store.load_settings()
    sites = [site for site in settings.get("sites", SITE_ORDER) if site in auth.SITES]
    if len(sites) <= 1:
        return [claim_site(site) for site in sites]
    with ThreadPoolExecutor(max_workers=len(sites)) as pool:
        return list(pool.map(claim_site, sites))
