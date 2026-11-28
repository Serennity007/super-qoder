"""领取统计：把历史按天聚合成图表数据。"""

from __future__ import annotations

import time
from collections import defaultdict

from . import store


def daily(days: int = 14) -> dict:
    """最近 N 天的每日领取（本地时区）。"""
    today = time.localtime()
    start = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1)) - (days - 1) * 86400

    buckets = defaultdict(lambda: {"credits": 0.0, "ok": 0, "fail": 0})
    by_site = defaultdict(float)
    total_credits = 0.0
    total_claims = 0
    for row in store.load_history():
        ts = row.get("ts") or 0
        if ts < start:
            continue
        day = time.strftime("%m-%d", time.localtime(ts))
        bucket = buckets[day]
        credits = row.get("credits") or 0
        if row.get("ok"):
            bucket["ok"] += 1
            bucket["credits"] += credits
            total_credits += credits
            total_claims += 1
            by_site[row.get("label") or row.get("site") or "?"] += credits
        else:
            bucket["fail"] += 1

    series = []
    for i in range(days - 1, -1, -1):
        stamp = time.mktime(today) - i * 86400
        key = time.strftime("%m-%d", time.localtime(stamp))
        info = buckets.get(key) or {"credits": 0, "ok": 0, "fail": 0}
        series.append({"day": key, **info})

    peak = max((item["credits"] for item in series), default=0) or 1
    for item in series:
        item["ratio"] = round(item["credits"] / peak, 3)

    return {
        "days": series,
        "total_credits": total_credits,
        "total_claims": total_claims,
        "by_site": [{"label": k, "credits": v} for k, v in sorted(by_site.items())],
        "peak": peak,
    }
