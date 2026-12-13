# Longtail CLMM Zombie
**Superteam Earn x CoinGecko Hackathon · Track: Long Tail: Analytics, Data & Media with Coingecko Data**

[See it live →](https://longtailclmmzombie.streamlit.app)

Of $14M scanned across 50 long-tail Orca and Meteora pools, $1.8M is out-of-range and untouched for 30+ days. Memecoins like MUSK/USDC (86% dormant) drive the biggest outliers, while tokenized stocks like SPCXx/USDC stay almost entirely active.

In a CLMM, an out-of-range position alone can be a deliberate passive strategy. Here, a "zombie" position is defined as being both out-of-range and having zero on-chain transactions (via `getSignaturesForAddress` on the position account) for 30+ days. To detect this, the scanner combines CoinGecko API pool discovery and token pricing with direct binary decoding of Orca Whirlpool and Meteora DLMM accounts.

## Run it locally (pre-scanned data included, no API keys needed)

```bash
git clone https://github.com/mennojohan/longtail_clmm_zombie.git && cd longtail_clmm_zombie
pip install -r requirements.txt
streamlit run dashboard.py
```

*(Optional: copy `.env.example` to `.env` with your CoinGecko and Solana RPC keys and run `python scan_zombies_v2.py --limit 25` for a fresh scan.)*

## What was built from 1 Dec onwards

The binary layout decoding for Orca Whirlpools is adapted from my earlier open-source repository (solana-clmm-listener). Everything else in this repository was built from 1 December onwards:

* Added CoinGecko on-chain pool discovery and batched token pricing (coingecko_prices.py), supporting both Pro and Demo API keys.
* Built the binary decoder for Meteora DLMM pools and positions (meteora_decoder.py).
* Created the multi-DEX scanner to verify on-chain inactivity and flag positions untouched for 30 to 90+ days (scan_zombies_v2.py).
* Built the interactive Streamlit dashboard comparing headline TVL against actual active liquidity (dashboard.py).


![Dashboard Overview](assets/dashboard_overview.png)
*Across $14M in scanned TVL, $1.8M sits truly dormant (30+ days) while $3.7M is currently out of range.*

---

![Pool Breakdown](assets/pool_breakdown.png)
*Memecoins like MUSK/USDC (86% dormant) drive the biggest outliers, while tokenized RWA stocks like SPCXx/USDC stay almost entirely active.*


## How CoinGecko API is used

We use the CoinGecko API in coingecko_prices.py and scan_zombies_v2.py to discover long-tail Solana pools ($50K–$1M TVL, excluding major-only pairs) and fetch batched USD prices (up to 100 mints per request) for the underlying tokens. This allows us to calculate the exact dollar value of idle, out-of-range positions.
Market and pricing data is powered by CoinGecko.

## How Solana is used

Instead of relying on third-party indexers or subgraphs, we pull raw account data directly from Solana RPC (getProgramAccounts, getMultipleAccounts, and getSignaturesForAddress via Helius).

* decoder.py and meteora_decoder.py parse the raw binary account layouts for Orca Whirlpools (CLMM) and Meteora (DLMM) directly in Python.
* clmm_math.py uses sqrt_price, active bin IDs, and tick/bin bounds to compute the exact token balances locked inside out-of-range positions.

Market data powered by CoinGecko.