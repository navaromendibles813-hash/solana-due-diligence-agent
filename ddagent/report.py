"""Report model and rendering.

The report is a plain dict (JSON-serializable). Every section records
its data source so every number is traceable. The text rendering carries
the required "Data by CoinGecko API" attribution.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

ATTRIBUTION = "Data by CoinGecko API"


def fmt_usd(value) -> str:
    if value is None:
        return "n/a"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if value == 0:
        return "$0"
    if abs(value) >= 1_000_000_000:
        return f"${value / 1e9:.2f}B"
    if abs(value) >= 1_000_000:
        return f"${value / 1e6:.2f}M"
    if abs(value) >= 1_000:
        return f"${value / 1e3:.1f}K"
    if abs(value) >= 1:
        return f"${value:,.2f}"
    if abs(value) >= 0.01:
        return f"${value:,.4f}"
    # Sub-cent tokens (memecoins): show full decimals, no sci notation.
    return "$" + f"{value:.8f}".rstrip("0").rstrip(".")


def fmt_pct(value, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):+.{digits}f}%"
    except (TypeError, ValueError):
        return "n/a"


def fmt_mag(value, digits: int = 0) -> str:
    """Magnitude percent without a sign (volatility, drawdown)."""
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{digits}f}%"
    except (TypeError, ValueError):
        return "n/a"


def new_report() -> dict:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "attribution": ATTRIBUTION,
        "token": {},
        "price": {},
        "history": {},
        "liquidity": {},
        "holders": {},
        "risk_score": None,
        "verdict": None,
        "flags": [],
        "sources": [],
        "notes": [],
    }


def render_text(report: dict) -> str:
    t = report["token"]
    p = report["price"]
    h = report["history"]
    liq = report["liquidity"]
    hol = report["holders"]
    lines = []
    lines.append("=" * 64)
    lines.append(f"SOLANA TOKEN DUE DILIGENCE  —  {t.get('symbol') or '?'} ({t.get('name') or '?'})")
    lines.append(f"Mint: {t.get('mint') or 'n/a'}")
    lines.append(f"Generated: {report['generated_at']}  |  {ATTRIBUTION}")
    lines.append("=" * 64)
    lines.append("")
    score_txt = report["risk_score"] if report["risk_score"] is not None else "n/a"
    verdict_txt = report["verdict"] or "n/a"
    lines.append(f"RISK SCORE: {score_txt}/100  —  {verdict_txt}")
    for f in report["flags"]:
        mark = {"high": "[!!]", "medium": "[!]", "low": "[-]", "info": "[i]"}.get(
            f["severity"], "[?]"
        )
        lines.append(f"  {mark} {f['label']}: {f['detail']}")
    lines.append("")
    lines.append("--- Price & Market (CoinGecko) ---")
    lines.append(f"  Price:           {fmt_usd(p.get('price_usd'))}  ({fmt_pct(p.get('change_24h_pct'))} 24h)")
    lines.append(f"  Market cap:      {fmt_usd(p.get('market_cap_usd'))}")
    lines.append(f"  24h volume:      {fmt_usd(p.get('volume_24h_usd'))}")
    lines.append(f"  Total supply:    {p.get('total_supply') if p.get('total_supply') is not None else 'n/a'}")
    lines.append(f"  Circulating:     {p.get('circulating_supply') if p.get('circulating_supply') is not None else 'n/a'}")
    lines.append(f"  ATH:             {fmt_usd(p.get('ath_usd'))}  ({fmt_pct(p.get('ath_change_pct'))} from ATH)")
    lines.append("")
    lines.append(f"--- Price history ({h.get('days', 30)}d, CoinGecko) ---")
    lines.append(f"  {h.get('days', 30)}d return:      {fmt_pct(h.get('return_pct'))}")
    lines.append(f"  Volatility (ann.): {fmt_mag(h.get('volatility_annualized_pct'))}")
    lines.append(f"  Max drawdown:    {fmt_mag(h.get('max_drawdown_pct'), 1)}")
    lines.append("")
    lines.append(f"--- Liquidity (source: {liq.get('source', 'n/a')}) ---")
    lines.append(f"  Total liquidity: {fmt_usd(liq.get('total_usd'))}")
    lines.append(f"  24h DEX volume:  {fmt_usd(liq.get('volume_24h_usd'))}")
    age = liq.get("oldest_pool_age_days")
    lines.append(f"  Oldest pool age: {f'{age} days' if age is not None else 'n/a'}")
    for pool in (liq.get("top_pools") or [])[:5]:
        lines.append(
            f"  - {pool.get('dex') or '?'}: liq {fmt_usd(pool.get('liquidity_usd'))}, "
            f"vol24 {fmt_usd(pool.get('volume_24h_usd'))}, "
            f"chg24 {fmt_pct(pool.get('price_change_24h_pct'))}"
        )
    lines.append("")
    lines.append(f"--- Holders (source: {hol.get('source', 'n/a')}) ---")
    if hol.get("available"):
        lines.append(f"  Top holder:      {fmt_pct(hol.get('top_holder_pct'))}")
        lines.append(f"  Top 10 combined: {fmt_pct(hol.get('top10_pct'))}")
        for hh in (hol.get("top") or [])[:5]:
            lines.append(f"  - {str(hh.get('address'))[:12]}...  {fmt_pct(hh.get('percentage'))}")
    else:
        lines.append(f"  {hol.get('note', 'Holder data unavailable.')}")
    lines.append("")
    for note in report.get("notes", []):
        lines.append(f"Note: {note}")
    lines.append("")
    lines.append(f"Sources: {', '.join(report.get('sources', []))}")
    lines.append(ATTRIBUTION)
    lines.append("This report is a data heuristic, not financial advice.")
    return "\n".join(lines)


def render_json(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False)
