"""DexScreener fallback client.

Used ONLY as a fallback for DEX pool data when no CoinGecko API key is
configured (CoinGecko's onchain endpoints need a key). When a key IS
configured, CoinGecko onchain is the primary source and this module is
not used. Every value coming from here is labelled with its source in
the report, so numbers stay traceable.

Free, no key, no account: https://api.dexscreener.com/latest/dex/tokens/{mint}
"""

from __future__ import annotations

import time

import requests

DEXSCREENER_BASE = "https://api.dexscreener.com/latest/dex"


class DexScreenerError(Exception):
    pass


def fetch_pairs(mint: str, timeout: int = 20) -> list[dict]:
    """Return normalized pool dicts for a mint, sorted by liquidity desc."""
    try:
        resp = requests.get(f"{DEXSCREENER_BASE}/tokens/{mint}", timeout=timeout)
    except requests.RequestException as exc:
        raise DexScreenerError(f"DexScreener request failed: {exc}") from exc
    if resp.status_code == 429:
        time.sleep(5)
        try:
            resp = requests.get(f"{DEXSCREENER_BASE}/tokens/{mint}", timeout=timeout)
        except requests.RequestException as exc:
            raise DexScreenerError(f"DexScreener request failed: {exc}") from exc
    if resp.status_code != 200:
        raise DexScreenerError(f"DexScreener HTTP {resp.status_code}")
    data = resp.json()
    pairs = []
    for p in data.get("pairs") or []:
        if p.get("chainId") != "solana":
            continue
        liq = p.get("liquidity") or {}
        vol = p.get("volume") or {}
        chg = p.get("priceChange") or {}
        txns = p.get("txns") or {}
        h24 = txns.get("h24") or {}
        pairs.append(
            {
                "dex": p.get("dexId"),
                "pair_address": p.get("pairAddress"),
                "base_token": (p.get("baseToken") or {}).get("symbol"),
                "quote_token": (p.get("quoteToken") or {}).get("symbol"),
                "liquidity_usd": _to_float(liq.get("usd")),
                "volume_24h_usd": _to_float(vol.get("h24")),
                "price_usd": _to_float(p.get("priceUsd")),
                "price_change_24h_pct": _to_float(chg.get("h24")),
                "txns_24h_buys": h24.get("buys"),
                "txns_24h_sells": h24.get("sells"),
                "fdv_usd": _to_float(p.get("fdv")),
                "market_cap_usd": _to_float(p.get("marketCap")),
                "created_at_ms": p.get("pairCreatedAt"),
            }
        )
    pairs.sort(key=lambda x: (x["liquidity_usd"] or 0), reverse=True)
    return pairs


def _to_float(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
