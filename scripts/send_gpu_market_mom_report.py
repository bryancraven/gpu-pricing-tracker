#!/usr/bin/env python3
"""
GPU Market Pricing Summary with Month-over-Month Change - Daily Report
========================================================================
Sends a daily email with:
- Current GPU market pricing summary (CSP vs Neocloud)
- Month-over-month percent change analysis using paired data only

This is the production version of the ad_hoc/2026-01-08_gpu_market_pricing_mom analysis.
Runs daily at 8:00 AM as part of daily_workflow.sh.

Output: HTML email with:
- Table 1: Current pricing summary (median $/GPU/hour)
- Table 2: MoM percent change (only for paired data)
- CSV attachments: current, mom, backing data
"""

import os
import smtplib
import sqlite3
import sys
from datetime import datetime, timedelta
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Set

import pandas as pd
import numpy as np

# Ensure repository root on path
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.collector_status import get_excluded_from_analysis
from config.pricing_config import get_database_path
from dotenv import load_dotenv
load_dotenv()
EMAIL_USER = os.environ.get("GMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")

# ----------------------------
# Configuration
# ----------------------------

# Output directory (temp for attachments)
OUTPUT_DIR = Path("/tmp/gpu_market_mom")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Email recipient
RECIPIENT = os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''

# CSP providers (Tier 1)
CSP_PROVIDERS = {"aws", "azure", "gcp", "oci"}

# GPU types to analyze (normalized names) - standardized order matching daily report
# Order: GB300 → B300 → GB200 → B200 → MI355X → H200 → MI325X → H100 → MI300X
GPU_TYPES = ["GB300", "B300", "GB200", "B200", "MI355X", "H200", "MI325X", "H100", "MI300X"]

# GPU normalization mapping (SXM variants → base type)
GPU_NORMALIZATION = {
    "H100_SXM": "H100",
    "H200_SXM": "H200",
    "B300_SXM": "B300",
    "B200_SXM": "B200",
    "GB300_NVL72": "GB300",
    "GB200_NVL72": "GB200",
}

# Pricing model grouping
PRICING_MODEL_MAP = {
    "on_demand": "On-Demand",
    "spot": "Spot",
    "reserved_1yr": "1-Year",
    "reserved_1yr_partial": "1-Year",
    "reserved_1yr_no_upfront": "1-Year",
    "cud_1yr": "1-Year",
    "2_year": "2-Year",
    "reserved_3yr": "3-Year",
    "reserved_3yr_partial": "3-Year",
    "reserved_3yr_no_upfront": "3-Year",
    "cud_3yr": "3-Year",
}

# Column order for output table
COLUMN_ORDER = [
    ("On-Demand", "CSP"),
    ("On-Demand", "Neocloud"),
    ("Spot", "CSP"),
    ("Spot", "Neocloud"),
    ("1-Year", "CSP"),
    ("1-Year", "Neocloud"),
    ("2-Year", "CSP"),
    ("2-Year", "Neocloud"),
    ("3-Year", "CSP"),
    ("3-Year", "Neocloud"),
]

# Header colors by pricing model group
HEADER_COLORS = {
    "GPU Type": "#333333",
    "On-Demand": "#0066cc",
    "Spot": "#d35400",
    "1-Year": "#27ae60",
    "2-Year": "#16a085",
    "3-Year": "#1abc9c",
}


# ----------------------------
# Data Extraction
# ----------------------------


def get_available_snapshot_dates() -> List[str]:
    """Get list of available snapshot dates in database."""
    db_path = get_database_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT snapshot_date
        FROM pricing_history
        WHERE snapshot_date IS NOT NULL
        ORDER BY snapshot_date DESC
        LIMIT 60
    """)
    dates = [row[0] for row in cursor.fetchall()]
    conn.close()
    return dates


def find_previous_month_date(current_date: str, available_dates: List[str]) -> Optional[str]:
    """Find the best previous month date (approximately 30 days prior)."""
    current_dt = datetime.strptime(current_date[:10], "%Y-%m-%d")
    target_dt = current_dt - timedelta(days=30)

    best_date = None
    min_diff = float('inf')

    for date_str in available_dates:
        try:
            date_dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
            diff = abs((date_dt - target_dt).days)
            if diff < min_diff and date_dt < current_dt:
                min_diff = diff
                best_date = date_str
        except ValueError:
            continue

    if best_date and min_diff <= 7:
        return best_date
    return None


def get_pricing_data_for_date(snapshot_date: str) -> pd.DataFrame:
    """Extract pricing data for a specific snapshot date."""
    db_path = get_database_path()
    excluded_providers = get_excluded_from_analysis()

    excluded_placeholders = ",".join(["?"] * len(excluded_providers))
    gpu_types_query = ["GB300", "GB300_NVL72", "B300", "B300_SXM", "GB200", "GB200_NVL72", "B200", "B200_SXM", "MI355X", "H200", "H200_SXM", "MI325X", "H100", "H100_SXM", "MI300X"]
    gpu_placeholders = ",".join(["?"] * len(gpu_types_query))

    query = f"""
    SELECT
        provider,
        instance_type,
        region,
        gpu_type,
        gpu_count,
        pricing_model,
        price_per_gpu_usd,
        snapshot_date
    FROM normalized_pricing
    WHERE snapshot_date = ?
      AND gpu_type IN ({gpu_placeholders})
      AND provider NOT IN ({excluded_placeholders})
      AND price_per_gpu_usd > 0
      AND price_per_gpu_usd IS NOT NULL
    """

    params = [snapshot_date] + list(gpu_types_query) + list(excluded_providers)

    conn = sqlite3.connect(db_path)
    df = pd.read_sql(query, conn, params=params)
    conn.close()

    return df


def enrich_data(df: pd.DataFrame) -> pd.DataFrame:
    """Add provider group, normalized GPU type, and pricing model group."""
    if len(df) == 0:
        return df

    df = df.copy()
    df["provider_group"] = df["provider"].apply(
        lambda p: "CSP" if p in CSP_PROVIDERS else "Neocloud"
    )
    df["gpu_type_normalized"] = df["gpu_type"].replace(GPU_NORMALIZATION)
    df["pricing_model_group"] = df["pricing_model"].map(PRICING_MODEL_MAP)
    df = df[df["pricing_model_group"].notna()].copy()

    return df


# ----------------------------
# Aggregation with Pairing
# ----------------------------


def calculate_summary_stats(df: pd.DataFrame) -> Dict:
    """Calculate summary statistics for each GPU/pricing model/provider group combination."""
    results = {}

    for gpu_type in GPU_TYPES:
        gpu_df = df[df["gpu_type_normalized"] == gpu_type]

        for pricing_group, provider_group in COLUMN_ORDER:
            key = (gpu_type, pricing_group, provider_group)

            subset = gpu_df[
                (gpu_df["pricing_model_group"] == pricing_group) &
                (gpu_df["provider_group"] == provider_group)
            ]

            if len(subset) == 0:
                results[key] = {
                    "median": None,
                    "count": 0,
                    "n_providers": 0,
                    "providers": [],
                    "provider_prices": [],
                    "sparse": True,
                }
            else:
                providers = subset["provider"].unique().tolist()
                # Collect individual provider prices for verification table
                provider_prices = []
                for provider in sorted(providers):
                    provider_subset = subset[subset["provider"] == provider]
                    avg_price = provider_subset["price_per_gpu_usd"].mean()
                    provider_prices.append((provider, avg_price))
                results[key] = {
                    "median": subset["price_per_gpu_usd"].median(),
                    "count": len(subset),
                    "n_providers": len(providers),
                    "providers": providers,
                    "provider_prices": provider_prices,
                    "sparse": len(providers) < 3,
                }

    return results


def calculate_paired_mom_stats(
    current_df: pd.DataFrame,
    previous_df: pd.DataFrame
) -> Tuple[Dict, Dict]:
    """Calculate MoM stats using only paired data points."""
    mom_stats = {}
    pairing_info = {}

    for gpu_type in GPU_TYPES:
        current_gpu_df = current_df[current_df["gpu_type_normalized"] == gpu_type]
        previous_gpu_df = previous_df[previous_df["gpu_type_normalized"] == gpu_type]

        for pricing_group, provider_group in COLUMN_ORDER:
            key = (gpu_type, pricing_group, provider_group)

            current_subset = current_gpu_df[
                (current_gpu_df["pricing_model_group"] == pricing_group) &
                (current_gpu_df["provider_group"] == provider_group)
            ]

            previous_subset = previous_gpu_df[
                (previous_gpu_df["pricing_model_group"] == pricing_group) &
                (previous_gpu_df["provider_group"] == provider_group)
            ]

            current_providers = set(current_subset["provider"].unique())
            previous_providers = set(previous_subset["provider"].unique())
            common_providers = current_providers & previous_providers

            pairing_info[key] = {
                "current_only": current_providers - previous_providers,
                "previous_only": previous_providers - current_providers,
                "paired": common_providers,
                "n_paired": len(common_providers),
            }

            if len(common_providers) == 0:
                mom_stats[key] = {
                    "pct_change": None,
                    "n_paired": 0,
                    "sparse": True,
                }
                continue

            current_paired = current_subset[current_subset["provider"].isin(common_providers)]
            previous_paired = previous_subset[previous_subset["provider"].isin(common_providers)]

            current_median = current_paired["price_per_gpu_usd"].median()
            previous_median = previous_paired["price_per_gpu_usd"].median()

            if previous_median > 0:
                pct_change = ((current_median - previous_median) / previous_median) * 100
            else:
                pct_change = None

            mom_stats[key] = {
                "pct_change": pct_change,
                "current_median": current_median,
                "previous_median": previous_median,
                "n_paired": len(common_providers),
                "sparse": len(common_providers) < 3,
            }

    return mom_stats, pairing_info


# ----------------------------
# Table Building
# ----------------------------


def build_summary_table(stats: Dict) -> pd.DataFrame:
    """Build the current pricing summary table."""
    rows = []

    for gpu_type in GPU_TYPES:
        row = {"GPU Type": gpu_type}

        for pricing_group, provider_group in COLUMN_ORDER:
            key = (gpu_type, pricing_group, provider_group)
            col_name = f"{pricing_group} {provider_group}"

            stat = stats.get(key, {})
            median = stat.get("median")
            sparse = stat.get("sparse", True)

            if median is None:
                row[col_name] = "N/A"
            else:
                value = f"${median:.2f}"
                if sparse:
                    value += "*"
                row[col_name] = value

        rows.append(row)

    return pd.DataFrame(rows)


def build_mom_table(mom_stats: Dict) -> pd.DataFrame:
    """Build the MoM percent change table."""
    rows = []

    for gpu_type in GPU_TYPES:
        row = {"GPU Type": gpu_type}

        for pricing_group, provider_group in COLUMN_ORDER:
            key = (gpu_type, pricing_group, provider_group)
            col_name = f"{pricing_group} {provider_group}"

            stat = mom_stats.get(key, {})
            pct_change = stat.get("pct_change")
            sparse = stat.get("sparse", True)
            n_paired = stat.get("n_paired", 0)

            if pct_change is None or n_paired == 0:
                row[col_name] = "N/A"
            else:
                sign = "+" if pct_change > 0 else ""
                value = f"{sign}{pct_change:.1f}%"
                if sparse:
                    value += "*"
                row[col_name] = value

        rows.append(row)

    return pd.DataFrame(rows)


def build_backing_data(
    current_df: pd.DataFrame,
    previous_df: pd.DataFrame,
    pairing_info: Dict
) -> pd.DataFrame:
    """Create backing data CSV with pairing status."""
    current_df = current_df.copy()
    current_df["period"] = "current"

    previous_df = previous_df.copy()
    previous_df["period"] = "previous"

    combined = pd.concat([current_df, previous_df], ignore_index=True)

    def get_pairing_status(row):
        key = (row["gpu_type_normalized"], row["pricing_model_group"], row["provider_group"])
        info = pairing_info.get(key, {})
        provider = row["provider"]

        if provider in info.get("paired", set()):
            return "paired"
        elif row["period"] == "current" and provider in info.get("current_only", set()):
            return "current_only"
        elif row["period"] == "previous" and provider in info.get("previous_only", set()):
            return "previous_only"
        return "unknown"

    combined["pairing_status"] = combined.apply(get_pairing_status, axis=1)

    cols = [
        "period", "pairing_status", "gpu_type_normalized", "provider_group",
        "pricing_model_group", "provider", "instance_type", "region",
        "gpu_count", "price_per_gpu_usd", "pricing_model", "gpu_type", "snapshot_date",
    ]

    backing = combined[cols].copy()
    backing = backing.rename(columns={
        "gpu_type_normalized": "gpu_type_final",
        "pricing_model_group": "pricing_model_final",
    })

    backing = backing.sort_values(
        ["period", "gpu_type_final", "provider_group", "pricing_model_final", "provider", "price_per_gpu_usd"]
    )

    return backing


# ----------------------------
# Report Generation
# ----------------------------


def build_verification_table_html(stats: Dict) -> str:
    """Build HTML verification table showing individual provider prices."""
    rows = []

    for gpu_type in GPU_TYPES:
        gpu_row = f"<tr><td rowspan='2' style='border:1px solid #ddd;padding:4px;font-weight:bold;vertical-align:top;'>{gpu_type}</td>"

        # First row: CSP prices
        csp_cells = []
        for pricing_group, provider_group in COLUMN_ORDER:
            if provider_group != "CSP":
                continue
            key = (gpu_type, pricing_group, provider_group)
            stat = stats.get(key, {})
            provider_prices = stat.get("provider_prices", [])

            if provider_prices:
                prices_str = ", ".join([f"{p}:${v:.2f}" for p, v in provider_prices])
            else:
                prices_str = "-"
            csp_cells.append(f"<td style='border:1px solid #ddd;padding:3px;font-size:8px;'>{prices_str}</td>")

        gpu_row += "".join(csp_cells) + "</tr>"
        rows.append(gpu_row)

        # Second row: Neocloud prices
        neo_row = "<tr>"
        neo_cells = []
        for pricing_group, provider_group in COLUMN_ORDER:
            if provider_group != "Neocloud":
                continue
            key = (gpu_type, pricing_group, provider_group)
            stat = stats.get(key, {})
            provider_prices = stat.get("provider_prices", [])

            if provider_prices:
                prices_str = ", ".join([f"{p}:${v:.2f}" for p, v in provider_prices])
            else:
                prices_str = "-"
            neo_cells.append(f"<td style='border:1px solid #ddd;padding:3px;font-size:8px;'>{prices_str}</td>")

        neo_row += "".join(neo_cells) + "</tr>"
        rows.append(neo_row)

    pricing_groups = ["On-Demand", "Spot", "1-Year", "2-Year", "3-Year"]
    header_cells = "<th style='border:1px solid #ddd;padding:4px;font-size:9px;'>GPU</th>"
    for group in pricing_groups:
        header_cells += f"<th style='border:1px solid #ddd;padding:4px;font-size:9px;'>{group}</th>"

    return f"""
    <table style="border-collapse:collapse;width:100%;margin:10px 0;font-size:9px;">
        <thead>
            <tr style="background:#f5f5f5;">{header_cells}</tr>
        </thead>
        <tbody>
            {''.join(rows)}
        </tbody>
    </table>
    """


def format_cell_for_html(value: str, is_mom: bool = False) -> str:
    """Format cell value for HTML display."""
    if value == "N/A":
        return '<span style="color: #999;">N/A</span>'
    elif value.endswith("*"):
        base_val = value[:-1]
        if is_mom and base_val != "N/A":
            if base_val.startswith("+"):
                color = "#c0392b"
            elif base_val.startswith("-"):
                color = "#27ae60"
            else:
                color = "#333"
            return f'<span style="color: {color};">{base_val}</span><sup style="color: #c00;">*</sup>'
        return f'{base_val}<sup style="color: #c00;">*</sup>'
    else:
        if is_mom:
            if value.startswith("+"):
                return f'<span style="color: #c0392b;">{value}</span>'
            elif value.startswith("-"):
                return f'<span style="color: #27ae60;">{value}</span>'
        return value


def generate_html_report(
    summary_df: pd.DataFrame,
    mom_df: pd.DataFrame,
    stats: Dict,
    mom_stats: Dict,
    pairing_info: Dict,
    current_date: str,
    previous_date: str,
    total_current_records: int,
    total_previous_records: int,
    excluded_count: int,
) -> str:
    """Generate HTML email body with both tables."""

    pricing_groups = ["On-Demand", "Spot", "1-Year", "2-Year", "3-Year"]
    headers = ["GPU Type"] + [f"{p} {g}" for p, g in COLUMN_ORDER]

    # Build provider coverage notes
    coverage_notes = []
    for gpu_type in GPU_TYPES:
        gpu_providers = set()
        for pricing_group, provider_group in COLUMN_ORDER:
            key = (gpu_type, pricing_group, provider_group)
            stat = stats.get(key, {})
            gpu_providers.update(stat.get("providers", []))

        if gpu_providers:
            coverage_notes.append(f"<li><strong>{gpu_type}</strong>: {', '.join(sorted(gpu_providers))}</li>")
        else:
            coverage_notes.append(f"<li><strong>{gpu_type}</strong>: <em>No data</em></li>")

    # Build pairing summary
    total_paired = sum(len(info.get("paired", set())) for info in pairing_info.values())
    total_current_only = sum(len(info.get("current_only", set())) for info in pairing_info.values())
    total_previous_only = sum(len(info.get("previous_only", set())) for info in pairing_info.values())

    # Build two-row header
    top_header_row = f"<th rowspan='2' style='border: 1px solid #ddd; padding: 10px; background-color: {HEADER_COLORS['GPU Type']}; color: white; vertical-align: middle;'>GPU Type</th>"
    for group in pricing_groups:
        color = HEADER_COLORS[group]
        top_header_row += f"<th colspan='2' style='border: 1px solid #ddd; padding: 10px; background-color: {color}; color: white; text-align: center;'>{group}</th>"

    bottom_header_row = ""
    for group in pricing_groups:
        color = HEADER_COLORS[group]
        bottom_header_row += f"<th style='border: 1px solid #ddd; padding: 6px; background-color: {color}; color: white; opacity: 0.9; font-size: 10px;'>CSP</th>"
        bottom_header_row += f"<th style='border: 1px solid #ddd; padding: 6px; background-color: {color}; color: white; opacity: 0.9; font-size: 10px;'>Neocloud</th>"

    header_rows = f"<tr>{top_header_row}</tr><tr>{bottom_header_row}</tr>"

    # Build current pricing table rows
    current_table_rows = []
    for _, row in summary_df.iterrows():
        cells = [f"<td style='border: 1px solid #ddd; padding: 8px; font-weight: bold;'>{row['GPU Type']}</td>"]
        for col in headers[1:]:
            value = row[col]
            formatted = format_cell_for_html(value, is_mom=False)
            cells.append(f"<td style='border: 1px solid #ddd; padding: 8px; text-align: center;'>{formatted}</td>")
        current_table_rows.append(f"<tr>{''.join(cells)}</tr>")

    # Build MoM table rows
    mom_table_rows = []
    for _, row in mom_df.iterrows():
        cells = [f"<td style='border: 1px solid #ddd; padding: 8px; font-weight: bold;'>{row['GPU Type']}</td>"]
        for col in headers[1:]:
            value = row[col]
            formatted = format_cell_for_html(value, is_mom=True)
            cells.append(f"<td style='border: 1px solid #ddd; padding: 8px; text-align: center;'>{formatted}</td>")
        mom_table_rows.append(f"<tr>{''.join(cells)}</tr>")

    # Calculate days between snapshots
    current_dt = datetime.strptime(current_date[:10], "%Y-%m-%d")
    previous_dt = datetime.strptime(previous_date[:10], "%Y-%m-%d")
    days_gap = (current_dt - previous_dt).days

    # Build verification table showing backing data
    verification_table = build_verification_table_html(stats)

    html = f"""
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; font-size: 11pt; margin: 20px; }}
            .data-table {{ border-collapse: collapse; width: 100%; margin: 20px 0; }}
            .section {{ margin: 30px 0; }}
            .notes {{ background-color: #f8f9fa; padding: 15px; border-radius: 5px; }}
            .methodology {{ background-color: #e7f3ff; padding: 15px; border-radius: 5px; }}
            .pairing-info {{ background-color: #fff3cd; padding: 15px; border-radius: 5px; border-left: 4px solid #ffc107; }}
        </style>
    </head>
    <body>
        <h1 style="color: #333; border-bottom: 2px solid #0066cc; padding-bottom: 10px;">
            GPU Market Pricing with MoM Change
        </h1>

        <div class="section">
            <p><strong>Report Date:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            <p><strong>Current Snapshot:</strong> {current_date} ({total_current_records:,} records)</p>
            <p><strong>Previous Snapshot:</strong> {previous_date} ({total_previous_records:,} records) - {days_gap} days ago</p>
            <p><strong>Providers Excluded:</strong> {excluded_count}</p>
        </div>

        <div class="section">
            <h2 style="color: #333;">Current Pricing ($/GPU/hour)</h2>
            <table class="data-table">
                <thead>
                    {header_rows}
                </thead>
                <tbody>
                    {''.join(current_table_rows)}
                </tbody>
            </table>
            <p style="font-size: 10pt; color: #666;">
                <sup style="color: #c00;">*</sup> = Limited data (fewer than 3 providers)
            </p>

            <details style="margin-top: 15px;">
                <summary style="cursor: pointer; font-size: 10px; color: #666; font-weight: bold;">
                    📊 Show Backing Data (click to expand)
                </summary>
                <div style="margin-top: 10px; background: #fafafa; padding: 10px; border-radius: 4px;">
                    <p style="font-size: 9px; color: #888; margin-bottom: 5px;">
                        Individual provider prices (provider:$/GPU/hr) used to calculate medians above.
                        Alternating rows show CSP then Neocloud for each GPU.
                    </p>
                    {verification_table}
                </div>
            </details>
        </div>

        <div class="section">
            <h2 style="color: #333;">Month-over-Month Change (Paired Data Only)</h2>
            <table class="data-table">
                <thead>
                    {header_rows}
                </thead>
                <tbody>
                    {''.join(mom_table_rows)}
                </tbody>
            </table>
            <p style="font-size: 10pt; color: #666;">
                <span style="color: #27ae60;">Green</span> = Price decrease |
                <span style="color: #c0392b;">Red</span> = Price increase |
                <sup style="color: #c00;">*</sup> = Limited paired data
            </p>
        </div>

        <div class="section pairing-info">
            <h3>Data Pairing Summary</h3>
            <p>MoM calculations use <strong>only paired data</strong> - providers present in both periods.</p>
            <ul>
                <li><strong>Paired:</strong> {total_paired} provider-cells</li>
                <li><strong>Current-only:</strong> {total_current_only} (new, excluded from MoM)</li>
                <li><strong>Previous-only:</strong> {total_previous_only} (dropped, excluded from MoM)</li>
            </ul>
        </div>

        <div class="section notes">
            <h3>Column Definitions</h3>
            <ul>
                <li><strong>CSP</strong>: AWS, Azure, GCP, OCI</li>
                <li><strong>Neocloud</strong>: CoreWeave, Lambda, RunPod, Crusoe, DigitalOcean, Vultr, etc.</li>
            </ul>
            <p><strong>Colors:</strong>
                <span style="background-color: #0066cc; color: white; padding: 2px 6px; border-radius: 3px;">On-Demand</span>
                <span style="background-color: #d35400; color: white; padding: 2px 6px; border-radius: 3px;">Spot</span>
                <span style="background-color: #27ae60; color: white; padding: 2px 6px; border-radius: 3px;">1-Year</span>
                <span style="background-color: #16a085; color: white; padding: 2px 6px; border-radius: 3px;">2-Year</span>
                <span style="background-color: #1abc9c; color: white; padding: 2px 6px; border-radius: 3px;">3-Year</span>
            </p>
        </div>

        <div class="section notes">
            <h3>Provider Coverage</h3>
            <ul>
                {''.join(coverage_notes)}
            </ul>
        </div>

        <hr>
        <p style="font-size: 9pt; color: #999;">
            GPU Market Pricing MoM Report | price_tracker
        </p>
    </body>
    </html>
    """

    return html


# ----------------------------
# Email Delivery
# ----------------------------


def send_email(
    html_body: str,
    current_csv_path: Path,
    mom_csv_path: Path,
    backing_csv_path: Path,
) -> None:
    """Send HTML email with CSV attachments."""

    msg = MIMEMultipart("mixed")
    msg["Subject"] = f"GPU Market Pricing MoM - {datetime.now().strftime('%Y-%m-%d')}"
    msg["From"] = EMAIL_USER
    msg["To"] = RECIPIENT

    html_part = MIMEText(html_body, "html")
    msg.attach(html_part)

    datetime_stamp = datetime.now().strftime("%Y%m%d")

    attachments = [
        (f"gpu_pricing_current_{datetime_stamp}.csv", current_csv_path),
        (f"gpu_pricing_mom_{datetime_stamp}.csv", mom_csv_path),
        (f"gpu_pricing_backing_{datetime_stamp}.csv", backing_csv_path),
    ]

    for filename, filepath in attachments:
        if filepath.exists():
            with open(filepath, "rb") as f:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(f.read())
                encoders.encode_base64(part)
                part.add_header("Content-Disposition", f"attachment; filename={filename}")
                msg.attach(part)
                print(f"  Attached: {filename}")

    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.starttls()
        server.login(EMAIL_USER, EMAIL_PASSWORD)
        server.send_message(msg)

    print(f"  Email sent to {RECIPIENT}")


# ----------------------------
# Main
# ----------------------------


def main():
    """Main entry point."""
    print("GPU Market Pricing MoM Report")
    print("=" * 50)

    # Find dates
    print("Finding snapshot dates...")
    available_dates = get_available_snapshot_dates()

    if len(available_dates) < 2:
        print("ERROR: Not enough snapshot dates available!")
        return 1

    current_date = available_dates[0]
    previous_date = find_previous_month_date(current_date, available_dates)

    if not previous_date:
        print(f"ERROR: Could not find a snapshot ~30 days before {current_date}")
        return 1

    print(f"  Current: {current_date}")
    print(f"  Previous: {previous_date}")

    # Extract data
    print("Extracting pricing data...")
    current_df = get_pricing_data_for_date(current_date)
    previous_df = get_pricing_data_for_date(previous_date)

    if len(current_df) == 0:
        print("ERROR: No current pricing data found!")
        return 1

    print(f"  Current: {len(current_df)} records")
    print(f"  Previous: {len(previous_df)} records")

    # Enrich data
    print("Enriching data...")
    current_df = enrich_data(current_df)
    previous_df = enrich_data(previous_df)
    excluded_count = len(get_excluded_from_analysis())

    # Calculate statistics
    print("Calculating statistics...")
    current_stats = calculate_summary_stats(current_df)
    mom_stats, pairing_info = calculate_paired_mom_stats(current_df, previous_df)

    # Build outputs
    print("Building tables...")
    summary_df = build_summary_table(current_stats)
    mom_df = build_mom_table(mom_stats)
    backing_df = build_backing_data(current_df, previous_df, pairing_info)

    # Save CSVs
    current_csv_path = OUTPUT_DIR / "gpu_market_pricing_current.csv"
    mom_csv_path = OUTPUT_DIR / "gpu_market_pricing_mom.csv"
    backing_csv_path = OUTPUT_DIR / "gpu_market_pricing_backing_data.csv"

    summary_df.to_csv(current_csv_path, index=False)
    mom_df.to_csv(mom_csv_path, index=False)
    backing_df.to_csv(backing_csv_path, index=False)

    # Generate and send email
    print("Sending email...")
    html_body = generate_html_report(
        summary_df, mom_df, current_stats, mom_stats, pairing_info,
        current_date, previous_date,
        len(current_df), len(previous_df), excluded_count
    )

    send_email(html_body, current_csv_path, mom_csv_path, backing_csv_path)

    print("=" * 50)
    print("Report complete!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
