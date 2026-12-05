"""Metrics and heuristic risk scoring.

Every number in the report is computed from fetched data; the risk score
is a transparent heuristic (flags are listed with their reasons), not a
financial recommendation.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone


def compute_history_metrics(prices: list[list]) -> dict:
    """prices: [[ts_ms, price], ...] from market_chart. Returns metrics.

    market_chart is requested with interval=daily, so points are daily
    closes and the sqrt(365) annualization is correct. coverage_days is
    the actual span covered (first to last point); for a token that
    launched recently it is shorter than the requested window.
    """
    valid = [(p[0], p[1]) for p in prices if p[1] is not None and p[1] > 0]
    closes = [v[1] for v in valid]
    coverage_days = (
        round((valid[-1][0] - valid[0][0]) / 86400000.0, 1) if len(valid) >= 2 else 0.0
    )
    if len(closes) < 2:
        return {
            "points": len(closes),
            "coverage_days": coverage_days,
            "return_pct": None,
            "volatility_annualized_pct": None,
            "max_drawdown_pct": None,
        }
    ret = (closes[-1] / closes[0] - 1.0) * 100.0
    # Daily log returns -> annualized volatility (365d, crypto trades daily).
    log_rets = [math.log(closes[i + 1] / closes[i]) for i in range(len(closes) - 1)]
    mean = sum(log_rets) / len(log_rets)
    var = sum((r - mean) ** 2 for r in log_rets) / max(len(log_rets) - 1, 1)
    vol = math.sqrt(var) * math.sqrt(365.0) * 100.0
    # Max drawdown from a running peak.
    peak = closes[0]
    max_dd = 0.0
    for c in closes:
        peak = max(peak, c)
        dd = (peak - c) / peak * 100.0
        max_dd = max(max_dd, dd)
    return {
        "points": len(closes),
        "coverage_days": coverage_days,
        "return_pct": round(ret, 2),
        "volatility_annualized_pct": round(vol, 1),
        "max_drawdown_pct": round(max_dd, 1),
    }


def oldest_pool_age_days(pools: list[dict]) -> float | None:
    """Age of the oldest pool in days. Pools carry created_at (ISO or ms)."""
    oldest = None
    for p in pools:
        ts = p.get("created_at_ms") or p.get("created_at")
        if ts is None:
            continue
        try:
            if isinstance(ts, (int, float)):
                dt = datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc)
            else:
                dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            oldest = dt if oldest is None or dt < oldest else oldest
        except (ValueError, TypeError, OSError):
            continue
    if oldest is None:
        return None
    return round((datetime.now(timezone.utc) - oldest).total_seconds() / 86400.0, 1)


def score_risk(ctx: dict) -> tuple[int, str, list[dict]]:
    """Heuristic 0-100 score (higher = lower risk) + verdict + flags.

    ctx keys (all optional): total_liquidity_usd, volatility_pct,
    return_30d_pct, ath_change_pct, volume_mcap_ratio_pct,
    top_holder_pct, top10_pct, oldest_pool_age_days, has_website,
    has_twitter, holders_available.
    Flags are (severity, label, detail) dicts; each deducts points.
    """
    score = 100
    flags: list[dict] = []
    days = ctx.get("days", 30)

    def deduct(points: int, severity: str, label: str, detail: str):
        nonlocal score
        score -= points
        flags.append({"severity": severity, "label": label, "detail": detail})

    liq = ctx.get("total_liquidity_usd")
    if liq is not None:
        if liq < 50_000:
            deduct(25, "high", "Very low liquidity",
                   f"Total DEX liquidity ${liq:,.0f} — thin books, high slippage risk.")
        elif liq < 250_000:
            deduct(12, "medium", "Low liquidity",
                   f"Total DEX liquidity ${liq:,.0f}.")
    else:
        flags.append({"severity": "info", "label": "Liquidity unknown",
                      "detail": "No pool data available for this token."})

    vol = ctx.get("volatility_pct")
    if vol is not None:
        if vol > 200:
            deduct(15, "high", "Extreme volatility",
                   f"Annualized volatility {vol:.0f}% over the last {days} days.")
        elif vol > 100:
            deduct(8, "medium", "High volatility",
                   f"Annualized volatility {vol:.0f}% over the last {days} days.")

    ret = ctx.get("return_30d_pct")
    if ret is not None:
        if ret < -50:
            deduct(12, "medium", f"Sharp {days}-day decline",
                   f"Price down {ret:.1f}% over the last {days} days.")
        elif ret < -25:
            deduct(8, "medium", f"Steep {days}-day decline",
                   f"Price down {ret:.1f}% over the last {days} days.")

    ath = ctx.get("ath_change_pct")
    if ath is not None and ath < -90:
        deduct(15, "medium", "Far below all-time high",
               f"Price is {ath:.1f}% below its all-time high.")

    ratio = ctx.get("volume_mcap_ratio_pct")
    if ratio is not None and ratio < 1.0:
        deduct(8, "medium", "Low trading interest",
               f"24h volume is only {ratio:.2f}% of market cap.")

    top1 = ctx.get("top_holder_pct")
    if top1 is not None and top1 > 20:
        deduct(15, "high", "Top holder concentration",
               f"Largest holder owns {top1:.1f}% of supply.")
    top10 = ctx.get("top10_pct")
    if top10 is not None and top10 > 50:
        deduct(12, "high", "Holder concentration",
               f"Top 10 holders own {top10:.1f}% of supply.")
    if not ctx.get("holders_available", False):
        flags.append({"severity": "info", "label": "Holder data unavailable",
                      "detail": ctx.get("holders_unavailable_reason")
                      or "Holder concentration needs a CoinGecko API key."})

    age = ctx.get("oldest_pool_age_days")
    if age is not None and age < 7:
        deduct(12, "medium", "Very new token",
               f"Oldest pool is only {age:.1f} days old.")
    elif age is not None and age < 30:
        deduct(5, "low", "Recently launched",
               f"Oldest pool is {age:.1f} days old.")

    if not ctx.get("has_website") and not ctx.get("has_twitter"):
        deduct(5, "low", "No public links",
               "No website or social links found for this token.")

    score = max(0, min(100, score))
    verdict = "LOWER RISK" if score >= 70 else ("MODERATE RISK" if score >= 40 else "HIGH RISK")
    return score, verdict, flags
