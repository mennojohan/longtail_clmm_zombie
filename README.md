# Longtail CLMM Zombie

[See it live →](https://longtailclmmzombie.streamlit.app)

Longtail CLMM Zombie combines CoinGecko API pool discovery and token pricing with direct binary on-chain decoding for Orca Whirlpools and Meteora DLMMs to expose out-of-range, dormant liquidity across 50 Solana pools.

## How CoinGecko API is used

We use the CoinGecko API in coingecko_prices.py and scan_zombies_v2.py to discover long-tail Solana pools ($50K–$1M TVL, excluding major-only pairs) and fetch batched USD prices (up to 100 mints per request) for the underlying tokens. This allows us to calculate the exact dollar value of idle, out-of-range positions.
Market and pricing data is powered by CoinGecko.

## How Solana is used

Instead of relying on third-party indexers or subgraphs, we pull raw account data directly from Solana RPC (getProgramAccounts, getMultipleAccounts, and getSignaturesForAddress via Helius).

* decoder.py and meteora_decoder.py parse the raw binary account layouts for Orca Whirlpools (CLMM) and Meteora (DLMM) directly in Python.
* clmm_math.py uses sqrt_price, active bin IDs, and tick/bin bounds to compute the exact token balances locked inside out-of-range positions.

## What was built from 1 Dec onwards

The binary layout decoding for Orca Whirlpools is adapted from my earlier open-source repository (solana-clmm-listener). Everything else in this repository was built from 1 December onwards:

* Added CoinGecko on-chain pool discovery and batched token pricing (coingecko_prices.py), supporting both Pro and Demo API keys.
* Built the binary decoder for Meteora DLMM pools and positions (meteora_decoder.py).
* Created the multi-DEX scanner to verify on-chain inactivity and flag positions untouched for 30 to 90+ days (scan_zombies_v2.py).
* Built the interactive Streamlit dashboard comparing headline TVL against actual active liquidity (dashboard.py).


![Dashboard Overview](assets/dashboard_overview.png)
*Across $14M in scanned TVL, only $1.8M sits truly dormant (30+ days) while $3.7M is currently out of range.*

---

![Pool Breakdown](assets/pool_breakdown.png)
*Memecoins like MUSK/USDC (86% dormant) drive the biggest outliers, while tokenized RWA stocks like SPCXx/USDC stay almost entirely active.*

## Quickstart

1. 

Clone the repo and install dependencies:
```bash
git clone https://github.com/mennojohan/longtail_clmm_zombie.git
cd longtail_clmm_zombie
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

2. 

Launch the dashboard immediately using the pre-scanned dataset included in data/ (no API keys required to explore the UI):
```bash
python3 -m streamlit run dashboard.py
```

3. 

(Optional) Run a fresh on-chain scan yourself by copying .env.example to .env and adding your CoinGecko API key and Solana RPC URL:
```bash
cp .env.example .env
python scan_zombies_v2.py --limit 25
```
Market data powered by CoinGecko.