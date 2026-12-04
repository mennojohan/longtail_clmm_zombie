"""CLMM Math for Orca Whirlpool Position Calculations
Converts position liquidity + tick bounds into exact token amounts and unclaimed fees.
Based on Uniswap V3 math (Orca uses identical CLMM formulas)."""

import math
from typing import Tuple


def sqrt_price_from_tick(tick: int) -> float:
    """Convert tick index to sqrt_price (Q64.64 fixed point)."""
    return math.sqrt(1.0001 ** tick) * (2 ** 64)


def get_amounts_from_liquidity(
    liquidity: int,
    sqrt_price_current: int,
    tick_lower: int,
    tick_upper: int,
) -> Tuple[int, int]:
    """Calculate token_a and token_b amounts from position liquidity and tick bounds."""
    if liquidity == 0:
        return 0, 0
    
    # Convert sqrt prices from Q64.64 fixed point to float
    sqrt_price = sqrt_price_current / (2 ** 64)
    sqrt_price_a = sqrt_price_from_tick(tick_lower) / (2 ** 64)
    sqrt_price_b = sqrt_price_from_tick(tick_upper) / (2 ** 64)
    
    amount_a = 0
    amount_b = 0
    
    # Case 1: Current price below range (only token_a)
    if sqrt_price <= sqrt_price_a:
        amount_a = liquidity * (sqrt_price_b - sqrt_price_a) / (sqrt_price_a * sqrt_price_b)
    
    # Case 2: Current price above range (only token_b)
    elif sqrt_price >= sqrt_price_b:
        amount_b = liquidity * (sqrt_price_b - sqrt_price_a)
    
    # Case 3: Current price in range (both tokens)
    else:
        amount_a = liquidity * (sqrt_price_b - sqrt_price) / (sqrt_price * sqrt_price_b)
        amount_b = liquidity * (sqrt_price - sqrt_price_a)
    
    return int(amount_a), int(amount_b)


def calculate_unclaimed_fees(
    liquidity: int,
    fee_growth_inside_a: int,
    fee_growth_inside_b: int,
    fee_growth_checkpoint_a: int,
    fee_growth_checkpoint_b: int,
) -> Tuple[int, int]:
    """Calculate unclaimed fees for a position."""
    if liquidity == 0:
        return 0, 0
    
    # Calculate fee deltas (handle Q64.64 fixed point and potential overflow)
    fee_delta_a = max(0, fee_growth_inside_a - fee_growth_checkpoint_a)
    fee_delta_b = max(0, fee_growth_inside_b - fee_growth_checkpoint_b)
    
    # Calculate owed fees (Q64.64 fixed point division)
    fee_owed_a = (liquidity * fee_delta_a) // (2 ** 64)
    fee_owed_b = (liquidity * fee_delta_b) // (2 ** 64)
    
    return int(fee_owed_a), int(fee_owed_b)


def is_position_out_of_range(
    tick_current: int,
    tick_lower: int,
    tick_upper: int,
) -> bool:
    """Check if position is out of range."""
    return tick_current < tick_lower or tick_current > tick_upper

def is_deep_out_of_range(
    tick_current: int,
    tick_lower: int,
    tick_upper: int,
    tick_spacing: int,
    threshold_multiplier: int = 50,
) -> bool:
    """Check if position is DEEP out of range (heuristic: >50 tick spacings away)."""
    # Guard: Must be out of range first
    if not is_position_out_of_range(tick_current, tick_lower, tick_upper):
        return False
    
    distance_from_lower = abs(tick_current - tick_lower)
    distance_from_upper = abs(tick_current - tick_upper)
    min_distance = min(distance_from_lower, distance_from_upper)
    
    threshold = tick_spacing * threshold_multiplier
    return min_distance > threshold