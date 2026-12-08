"""Meteora DLMM Account Decoder."""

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

LBPAIR_DISCRIMINATOR = bytes.fromhex("210b3162b565b10d")
POSITIONV2_DISCRIMINATOR = bytes.fromhex("75b0d4c7f5b485b6")
POSITION_V1_DISCRIMINATOR = bytes.fromhex("aabc8fe47a40f7d0")

LbPairAccount = Struct(
    "discriminator" / Bytes(8),
    "parameters" / Bytes(32),
    "v_parameters" / Bytes(32),
    "bump_seed" / Array(1, Int8ul),
    "bin_step_seed" / Bytes(2),
    "pair_type" / Int8ul,
    "active_id" / Int32sl,
    "bin_step" / Int16ul,
    "status" / Int8ul,
    "require_base_factor_seed" / Int8ul,
    "base_factor_seed" / Bytes(2),
    "activation_type" / Int8ul,
    "padding" / Bytes(1),
    "token_x_mint" / Bytes(32),
    "token_y_mint" / Bytes(32),
    "token_x_reserve" / Bytes(32),
    "token_y_reserve" / Bytes(32),
)

PositionV1Account = Struct(
    "discriminator" / Bytes(8),
    "lb_pair" / Bytes(32),
    "owner" / Bytes(32),
    "liquidity" / BytesInteger(16, swapped=True),
    "lower_bin_id" / Int32sl,
    "upper_bin_id" / Int32sl,
    "last_updated_at" / Int64ul,
    "fee_x_pending" / Int64ul,
    "fee_y_pending" / Int64ul,
)


def bytes_to_base58(raw_bytes: bytes) -> str:
    """Convert raw bytes to Base58 Solana address."""
    return str(Pubkey.from_bytes(raw_bytes))


def decode_meteora_pool_state(data: bytes) -> dict:
    """Decode Meteora LbPair account into a unified pool state schema."""
    if len(data) < 200:
        raise ValueError(f"Invalid Meteora LbPair size: {len(data)} bytes")

    try:
        parsed = LbPairAccount.parse(data)
    except Exception as e:
        raise ValueError(f"Failed to parse Meteora LbPair: {e}")

    if parsed.discriminator != LBPAIR_DISCRIMINATOR:
        raise ValueError(
            f"Invalid LbPair discriminator: {parsed.discriminator.hex()} "
            f"(expected: {LBPAIR_DISCRIMINATOR.hex()})"
        )

    return {
        "active_id": parsed.active_id,
        "bin_step": parsed.bin_step,
        "token_mint_a": bytes_to_base58(parsed.token_x_mint),
        "token_mint_b": bytes_to_base58(parsed.token_y_mint),
        "reserve_x": bytes_to_base58(parsed.token_x_reserve),
        "reserve_y": bytes_to_base58(parsed.token_y_reserve),
        "tick_current_index": parsed.active_id,
        "tick_spacing": parsed.bin_step,
    }


def decode_meteora_position(data: bytes) -> dict:
    """Decode Meteora Position (v1 or v2) into a unified position schema."""
    if len(data) < 100:
        raise ValueError(f"Invalid Meteora Position size: {len(data)} bytes")

    discriminator = data[:8]

    if discriminator == POSITIONV2_DISCRIMINATOR:
        if len(data) < 7928:
            raise ValueError(f"Invalid Meteora PositionV2 size: {len(data)} bytes")

        lb_pair = bytes_to_base58(data[8:40])
        owner = bytes_to_base58(data[40:72])

        liquidity_shares = []
        offset_shares = 72
        for i in range(70):
            share_bytes = data[offset_shares + i * 16 : offset_shares + (i + 1) * 16]
            liquidity_shares.append(int.from_bytes(share_bytes, "little"))

        total_liquidity = sum(liquidity_shares)

        offset_bin_range = 7912
        lower_bin_id = int.from_bytes(data[offset_bin_range : offset_bin_range + 4], "little", signed=True)
        upper_bin_id = int.from_bytes(data[offset_bin_range + 4 : offset_bin_range + 8], "little", signed=True)
        last_updated_at = int.from_bytes(data[offset_bin_range + 8 : offset_bin_range + 16], "little")

        offset_fee_info = 1192
        fee_x_pending = int.from_bytes(data[offset_fee_info + 32 : offset_fee_info + 40], "little")
        fee_y_pending = int.from_bytes(data[offset_fee_info + 40 : offset_fee_info + 48], "little")

        return {
            "lb_pair": lb_pair,
            "owner": owner,
            "liquidity": total_liquidity,
            "liquidity_shares": liquidity_shares,
            "lower_bin_id": lower_bin_id,
            "upper_bin_id": upper_bin_id,
            "tick_lower": lower_bin_id,
            "tick_upper": upper_bin_id,
            "fee_owed_a": fee_x_pending,
            "fee_owed_b": fee_y_pending,
            "last_updated_at": last_updated_at,
            "version": "v2",
        }

    elif discriminator == POSITION_V1_DISCRIMINATOR:
        try:
            parsed = PositionV1Account.parse(data)
        except Exception as e:
            raise ValueError(f"Failed to parse Meteora Position V1: {e}")

        return {
            "lb_pair": bytes_to_base58(parsed.lb_pair),
            "owner": bytes_to_base58(parsed.owner),
            "liquidity": parsed.liquidity,
            "lower_bin_id": parsed.lower_bin_id,
            "upper_bin_id": parsed.upper_bin_id,
            "tick_lower": parsed.lower_bin_id,
            "tick_upper": parsed.upper_bin_id,
            "fee_owed_a": parsed.fee_x_pending,
            "fee_owed_b": parsed.fee_y_pending,
            "last_updated_at": parsed.last_updated_at,
            "version": "v1",
        }

    raise ValueError(f"Unknown Meteora Position discriminator: {discriminator.hex()}")


def calculate_bin_price(bin_id: int, bin_step: int) -> float:
    """Calculate price from bin_id and bin_step: (1 + bin_step / 10000) ^ bin_id."""
    return (1 + bin_step / 10000.0) ** bin_id


"""Meteora DLMM Account Decoder."""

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

LBPAIR_DISCRIMINATOR = bytes.fromhex("210b3162b565b10d")
POSITIONV2_DISCRIMINATOR = bytes.fromhex("75b0d4c7f5b485b6")
POSITION_V1_DISCRIMINATOR = bytes.fromhex("aabc8fe47a40f7d0")

LbPairAccount = Struct(
    "discriminator" / Bytes(8),
    "parameters" / Bytes(32),
    "v_parameters" / Bytes(32),
    "bump_seed" / Array(1, Int8ul),
    "bin_step_seed" / Bytes(2),
    "pair_type" / Int8ul,
    "active_id" / Int32sl,
    "bin_step" / Int16ul,
    "status" / Int8ul,
    "require_base_factor_seed" / Int8ul,
    "base_factor_seed" / Bytes(2),
    "activation_type" / Int8ul,
    "padding" / Bytes(1),
    "token_x_mint" / Bytes(32),
    "token_y_mint" / Bytes(32),
    "token_x_reserve" / Bytes(32),
    "token_y_reserve" / Bytes(32),
)

PositionV1Account = Struct(
    "discriminator" / Bytes(8),
    "lb_pair" / Bytes(32),
    "owner" / Bytes(32),
    "liquidity" / BytesInteger(16, swapped=True),
    "lower_bin_id" / Int32sl,
    "upper_bin_id" / Int32sl,
    "last_updated_at" / Int64ul,
    "fee_x_pending" / Int64ul,
    "fee_y_pending" / Int64ul,
)


def bytes_to_base58(raw_bytes: bytes) -> str:
    """Convert raw bytes to Base58 Solana address."""
    return str(Pubkey.from_bytes(raw_bytes))


def decode_meteora_pool_state(data: bytes) -> dict:
    """Decode Meteora LbPair account into a unified pool state schema."""
    if len(data) < 200:
        raise ValueError(f"Invalid Meteora LbPair size: {len(data)} bytes")

    try:
        parsed = LbPairAccount.parse(data)
    except Exception as e:
        raise ValueError(f"Failed to parse Meteora LbPair: {e}")

    if parsed.discriminator != LBPAIR_DISCRIMINATOR:
        raise ValueError(
            f"Invalid LbPair discriminator: {parsed.discriminator.hex()} "
            f"(expected: {LBPAIR_DISCRIMINATOR.hex()})"
        )

    return {
        "active_id": parsed.active_id,
        "bin_step": parsed.bin_step,
        "token_mint_a": bytes_to_base58(parsed.token_x_mint),
        "token_mint_b": bytes_to_base58(parsed.token_y_mint),
        "reserve_x": bytes_to_base58(parsed.token_x_reserve),
        "reserve_y": bytes_to_base58(parsed.token_y_reserve),
        "tick_current_index": parsed.active_id,
        "tick_spacing": parsed.bin_step,
    }


def decode_meteora_position(data: bytes) -> dict:
    """Decode Meteora Position (v1 or v2) into a unified position schema."""
    if len(data) < 100:
        raise ValueError(f"Invalid Meteora Position size: {len(data)} bytes")

    discriminator = data[:8]

    if discriminator == POSITIONV2_DISCRIMINATOR:
        lb_pair = bytes_to_base58(data[8:40])
        owner = bytes_to_base58(data[40:72])

        liquidity_shares = []
        offset_shares = 72
        for i in range(70):
            share_bytes = data[offset_shares + i * 16 : offset_shares + (i + 1) * 16]
            liquidity_shares.append(int.from_bytes(share_bytes, "little"))

        total_liquidity = sum(liquidity_shares)

        offset_bin_range = 7912
        lower_bin_id = int.from_bytes(data[offset_bin_range : offset_bin_range + 4], "little", signed=True)
        upper_bin_id = int.from_bytes(data[offset_bin_range + 4 : offset_bin_range + 8], "little", signed=True)
        last_updated_at = int.from_bytes(data[offset_bin_range + 8 : offset_bin_range + 16], "little")

        offset_fee_info = 1192
        fee_x_pending = int.from_bytes(data[offset_fee_info + 32 : offset_fee_info + 40], "little")
        fee_y_pending = int.from_bytes(data[offset_fee_info + 40 : offset_fee_info + 48], "little")

        return {
            "lb_pair": lb_pair,
            "owner": owner,
            "liquidity": total_liquidity,
            "liquidity_shares": liquidity_shares,
            "lower_bin_id": lower_bin_id,
            "upper_bin_id": upper_bin_id,
            "tick_lower": lower_bin_id,
            "tick_upper": upper_bin_id,
            "fee_owed_a": fee_x_pending,
            "fee_owed_b": fee_y_pending,
            "last_updated_at": last_updated_at,
            "version": "v2",
        }

    elif discriminator == POSITION_V1_DISCRIMINATOR:
        try:
            parsed = PositionV1Account.parse(data)
        except Exception as e:
            raise ValueError(f"Failed to parse Meteora Position V1: {e}")

        return {
            "lb_pair": bytes_to_base58(parsed.lb_pair),
            "owner": bytes_to_base58(parsed.owner),
            "liquidity": parsed.liquidity,
            "lower_bin_id": parsed.lower_bin_id,
            "upper_bin_id": parsed.upper_bin_id,
            "tick_lower": parsed.lower_bin_id,
            "tick_upper": parsed.upper_bin_id,
            "fee_owed_a": parsed.fee_x_pending,
            "fee_owed_b": parsed.fee_y_pending,
            "last_updated_at": parsed.last_updated_at,
            "version": "v1",
        }

    raise ValueError(f"Unknown Meteora Position discriminator: {discriminator.hex()}")


def calculate_bin_price(bin_id: int, bin_step: int) -> float:
    """Calculate price from bin_id and bin_step: (1 + bin_step / 10000) ^ bin_id."""
    return (1 + bin_step / 10000.0) ** bin_id


def calculate_meteora_position_amounts(
    position: dict,
    active_bin_id: int,
    bin_step: int,
) -> tuple:
    """Calculate exact raw token amounts (amount_x, amount_y) for out-of-range Meteora positions."""
    lower_bin_id = position.get("lower_bin_id", position.get("tick_lower"))
    upper_bin_id = position.get("upper_bin_id", position.get("tick_upper"))
    shares = position.get("liquidity_shares", [])
    
    if not shares and position.get("liquidity", 0) > 0:
        liq = position["liquidity"] / (1 << 64)
        if active_bin_id < lower_bin_id:
            mid_bin = (lower_bin_id + upper_bin_id) // 2
            return (int(liq / calculate_bin_price(mid_bin, bin_step)), 0)
        if active_bin_id > upper_bin_id:
            return (0, int(liq))


    # 100% Token X (market price dropped below position range)
    if active_bin_id < lower_bin_id:
        total_x = 0.0
        for i, share in enumerate(shares):
            if share > 0:
                bin_id = lower_bin_id + i
                price = calculate_bin_price(bin_id, bin_step)
                # Convert Q64.64 fixed-point share to raw units
                liq = share / (1 << 64)
                total_x += liq / price
        return (int(total_x), 0)

    # 100% Token Y (market price rose above position range)
    if active_bin_id > upper_bin_id:
        total_y = 0.0
        for i, share in enumerate(shares):
            if share > 0:
                liq = share / (1 << 64)
                total_y += liq
        return (0, int(total_y))

    return (0, 0)


METEORA_DLMM_PROGRAM_ID = "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo"