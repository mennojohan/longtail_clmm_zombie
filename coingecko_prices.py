"""CoinGecko Pro On-Chain Price API Client with Batch Support."""

import logging
import os
from typing import Dict, List

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "")
COINGECKO_BASE_URL = os.getenv(
    "COINGECKO_BASE_URL",
    "https://pro-api.coingecko.com/api/v3/onchain",
)
MAX_BATCH_SIZE = 100

def _get_headers() -> Dict[str, str]:
    headers = {"Accept": "application/json"}
    if COINGECKO_API_KEY:
        header_name = (
            "x-cg-pro-api-key"
            if "pro-api" in COINGECKO_BASE_URL
            else "x-cg-demo-api-key"
        )
        headers[header_name] = COINGECKO_API_KEY
    return headers

async def fetch_prices_batch(
    token_mints: List[str],
    timeout: float = 10.0,
) -> Dict[str, float]:
    """Fetch USD prices for multiple Solana tokens in a single batched CoinGecko API call."""
    if not token_mints:
        return {}

    unique_mints = list(dict.fromkeys(token_mints))

    if len(unique_mints) > MAX_BATCH_SIZE:
        prices: Dict[str, float] = {}
        for i in range(0, len(unique_mints), MAX_BATCH_SIZE):
            chunk = unique_mints[i : i + MAX_BATCH_SIZE]
            chunk_prices = await fetch_prices_batch(chunk, timeout)
            prices.update(chunk_prices)
        return prices

    addresses_param = ",".join(unique_mints)
    url = f"{COINGECKO_BASE_URL}/simple/networks/solana/token_price/{addresses_param}"

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url, headers=_get_headers())
            response.raise_for_status()
            payload = response.json()

        token_prices = (
            payload.get("data", {})
            .get("attributes", {})
            .get("token_prices", {})
        )

        prices: Dict[str, float] = {}
        for mint in unique_mints:
            raw_price = token_prices.get(mint)
            try:
                prices[mint] = float(raw_price) if raw_price is not None else 0.0
            except (ValueError, TypeError):
                logger.warning(f"Invalid price data for {mint}: {raw_price}")
                prices[mint] = 0.0

        logger.info(
            f"Fetched {sum(1 for p in prices.values() if p > 0)}/{len(unique_mints)} prices from CoinGecko API"
        )
        return prices

    except httpx.HTTPError as e:
        logger.error(f"HTTP error fetching CoinGecko prices: {e}")
        return {mint: 0.0 for mint in unique_mints}

    except Exception as e:
        logger.error(f"Unexpected error fetching CoinGecko prices: {e}")
        return {mint: 0.0 for mint in unique_mints}


def calculate_position_usd(
    amount_a: int,
    amount_b: int,
    decimals_a: int,
    decimals_b: int,
    price_a: float,
    price_b: float,
) -> float:
    """Calculate total USD value of an LP position."""
    usd_a = (amount_a / (10 ** decimals_a)) * price_a
    usd_b = (amount_b / (10 ** decimals_b)) * price_b
    return usd_a + usd_b
