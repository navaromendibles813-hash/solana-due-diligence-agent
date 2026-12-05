# Solana Token Due-Diligence Agent

**Superteam Earn — Long Tail (CoinGecko × Solana) · AI Agents track**

Give it a Solana token (mint address or symbol) and it produces a grounded
due-diligence report: live price and market data, 30-day history and
volatility, DEX liquidity, holder concentration, and a transparent risk
score. **Every number is traceable to its data source** — the report lists
the exact API endpoint behind each section.

Data by CoinGecko API.

## Quick start

```bash
git clone https://github.com/navaromendibles813-hash/solana-due-diligence-agent.git
cd solana-due-diligence-agent
pip install -r requirements.txt

# No key needed to try it:
python agent.py BONK
python agent.py JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN

# JSON report is written to reports/<symbol>.json
python agent.py WIF --out my-report.json
```

Options: `--days 30` (history window), `--strict` (CoinGecko data only, no
DexScreener fallback), `--quiet` (JSON only, no text report).

### Optional: unlock the full onchain report (free)

The CoinGecko **onchain** endpoints (token info, pools, pool OHLCV, top
holders) need an API key. A free Demo key needs no card:

1. Create a free account at https://www.coingecko.com/en/api/pricing
2. Copy your Demo key
3. `cp .env.example .env` and set `COINGECKO_API_KEY=your-key`

The agent loads `.env` automatically (no extra dependency). If your key
is from a paid plan (Analyst / Lite / Pro — e.g. the complimentary
Analyst key from the Long Tail hackathon), also set
`COINGECKO_API_PLAN=analyst` in `.env`: paid-plan keys use the Pro API
endpoint (`pro-api.coingecko.com`) with the `x-cg-pro-api-key` header,
while free Demo keys use the public endpoint. The default plan is `demo`.

Without a key the agent still runs end-to-end: price, market data and
history come from the keyless CoinGecko endpoints, and DEX pool data falls
back to DexScreener (labelled as such in the report). **Never commit a real
key** — `.env` is gitignored and `.env.example` is the template.

## Example output

```
================================================================
SOLANA TOKEN DUE DILIGENCE  —  BONK (Bonk)
Mint: DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263
Generated: 2026-12-05T09:58:00+00:00  |  Data by CoinGecko API
================================================================

RISK SCORE: 69/100  —  MODERATE RISK
  [!] High volatility: Annualized volatility 102% over the last 30 days.
  [!] Steep 30-day decline: Price down -37.8% over the last 30 days.
  [!] Far below all-time high: Price is -97.0% below its all-time high.

--- Price & Market (CoinGecko) ---
  Price:           $0.00000175  (-11.4% 24h)
  Market cap:      $154.17M
  24h volume:      $36.17M
--- Liquidity (source: dexscreener-fallback) ---
  Total liquidity: $619.4K
  Oldest pool age: 1445.5 days
```

Full JSON reports for three live tokens are in [`examples/`](examples/)
(`bonk.json`, `jup.json`, `wif.json`).

![BONK report card](docs/screenshot-bonk.svg)

![JUP report card](docs/screenshot-jup.svg)

## How CoinGecko API is used

CoinGecko is the **core data source** — the agent is built on it, not just
mentioning it:

| Endpoint | What it feeds | Key needed? |
|---|---|---|
| `GET /simple/token_price/solana` | Live price, 24h change, market cap, 24h volume per mint | No |
| `GET /search` | Symbol → CoinGecko coin id | No |
| `GET /coins/{id}` | Token identity, supply, ATH, links (website/Twitter/Telegram) | No |
| `GET /coins/{id}/market_chart` | Daily prices → 30d return, annualized volatility, max drawdown | No |
| `GET /onchain/networks/solana/tokens/{address}` | Token info (name, symbol, decimals, links, gt_score) | Demo key |
| `GET /onchain/networks/solana/tokens/{address}/pools` | Top DEX pools, reserves, volumes | Demo key |
| `GET /onchain/networks/solana/pools/{pool}/ohlcv/{timeframe}` | Pool candles | Demo key |
| `GET /onchain/networks/solana/tokens/{address}/top_holders` | Holder concentration (top holder %, top-10 %) | Demo key |

Every report section records the exact endpoint it came from, and the
"Data by CoinGecko API" attribution is shown wherever data is displayed.
When no key is configured, the onchain sections degrade gracefully (the
report says so explicitly) and DEX pool data falls back to DexScreener —
labelled `dexscreener-fallback` — so the agent still runs end-to-end.

## How Solana is used

- **The subject is a Solana token.** Input is a Solana mint address
  (base58) or symbol; resolution is verified against CoinGecko's Solana
  platform data (`platforms.solana`).
- **Onchain data is the product.** Pool liquidity, reserves, volumes,
  pool age and holder concentration all come from Solana DEX activity —
  via the CoinGecko onchain API (network id `solana`) when a key is set,
  via DexScreener's Solana pairs as a labelled fallback otherwise.
- **Solana-native risk signals.** Pool age, DEX liquidity depth, holder
  concentration and volume/market-cap ratio are all Solana-specific
  diligence signals; the risk score is built from them.

## Architecture

```
agent.py                  CLI entry: python agent.py <token|mint>
ddagent/
  coingecko.py            CoinGecko client (key optional, retry/backoff on 429/5xx)
  resolve.py              mint/symbol -> mint (built-in map, verified live; /search fallback)
  onchain.py              Parsers for CoinGecko onchain payloads (defensive .get())
  dex.py                  DexScreener fallback client (pools only, labelled)
  analyze.py              History metrics + heuristic risk score (flags listed)
  report.py               Report model + text/JSON rendering, attribution
tests/
  test_parsers.py         Offline unit tests (fixtures mirror CoinGecko payloads)
  fixtures/               Sample onchain token/pools/ohlcv/top-holders JSON
scripts/
  make_screenshots.py    Regenerates docs/*.svg from examples/*.json
examples/                 Real JSON reports (BONK, JUP, WIF)
docs/                     README screenshots (SVG report cards)
```

Dependencies: `requests` only (plus the standard library).

## Tests

```bash
python tests/test_parsers.py     # offline: parsers + risk scoring (6 tests)
python agent.py BONK             # live smoke test (needs network)
python agent.py JUP
python agent.py WIF
```

## Risk score — what it means

A transparent heuristic, 0–100 (higher = lower risk), with every deduction
listed as a flag in the report. It weighs DEX liquidity depth, annualized
volatility, 30-day decline, distance from ATH, volume/market-cap ratio,
holder concentration, pool age and missing public links. It is a data
summary, **not financial advice**.

## Status

- [x] CLI agent working end-to-end (keyless and keyed paths)
- [x] Live-tested on BONK (69/100 MODERATE), JUP (77/100 LOWER), WIF (77/100 LOWER)
- [x] Offline unit tests for onchain parsers + risk scoring
- [x] Demo video (≤ 3 min) — 1:52 narrated screen demo (BONK run, JUP/WIF comparison, data sources). Watch on YouTube: https://www.youtube.com/watch?v=SdKQzKIsuwk
- [ ] Submit on Superteam Earn (Long Tail, AI Agents track) before Dec 15, 2026, 23:59 UTC

## License

MIT. Data by CoinGecko API.
