#!/usr/bin/env python3
"""
Generate and email an AWS spot pricing history report using data in pricing.db.

Content:
  - Coverage summary for P4/P5/P6 AWS spot instances
  - Table comparing latest price vs 30d/90d moving averages of daily medians
  - Charts: combined trend + per-instance AZ detail and trend/MAs
  - New: US-only spot vs on-demand overlay (median spot vs median on-demand) with 30d/90d MAs

This runs after the main daily intelligence email to avoid interference.
"""

import argparse
import base64
import os
import smtplib
import sqlite3
import sys
from datetime import datetime, timedelta
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib

# Use non-interactive backend for headless execution
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

# Ensure repository root on path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.pricing_config import get_database_path, get_email_recipients  # noqa: E402
from dotenv import load_dotenv
load_dotenv()
EMAIL_USER = os.environ.get("GMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")

TARGET_INSTANCES = [
    "p4d.24xlarge",
    "p5.48xlarge",
    "p5e.48xlarge",
    "p5en.48xlarge",
    "p6-b200.48xlarge",
    "p6-b300.48xlarge",
    "p6e-gb200.36xlarge",
]

# GPU type mapping for normalization (raw DB values -> display name)
# Note: H200 is further split by instance type in the chart
GPU_TYPE_MAP = {
    'A100_SXM': 'A100',
    'A100 SXM': 'A100',
    'H100_SXM': 'H100',
    'H100 SXM': 'H100',
    'H200': 'H200',
    'H200 SXM': 'H200',
    'H200_SXM': 'H200',
    'B200': 'B200',
    'B300': 'B300',
}

# Target GPU types for the bands chart (in desired display order)
# H200 will be split into p5e and p5en variants
TARGET_GPU_TYPES = ['A100', 'B200', 'B300', 'H100', 'H200']

# Instance type display names for legend
INSTANCE_DISPLAY_NAMES = {
    'p4d.24xlarge': 'p4d',
    'p4de.24xlarge': 'p4de',
    'p5.48xlarge': 'p5',
    'p5.4xlarge': 'p5-4x',
    'p5e.48xlarge': 'p5e',
    'p5en.48xlarge': 'p5en',
    'p6-b200.48xlarge': 'p6-b200',
    'p6-b300.48xlarge': 'p6-b300',
}

# Colors adapted for dark background
# All labels now include instance types for clarity in legend
GPU_COLORS = {
    'A100 (p4d/p4de)': '#00CED1',  # Cyan/teal - combines 40GB + 80GB variants
    'B200 (p6-b200)': '#9370DB',   # Purple
    'B300 (p6-b300)': '#FF6B6B',   # Coral/red
    'H100 (p5)': '#32CD32',        # Green
    'H200 (p5e)': '#FFFFFF',       # White
    'H200 (p5en)': '#FFD700',      # Gold/yellow
}

# H100 regions excluded from bands chart due to erroneous historical data
# Investigation (Jan 2025): Historical CSV showed H100 spot prices of $14-16/GPU in these regions,
# but on-demand pricing is only $8.94/GPU (Sydney) and similar (Canada).
# Spot prices should NEVER exceed on-demand - this indicates data quality issues in the CSV import.
# Decision: Exclude these regions rather than show misleading data.
# Regions affected: ap-southeast-2 (Sydney), ca-central-1 (Canada) and their AZs
H100_EXCLUDED_REGIONS = {
    'ap-southeast-2',      # Sydney - CSV showed $15.98/GPU spot vs $8.94/GPU on-demand
    'ap-southeast-2a',     # Sydney AZ
    'ap-southeast-2c',     # Sydney AZ
    'ca-central-1',        # Canada - CSV showed $14.13/GPU spot vs ~$8/GPU on-demand
    'ca-central-1d',       # Canada AZ
}

# Reporting windows
REPORT_LOOKBACK_DAYS = 420  # include full historic CSV + recent runs
AZ_DETAIL_DAYS = 180       # AZ-level lines can be noisy; cap to recent window


def fetch_spot_data(db_path: str) -> pd.DataFrame:
    """Load AWS spot records for target instances within the lookback window."""
    since_date = (datetime.utcnow() - timedelta(days=REPORT_LOOKBACK_DAYS)).date().isoformat()
    placeholders = ",".join(["?"] * len(TARGET_INSTANCES))
    query = f"""
        SELECT instance_type, region, availability_zone, snapshot_date, price, source
        FROM pricing_history
        WHERE provider='aws'
          AND pricing_model='spot'
          AND instance_type IN ({placeholders})
          AND snapshot_date >= ?
    """
    params = [*TARGET_INSTANCES, since_date]
    conn = sqlite3.connect(db_path)
    df = pd.read_sql(query, conn, params=params)
    conn.close()

    if df.empty:
        return df

    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    df["region_norm"] = df["region"].str.lower()
    return df


def fetch_on_demand_data(db_path: str) -> pd.DataFrame:
    """Load AWS on-demand records for target instances within the lookback window."""
    since_date = (datetime.utcnow() - timedelta(days=REPORT_LOOKBACK_DAYS)).date().isoformat()
    placeholders = ",".join(["?"] * len(TARGET_INSTANCES))
    query = f"""
        SELECT instance_type, region, snapshot_date, price, source
        FROM pricing_history
        WHERE provider='aws'
          AND pricing_model='on_demand'
          AND instance_type IN ({placeholders})
          AND snapshot_date >= ?
    """
    params = [*TARGET_INSTANCES, since_date]
    conn = sqlite3.connect(db_path)
    df = pd.read_sql(query, conn, params=params)
    conn.close()

    if df.empty:
        return df

    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    df["region_norm"] = df["region"].str.lower()
    return df


def fetch_spot_data_by_gpu(db_path: str) -> pd.DataFrame:
    """Load AWS spot records with GPU type info for bands chart.

    Returns per-GPU normalized pricing data grouped by GPU type and instance type.
    """
    raw_gpu_types = list(GPU_TYPE_MAP.keys())
    placeholders = ",".join(["?"] * len(raw_gpu_types))
    query = f"""
        SELECT gpu_type, gpu_count, region, availability_zone, snapshot_date, price, instance_type
        FROM pricing_history
        WHERE provider='aws'
          AND pricing_model='spot'
          AND gpu_type IN ({placeholders})
          AND gpu_count > 0
    """
    conn = sqlite3.connect(db_path)
    df = pd.read_sql(query, conn, params=raw_gpu_types)
    conn.close()

    if df.empty:
        return df

    # Convert to datetime
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])

    # Calculate per-GPU price (AWS spot is total instance pricing)
    df["per_gpu_price"] = df["price"] / df["gpu_count"]

    # Normalize GPU type names
    df["gpu_type_norm"] = df["gpu_type"].map(GPU_TYPE_MAP)

    # Get short instance name for display
    df["instance_short"] = df["instance_type"].map(INSTANCE_DISPLAY_NAMES).fillna(df["instance_type"])

    # Create combined label: "GPU (instance)" for all types
    # A100 combines p4d (40GB) and p4de (80GB) into single line with combined label
    # H100, B200, B300 each have one instance type
    # H200 shows p5e vs p5en separately (different instance generations)
    def make_chart_label(row):
        gpu = row["gpu_type_norm"]
        inst = row["instance_short"]
        if gpu == "A100":
            # Combined label for A100 (p4d 40GB + p4de 80GB)
            return "A100 (p4d/p4de)"
        elif gpu == "H200":
            # Keep H200 split by instance type
            return f"{gpu} ({inst})"
        else:
            # B200, B300, H100 - include their instance type
            return f"{gpu} ({inst})"

    df["chart_label"] = df.apply(make_chart_label, axis=1)

    # Filter to only target GPU types
    df = df[df["gpu_type_norm"].isin(TARGET_GPU_TYPES)]

    # Exclude p5.4xlarge (small 1-GPU H100 instance) - only show full p5.48xlarge
    df = df[df["instance_type"] != "p5.4xlarge"]

    # Exclude H100 data from regions with erroneous historical pricing
    # See H100_EXCLUDED_REGIONS constant for full explanation
    # These regions showed spot > on-demand in CSV data, which is impossible
    h100_mask = (df["gpu_type_norm"] == "H100") & (df["region"].isin(H100_EXCLUDED_REGIONS))
    excluded_count = h100_mask.sum()
    if excluded_count > 0:
        df = df[~h100_mask]
        # Log exclusion for transparency (will show in report generation output)
        print(f"  [GPU Bands] Excluded {excluded_count} H100 records from {len(H100_EXCLUDED_REGIONS)} regions with bad data")

    return df


def aggregate_daily_by_gpu(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate to daily stats per GPU type + instance type (for bands chart).

    Returns avg, min, max of per-GPU prices for each GPU/instance combo and date.
    Uses 95th percentile for max to reduce outlier impact (esp. H100 ap-southeast-2 spikes).
    """
    if df.empty:
        return pd.DataFrame()

    def percentile_95(x):
        return x.quantile(0.95)

    grouped = (
        df.groupby(["chart_label", "gpu_type_norm", "snapshot_date"])
        .agg(
            avg_price=("per_gpu_price", "mean"),
            min_price=("per_gpu_price", "min"),
            max_price=("per_gpu_price", percentile_95),  # 95th percentile to reduce outliers
            region_count=("region", "nunique"),
            samples=("per_gpu_price", "count"),
        )
        .reset_index()
        .sort_values(["chart_label", "snapshot_date"])
    )

    return grouped


def aggregate_daily(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate to daily stats per instance type."""
    grouped = (
        df.groupby(["instance_type", "snapshot_date"])
        .agg(
            price_median=("price", "median"),
            price_mean=("price", "mean"),
            price_min=("price", "min"),
            price_max=("price", "max"),
            az_count=("availability_zone", "nunique"),
            samples=("price", "count"),
        )
        .reset_index()
    )

    grouped = grouped.sort_values(["instance_type", "snapshot_date"])

    for window in (30, 90):
        grouped[f"median_ma_{window}"] = (
            grouped.groupby("instance_type")["price_median"]
            .transform(lambda s: s.rolling(window=window, min_periods=max(7, window // 3)).mean())
        )
        grouped[f"mean_ma_{window}"] = (
            grouped.groupby("instance_type")["price_mean"]
            .transform(lambda s: s.rolling(window=window, min_periods=max(7, window // 3)).mean())
        )

    return grouped


def aggregate_on_demand_daily(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate on-demand to daily medians per instance type with rolling MAs."""
    if df.empty:
        return df

    grouped = (
        df.groupby(["instance_type", "snapshot_date"])
        .agg(
            price_median=("price", "median"),
        )
        .reset_index()
        .sort_values(["instance_type", "snapshot_date"])
    )

    for window in (30, 90):
        grouped[f"median_ma_{window}"] = (
            grouped.groupby("instance_type")["price_median"]
            .transform(lambda s: s.rolling(window=window, min_periods=max(7, window // 3)).mean())
        )

    return grouped


def encode_fig(fig: plt.Figure) -> str:
    """Convert matplotlib figure to base64 string."""
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    encoded = base64.b64encode(buf.read()).decode("utf-8")
    buf.close()
    return encoded


def plot_gpu_spot_bands(daily_gpu: pd.DataFrame, figsize: tuple = (14, 8), widescreen: bool = False) -> str:
    """Create GPU spot pricing chart with regional min-max bands.

    Style: Black background, white text, colored lines with shaded bands.
    Matches reference chart from 3Fourteen Research.

    Args:
        daily_gpu: Aggregated daily GPU pricing data
        figsize: Figure dimensions (width, height) in inches. Default (14, 8).
                 Use (20, 9) for widescreen/slide format.
        widescreen: If True, adjusts styling for widescreen dimensions.
    """
    if daily_gpu.empty:
        return ""

    import matplotlib.dates as mdates

    # Create figure with black background
    fig, ax = plt.subplots(figsize=figsize)
    fig.patch.set_facecolor('black')
    ax.set_facecolor('black')

    # Get date range for subtitle
    min_date = daily_gpu["snapshot_date"].min()
    max_date = daily_gpu["snapshot_date"].max()

    # Track latest prices for legend annotations
    latest_prices = {}

    # Create complete date range for proper gap handling
    all_dates = pd.date_range(start=min_date, end=max_date, freq='D')

    # Get unique chart labels (GPU + instance combinations)
    chart_labels = sorted(daily_gpu["chart_label"].unique())

    # Plot each GPU/instance combo with band
    for chart_label in chart_labels:
        subset = daily_gpu[daily_gpu["chart_label"] == chart_label].copy()
        if subset.empty:
            continue

        subset = subset.sort_values("snapshot_date")

        # Reindex to full date range - missing dates become NaN (breaks the line)
        subset = subset.set_index("snapshot_date").reindex(all_dates)
        subset = subset.reset_index().rename(columns={"index": "snapshot_date"})

        color = GPU_COLORS.get(chart_label, '#FFFFFF')

        # Get latest non-NaN price for legend
        valid_prices = subset.dropna(subset=["avg_price"])
        if valid_prices.empty:
            continue
        latest_price = valid_prices.iloc[-1]["avg_price"]
        latest_prices[chart_label] = latest_price

        # Plot shaded band for min-max (regional variation)
        # Use mask to avoid artifacts at NaN boundaries
        mask = ~subset["avg_price"].isna()
        ax.fill_between(
            subset["snapshot_date"],
            subset["min_price"],
            subset["max_price"],
            where=mask,
            color=color,
            alpha=0.2,
            linewidth=0,
            interpolate=False,  # Don't interpolate across gaps
        )

        # Plot average price line (NaN values naturally break the line)
        ax.plot(
            subset["snapshot_date"],
            subset["avg_price"],
            color=color,
            linewidth=2,
            label=f"{chart_label} (Latest: ${latest_price:.2f}/GPU/hr)",
        )

    # Create secondary Y-axis (same scale, for reference on right side)
    ax2 = ax.twinx()
    ax2.set_ylim(ax.get_ylim())
    ax2.set_facecolor('black')

    # Style axes for dark background
    for spine in ax.spines.values():
        spine.set_color('white')
    for spine in ax2.spines.values():
        spine.set_color('white')

    ax.tick_params(colors='white', which='both')
    ax2.tick_params(colors='white', which='both')

    # X-axis: Month labels
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%b %Y'))
    ax.xaxis.set_minor_locator(mdates.MonthLocator())
    fig.autofmt_xdate(rotation=0, ha='center')

    # Labels - note: prices are per GPU (total instance price / gpu_count)
    ax.set_ylabel("Spot Price ($/GPU/hour)", color='white', fontsize=12)
    ax2.set_ylabel("Spot Price ($/GPU/hour)", color='white', fontsize=12)

    # Title and subtitle
    title_text = "AWS GPU Spot Prices (Per GPU): Average with Regional Min-Max Bands"
    subtitle_text = f"Daily Frequency {min_date.strftime('%Y-%m-%d')} to {max_date.strftime('%Y-%m-%d')}"
    ax.set_title(f"{title_text}\n{subtitle_text}", color='white', fontsize=14, fontweight='bold', pad=10)

    # Grid
    ax.grid(True, linestyle='--', alpha=0.3, color='gray')

    # Legend in upper left with dark background (avoids blocking data on right side)
    legend = ax.legend(
        loc='upper left',
        facecolor='black',
        edgecolor='white',
        fontsize=10,
        framealpha=0.9,
    )
    for text in legend.get_texts():
        text.set_color('white')

    plt.tight_layout()

    return encode_fig(fig)


def plot_combined(daily: pd.DataFrame) -> str:
    """Combined trend chart across all target instances."""
    fig, ax = plt.subplots(figsize=(12, 7))
    colors = ["#0066cc", "#2ca02c", "#ff7f0e", "#9467bd", "#d62728"]

    for idx, inst in enumerate(TARGET_INSTANCES):
        subset = daily[daily["instance_type"] == inst]
        if subset.empty:
            continue
        ax.plot(
            subset["snapshot_date"],
            subset["price_median"],
            label=f"{inst} median",
            color=colors[idx % len(colors)],
            alpha=0.5,
        )
        ax.plot(
            subset["snapshot_date"],
            subset["median_ma_30"],
            label=f"{inst} 30d MA",
            color=colors[idx % len(colors)],
            linewidth=2,
        )

    ax.set_title("AWS Spot Median Pricing (with 30d MA)", fontsize=14, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD/hour (total instance)")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper left", ncol=2)
    fig.autofmt_xdate()

    return encode_fig(fig)


def plot_instance_trend(daily: pd.DataFrame, inst: str) -> str:
    """Per-instance trend with 30d/90d MAs and AZ spread."""
    subset = daily[daily["instance_type"] == inst]
    fig, ax = plt.subplots(figsize=(11, 6))

    ax.plot(subset["snapshot_date"], subset["price_median"], label="Daily median", color="#1f77b4")
    ax.plot(subset["snapshot_date"], subset["median_ma_30"], label="30d MA", color="#ff7f0e", linewidth=2)
    ax.plot(subset["snapshot_date"], subset["median_ma_90"], label="90d MA", color="#2ca02c", linestyle="--")

    # AZ spread shading
    ax.fill_between(
        subset["snapshot_date"],
        subset["price_min"],
        subset["price_max"],
        color="#c5d5f2",
        alpha=0.3,
        label="AZ spread (min-max)",
    )

    ax.set_title(f"{inst} Spot Pricing (median + MAs)", fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD/hour")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper left")
    fig.autofmt_xdate()

    return encode_fig(fig)


def plot_az_detail(raw_df: pd.DataFrame, inst: str) -> str:
    """AZ-level chart for a single instance type (recent window)."""
    inst_df = raw_df[raw_df["instance_type"] == inst]
    if inst_df.empty:
        return ""

    cutoff = inst_df["snapshot_date"].max() - timedelta(days=AZ_DETAIL_DAYS)
    inst_df = inst_df[inst_df["snapshot_date"] >= cutoff]

    # Limit to top AZs to keep chart readable
    top_pairs = (
        inst_df.groupby(["region", "availability_zone"])["price"]
        .count()
        .sort_values(ascending=False)
        .head(12)
        .index
    )
    inst_df = inst_df[
        inst_df.apply(lambda r: (r["region"], r["availability_zone"]) in set(top_pairs), axis=1)
    ]

    fig, ax = plt.subplots(figsize=(11, 6))
    for (region, az), az_df in inst_df.groupby(["region", "availability_zone"]):
        # Ensure chronological order and single point per day to avoid backtracking lines
        az_df = (
            az_df.groupby("snapshot_date", as_index=False)["price"]
            .median()
            .sort_values("snapshot_date")
        )
        label = f"{az} ({region})"
        ax.plot(az_df["snapshot_date"], az_df["price"], label=label, linewidth=1.4)

    ax.set_title(f"{inst} AZ-Level Spot Prices (last {AZ_DETAIL_DAYS}d)", fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD/hour")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), fontsize=8)
    fig.autofmt_xdate()

    return encode_fig(fig)


def plot_az_spot_vs_on_demand(raw_spot_df: pd.DataFrame, raw_on_df: pd.DataFrame, inst: str) -> str:
    """AZ-level spot lines with region-level on-demand overlay (recent window)."""
    spot_df = raw_spot_df[raw_spot_df["instance_type"] == inst]
    if spot_df.empty:
        return ""

    cutoff = spot_df["snapshot_date"].max() - timedelta(days=AZ_DETAIL_DAYS)
    spot_df = spot_df[spot_df["snapshot_date"] >= cutoff]

    # Limit to top AZs to keep chart readable
    top_pairs = (
        spot_df.groupby(["region", "availability_zone"])["price"]
        .count()
        .sort_values(ascending=False)
        .head(12)
        .index
    )
    spot_df = spot_df[spot_df.apply(lambda r: (r["region"], r["availability_zone"]) in set(top_pairs), axis=1)]

    # On-demand by region for regions present in spot data
    regions = spot_df["region"].unique()
    on_df = raw_on_df[(raw_on_df["instance_type"] == inst) & (raw_on_df["region"].isin(regions))]
    if on_df.empty:
        return ""

    # Median per day per region for on-demand
    on_daily = (
        on_df.groupby(["region", "snapshot_date"])["price"]
        .median()
        .reset_index()
        .sort_values(["region", "snapshot_date"])
    )

    fig, ax = plt.subplots(figsize=(12, 7))

    # Spot AZ lines
    for (region, az), az_df in spot_df.groupby(["region", "availability_zone"]):
        az_daily = (
            az_df.groupby("snapshot_date", as_index=False)["price"]
            .median()
            .sort_values("snapshot_date")
        )
        label = f"{az} ({region})"
        ax.plot(az_daily["snapshot_date"], az_daily["price"], label=label, linewidth=1.4, alpha=0.85)

    # On-demand region overlays
    for region, reg_df in on_daily.groupby("region"):
        ax.plot(
            reg_df["snapshot_date"],
            reg_df["price"],
            label=f"On-demand {region}",
            linestyle="--",
            linewidth=2.0,
            alpha=0.9,
        )

    ax.set_title(f"{inst} Spot (AZ) vs On-Demand (Region) – last {AZ_DETAIL_DAYS}d", fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD/hour")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), fontsize=8)
    fig.autofmt_xdate()

    return encode_fig(fig)


def plot_spot_vs_on_demand(
    spot_daily: pd.DataFrame, on_demand_daily: pd.DataFrame, inst: str
) -> str:
    """US-only per-instance overlay of spot vs on-demand daily medians + MAs."""
    spot = spot_daily[spot_daily["instance_type"] == inst]
    ond = on_demand_daily[on_demand_daily["instance_type"] == inst]
    if spot.empty or ond.empty:
        return ""

    fig, ax = plt.subplots(figsize=(11, 6))
    ax.plot(spot["snapshot_date"], spot["price_median"], label="Spot median (US)", color="#1f77b4", alpha=0.8)
    ax.plot(spot["snapshot_date"], spot["median_ma_30"], label="Spot 30d MA", color="#1f77b4", linewidth=2)
    ax.plot(
        spot["snapshot_date"],
        spot["median_ma_90"],
        label="Spot 90d MA",
        color="#1f77b4",
        linestyle="--",
        linewidth=1.6,
    )

    ax.plot(ond["snapshot_date"], ond["price_median"], label="On-demand median (US)", color="#6b7280", alpha=0.9)
    ax.plot(ond["snapshot_date"], ond["median_ma_30"], label="On-demand 30d MA", color="#9ca3af", linewidth=2)
    ax.plot(
        ond["snapshot_date"],
        ond["median_ma_90"],
        label="On-demand 90d MA",
        color="#9ca3af",
        linestyle="--",
        linewidth=1.6,
    )

    ax.set_title(f"{inst} Spot vs On-Demand (US regions)", fontsize=13, fontweight="bold")
    ax.set_xlabel("Date")
    ax.set_ylabel("USD/hour")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="upper left")
    fig.autofmt_xdate()

    return encode_fig(fig)


def build_summary(daily: pd.DataFrame, raw_df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """Build summary table and chart payloads."""
    rows = []
    charts: Dict[str, str] = {}

    latest_date = daily["snapshot_date"].max()
    for inst in TARGET_INSTANCES:
        subset = daily[daily["instance_type"] == inst]
        if subset.empty:
            continue

        latest_row = subset[subset["snapshot_date"] == subset["snapshot_date"].max()].iloc[-1]
        current = latest_row["price_median"]
        ma30 = latest_row.get("median_ma_30")
        ma90 = latest_row.get("median_ma_90")

        def pct_delta(value, baseline):
            if baseline is None or pd.isna(baseline) or baseline == 0:
                return None
            return (value - baseline) / baseline * 100

        rows.append(
            {
                "instance_type": inst,
                "latest_date": latest_row["snapshot_date"].date().isoformat(),
                "current": current,
                "ma30": ma30,
                "ma90": ma90,
                "pct_vs_30": pct_delta(current, ma30),
                "pct_vs_90": pct_delta(current, ma90),
                "az_count": int(latest_row["az_count"]),
            }
        )

        charts[f"{inst}_trend"] = plot_instance_trend(daily, inst)
        charts[f"{inst}_az"] = plot_az_detail(raw_df, inst)

    summary_df = pd.DataFrame(rows).sort_values("instance_type")
    charts["combined"] = plot_combined(daily)
    return summary_df, charts


def build_az_spot_on_demand_charts(raw_spot_df: pd.DataFrame, raw_on_df: pd.DataFrame) -> Dict[str, str]:
    """Per-instance AZ spot vs region on-demand charts."""
    charts: Dict[str, str] = {}
    for inst in TARGET_INSTANCES:
        charts[inst] = plot_az_spot_vs_on_demand(raw_spot_df, raw_on_df, inst)
    return charts


def build_us_spot_vs_on_demand_summary(spot_df: pd.DataFrame, on_df: pd.DataFrame) -> pd.DataFrame:
    """
    US-only spot vs on-demand (current day overlap).
    Uses same-day medians per instance/region/AZ (spot) and region (on-demand).
    """
    if spot_df.empty or on_df.empty:
        return pd.DataFrame()

    latest_overlap = min(spot_df["snapshot_date"].max(), on_df["snapshot_date"].max())
    spot_day = spot_df[spot_df["snapshot_date"] == latest_overlap]
    on_day = on_df[on_df["snapshot_date"] == latest_overlap]

    rows = []
    for inst in TARGET_INSTANCES:
        s_inst = spot_day[spot_day["instance_type"] == inst]
        if s_inst.empty:
            continue
        # Median spot per AZ
        az_group = (
            s_inst.groupby(["region", "availability_zone"])["price"]
            .median()
            .reset_index()
            .rename(columns={"price": "spot_median"})
        )
        # On-demand medians per region (no AZ in on-demand data)
        on_inst = on_day[on_day["instance_type"] == inst]
        on_group = (
            on_inst.groupby("region")["price"]
            .median()
            .reset_index()
            .rename(columns={"price": "on_median"})
        )
        merged = az_group.merge(on_group, on="region", how="left")
        merged = merged.dropna(subset=["on_median"])
        for _, row in merged.iterrows():
            rows.append(
                {
                    "instance_type": inst,
                    "date": latest_overlap.date().isoformat(),
                    "region": row["region"],
                    "availability_zone": row["availability_zone"],
                    "spot_median": row["spot_median"],
                    "on_median": row["on_median"],
                    "spot_vs_on": (row["spot_median"] - row["on_median"]) / row["on_median"] * 100
                    if row["on_median"]
                    else None,
                }
            )

    return pd.DataFrame(rows).sort_values(["instance_type", "region", "availability_zone"])


def format_delta(val: float) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{val:+.1f}%"


def format_currency(val: float) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"${val:,.2f}"


def render_html(summary_df: pd.DataFrame, charts: Dict[str, str], coverage: Dict[str, str]) -> str:
    """Compose HTML report."""
    summary_rows = ""
    for _, row in summary_df.iterrows():
        current_val = f"${row['current']:.2f}"
        ma30_val = "—" if pd.isna(row["ma30"]) else f"${row['ma30']:.2f}"
        ma90_val = "—" if pd.isna(row["ma90"]) else f"${row['ma90']:.2f}"
        summary_rows += f"""
            <tr>
                <td>{row['instance_type']}</td>
                <td>{row['latest_date']}</td>
                <td>{current_val}</td>
                <td>{ma30_val}</td>
                <td>{ma90_val}</td>
                <td>{format_delta(row['pct_vs_30'])}</td>
                <td>{format_delta(row['pct_vs_90'])}</td>
                <td>{row['az_count']}</td>
            </tr>
        """

    # Build chart sections
    per_instance_sections = ""
    for inst in TARGET_INSTANCES:
        trend_img = charts.get(f"{inst}_trend")
        az_img = charts.get(f"{inst}_az")
        if not trend_img and not az_img:
            continue
        trend_tag = (
            f'<img src="data:image/png;base64,{trend_img}" style="max-width:48%; min-width:320px;" />'
            if trend_img
            else ""
        )
        az_tag = (
            f'<img src="data:image/png;base64,{az_img}" style="max-width:48%; min-width:320px;" />'
            if az_img
            else ""
        )
        per_instance_sections += f"""
            <h3>{inst}</h3>
            <div style="display:flex; gap:20px; flex-wrap: wrap;">
                {trend_tag}
                {az_tag}
            </div>
        """

    html = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #222;">
        <h2 style="margin-bottom:4px;">AWS Spot Pricing History Report</h2>
        <div style="color:#555; margin-bottom:12px;">
            Coverage: {coverage['min_date']} → {coverage['max_date']} |
            Rows: {coverage['rows']:,} |
            Source mix: {coverage['sources']}
        </div>

        <h3>Latest Pricing vs Moving Averages</h3>
        <table cellspacing="0" cellpadding="6" style="border-collapse: collapse; min-width: 720px;">
            <thead style="background:#f1f3f7;">
                <tr>
                    <th align="left">Instance</th>
                    <th align="left">Last Date</th>
                    <th align="left">Current</th>
                    <th align="left">30d MA</th>
                    <th align="left">90d MA</th>
                    <th align="left">Δ vs 30d</th>
                    <th align="left">Δ vs 90d</th>
                    <th align="left">AZs</th>
                </tr>
            </thead>
            <tbody>
                {summary_rows}
            </tbody>
        </table>

        <h3 style="margin-top:30px;">Combined Trend</h3>
        <img src="data:image/png;base64,{charts.get('combined','')}" style="max-width:100%;" />

        <h3 style="margin-top:30px;">Instance Detail</h3>
        {per_instance_sections}
    </body>
    </html>
    """
    return html


def render_az_spot_on_demand_section(charts: Dict[str, str]) -> str:
    chart_tags = ""
    for inst in TARGET_INSTANCES:
        img = charts.get(inst)
        if not img:
            continue
        chart_tags += f"""
            <h4 style="margin-bottom:6px;">{inst}</h4>
            <img src="data:image/png;base64,{img}" style="max-width:100%; margin-bottom:24px;" />
        """

    if not chart_tags:
        return "<p>No AZ-level spot/on-demand overlap available.</p>"

    return f"""
        <h3 style="margin-top:36px;">AZ-Level Spot vs On-Demand (AWS only)</h3>
        <div style="color:#555; margin-bottom:12px;">Spot lines per AZ (top 12), on-demand overlays per region.</div>
        {chart_tags}
    """


def render_us_spot_vs_on_demand_section(summary_df: pd.DataFrame, coverage: Dict[str, str]) -> str:
    if summary_df.empty:
        return "<p>No US spot/on-demand overlap available.</p>"

    summary_rows = ""
    for _, row in summary_df.iterrows():
        summary_rows += f"""
            <tr>
                <td>{row['instance_type']}</td>
                <td>{row['date']}</td>
                <td>{row['region']}</td>
                <td>{row['availability_zone']}</td>
                <td>{format_currency(row['spot_median'])}</td>
                <td>{format_currency(row['on_median'])}</td>
                <td>{format_delta(row['spot_vs_on'])}</td>
            </tr>
        """

    return f"""
        <h3 style="margin-top:36px;">US Spot vs On-Demand (current day medians)</h3>
        <div style="color:#555; margin-bottom:12px;">
            Coverage: {coverage['min_date']} → {coverage['max_date']} | Rows: {coverage['rows']:,}
        </div>
        <table cellspacing="0" cellpadding="6" style="border-collapse: collapse; min-width: 920px;">
            <thead style="background:#f1f3f7;">
                <tr>
                    <th align="left">Instance</th>
                    <th align="left">Date</th>
                    <th align="left">Region</th>
                    <th align="left">AZ</th>
                    <th align="left">Spot (median)</th>
                    <th align="left">On-demand (median)</th>
                    <th align="left">Δ Spot vs On-demand</th>
                </tr>
            </thead>
            <tbody>
                {summary_rows}
            </tbody>
        </table>
    """


def render_gpu_spot_bands_section(chart_b64: str, daily_gpu: pd.DataFrame, chart_wide_b64: str = "") -> str:
    """Render the GPU spot pricing bands section with chart and assumptions.

    Includes embedded chart(s) and documented assumptions for transparency.

    Args:
        chart_b64: Standard chart (14x8 inches)
        daily_gpu: Aggregated daily GPU pricing data
        chart_wide_b64: Optional widescreen chart (20x9 inches) for slides
    """
    if not chart_b64 or daily_gpu.empty:
        return ""

    # Calculate coverage stats
    min_date = daily_gpu["snapshot_date"].min().strftime("%Y-%m-%d")
    max_date = daily_gpu["snapshot_date"].max().strftime("%Y-%m-%d")

    # Get available GPU/instance combos and their date ranges
    gpu_coverage = []
    chart_labels = sorted(daily_gpu["chart_label"].unique())
    for chart_label in chart_labels:
        subset = daily_gpu[daily_gpu["chart_label"] == chart_label]
        if not subset.empty:
            gpu_min = subset["snapshot_date"].min().strftime("%Y-%m-%d")
            gpu_max = subset["snapshot_date"].max().strftime("%Y-%m-%d")
            days = len(subset["snapshot_date"].unique())
            gpu_coverage.append(f"<li><strong>{chart_label}</strong>: {gpu_min} → {gpu_max} ({days} days)</li>")

    coverage_html = "\n".join(gpu_coverage)

    return f"""
        <h3 style="margin-top:36px; border-top:2px solid #ccc; padding-top:20px;">
            GPU Spot Pricing (Per GPU): Daily Average with Regional Min-Max Bands
        </h3>
        <div style="color:#555; margin-bottom:12px;">
            Coverage: {min_date} → {max_date}
        </div>

        <h4>Standard View</h4>
        <img src="data:image/png;base64,{chart_b64}" style="max-width:100%; margin-bottom:20px;" />

        {"" if not chart_wide_b64 else f'''
        <h4 style="margin-top:30px;">Widescreen View (for slides)</h4>
        <p style="color:#666; font-size:12px; margin-bottom:10px;">Optimized for 16:9 widescreen presentations</p>
        <img src="data:image/png;base64,{chart_wide_b64}" style="max-width:100%; margin-bottom:20px;" />
        '''}

        <h4 style="margin-top:20px;">Assumptions & Methodology</h4>
        <div style="background:#f9f9f9; padding:15px; border-radius:5px; font-size:13px; color:#333;">
            <ul style="margin:0; padding-left:20px;">
                <li><strong>GPU Type Normalization</strong>: H100_SXM/H100 SXM → H100, A100_SXM/A100 SXM → A100, H200/H200 SXM → H200</li>
                <li><strong>A100 Combined</strong>: p4d.24xlarge (40GB) and p4de.24xlarge (80GB) variants combined into single "A100" line</li>
                <li><strong>Per-GPU Pricing</strong>: Total instance spot price divided by GPU count (e.g., $25/hr for 8x H100 = $3.125/GPU/hr)</li>
                <li><strong>Regional Bands</strong>: Shaded area shows min to 95th percentile price across all AWS regions/AZs</li>
                <li><strong>Outlier Filtering</strong>: Upper band uses 95th percentile (not max) to reduce impact of extreme values</li>
                <li><strong>Average Line</strong>: Daily mean of per-GPU prices across all included regions</li>
                <li><strong>Data Sources</strong>: Automated daily collection (Aug 2025+) + historical AWS spot CSV import (Jul 2024 - Nov 2025)</li>
                <li><strong>Data Availability Note</strong>: User requested 2024-01-28 start date; earliest AWS spot data available is 2024-07-25</li>
            </ul>

            <p style="margin-top:12px; margin-bottom:5px;"><strong>⚠️ Data Quality Exclusions:</strong></p>
            <ul style="margin:0; padding-left:20px; color:#8B0000;">
                <li><strong>H100 - ap-southeast-2 (Sydney)</strong>: Excluded. Historical CSV showed spot @ $15.98/GPU but on-demand is only $8.94/GPU. Spot > on-demand is impossible.</li>
                <li><strong>H100 - ca-central-1 (Canada)</strong>: Excluded. Historical CSV showed spot @ $14.13/GPU, exceeding on-demand pricing. Data quality issue in CSV import.</li>
            </ul>
            <p style="font-size:11px; color:#666; margin-top:8px;">
                Investigation (Jan 2025): These regions were excluded rather than show misleading data. All other regions retained.
            </p>

            <p style="margin-top:12px; margin-bottom:5px;"><strong>GPU Data Coverage:</strong></p>
            <ul style="margin:0; padding-left:20px;">
                {coverage_html}
            </ul>
        </div>
    """


def send_email(html_content: str, recipients: List[str], attachments: List[Path] | None = None) -> None:
    """Send HTML email via Gmail."""
    msg = EmailMessage()
    msg["Subject"] = "AWS Spot History Report (with selected on-demand)"
    msg["From"] = EMAIL_USER
    msg["To"] = ", ".join(recipients)
    msg.set_content("HTML report attached.")
    msg.add_alternative(html_content, subtype="html")

    attachments = attachments or []
    for path in attachments:
        if path.exists():
            maintype, subtype = "application", "octet-stream"
            msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(EMAIL_USER, EMAIL_PASSWORD)
        server.send_message(msg)


def main():
    parser = argparse.ArgumentParser(description="Send AWS spot history email report")
    parser.add_argument("--no-email", action="store_true", help="Generate report but do not send email")
    parser.add_argument("--output", type=Path, help="Optional path to save HTML copy")
    args = parser.parse_args()

    db_path = get_database_path()
    recipients = get_email_recipients("daily_report")

    df = fetch_spot_data(db_path)
    on_df = fetch_on_demand_data(db_path)
    if df.empty:
        print("No AWS spot data available; skipping email.")
        return

    daily = aggregate_daily(df)
    on_daily = aggregate_on_demand_daily(on_df)

    # GPU-level spot data for bands chart
    gpu_df = fetch_spot_data_by_gpu(db_path)
    daily_gpu = aggregate_daily_by_gpu(gpu_df) if not gpu_df.empty else pd.DataFrame()

    # US-only overlap for spot vs on-demand section
    df_us = df[df["region_norm"].str.startswith("us")]
    on_us = on_df[on_df["region_norm"].str.startswith("us")] if not on_df.empty else pd.DataFrame()
    daily_us_spot = aggregate_daily(df_us) if not df_us.empty else pd.DataFrame()
    daily_us_on = aggregate_on_demand_daily(on_us) if not on_us.empty else pd.DataFrame()

    coverage = {
        "min_date": daily["snapshot_date"].min().date().isoformat(),
        "max_date": daily["snapshot_date"].max().date().isoformat(),
        "rows": len(df),
        "sources": ", ".join(sorted(df["source"].fillna("automated").unique())),
    }

    summary_df, charts = build_summary(daily, df)
    us_summary = build_us_spot_vs_on_demand_summary(df_us, on_us)
    az_spot_on_demand_charts = build_az_spot_on_demand_charts(df_us, on_us)

    # GPU spot bands charts (standard + widescreen for slides)
    gpu_bands_chart = plot_gpu_spot_bands(daily_gpu) if not daily_gpu.empty else ""
    gpu_bands_chart_wide = plot_gpu_spot_bands(daily_gpu, figsize=(20, 9), widescreen=True) if not daily_gpu.empty else ""
    us_coverage = (
        {
            "min_date": min(df_us["snapshot_date"].min(), on_us["snapshot_date"].min()).date().isoformat(),
            "max_date": max(df_us["snapshot_date"].max(), on_us["snapshot_date"].max()).date().isoformat(),
            "rows": len(us_summary),
        }
        if not us_summary.empty
        else {"min_date": "—", "max_date": "—", "rows": 0}
    )

    html = (
        render_html(summary_df, charts, coverage)
        + render_gpu_spot_bands_section(gpu_bands_chart, daily_gpu, gpu_bands_chart_wide)
        + render_us_spot_vs_on_demand_section(us_summary, us_coverage)
        + render_az_spot_on_demand_section(az_spot_on_demand_charts)
    )

    # CSV summaries (always generate + attach)
    output_base = Path(args.output) if args.output else Path("/tmp/aws_spot_history_report")
    if output_base.suffix:
        output_dir = output_base.parent
        base_name = output_base.stem
    else:
        output_dir = output_base
        base_name = "aws_spot_history"
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_paths: List[Path] = []
    aws_csv = output_dir / f"{base_name}_summary.csv"
    summary_df.to_csv(aws_csv, index=False)
    csv_paths.append(aws_csv)

    if not us_summary.empty:
        us_csv = output_dir / f"{base_name}_us_spot_vs_on_demand.csv"
        us_summary.to_csv(us_csv, index=False)
        csv_paths.append(us_csv)

    # GPU bands CSV export
    if not daily_gpu.empty:
        gpu_csv = output_dir / f"{base_name}_gpu_daily_bands.csv"
        # Format for export: date, gpu_instance, gpu_type, avg_price, min_price, max_price
        export_df = daily_gpu.copy()
        export_df["date"] = export_df["snapshot_date"].dt.strftime("%Y-%m-%d")
        export_df = export_df.rename(columns={"chart_label": "gpu_instance", "gpu_type_norm": "gpu_type"})
        export_df = export_df[["date", "gpu_instance", "gpu_type", "avg_price", "min_price", "max_price", "region_count", "samples"]]
        export_df = export_df.sort_values(["date", "gpu_instance"])
        export_df.to_csv(gpu_csv, index=False)
        csv_paths.append(gpu_csv)

    # Allow local save for debugging
    if args.output:
        args.output.write_text(html)
        print(f"Wrote HTML preview to {args.output}")

    if args.no_email:
        print("no-email flag set; skipping send.")
        return

    send_email(html, recipients, attachments=csv_paths)
    print(f"AWS spot history report sent to {', '.join(recipients)}")


if __name__ == "__main__":
    main()
