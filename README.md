# Longtail CLMM Zombie

Exposing the TVL illusion in long-tail Solana liquidity pools.
We combine CoinGecko Pro API pool discovery and batch token pricing with direct binary on-chain decoding for Orca Whirlpools (CLMM) and Meteora (DLMM) to uncover out-of-range LP positions that sit abandoned for 30 to 90+ days earning $0 yield.

Who Is This For?
- **Liquidity Providers (LPs):** Detect forgotten out-of-range positions and calculate idle capital earning zero swap fees.
- **Traders & DeFi Analysts:** Separate real, active pool depth from inflated headline TVL before entering thin long-tail markets.

Key Findings (20 Pure Long-Tail Pools)
Scanning 20 long-tail pools ($50K-$1M TVL, excluding major-only pairs) across Orca and Meteora uncovered 417 out-of-range positions, including **183 positions ($351,172)** untouched for 30+ days.  
- Case Study (`MUSK/USDC` on Meteora):** Out of $104K in reported TVL, $88K (84.6%) sits in 4 abandoned 30d+ out-of-range positions (led by a single **$81.9K** position), leaving only ~$16K in active trading liquidity.

Quickstart (VS Code / Local Terminal or GitHub Codespaces)

1. **Clone & install dependencies**
   ```bash
   git clone https://github.com
   cd longtail_clmm_zombie
   python3 -m venv venv && source venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   Create a `.env` file in the project root:
   ```env
   COINGECKO_API_KEY=your_coingecko_pro_key
   RPC_URL=https://helius-rpc.com
   ```

3. **Run the multi-DEX zombie scanner**
   ```bash
   python scan_zombies_v2.py --limit 10
   ```
   Results are saved to `data/zombies_v2_latest.json`.

(Interactive Streamlit reality-check dashboard dropping in the next update.)