"""Multi-DEX Solana Zombie Liquidity Scanner (Orca & Meteora)."""

import argparse
import asyncio
import base64
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from construct import Bytes, BytesInteger, Int32sl, Struct
from dotenv import load_dotenv
from solana.rpc.async_api import AsyncClient
from solders.pubkey import Pubkey

from clmm_math import (
    get_amounts_from_liquidity,
    is_position_out_of_range,
)
from coingecko_prices import (
    COINGECKO_BASE_URL,
    _get_headers,
    calculate_position_usd,
    fetch_prices_batch,
)
from decoder import bytes_to_base58, decode_pool_state
from meteora_decoder import (
    METEORA_DLMM_PROGRAM_ID,
    calculate_meteora_position_amounts,
    decode_meteora_pool_state,
    decode_meteora_position,
)

load_dotenv()

import re

class _RedactApiKey(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        record.msg = re.sub(r"(api-key=)[^&\s\"']+", r"\1***", message)
        record.args = None
        return True

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    force=True,
)
for _noisy in ("httpx", "httpcore", "solana", "solders"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
for _handler in logging.getLogger().handlers:
    _handler.addFilter(_RedactApiKey())
logger = logging.getLogger(__name__)


RPC_URL = os.getenv("RPC_URL")
if not RPC_URL:
    raise ValueError("RPC_URL is not set! Please check your .env file.")

RPC_DELAY_SECONDS = float(os.getenv("RPC_DELAY_SECONDS", 0.35))
MAX_CONCURRENT_RPC = int(os.getenv("MAX_CONCURRENT_RPC", 3))
WHIRLPOOL_PROGRAM_ID = Pubkey.from_string("whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc")
POSITION_DISCRIMINATOR = bytes([0xAA, 0xBC, 0x8F, 0xE4, 0x7A, 0x40, 0xF7, 0xD0])

MIN_POSITION_USD = 50.0
DATA_DIR = Path(__file__).parent / "data"

WhirlpoolPosition = Struct(
    "discriminator" / Bytes(8),
    "whirlpool" / Bytes(32),
    "position_mint" / Bytes(32),
    "liquidity" / BytesInteger(16, swapped=True),
    "tick_lower_index" / Int32sl,
    "tick_upper_index" / Int32sl,
    "fee_growth_checkpoint_a" / BytesInteger(16, swapped=True),
    "fee_owed_a" / BytesInteger(8, swapped=True),
    "fee_growth_checkpoint_b" / BytesInteger(16, swapped=True),
    "fee_owed_b" / BytesInteger(8, swapped=True),
)

MAJOR_TOKENS = {
    "SOL", "WSOL", "MSOL", "JITOSOL", "BSOL", "JUPSOL", "INF",
    "BTC", "WBTC", "CBBTC", "TBTC", "ZBTC",
    "ETH", "WETH", "STETH",
    "USDC", "USDT", "PYUSD", "USDS", "DAI", "USDG", "EURC",
}


def is_major_only_pair(pool_name: str) -> bool:
    """Return True if all tokens in the pool name are major assets or stablecoins."""
    clean_name = re.sub(r"\s*\([^)]*\)", "", str(pool_name)).strip()
    tokens = [t.strip().upper() for t in re.split(r"[/\-]", clean_name) if t.strip()]
    return len(tokens) >= 2 and all(t in MAJOR_TOKENS for t in tokens)


async def fetch_longtail_pools(
    dex_id: str = "orca",
    max_tvl_usd: float = 1_000_000.0,
    min_tvl_usd: float = 50_000.0,
    pages: int = 8,
) -> List[Dict[str, Any]]:
    pools: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=15.0) as client:
        for page in range(1, pages + 1):
            url = f"{COINGECKO_BASE_URL}/networks/solana/dexes/{dex_id}/pools"
            resp = await client.get(url, headers=_get_headers(), params={"page": page, "sort": "h24_volume_usd_desc"})
            if resp.status_code != 200:
                break
            for item in resp.json().get("data", []):
                attrs, rels = item.get("attributes", {}), item.get("relationships", {})
                tvl = float(attrs.get("reserve_in_usd") or 0)
                if not (min_tvl_usd <= tvl <= max_tvl_usd):
                    continue
                pool_name = attrs.get("name", "Unknown")
                if is_major_only_pair(pool_name):
                    continue

                pools.append({
                    "dex": dex_id,
                    "address": attrs.get("address"),
                    "name": attrs.get("name", "Unknown"),
                    "tvl_usd": tvl,
                    "mint_a": rels.get("base_token", {}).get("data", {}).get("id", "").replace("solana_", ""),
                    "mint_b": rels.get("quote_token", {}).get("data", {}).get("id", "").replace("solana_", ""),
                    "price_a": float(attrs.get("base_token_price_usd") or 0),
                    "price_b": float(attrs.get("quote_token_price_usd") or 0),
                })
    logger.info(f"Discovered {len(pools)} long-tail {dex_id.upper()} pools via CoinGecko API")
    return pools



async def get_mint_decimals(rpc: AsyncClient, mints: List[str]) -> Dict[str, int]:
    """Fetch token decimals on-chain for accurate amount calculations."""
    decimals_map: Dict[str, int] = {}
    unique_mints = list(dict.fromkeys(m for m in mints if m))
    pubkeys = [Pubkey.from_string(m) for m in unique_mints]

    resp = await rpc.get_multiple_accounts(pubkeys)
    for mint, acc in zip(unique_mints, resp.value):
        if acc and len(acc.data) >= 45:
            decimals_map[mint] = acc.data[44]
        else:
            decimals_map[mint] = 6
    return decimals_map

def calc_pct_off_range(
    current_idx: int,
    lower_idx: int,
    upper_idx: int,
    bin_step: Optional[int] = None,
) -> float:
    """Return % price distance from the nearest active range boundary."""
    if current_idx < lower_idx:
        delta = lower_idx - current_idx
    elif current_idx > upper_idx:
        delta = current_idx - upper_idx
    else:
        return 0.0

    step_factor = (1.0 + bin_step / 10_000.0) if bin_step else 1.0001
    try:
        pct = (step_factor ** min(delta, 50_000) - 1.0) * 100.0
    except OverflowError:
        pct = 999_999.0
    return round(pct, 2)


def classify_zombie_tier(days_dormant: Optional[int]) -> str:
    """Classify position primarily by days since last on-chain activity."""
    if days_dormant is None:
        return "unknown"
    if days_dormant >= 90:
        return "90d_zombie"
    if days_dormant >= 60:
        return "60d_dormant"
    if days_dormant >= 30:
        return "30d_stale"
    return "fresh_dip"


async def enrich_with_dormancy(
    http_client: httpx.AsyncClient,
    positions: List[Dict[str, Any]],
) -> None:
    """Fetch last tx timestamp for all out-of-range positions concurrently."""
    sem = asyncio.Semaphore(10)
    now_ts = int(time.time())

    async def _fetch_one(pos: Dict[str, Any]) -> None:
        async with sem:
            payload = {
                "jsonrpc": "2.0",
                "id": "1",
                "method": "getSignaturesForAddress",
                "params": [pos["position_address"], {"limit": 1}],
            }
            for attempt in range(3):
                try:
                    resp = await http_client.post(RPC_URL, json=payload)
                    if resp.status_code == 429:
                        await asyncio.sleep(1.0 * (attempt + 1))
                        continue
                    resp.raise_for_status()
                    sigs = resp.json().get("result", [])
                    days = (
                        max(0, int((now_ts - sigs[0]["blockTime"]) // 86400))
                        if sigs and sigs[0].get("blockTime")
                        else None
                    )
                    pos["days_dormant"] = days
                    pos["zombie_tier"] = classify_zombie_tier(days)
                    pos["is_deep_zombie"] = (days is not None and days >= 90) or pos["pct_off_range"] >= 50.0
                    break
                except Exception:
                    await asyncio.sleep(0.4)
            else:
                pos["days_dormant"] = None
                pos["zombie_tier"] = "unknown"
                pos["is_deep_zombie"] = pos["pct_off_range"] >= 50.0
            await asyncio.sleep(0.08)
            nonlocal done
            done += 1
            if done % 100 == 0 or done == total:
                logger.info(f"Dormancy check progress: {done}/{total}")

    done = 0
    total = len(positions)

    await asyncio.gather(*(_fetch_one(p) for p in positions))

async def scan_pool_positions(
    rpc: AsyncClient,
    http_client: httpx.AsyncClient,
    pool_meta: Dict[str, Any],
    prices: Dict[str, float],
    decimals_map: Dict[str, int],
) -> List[Dict[str, Any]]:
    """Decode Whirlpool state and scan all open LP positions for zombie liquidity."""
    pool_addr = pool_meta["address"]
    pool_pubkey = Pubkey.from_string(pool_addr)

    acc_info = await rpc.get_account_info(pool_pubkey)
    if not acc_info.value:
        return []

    pool_state = decode_pool_state(bytes(acc_info.value.data))
    tick_current = pool_state["tick_current_index"]
    tick_spacing = pool_state["tick_spacing"]
    sqrt_price = pool_state["sqrt_price"]
    mint_a = pool_state["token_mint_a"]
    mint_b = pool_state["token_mint_b"]

    dec_a = decimals_map.get(mint_a, 6)
    dec_b = decimals_map.get(mint_b, 6)
    price_a = prices.get(mint_a, 0.0)
    price_b = prices.get(mint_b, 0.0)

    accounts_list = []
    pagination_key = None
    while True:
        params_cfg = {
            "encoding": "base64",
            "limit": 1000,
            "filters": [
                {"dataSize": 216},
                {"memcmp": {"offset": 8, "bytes": pool_addr}},
            ],
        }
        if pagination_key:
            params_cfg["paginationKey"] = pagination_key

        payload = {
            "jsonrpc": "2.0",
            "id": "1",
            "method": "getProgramAccountsV2",
            "params": [str(WHIRLPOOL_PROGRAM_ID), params_cfg],
        }
        for attempt in range(4):
            rpc_resp = await http_client.post(RPC_URL, json=payload)
            if rpc_resp.status_code == 429:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            rpc_resp.raise_for_status()
            break
        else:
            logger.warning(f"Rate limited on {pool_addr}, skipping")
            break
        body = rpc_resp.json()
        await asyncio.sleep(RPC_DELAY_SECONDS)
        if "error" in body:
            logger.warning(f"RPC error for {pool_addr}: {body['error']}")
            break
        res = body.get("result", {})
        accounts_list.extend(res.get("accounts", []))
        pagination_key = res.get("paginationKey")
        if not pagination_key:
            break

    zombies: List[Dict[str, Any]] = []
    for item in accounts_list:
        raw = base64.b64decode(item["account"]["data"][0])
        if len(raw) < 152 or raw[:8] != POSITION_DISCRIMINATOR:
            continue

        pos = WhirlpoolPosition.parse(raw)
        if pos.liquidity == 0:
            continue

        if not is_position_out_of_range(tick_current, pos.tick_lower_index, pos.tick_upper_index):
            continue

        amt_a, amt_b = get_amounts_from_liquidity(
            pos.liquidity, sqrt_price, pos.tick_lower_index, pos.tick_upper_index
        )
        usd_val = calculate_position_usd(amt_a, amt_b, dec_a, dec_b, price_a, price_b)

        if usd_val < MIN_POSITION_USD:
            continue

        pct_off = calc_pct_off_range(tick_current, pos.tick_lower_index, pos.tick_upper_index)
        unclaimed_fees_usd = calculate_position_usd(
            pos.fee_owed_a, pos.fee_owed_b, dec_a, dec_b, price_a, price_b
        )

        zombies.append(
            {
                "dex": "orca",
                "pool_address": pool_addr,
                "pool_name": pool_meta["name"],
                "pool_tvl_usd": pool_meta["tvl_usd"],
                "position_address": item["pubkey"],
                "position_mint": bytes_to_base58(pos.position_mint),
                "tick_current": tick_current,
                "tick_lower": pos.tick_lower_index,
                "tick_upper": pos.tick_upper_index,
                "pct_off_range": pct_off,
                "days_dormant": None,
                "zombie_tier": "pending",
                "is_deep_zombie": False,
                "liquidity_usd": round(usd_val, 2),
                "unclaimed_fees_usd": round(unclaimed_fees_usd, 4),
            }
        )

    return zombies

async def scan_meteora_positions(
    rpc: AsyncClient,
    http_client: httpx.AsyncClient,
    pool_meta: Dict[str, Any],
    prices: Dict[str, float],
    decimals_map: Dict[str, int],
) -> List[Dict[str, Any]]:
    pool_addr = pool_meta["address"]
    acc_info = await rpc.get_account_info(Pubkey.from_string(pool_addr))
    if not acc_info.value:
        return []

    state = decode_meteora_pool_state(bytes(acc_info.value.data))
    active_id = state["active_id"]
    bin_step = state["bin_step"]
    mint_a, mint_b = state["token_mint_a"], state["token_mint_b"]
    dec_a, dec_b = decimals_map.get(mint_a, 6), decimals_map.get(mint_b, 6)
    price_a, price_b = prices.get(mint_a, 0.0), prices.get(mint_b, 0.0)

    accounts_list, pagination_key = [], None
    while True:
        params_cfg: Dict[str, Any] = {
            "encoding": "base64",
            "limit": 1000,
            "filters": [{"dataSize": 8120}, {"memcmp": {"offset": 8, "bytes": pool_addr}}],
        }
        if pagination_key:
            params_cfg["paginationKey"] = pagination_key
        for attempt in range(4):
            r = await http_client.post(RPC_URL, json={"jsonrpc": "2.0", "id": "1", "method": "getProgramAccountsV2", "params": [METEORA_DLMM_PROGRAM_ID, params_cfg]})
            if r.status_code == 429:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            break
        else:
            break
        res = r.json().get("result", {})
        accounts_list.extend(res.get("accounts", []))
        pagination_key = res.get("paginationKey")
        await asyncio.sleep(RPC_DELAY_SECONDS)
        if not pagination_key:
            break

    zombies: List[Dict[str, Any]] = []
    for item in accounts_list:
        raw = base64.b64decode(item["account"]["data"][0])
        try:
            pos = decode_meteora_position(raw)
        except ValueError:
            continue
        if pos["liquidity"] == 0 or not is_position_out_of_range(active_id, pos["lower_bin_id"], pos["upper_bin_id"]):
            continue

        amt_a, amt_b = calculate_meteora_position_amounts(pos, active_id, bin_step)
        usd_val = calculate_position_usd(amt_a, amt_b, dec_a, dec_b, price_a, price_b)
        if usd_val < MIN_POSITION_USD:
            continue

        pct_off = calc_pct_off_range(active_id, pos["lower_bin_id"], pos["upper_bin_id"], bin_step=bin_step)
        fees_usd = calculate_position_usd(pos["fee_owed_a"], pos["fee_owed_b"], dec_a, dec_b, price_a, price_b)
        zombies.append({
            "dex": "meteora",
            "pool_address": pool_addr,
            "pool_name": pool_meta["name"],
            "pool_tvl_usd": pool_meta["tvl_usd"],
            "position_address": item["pubkey"],
            "position_mint": item["pubkey"],
            "tick_current": active_id,
            "tick_lower": pos["lower_bin_id"],
            "tick_upper": pos["upper_bin_id"],
            "pct_off_range": pct_off,
            "days_dormant": None,
            "zombie_tier": "pending",
            "is_deep_zombie": False,
            "liquidity_usd": round(usd_val, 2),
            "unclaimed_fees_usd": round(fees_usd, 4),
        })

    return zombies

async def main(limit_pools: int = 10) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    orca_pools = await fetch_longtail_pools("orca")
    meteora_pools = await fetch_longtail_pools("meteora")
    target_pools = orca_pools[:limit_pools] + meteora_pools[:limit_pools]

    all_mints = [m for p in target_pools for m in (p["mint_a"], p["mint_b"]) if m]
    prices = await fetch_prices_batch(all_mints)
    for p in target_pools:
        if prices.get(p["mint_a"], 0.0) == 0.0 and p.get("price_a", 0.0) > 0:
            prices[p["mint_a"]] = p["price_a"]
        if prices.get(p["mint_b"], 0.0) == 0.0 and p.get("price_b", 0.0) > 0:
            prices[p["mint_b"]] = p["price_b"]

    all_zombies: List[Dict[str, Any]] = []
    async with AsyncClient(RPC_URL) as rpc, httpx.AsyncClient(timeout=20.0) as http_client:
        decimals_map = await get_mint_decimals(rpc, all_mints)
        for pool_meta in target_pools:
            try:
                if pool_meta.get("dex") == "meteora":
                    found = await scan_meteora_positions(rpc, http_client, pool_meta, prices, decimals_map)
                else:
                    found = await scan_pool_positions(rpc, http_client, pool_meta, prices, decimals_map)
                    for z in found:
                        z["dex"] = "orca"
                all_zombies.extend(found)
                logger.info(f"[{pool_meta['dex'].upper()}] {pool_meta['name']}: {len(found)} zombie positions found")
                await asyncio.sleep(RPC_DELAY_SECONDS)
            except Exception as e:
                logger.warning(f"Skipping pool {pool_meta['address']}: {e}")

        logger.info(f"Checking on-chain inactivity timestamps for {len(all_zombies)} out-of-range positions...")
        await enrich_with_dormancy(http_client, all_zombies)
    
    out_path = DATA_DIR / "zombies_v2_latest.json"
    dormant_30d_plus = [z for z in all_zombies if (z.get("days_dormant") or 0) >= 30]
    result = {
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "pools_scanned": len(target_pools),
        "scanned_pools": [
            {
                "dex": p["dex"],
                "pool_address": p["address"],
                "pool_name": p["name"],
                "pool_tvl_usd": p["tvl_usd"],
            }
            for p in target_pools
        ],
        "total_out_of_range_positions": len(all_zombies),
        "total_out_of_range_usd": round(sum(z["liquidity_usd"] for z in all_zombies), 2),
        "total_zombies": len(dormant_30d_plus),
        "total_zombie_liquidity_usd": round(sum(z["liquidity_usd"] for z in dormant_30d_plus), 2),
        "tier_breakdown": {
            "90d_zombie": sum(1 for z in all_zombies if z.get("zombie_tier") == "90d_zombie"),
            "60d_dormant": sum(1 for z in all_zombies if z.get("zombie_tier") == "60d_dormant"),
            "30d_stale": sum(1 for z in all_zombies if z.get("zombie_tier") == "30d_stale"),
            "fresh_dip": sum(1 for z in all_zombies if z.get("zombie_tier") == "fresh_dip"),
        },
        "positions": sorted(all_zombies, key=lambda x: x["liquidity_usd"], reverse=True),
    }    
    out_path.write_text(json.dumps(result, indent=2))
    logger.info(
        f"Scan complete! {len(dormant_30d_plus)} dormant zombies 30d+ "
        f"(${result['total_zombie_liquidity_usd']:,.2f}) out of {len(all_zombies)} out-of-range positions "
        f"saved to {out_path}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Multi-DEX Solana Zombie Scanner (Orca & Meteora)")
    parser.add_argument("--limit", type=int, default=10, help="Number of long-tail pools to scan")
    args = parser.parse_args()
    asyncio.run(main(limit_pools=args.limit))
