"""Parsers for CoinGecko onchain payloads.

Shapes follow the CoinGecko onchain API docs. Every field access is
defensive (.get with defaults) because the API omits fields it does not
have. These parsers are unit-tested offline against fixtures in
tests/fixtures/ so the code paths are verified even without an API key.
"""

from __future__ import annotations


def parse_onchain_token(payload: dict) -> dict:
    """Parse GET /onchain/networks/solana/tokens/{address}."""
    data = payload.get("data") or {}
    attrs = data.get("attributes") or {}
    links = []
    for key in ("websites",):
        links.extend(attrs.get(key) or [])
    return {
        "mint": attrs.get("address"),
        "name": attrs.get("name"),
        "symbol": attrs.get("symbol"),
        "decimals": attrs.get("decimals"),
        "image_url": attrs.get("image_url"),
        "description": attrs.get("description"),
        "websites": attrs.get("websites") or [],
        "twitter_handle": attrs.get("twitter_handle"),
        "telegram_handle": attrs.get("telegram_handle"),
        "discord_url": attrs.get("discord_url"),
        "coingecko_coin_id": attrs.get("coingecko_coin_id"),
        "gt_score": attrs.get("gt_score"),
        "links": links,
    }


def parse_onchain_pools(payload: dict) -> list[dict]:
    """Parse GET /onchain/networks/solana/tokens/{address}/pools."""
    pools = []
    for item in payload.get("data") or []:
        attrs = item.get("attributes") or {}
        rel = item.get("relationships") or {}
        dex = (rel.get("dex") or {}).get("data") or {}
        vol = attrs.get("volume_usd") or {}
        chg = attrs.get("price_change_percentage") or {}
        txns = attrs.get("transactions") or {}
        h24 = txns.get("h24") or {}
        pools.append(
            {
                "pool_address": attrs.get("address"),
                "name": attrs.get("name"),
                "dex": dex.get("id"),
                "created_at": attrs.get("pool_created_at"),
                "fdv_usd": _num(attrs.get("fdv_usd")),
                "market_cap_usd": _num(attrs.get("market_cap_usd")),
                "reserve_usd": _num(attrs.get("reserve_in_usd")),
                # Same value under the key the report/scoring expect
                # (DexScreener pools use "liquidity_usd").
                "liquidity_usd": _num(attrs.get("reserve_in_usd")),
                "volume_24h_usd": _num(vol.get("h24")),
                "price_change_24h_pct": _num(chg.get("h24")),
                "txns_24h_buys": h24.get("buys"),
                "txns_24h_sells": h24.get("sells"),
                "base_price_usd": _num(attrs.get("base_token_price_usd")),
            }
        )
    pools.sort(key=lambda x: (x["reserve_usd"] or 0), reverse=True)
    return pools


def parse_onchain_ohlcv(payload: dict) -> list[dict]:
    """Parse GET /onchain/networks/solana/pools/{pool}/ohlcv/{timeframe}.

    Returns candles [{ts, open, high, low, close, volume}, ...] sorted by time.
    """
    data = payload.get("data") or {}
    attrs = data.get("attributes") or {}
    candles = []
    for row in attrs.get("ohlcv_list") or []:
        if len(row) < 6:
            continue
        candles.append(
            {
                "ts": row[0],
                "open": _num(row[1]),
                "high": _num(row[2]),
                "low": _num(row[3]),
                "close": _num(row[4]),
                "volume": _num(row[5]),
            }
        )
    candles.sort(key=lambda c: c["ts"])
    return candles


def parse_onchain_top_holders(payload: dict, total_supply: float | None = None) -> list[dict]:
    """Parse GET /onchain/networks/solana/tokens/{address}/top_holders.

    Real shape (verified live against the Analyst key):
    {"data": {"attributes": {"holders": [{rank, address, label, amount,
    percentage, value}, ...]}}}. Also accepts the older list shape
    {"data": [{"attributes": {...}}, ...]} as a fallback.
    """
    data = payload.get("data") or {}
    if isinstance(data, dict):
        raw = (data.get("attributes") or {}).get("holders") or []
    else:
        raw = data
    holders = []
    for item in raw:
        if isinstance(item, dict) and "attributes" in item:
            attrs = item.get("attributes") or {}
        elif isinstance(item, dict):
            attrs = item
        else:
            continue
        pct = _num(attrs.get("percentage"))
        if pct is None and total_supply and attrs.get("amount") is not None:
            try:
                pct = float(attrs["amount"]) / float(total_supply) * 100.0
            except (TypeError, ValueError, ZeroDivisionError):
                pct = None
        holders.append(
            {
                "address": attrs.get("address"),
                "amount": attrs.get("amount"),
                "percentage": pct,
            }
        )
    holders.sort(key=lambda h: (h["percentage"] or 0), reverse=True)
    return holders


def _num(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
