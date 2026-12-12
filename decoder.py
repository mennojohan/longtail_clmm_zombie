"""
Orca Whirlpool Account Decoder

Matches the official Orca Whirlpool Rust struct layout byte-for-byte (653 bytes).
Source: https://github.com/orca-so/whirlpools/blob/main/programs/whirlpool/src/state/whirlpool.rs
"""

import math

from construct import (
    Array,
    Bytes,
    BytesInteger,
    Int8ul,
    Int16ul,
    Int32sl,
    Int64ul,
    Struct,
)
from solders.pubkey import Pubkey

WhirlpoolRewardInfo = Struct(
    "mint" / Bytes(32),
    "vault" / Bytes(32),
    "authority" / Bytes(32),
    "emissions_per_second_x64" / BytesInteger(16, swapped=True),
    "growth_global_x64" / BytesInteger(16, swapped=True),
)

WhirlpoolAccount = Struct(
    "discriminator" / Bytes(8),
    "whirlpools_config" / Bytes(32),
    "whirlpool_bump" / Array(1, Int8ul),
    "tick_spacing" / Int16ul,
    "tick_spacing_seed" / Bytes(2),
    "fee_rate" / Int16ul,
    "protocol_fee_rate" / Int16ul,
    "liquidity" / BytesInteger(16, swapped=True),
    "sqrt_price" / BytesInteger(16, swapped=True),
    "tick_current_index" / Int32sl,
    "protocol_fee_owed_a" / Int64ul,
    "protocol_fee_owed_b" / Int64ul,
    "token_mint_a" / Bytes(32),
    "token_mint_b" / Bytes(32),
    "token_vault_a" / Bytes(32),
    "token_vault_b" / Bytes(32),
    "fee_growth_global_a" / BytesInteger(16, swapped=True),
    "fee_growth_global_b" / BytesInteger(16, swapped=True),
    "reward_last_updated_timestamp" / Int64ul,
    "reward_infos" / Array(3, WhirlpoolRewardInfo),
)

WHIRLPOOL_DISCRIMINATOR = bytes([0x3F, 0x95, 0xD1, 0x0C, 0xE1, 0x80, 0x63, 0x09])


def decode_pool_state(data: bytes) -> dict:
    """Decode raw 653-byte Whirlpool account bytes into a dictionary."""
    if len(data) != 653:
        raise ValueError(f"Invalid Whirlpool account size: {len(data)} bytes (expected 653)")

    try:
        parsed = WhirlpoolAccount.parse(data)
    except Exception as e:
        raise ValueError(f"Failed to parse Whirlpool account structure: {e}")

    if parsed.discriminator != WHIRLPOOL_DISCRIMINATOR:
        raise ValueError(
            f"Invalid discriminator: {parsed.discriminator.hex()} "
            f"(expected: {WHIRLPOOL_DISCRIMINATOR.hex()})"
        )

    return {
        "whirlpools_config": bytes_to_base58(parsed.whirlpools_config),
        "whirlpool_bump": parsed.whirlpool_bump[0],
        "tick_spacing": parsed.tick_spacing,
        "tick_spacing_seed": parsed.tick_spacing_seed.hex(),
        "fee_rate": parsed.fee_rate,
        "protocol_fee_rate": parsed.protocol_fee_rate,
        "liquidity": parsed.liquidity,
        "sqrt_price": parsed.sqrt_price,
        "tick_current_index": parsed.tick_current_index,
        "protocol_fee_owed_a": parsed.protocol_fee_owed_a,
        "protocol_fee_owed_b": parsed.protocol_fee_owed_b,
        "token_mint_a": bytes_to_base58(parsed.token_mint_a),
        "token_mint_b": bytes_to_base58(parsed.token_mint_b),
        "token_vault_a": bytes_to_base58(parsed.token_vault_a),
        "token_vault_b": bytes_to_base58(parsed.token_vault_b),
        "fee_growth_global_a": parsed.fee_growth_global_a,
        "fee_growth_global_b": parsed.fee_growth_global_b,
        "reward_last_updated_timestamp": parsed.reward_last_updated_timestamp,
        "reward_infos": [
            {
                "mint": bytes_to_base58(info.mint),
                "vault": bytes_to_base58(info.vault),
                "authority": bytes_to_base58(info.authority),
                "emissions_per_second_x64": info.emissions_per_second_x64,
                "growth_global_x64": info.growth_global_x64,
            }
            for info in parsed.reward_infos
        ],
    }


def calculate_price_from_sqrt(sqrt_price_x64: int, decimals_a: int, decimals_b: int) -> float:
    """Convert Q64.64 sqrt_price to human-readable price adjusted for token decimals."""
    price = (sqrt_price_x64 / (2 ** 64)) ** 2
    return price * (10 ** decimals_a) / (10 ** decimals_b)


def calculate_tick_from_sqrt_price(sqrt_price_x64: int) -> int:
    """Calculate tick index from Q64.64 sqrt_price."""
    price = (sqrt_price_x64 / (2 ** 64)) ** 2
    return int(round(math.log(price) / math.log(1.0001)))


def bytes_to_base58(raw_bytes: bytes) -> str:
    """Convert 32 raw bytes to a Base58 Solana address."""
    return str(Pubkey.from_bytes(raw_bytes))
