"""Qoder 活动接口：查询 + 领取（幂等）。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .auth import SITES, load_session, token_expired

TIMEOUT = 20
RETRY_DELAYS = (3, 8, 20)

CLAIMABLE = "CLAIMABLE"
CLAIMED = "CLAIMED"


class ApiError(Exception):
    """接口调用失败；status 为 HTTP 码，0 表示网络错误。"""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def _headers(session: dict) -> dict:
    h = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "Qoder/claim",
        "Cosy-ClientType": "10",
        "Authorization": "Bearer %s" % session["token"],
    }
    mid = session.get("machine_id")
    if mid:
        h["Cosy-MachineId"] = mid
    return h


def _call(session: dict, path: str, base: str, method: str = "GET", retry: bool = True):
    url = base.rstrip("/") + path
    data = b"{}" if method == "POST" else None
    attempt = 0
    while True:
        req = urllib.request.Request(url, data=data, method=method, headers=_headers(session))
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                body = resp.read(1 << 20)
                code = resp.status
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(1 << 20)
            except OSError:
                body = b""
            code = exc.code
        except (urllib.error.URLError, OSError) as exc:
            if retry and attempt < len(RETRY_DELAYS):
                time.sleep(RETRY_DELAYS[attempt])
                attempt += 1
                continue
            raise ApiError("网络不可达：%s" % exc) from None

        parsed = _parse(body)
        if code == 0 or code == 429 or 500 <= code < 600:
            if retry and attempt < len(RETRY_DELAYS):
                time.sleep(RETRY_DELAYS[attempt])
                attempt += 1
                continue
        return code, parsed


def _parse(body: bytes):
    text = body.decode("utf-8", "replace")
    try:
        return json.loads(text)
    except ValueError:
        return text


def _friendly(code: int, payload, action: str) -> ApiError:
    detail = payload
    if isinstance(payload, dict):
        detail = payload.get("message") or payload.get("code") or payload
    detail = str(detail)[:160]
    if code == 401:
        return ApiError("登录态已失效，请打开 %s 重新登录" % action, 401)
    if code == 403:
        return ApiError("没有领取资格（403）：活动要求试用期 / 个人付费订阅 / 会员卡", 403)
    return ApiError("%s失败：HTTP %s %s" % (action, code, detail), code)


def campaigns(session: dict, base: str | None = None, retry: bool = True) -> dict:
    base = base or SITES[session["site"]]["api_base"]
    code, payload = _call(session, "/sash/api/v1/me/campaigns", base, retry=retry)
    if code != 200 or not isinstance(payload, dict):
        raise _friendly(code, payload, "查询活动")
    rows = payload.get("campaigns")
    return {
        "campaigns": rows if isinstance(rows, list) else [],
        "show_campaign": payload.get("showCampaign"),
        "claimable": payload.get("claimable"),
    }


def claim(session: dict, campaign_id: str, base: str | None = None) -> dict:
    base = base or SITES[session["site"]]["api_base"]
    path = "/sash/api/v1/me/campaigns/%s/claim" % urllib.parse.quote(str(campaign_id), safe="")
    code, payload = _call(session, path, base, method="POST", retry=False)
    data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
    if code != 200 or not isinstance(data, dict) or data.get("status") != CLAIMED:
        if code == 200 and isinstance(data, dict):
            raise ApiError("领取返回 status=%s" % data.get("status"), code)
        raise _friendly(code, payload, "领取")
    benefit = data.get("benefit") if isinstance(data.get("benefit"), dict) else {}
    return {
        "status": data.get("status"),
        "amount": benefit.get("amount"),
        "replayed": bool(data.get("replayed")),
    }


def _ts(value) -> float | None:
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e12 else float(value)
    return None


def analyze(payload: dict, now: float | None = None) -> dict:
    """把活动列表整理成面板需要的样子。"""
    now = time.time() if now is None else now
    rows = [c for c in payload.get("campaigns", []) if isinstance(c, dict)]
    benefit = [c for c in rows if c.get("actionType") == "CLAIM_BENEFIT"]

    def active(c):
        start, end = _ts(c.get("startAt")), _ts(c.get("endAt"))
        return (start is None or now >= start) and (end is None or now < end)

    live = [c for c in benefit if active(c)]
    todo = [c for c in live if c.get("claimStatus") == CLAIMABLE]
    done = [c for c in live if c.get("claimStatus") == CLAIMED]

    def amount(c):
        b = c.get("benefit") if isinstance(c.get("benefit"), dict) else {}
        a = b.get("amount")
        return a if isinstance(a, (int, float)) else None

    next_end = None
    for c in live:
        end = _ts(c.get("endAt"))
        if end and (next_end is None or end < next_end):
            next_end = end

    return {
        "campaigns": len(rows),
        "claimable": todo,
        "claimed": done,
        "claimable_credits": sum(amount(c) or 0 for c in todo) if todo else 0,
        "claimed_credits": sum(amount(c) or 0 for c in done) if done else 0,
        "window_end": next_end,
        "window": _window(live[0]) if live else "",
        "raw_active": [{"id": c.get("campaignKey") or c.get("campaignId"),
                        "credits": amount(c),
                        "status": c.get("claimStatus")} for c in live],
    }


def _window(c: dict) -> str:
    def fmt(v):
        t = _ts(v)
        return time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "?"
    return "%s ~ %s" % (fmt(c.get("startAt")), fmt(c.get("endAt")))


def status(site: str, base: str | None = None) -> dict:
    """查询单个站点：登录态 + 活动概况。"""
    session = load_session(site)
    if token_expired(session):
        raise ApiError("登录态已过期，请打开 %s 重新登录" % session["label"], 401)
    info = analyze(campaigns(session, base))
    return {
        "site": site,
        "label": session["label"],
        "user": session["user"],
        "uid": session["uid"],
        "dir": session["dir"],
        "expires_at": session["expires_at"],
        "token_expired": token_expired(session),
        **info,
    }
