"""Offline unit tests for onchain parsers and risk scoring.

Run:  python -m pytest tests/ -q        (if pytest is installed)
  or:  python tests/test_parsers.py       (plain asserts, no pytest needed)

These tests never touch the network: fixtures mirror the shapes in the
CoinGecko onchain API docs, so the key-gated code paths are verified
even before a free Demo key is configured.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ddagent.analyze import compute_history_metrics, score_risk
from ddagent.onchain import (
    parse_onchain_ohlcv,
    parse_onchain_pools,
    parse_onchain_token,
    parse_onchain_top_holders,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_onchain_token():
    token = parse_onchain_token(_load("onchain_token_bonk.json"))
    assert token["symbol"] == "BONK"
    assert token["name"] == "Bonk"
    assert token["mint"] == "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
    assert token["decimals"] == 5
    assert token["coingecko_coin_id"] == "bonk"
    assert "https://bonkcoin.com" in (token["websites"] or [])


def test_parse_onchain_pools_sorted_by_reserve():
    pools = parse_onchain_pools(_load("onchain_pools_bonk.json"))
    assert len(pools) == 2
    assert pools[0]["dex"] == "raydium"
    assert pools[0]["reserve_usd"] == 4_500_000.0
    assert pools[1]["reserve_usd"] == 1_200_000.0
    assert pools[0]["volume_24h_usd"] == 9_800_000.0
    assert pools[0]["price_change_24h_pct"] == -11.6


def test_parse_onchain_ohlcv_sorted():
    candles = parse_onchain_ohlcv(_load("onchain_ohlcv_bonk.json"))
    assert len(candles) == 3
    assert candles[0]["ts"] < candles[1]["ts"] < candles[2]["ts"]
    assert candles[0]["close"] == 0.00000172


def test_parse_onchain_top_holders_percentages():
    holders = parse_onchain_top_holders(
        _load("onchain_top_holders_bonk.json"), total_supply=100_000_000.0
    )
    assert len(holders) == 3
    assert holders[0]["percentage"] == 25.0  # largest first
    assert holders[1]["percentage"] == 10.0  # computed from amount/supply


def test_parse_onchain_top_holders_live_shape():
    """Real shape from the Analyst key (verified 2026-12-05): data is a
    dict, holders live under data.attributes.holders, percentages are
    strings."""
    holders = parse_onchain_top_holders(
        _load("onchain_top_holders_live_shape.json"), total_supply=87_994_263_063_841.0
    )
    assert len(holders) == 2
    assert holders[0]["percentage"] == 10.4
    assert holders[0]["address"] == "51yZyDSnec4x..."
    assert holders[1]["percentage"] == 9.5


def test_parse_onchain_pools_liquidity_key():
    """Parsed onchain pools must expose liquidity_usd (the key the
    report and risk scoring read), not just reserve_usd."""
    pools = parse_onchain_pools(_load("onchain_pools_bonk.json"))
    assert pools[0]["liquidity_usd"] == pools[0]["reserve_usd"] == 4_500_000.0


def test_history_metrics():
    prices = [[i * 86400000, p] for i, p in enumerate([1.0, 1.1, 1.05, 1.2, 1.15])]
    m = compute_history_metrics(prices)
    assert m["points"] == 5
    assert m["return_pct"] == 15.0
    assert m["volatility_annualized_pct"] > 0
    assert m["max_drawdown_pct"] > 0


def test_score_risk_high_and_low():
    risky = score_risk(
        {
            "total_liquidity_usd": 20_000,
            "volatility_pct": 250,
            "return_30d_pct": -60,
            "ath_change_pct": -97,
            "volume_mcap_ratio_pct": 0.5,
            "top_holder_pct": 30,
            "top10_pct": 65,
            "oldest_pool_age_days": 3,
            "has_website": False,
            "has_twitter": False,
            "holders_available": True,
        }
    )
    assert risky[0] < 40 and risky[1] == "HIGH RISK"
    assert any(f["label"] == "Very low liquidity" for f in risky[2])

    safe = score_risk(
        {
            "total_liquidity_usd": 50_000_000,
            "volatility_pct": 80,
            "return_30d_pct": 5,
            "ath_change_pct": -30,
            "volume_mcap_ratio_pct": 8.0,
            "top_holder_pct": 5,
            "top10_pct": 25,
            "oldest_pool_age_days": 900,
            "has_website": True,
            "has_twitter": True,
            "holders_available": True,
        }
    )
    assert safe[0] >= 70 and safe[1] == "LOWER RISK"


def test_history_metrics_coverage():
    prices = [[i * 86400000, p] for i, p in enumerate([1.0, 1.1, 1.05, 1.2, 1.15])]
    m = compute_history_metrics(prices)
    assert m["coverage_days"] == 4.0  # 5 daily closes span 4 days


def test_score_risk_days_label():
    score, _, flags = score_risk(
        {"volatility_pct": 250, "holders_available": True, "days": 7}
    )
    assert any("7 days" in f["detail"] for f in flags)


def test_score_risk_holders_reason():
    _, _, flags = score_risk(
        {
            "holders_available": False,
            "holders_unavailable_reason": "CoinGecko returned no top holders.",
        }
    )
    info = [f for f in flags if f["label"] == "Holder data unavailable"]
    assert len(info) == 1
    assert info[0]["detail"] == "CoinGecko returned no top holders."


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} tests passed.")
