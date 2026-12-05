"""Solana token due-diligence agent — CoinGecko × Solana (Long Tail)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Allow running from the repo root without installation.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ddagent.analyze import compute_history_metrics, oldest_pool_age_days, score_risk
from ddagent.coingecko import ApiKeyRequired, CoinGeckoClient, CoinGeckoError
from ddagent.dex import DexScreenerError, fetch_pairs
from ddagent.onchain import (
    parse_onchain_pools,
    parse_onchain_token,
    parse_onchain_top_holders,
)
from ddagent.report import new_report, render_json, render_text
from ddagent.resolve import ResolveError, resolve_token


def _load_dotenv() -> None:
    """Load KEY=VALUE pairs from a .env file (repo root, then cwd) into
    os.environ without overriding variables that are already set.
    Stdlib only — no python-dotenv dependency. This makes the README's
    `cp .env.example .env` step actually work."""
    for path in (Path(__file__).resolve().parent / ".env", Path.cwd() / ".env"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def build_report(user_input: str, days: int = 30, strict: bool = False) -> dict:
    """Run the full pipeline and return the report dict."""
    client = CoinGeckoClient()
    report = new_report()
    resolved = resolve_token(user_input, client)
    mint = resolved["mint"]
    coin_id = resolved.get("coin_id")
    report["token"]["mint"] = mint
    report["token"]["symbol"] = resolved.get("symbol")
    report["token"]["coin_id"] = coin_id

    # --- Identity + market data (CoinGecko, keyless-capable) ---
    price = client.token_price_solana(mint)
    if price is None and coin_id:
        # Safety net: a built-in mint may go stale (e.g. token migrated).
        # Re-resolve the mint from the CoinGecko coin page and retry once.
        try:
            detail = client.coin(coin_id)
            fresh = (detail.get("platforms") or {}).get("solana")
        except CoinGeckoError:
            fresh = None
        if fresh and fresh != mint:
            mint = fresh
            report["token"]["mint"] = mint
            report["notes"].append(
                f"Built-in mint for {resolved.get('symbol')} was stale; "
                "corrected via CoinGecko coin page."
            )
            price = client.token_price_solana(mint)
    if price is None:
        raise CoinGeckoError(f"CoinGecko has no price data for mint {mint}")
    report["price"] = {
        "price_usd": price.get("usd"),
        "change_24h_pct": price.get("usd_24h_change"),
        "market_cap_usd": price.get("usd_market_cap"),
        "volume_24h_usd": price.get("usd_24h_vol"),
        "source": "coingecko",
    }
    report["sources"].append("CoinGecko /simple/token_price/solana")

    coin = None
    if coin_id:
        try:
            coin = client.coin(coin_id)
        except CoinGeckoError:
            coin = None
    if coin:
        md = coin.get("market_data") or {}
        report["token"]["name"] = coin.get("name")
        report["token"]["symbol"] = (coin.get("symbol") or "").upper() or report["token"]["symbol"]
        links = coin.get("links") or {}
        report["token"]["links"] = {
            "homepage": (links.get("homepage") or [None])[0],
            "twitter": links.get("twitter_screen_name"),
            "telegram": links.get("telegram_channel_identifier"),
        }
        report["price"]["total_supply"] = md.get("total_supply")
        report["price"]["circulating_supply"] = md.get("circulating_supply")
        report["price"]["ath_usd"] = (md.get("ath") or {}).get("usd")
        report["price"]["ath_change_pct"] = (md.get("ath_change_percentage") or {}).get("usd")
        report["sources"].append(f"CoinGecko /coins/{coin_id}")
        # --- Price history (CoinGecko) ---
        try:
            chart = client.market_chart(coin_id, days=days)
            metrics = compute_history_metrics(chart.get("prices") or [])
            report["history"] = {**metrics, "days": days, "source": "coingecko"}
            report["sources"].append(f"CoinGecko /coins/{coin_id}/market_chart")
            cov = metrics.get("coverage_days")
            if cov is not None and cov < days - 1.0:
                report["notes"].append(
                    f"Price history covers only {cov} days (short history); "
                    f"return is over that window, not the full {days} days."
                )
        except CoinGeckoError as exc:
            report["notes"].append(f"Price history unavailable: {exc}")
            report["history"] = {"days": days, "source": "coingecko", "points": 0}
    else:
        report["notes"].append("No CoinGecko coin page matched; history skipped.")
        report["history"] = {"days": days, "source": "coingecko", "points": 0}

    # --- Onchain: CoinGecko onchain API when a key is configured ---
    onchain_ok = False
    pools: list[dict] = []
    pool_source = None
    if client.has_key:
        try:
            info = parse_onchain_token(client.onchain_token(mint))
            if info.get("name"):
                report["token"]["name"] = report["token"].get("name") or info["name"]
            if info.get("symbol"):
                report["token"]["symbol"] = report["token"].get("symbol") or info["symbol"]
            pools = parse_onchain_pools(client.onchain_token_pools(mint))
            onchain_ok = True
            pool_source = "coingecko-onchain"
            report["sources"].append("CoinGecko /onchain/networks/solana")
        except ApiKeyRequired:
            report["notes"].append("CoinGecko API key rejected; onchain data unavailable.")
        except CoinGeckoError as exc:
            report["notes"].append(f"CoinGecko onchain lookup failed: {exc}")
    else:
        report["notes"].append(
            "No CoinGecko API key configured (COINGECKO_API_KEY): "
            "onchain endpoints need a free Demo key; using DexScreener fallback for pools."
        )

    # --- Pools: DexScreener fallback when CoinGecko onchain is unavailable ---
    if not onchain_ok and not strict:
        try:
            dex_pairs = fetch_pairs(mint)
            pools = [
                {
                    "dex": p["dex"],
                    "pair_address": p["pair_address"],
                    "liquidity_usd": p["liquidity_usd"],
                    "volume_24h_usd": p["volume_24h_usd"],
                    "price_change_24h_pct": p["price_change_24h_pct"],
                    "created_at_ms": p["created_at_ms"],
                }
                for p in dex_pairs
            ]
            pool_source = "dexscreener-fallback"
            report["sources"].append("DexScreener /dex/tokens (pool fallback)")
            # Identity from the top pair when CoinGecko gave us nothing.
            if dex_pairs and not report["token"].get("name"):
                report["token"]["name"] = dex_pairs[0].get("base_token")
                report["token"]["symbol"] = dex_pairs[0].get("base_token")
        except DexScreenerError as exc:
            report["notes"].append(f"DexScreener fallback failed: {exc}")
    elif not onchain_ok and strict:
        report["notes"].append("Strict mode: no DexScreener fallback; pool data omitted.")

    total_liq = sum((p.get("liquidity_usd") or 0) for p in pools)
    total_vol = sum((p.get("volume_24h_usd") or 0) for p in pools)
    report["liquidity"] = {
        "total_usd": round(total_liq, 2) if pools else None,
        "volume_24h_usd": round(total_vol, 2) if pools else None,
        "top_pools": pools[:5],
        "oldest_pool_age_days": oldest_pool_age_days(pools),
        "source": pool_source or "unavailable",
    }

    # --- Holders: CoinGecko onchain top holders (needs API key) ---
    holders_available = False
    holders_reason = (
        "Holder concentration needs a CoinGecko API key. "
        "Set COINGECKO_API_KEY to a free Demo key to unlock it."
    )
    top_holder_pct = None
    top10_pct = None
    if client.has_key:
        try:
            total_supply = report["price"].get("total_supply")
            holders = parse_onchain_top_holders(
                client.onchain_top_holders(mint), total_supply
            )
            if holders:
                holders_available = True
                top_holder_pct = holders[0].get("percentage")
                top10_pct = round(
                    sum(h.get("percentage") or 0 for h in holders[:10]), 2
                )
                report["holders"] = {
                    "available": True,
                    "top_holder_pct": top_holder_pct,
                    "top10_pct": top10_pct,
                    "top": holders[:10],
                    "source": "coingecko-onchain",
                }
            else:
                holders_reason = (
                    "CoinGecko returned no top holders for this token "
                    "(not indexed onchain)."
                )
        except (ApiKeyRequired, CoinGeckoError) as exc:
            holders_reason = f"Holder data unavailable: {exc}"
            report["notes"].append(f"Holder data unavailable: {exc}")
    if not holders_available:
        report["holders"] = {
            "available": False,
            "source": "coingecko-onchain"
            if client.has_key
            else "coingecko-onchain (API key required)",
            "note": holders_reason,
        }

    # --- Risk score ---
    mcap = report["price"].get("market_cap_usd")
    vol24 = report["price"].get("volume_24h_usd")
    ratio = (vol24 / mcap * 100.0) if (mcap and vol24) else None
    links = report["token"].get("links") or {}
    score, verdict, flags = score_risk(
        {
            "total_liquidity_usd": report["liquidity"].get("total_usd"),
            "volatility_pct": report["history"].get("volatility_annualized_pct"),
            "return_30d_pct": report["history"].get("return_pct"),
            "ath_change_pct": report["price"].get("ath_change_pct"),
            "volume_mcap_ratio_pct": ratio,
            "top_holder_pct": top_holder_pct,
            "top10_pct": top10_pct,
            "oldest_pool_age_days": report["liquidity"].get("oldest_pool_age_days"),
            "has_website": bool(links.get("homepage")),
            "has_twitter": bool(links.get("twitter")),
            "holders_available": holders_available,
            "holders_unavailable_reason": holders_reason,
            "days": days,
        }
    )
    report["risk_score"] = score
    report["verdict"] = verdict
    report["flags"] = flags
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Solana token due-diligence agent (CoinGecko x Solana)."
    )
    parser.add_argument("token", help="Solana mint address or symbol, e.g. BONK or JUP")
    parser.add_argument("--days", type=int, default=30, help="History window in days (default 30)")
    parser.add_argument("--out", help="Write JSON report to this path")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="CoinGecko data only: no DexScreener pool fallback",
    )
    parser.add_argument("--quiet", action="store_true", help="Only write JSON, no text report")
    args = parser.parse_args(argv)

    _load_dotenv()

    try:
        report = build_report(args.token, days=args.days, strict=args.strict)
    except ResolveError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except CoinGeckoError as exc:
        print(f"Error: CoinGecko request failed: {exc}", file=sys.stderr)
        return 3

    symbol = (report["token"].get("symbol") or "token").lower()
    out_path = Path(args.out) if args.out else Path("reports") / f"{symbol}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_json(report), encoding="utf-8")

    if not args.quiet:
        print(render_text(report))
        print(f"\nJSON report written to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
