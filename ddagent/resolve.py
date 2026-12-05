"""Resolve a user-supplied token (mint address or symbol) to a Solana mint.

Resolution order:
1. Looks like a base58 mint address -> use directly.
2. Built-in map of well-known tokens (instant, no network).
3. CoinGecko /search -> first coin whose symbol matches AND whose
   platforms include a Solana contract address.
"""

from __future__ import annotations

from .coingecko import ApiKeyRequired, CoinGeckoClient

BASE58_ALPHABET = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")

# Well-known Solana mints — every entry verified live against
# CoinGecko /coins/{id} platforms.solana on 2026-12-05.
# (SOL has no platforms entry on CoinGecko — the wrapped-SOL mint is used.)
KNOWN_TOKENS = {
    "SOL": ("So11111111111111111111111111111111111111112", "solana"),
    "WSOL": ("So11111111111111111111111111111111111111112", "solana"),
    "USDC": ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "usd-coin"),
    "USDT": ("Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB", "tether"),
    "BONK": ("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", "bonk"),
    "JUP": ("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "jupiter-exchange-solana"),
    "WIF": ("EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm", "dogwifcoin"),
    "RAY": ("4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R", "raydium"),
    "PYTH": ("HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3", "pyth-network"),
    "ORCA": ("orcaEKTdK7LKz57vaAYr9QeNsVEPfiu6QeMU1kektZE", "orca"),
    "RENDER": ("rndrizKT3MK1iimdxRdWabcF7Zg7AR5T4nud4EkHBof", "render-token"),
    "JTO": ("jtojtomepa8beP8AuQc6eXt5FriJwfFMwQx2v2f9mCL", "jito-governance-token"),
    "TNSR": ("TNSRxcUxoT9xBG3de7PiJyTDYu7kskLqcpddxnEJAS6", "tensor"),
    "POPCAT": ("7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr", "popcat"),
}


class ResolveError(Exception):
    """Could not resolve the token input to a Solana mint."""


def looks_like_mint(text: str) -> bool:
    text = text.strip()
    return 32 <= len(text) <= 44 and all(c in BASE58_ALPHABET for c in text)


def resolve_token(user_input: str, client: CoinGeckoClient) -> dict:
    """Return {'mint': str, 'symbol': str|None, 'coin_id': str|None}."""
    text = user_input.strip()
    if looks_like_mint(text):
        return {"mint": text, "symbol": None, "coin_id": None}

    upper = text.upper()
    if upper in KNOWN_TOKENS:
        mint, coin_id = KNOWN_TOKENS[upper]
        return {"mint": mint, "symbol": upper, "coin_id": coin_id}

    # Fall back to CoinGecko search: match symbol, require a Solana platform.
    coins = client.search(text)
    for coin in coins:
        if str(coin.get("symbol", "")).upper() != upper:
            continue
        coin_id = coin.get("id")
        if not coin_id:
            continue
        try:
            detail = client.coin(coin_id)
        except ApiKeyRequired:
            raise
        except Exception:
            continue
        platforms = detail.get("platforms") or {}
        mint = platforms.get("solana")
        if mint:
            return {"mint": mint, "symbol": upper, "coin_id": coin_id}

    raise ResolveError(
        f"Could not resolve '{user_input}' to a Solana token. "
        "Try a mint address (base58) or a listed symbol such as BONK, JUP, WIF."
    )
