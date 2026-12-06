"""Orca CLMM Zombie Liquidity Scanner - Powered by CoinGecko API

Scans long-tail Orca Whirlpool pools on Solana for dormant ("zombie") out-of-range
LP positions, computes USD values via CoinGecko Pro API, and exports results to JSON.
"""

import argparse
import asyncio
import base64
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
from construct import Bytes, BytesInteger, Int32sl, Struct
from dotenv import load_dotenv
from solana.rpc.async_api import AsyncClient
from solders.pubkey import Pubkey

from clmm_math import (
    get_amounts_from_liquidity,
    is_deep_out_of_range,
    is_position_out_of_range,
)
from coingecko_prices import (
    COINGECKO_BASE_URL,
    _get_headers,
    calculate_position_usd,
    fetch_prices_batch,
)
from decoder import bytes_to_base58, decode_pool_state

load_dotenv(".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logging.getLogger("httpx").setLevel(logging.ERROR)
logging.getLogger("httpcore").setLevel(logging.ERROR)
logging.getLogger("httpx2").setLevel(logging.ERROR)
logger = logging.getLogger(__name__)

RPC_URL = os.getenv("RPC_URL")
if not RPC_URL:
    raise ValueError("RPC_URL is not set! Please check your .env file.")

RPC_DELAY_SECONDS = float(os.getenv("RPC_DELAY_SECONDS", 0.35))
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


async def fetch_longtail_orca_pools(
    max_tvl_usd: float = 1_000_000.0,
    min_tvl_usd: float = 50_000.0,
    pages: int = 10,
) -> List[Dict[str, Any]]:
    """Fetch Orca pools from CoinGecko On-Chain API and filter for long-tail pools."""
    longtail_pools: List[Dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=15.0) as client:
        for page in range(1, pages + 1):
            url = f"{COINGECKO_BASE_URL}/networks/solana/dexes/orca/pools"
            params = {"page": page, "sort": "h24_volume_usd_desc"}
            resp = await client.get(url, headers=_get_headers(), params=params)
            resp.raise_for_status()
            payload = resp.json()

            for item in payload.get("data", []):
                attrs = item.get("attributes", {})
                rels = item.get("relationships", {})
                pool_address = attrs.get("address")
                tvl = float(attrs.get("reserve_in_usd") or 0)

                if not (min_tvl_usd <= tvl <= max_tvl_usd):
                    continue

                base_token_id = rels.get("base_token", {}).get("data", {}).get("id", "")
                quote_token_id = rels.get("quote_token", {}).get("data", {}).get("id", "")
                mint_a = base_token_id.replace("solana_", "")
                mint_b = quote_token_id.replace("solana_", "")

                longtail_pools.append(
                    {
                        "address": pool_address,
                        "name": attrs.get("name", "Unknown"),
                        "tvl_usd": tvl,
                        "volume_24h_usd": float(attrs.get("volume_usd", {}).get("h24") or 0),
                        "mint_a": mint_a,
                        "mint_b": mint_b,
                        "price_a": float(attrs.get("base_token_price_usd") or 0),
                        "price_b": float(attrs.get("quote_token_price_usd") or 0),
                    }
                )

    logger.info(f"Discovered {len(longtail_pools)} long-tail Orca pools via CoinGecko API")
    return longtail_pools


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

        deep_zombie = is_deep_out_of_range(
            tick_current, pos.tick_lower_index, pos.tick_upper_index, tick_spacing
        )
        unclaimed_fees_usd = calculate_position_usd(
            pos.fee_owed_a, pos.fee_owed_b, dec_a, dec_b, price_a, price_b
        )

        zombies.append(
            {
                "pool_address": pool_addr,
                "pool_name": pool_meta["name"],
                "pool_tvl_usd": pool_meta["tvl_usd"],
                "position_address": item["pubkey"],
                "position_mint": bytes_to_base58(pos.position_mint),
                "tick_current": tick_current,
                "tick_lower": pos.tick_lower_index,
                "tick_upper": pos.tick_upper_index,
                "is_deep_zombie": deep_zombie,
                "liquidity_usd": round(usd_val, 2),
                "unclaimed_fees_usd": round(unclaimed_fees_usd, 4),
            }
        )

    return zombies


async def main(limit_pools: int = 10) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    pools = await fetch_longtail_orca_pools()
    target_pools = pools[:limit_pools]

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
                found = await scan_pool_positions(rpc, http_client, pool_meta, prices, decimals_map)
                all_zombies.extend(found)
                logger.info(f"Pool {pool_meta['name']}: {len(found)} zombie positions found")
                await asyncio.sleep(RPC_DELAY_SECONDS)
            except Exception as e:
                logger.warning(f"Skipping pool {pool_meta['address']}: {e}")

    out_path = DATA_DIR / "zombies_latest.json"
    result = {
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "pools_scanned": len(target_pools),
        "total_zombies": len(all_zombies),
        "total_zombie_liquidity_usd": round(sum(z["liquidity_usd"] for z in all_zombies), 2),
        "positions": sorted(all_zombies, key=lambda x: x["liquidity_usd"], reverse=True),
    }
    out_path.write_text(json.dumps(result, indent=2))
    logger.info(
        f"Scan complete! Saved {len(all_zombies)} zombie positions "
        f"(${result['total_zombie_liquidity_usd']:,.2f}) to {out_path}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Orca Longtail CLMM Zombie Scanner")
    parser.add_argument("--limit", type=int, default=10, help="Number of long-tail pools to scan")
    args = parser.parse_args()
    asyncio.run(main(limit_pools=args.limit))
