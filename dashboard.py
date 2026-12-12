"""Solana Long-Tail CLMM/DLMM Zombie Liquidity Dashboard."""

import json
import re
from pathlib import Path
from typing import Any, Dict

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Solana Long-Tail Liquidity Depth | CoinGecko API",
    page_icon="📊",
    layout="wide",
)

DATA_DIR = Path(__file__).parent / "data"
V2_DATA_PATH = DATA_DIR / "zombies_v2_latest.json"
V1_DATA_PATH = DATA_DIR / "zombies_latest.json"
LOGO_PATH = Path(__file__).parent / "assets" / "coingecko_logo.png"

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


@st.cache_data(ttl=600)
def load_data() -> Dict[str, Any]:
    path = V2_DATA_PATH if V2_DATA_PATH.exists() else V1_DATA_PATH
    if not path.exists():
        st.error("Run `python scan_zombies_v2.py` first to generate scan data.")
        st.stop()
    return json.loads(path.read_text())

import base64

def render_coingecko_attribution(logo_path: Path) -> None:
    """Render official CoinGecko API attribution with clickable logo and link."""
    api_url = "https://" + "www.coingecko.com/en/api"
    if logo_path.exists():
        b64 = base64.b64encode(logo_path.read_bytes()).decode()
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:10px;margin:4px 0 12px 0;">'
            f'<span style="font-size:14px;font-weight:600;">Powered by</span>'
            f'<a href="{api_url}" target="_blank" rel="noopener">'
            f'<img src="data:image/png;base64,{b64}" style="height:28px;vertical-align:middle;" alt="CoinGecko API"/>'
            f'</a></div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(f"**[Powered by CoinGecko API]({api_url})**")


def main() -> None:
    data = load_data()
    positions = data.get("positions", [])
    if not positions:
        st.info("No zombie positions found.")
        st.stop()

    df_pos = pd.DataFrame(positions)
    if "dex" not in df_pos.columns:
        df_pos["dex"] = "orca"
    if "days_dormant" not in df_pos.columns:
        df_pos["days_dormant"] = None
    if "pct_off_range" not in df_pos.columns:
        df_pos["pct_off_range"] = 0.0


    scanned_pools = data.get("scanned_pools", [])
    if scanned_pools:
        pool_entries = [
            (p["pool_address"], str(p["dex"]).upper(), str(p["pool_name"]), float(p["pool_tvl_usd"]))
            for p in scanned_pools
        ]
    else:
        pool_entries = [
            (
                addr,
                str(grp["dex"].iloc[0]).upper(),
                str(grp["pool_name"].iloc[0]),
                float(grp["pool_tvl_usd"].iloc[0]),
            )
            for addr, grp in df_pos.groupby("pool_address")
        ]

    rows = []
    for pool_addr, dex, raw_pool_name, cg_tvl in pool_entries:
        group = df_pos[df_pos["pool_address"] == pool_addr]
        name = f"{raw_pool_name} ({dex})"
        oor_usd = float(group["liquidity_usd"].sum()) if not group.empty else 0.0

        valid_days = group["days_dormant"].dropna() if not group.empty else pd.Series(dtype=float)
        if not valid_days.empty:
            zombie_90d_usd = float(group[group["days_dormant"] >= 90]["liquidity_usd"].sum())
            dormant_30_89_usd = float(
                group[(group["days_dormant"] >= 30) & (group["days_dormant"] < 90)]["liquidity_usd"].sum()
            )
            recent_oor_usd = max(0.0, oor_usd - zombie_90d_usd - dormant_30_89_usd)
            avg_days = float(valid_days.mean())
        elif not group.empty:
            zombie_90d_usd = float(group[group["is_deep_zombie"]]["liquidity_usd"].sum())
            dormant_30_89_usd = 0.0
            recent_oor_usd = max(0.0, oor_usd - zombie_90d_usd)
            avg_days = None
        else:
            zombie_90d_usd = 0.0
            dormant_30_89_usd = 0.0
            recent_oor_usd = 0.0
            avg_days = None

        dormant_total_usd = zombie_90d_usd + dormant_30_89_usd
        rows.append(
            {
                "pool_address": pool_addr,
                "is_major_only": is_major_only_pair(raw_pool_name),
                "DEX": dex,
                "Pool": name,
                "CoinGecko TVL": cg_tvl,
                "Active TVL": max(0.0, cg_tvl - oor_usd),
                "Recent Dip (<30d)": recent_oor_usd,
                "Dormant (30-89d)": dormant_30_89_usd,
                "90d+ Zombie TVL": zombie_90d_usd,
                "Total Zombie (30d+)": dormant_total_usd,
                "Out-of-Range %": (oor_usd / cg_tvl * 100) if cg_tvl > 0 else 0.0,
                "Zombie 30d+ %": (dormant_total_usd / cg_tvl * 100) if cg_tvl > 0 else 0.0,
                "Avg Days Dormant": avg_days,
                "Max % Off-Range": float(group["pct_off_range"].max()) if not group.empty else 0.0,
            }
        )


    df_pools = pd.DataFrame(rows).sort_values("Zombie 30d+ %", ascending=False)

    head_left, head_right = st.columns([3, 1])
    with head_left:
        st.title("Solana Long-Tail Liquidity Depth")
        st.caption(
            "On-chain position state decoded from Orca Whirlpools & Meteora DLMM "
            "using CoinGecko Pro market pricing."
        )
    with head_right:
        render_coingecko_attribution(LOGO_PATH)
        st.caption(
            f"Scan: {data.get('scanned_at', '')[:16].replace('T', ' ')} UTC "
            f"({data.get('pools_scanned', 50)} pools)"
        )

    dexes = sorted(df_pools["DEX"].unique().tolist())
    if len(dexes) > 1:
        choice = st.radio("Protocol", ["ALL"] + dexes, horizontal=True, label_visibility="collapsed")
        if choice != "ALL":
            df_pools = df_pools[df_pools["DEX"] == choice]

    if df_pools.empty:
        st.warning("No pools match the current filter selection.")
        st.stop()

    active_pool_addrs = set(df_pools["pool_address"])
    df_pos_filtered = df_pos[df_pos["pool_address"].isin(active_pool_addrs)].copy()

    total_cg = df_pools["CoinGecko TVL"].sum()
    total_oor = (
        df_pools["Recent Dip (<30d)"].sum()
        + df_pools["Dormant (30-89d)"].sum()
        + df_pools["90d+ Zombie TVL"].sum()
    )
    total_zombie = df_pools["Total Zombie (30d+)"].sum()
    oor_pct = (total_oor / total_cg * 100) if total_cg > 0 else 0.0
    zombie_pct = (total_zombie / total_cg * 100) if total_cg > 0 else 0.0

    oor_count = len(df_pos_filtered)
    zombie_30d_mask = df_pos_filtered["days_dormant"].fillna(0) >= 30
    zombie_30d_count = int(zombie_30d_mask.sum())

    kpi1, kpi2, kpi3 = st.columns(3)
    kpi1.metric(
        label="Tracked Pool TVL",
        value=f"${total_cg:,.0f}",
        delta=f"{len(df_pools)} pools ($50K–$1M)",
        delta_color="off",
    )
    kpi2.metric(
        label="Out-of-Range Liquidity",
        value=f"${total_oor:,.0f}",
        delta=f"{oor_pct:.1f}% of TVL ({oor_count} positions)",
        delta_color="inverse",
    )
    kpi3.metric(
        label="Dormant Liquidity (30d+)",
        value=f"${total_zombie:,.0f}",
        delta=f"{zombie_pct:.1f}% of TVL ({zombie_30d_count} positions)",
        delta_color="inverse",
    )
   
    st.subheader("Liquidity Distribution by Pool")
    st.markdown(
        '<div style="display:flex;gap:18px;font-size:13px;margin-bottom:8px;flex-wrap:wrap;">'
        '<span><span style="color:#22c55e;">●</span> Active TVL</span>'
        '<span><span style="color:#38bdf8;">●</span> Recent Dip (&lt;30d)</span>'
        '<span><span style="color:#f59e0b;">●</span> Dormant (30-89d)</span>'
        '<span><span style="color:#ef4444;">●</span> 90d+ Inactive TVL</span>'
        '</div>',
        unsafe_allow_html=True,
    )

    melted = df_pools.melt(
        id_vars=["Pool", "Zombie 30d+ %"],
        value_vars=["Active TVL", "Recent Dip (<30d)", "Dormant (30-89d)", "90d+ Zombie TVL"],
        var_name="Status",
        value_name="USD",
    )

    with st.container(height=360, border=False):
        chart = (
            alt.Chart(melted)
            .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
            .encode(
                y=alt.Y(
                    "Pool:N",
                    sort=alt.EncodingSortField(field="Zombie 30d+ %", order="descending"),
                    title="",
                    axis=alt.Axis(labelFontSize=12, labelLimit=175, minExtent=175, maxExtent=175),
                ),
                x=alt.X(
                    "USD:Q",
                    scale=alt.Scale(domain=[0, 1_000_000]),
                    axis=None,
                ),
                color=alt.Color(
                    "Status:N",
                    scale=alt.Scale(
                        domain=["Active TVL", "Recent Dip (<30d)", "Dormant (30-89d)", "90d+ Zombie TVL"],
                        range=["#22c55e", "#38bdf8", "#f59e0b", "#ef4444"],
                    ),
                    legend=None,
                ),
                tooltip=["Pool", "Status", alt.Tooltip("USD:Q", format="$,.0f")],
            )
            .properties(height=alt.Step(28))
        )
        st.altair_chart(chart, width="stretch")

    x_axis = (
        alt.Chart(melted.head(1))
        .mark_point(opacity=0)
        .encode(
            y=alt.Y(
                "Pool:N",
                title="",
                axis=alt.Axis(labelOpacity=0, ticks=False, domain=False, minExtent=175, maxExtent=175),
            ),
            x=alt.X(
                "USD:Q",
                scale=alt.Scale(domain=[0, 1_000_000]),
                title="Liquidity (USD)",
                axis=alt.Axis(format="$,.0f", tickCount=5),
            ),
        )
        .properties(height=45)
        .configure_view(strokeWidth=0)
    )
    st.altair_chart(x_axis, width="stretch")

    st.subheader("Pool-Level Liquidity Table")
    st.dataframe(
        df_pools[
            [
                "DEX",
                "Pool",
                "CoinGecko TVL",
                "Active TVL",
                "Total Zombie (30d+)",
                "Out-of-Range %",
                "Zombie 30d+ %",
                "Avg Days Dormant",
                "Max % Off-Range",
            ]
        ],
        width="stretch",
        height=360,
        hide_index=True,
        column_config={
            "CoinGecko TVL": st.column_config.NumberColumn(format="$%,.0f"),
            "Active TVL": st.column_config.NumberColumn(format="$%,.0f"),
            "Total Zombie (30d+)": st.column_config.NumberColumn("Dormant (30d+)", format="$%,.0f"),
            "Out-of-Range %": st.column_config.NumberColumn(format="%.1f%%"),
            "Zombie 30d+ %": st.column_config.NumberColumn("Dormant 30d+ %", format="%.1f%%"),
            "Avg Days Dormant": st.column_config.NumberColumn(format="%.0f d"),
            "Max % Off-Range": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )

    with st.expander("🔍 Inspect Individual Dormant Positions (30d+ On-Chain Lookup)"):
        df_abandoned = df_pos_filtered[zombie_30d_mask].sort_values("liquidity_usd", ascending=False).copy()

        search_query = st.text_input(
            "Filter by pool name or Solana position address:",
            placeholder="e.g. MUSK, JLP, NVDAx, or position address...",
        ).strip().lower()

        if search_query:
            df_abandoned = df_abandoned[
                df_abandoned["pool_name"].str.lower().str.contains(search_query, na=False)
                | df_abandoned["position_address"].str.lower().str.contains(search_query, na=False)
            ]

        if df_abandoned.empty:
            st.info("No 30d+ dormant positions match your search.")
        else:
            df_abandoned["DEX"] = df_abandoned["dex"].str.upper()
            df_abandoned["Solscan"] = "https://solscan.io/account/" + df_abandoned["position_address"].astype(str)
            st.dataframe(
                df_abandoned[
                    [
                        "DEX",
                        "pool_name",
                        "liquidity_usd",
                        "days_dormant",
                        "pct_off_range",
                        "unclaimed_fees_usd",
                        "Solscan",
                    ]
                ].head(50),
                width="stretch",
                height=360,
                hide_index=True,
                column_config={
                    "pool_name": st.column_config.TextColumn("Pool"),
                    "liquidity_usd": st.column_config.NumberColumn("Idle Liquidity", format="$%,.2f"),
                    "days_dormant": st.column_config.NumberColumn("Days Dormant", format="%d d"),
                    "pct_off_range": st.column_config.NumberColumn("% Off-Range", format="%.1f%%"),
                    "unclaimed_fees_usd": st.column_config.NumberColumn("Unclaimed Fees", format="$%,.2f"),
                    "Solscan": st.column_config.LinkColumn(
                        "On-Chain Account",
                        display_text=r"https://solscan.io/account/([A-Za-z0-9]{6}).*",
                    ),
                },
            )


if __name__ == "__main__":
    main()