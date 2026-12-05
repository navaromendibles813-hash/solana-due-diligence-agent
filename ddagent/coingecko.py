"""CoinGecko API client.

Core data source for the Long Tail due-diligence agent.

Works in two modes:
- Keyless: price, search, coin detail and market charts work without a key.
  The onchain endpoints (token info, pools, OHLCV, top holders) return
  HTTP 401 without a key, so those methods raise ApiKeyRequired and the
  caller degrades gracefully.
- With a free Demo key (COINGECKO_API_KEY, no card needed): everything
  above plus the onchain endpoints.

Rate limits are handled with retry + exponential backoff on 429/5xx,
respecting the Retry-After header when present.
"""

from __future__ import annotations

import os
import time

import requests

PUBLIC_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"

# Paid CoinGecko plans (Analyst / Lite / Pro / Enterprise) use the Pro API
# endpoint and the x-cg-pro-api-key header. Only the free Demo plan uses
# the public endpoint with x-cg-demo-api-key.
PRO_PLANS = {"pro", "analyst", "lite", "enterprise"}


class CoinGeckoError(Exception):
    """Base error for CoinGecko API failures."""


class ApiKeyRequired(CoinGeckoError):
    """An endpoint needs an API key (set COINGECKO_API_KEY)."""


class CoinGeckoClient:
    def __init__(
        self,
        api_key: str | None = None,
        plan: str | None = None,
        timeout: int = 25,
        max_retries: int = 3,
    ):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY") or None
        self.plan = (plan or os.environ.get("COINGECKO_API_PLAN") or "demo").lower()
        self.timeout = timeout
        self.max_retries = max_retries
        self.base = PRO_BASE if self.plan in PRO_PLANS else PUBLIC_BASE
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict:
        if not self.api_key:
            return {}
        if self.plan in PRO_PLANS:
            return {"x-cg-pro-api-key": self.api_key}
        return {"x-cg-demo-api-key": self.api_key}

    def _get(self, path: str, params: dict | None = None):
        """GET with retry on 429/5xx. Returns parsed JSON."""
        url = self.base + path
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(
                    url, params=params, headers=self._headers(), timeout=self.timeout
                )
            except requests.RequestException as exc:  # network error: retry
                last_exc = exc
                time.sleep(min(2 ** attempt, 8))
                continue
            if resp.status_code == 401:
                raise ApiKeyRequired(
                    "CoinGecko endpoint requires an API key. "
                    "Set COINGECKO_API_KEY to a free Demo key "
                    "(https://www.coingecko.com/en/api/pricing — no card needed)."
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = resp.headers.get("Retry-After")
                sleep_s = float(wait) if wait else min(2 ** attempt, 16)
                time.sleep(sleep_s)
                last_exc = CoinGeckoError(f"HTTP {resp.status_code} on {path}")
                continue
            if resp.status_code != 200:
                raise CoinGeckoError(f"HTTP {resp.status_code} on {path}: {resp.text[:200]}")
            return resp.json()
        raise CoinGeckoError(f"CoinGecko request failed after retries: {path}: {last_exc}")

    # ------------------------------------------------------------------
    # Keyless-capable endpoints
    # ------------------------------------------------------------------

    def token_price_solana(self, mint: str) -> dict | None:
        """Price / market cap / 24h volume / 24h change for a Solana mint.

        GET /simple/token_price/solana — works without a key.
        Returns the per-mint dict, or None if the mint is unknown.
        """
        data = self._get(
            "/simple/token_price/solana",
            {
                "contract_addresses": mint,
                "vs_currencies": "usd",
                "include_24hr_change": "true",
                "include_market_cap": "true",
                "include_24hr_vol": "true",
            },
        )
        return data.get(mint) if isinstance(data, dict) else None

    def search(self, query: str) -> list[dict]:
        """GET /search — works without a key. Returns the coins list."""
        data = self._get("/search", {"query": query})
        return data.get("coins", []) if isinstance(data, dict) else []

    def coin(self, coin_id: str) -> dict:
        """GET /coins/{id} — detail incl. platforms, market data, links."""
        return self._get(
            f"/coins/{coin_id}",
            {
                "localization": "false",
                "tickers": "false",
                "community_data": "false",
                "developer_data": "false",
                "sparkline": "false",
            },
        )

    def market_chart(self, coin_id: str, days: int = 30) -> dict:
        """GET /coins/{id}/market_chart — daily prices for the last N days."""
        return self._get(
            f"/coins/{coin_id}/market_chart",
            {"vs_currency": "usd", "days": str(days), "interval": "daily"},
        )

    # ------------------------------------------------------------------
    # Onchain endpoints — need an API key (free Demo key suffices)
    # ------------------------------------------------------------------

    def onchain_token(self, mint: str) -> dict:
        """GET /onchain/networks/solana/tokens/{address}."""
        return self._get(f"/onchain/networks/solana/tokens/{mint}")

    def onchain_token_pools(self, mint: str, page: int = 1) -> dict:
        """GET /onchain/networks/solana/tokens/{address}/pools."""
        return self._get(
            f"/onchain/networks/solana/tokens/{mint}/pools", {"page": str(page)}
        )

    def onchain_pool_ohlcv(
        self, pool_address: str, timeframe: str = "day", aggregate: int = 1, limit: int = 30
    ) -> dict:
        """GET /onchain/networks/solana/pools/{pool}/ohlcv/{timeframe}."""
        return self._get(
            f"/onchain/networks/solana/pools/{pool_address}/ohlcv/{timeframe}",
            {"aggregate": str(aggregate), "limit": str(limit)},
        )

    def onchain_top_holders(self, mint: str) -> dict:
        """GET /onchain/networks/solana/tokens/{address}/top_holders."""
        return self._get(f"/onchain/networks/solana/tokens/{mint}/top_holders")
