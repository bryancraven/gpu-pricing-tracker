"""
Chart Generator for Weekly GPU Market Report

Generates professional visualization charts with dark "Chromatic Data" theme:
- Price Snapshot (box plot) - Today's price distribution by GPU type
- Provider Coverage (horizontal bar) - Provider count by GPU type
- Price Trend (line chart) - 6-month daily median prices
- Coverage Trend (line chart) - 6-month provider count

Chart Sizing: 960x540 (16:9) per chart at 120 DPI for widescreen slides.
"""

from __future__ import annotations

import logging
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import matplotlib
matplotlib.use("Agg")  # Headless rendering (Pi-compatible)
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd

from weekly_market_report.report_config import (
    CHART_WIDTH, CHART_HEIGHT, CHART_DPI, COLORS, FOCUS_GPU_TYPES,
    get_gpu_color, normalize_gpu_type
)

logger = logging.getLogger(__name__)


def _setup_dark_style():
    """Configure matplotlib for dark theme with slide-friendly fonts."""
    plt.rcParams.update({
        "figure.facecolor": COLORS["background"],
        "axes.facecolor": COLORS["plot_area"],
        "axes.edgecolor": COLORS["grid"],
        "axes.labelcolor": COLORS["labels"],
        "text.color": COLORS["labels"],
        "xtick.color": COLORS["labels"],
        "ytick.color": COLORS["labels"],
        "grid.color": COLORS["grid"],
        "grid.alpha": 0.3,
        "grid.linestyle": "--",
        "font.family": "sans-serif",
        "font.size": 10,
    })


def _add_legend(ax, loc: str = "upper right", ncol: int = 1):
    """Add consistently styled legend to chart."""
    ax.legend(
        loc=loc,
        ncol=ncol,
        framealpha=0.9,
        facecolor=COLORS["plot_area"],
        edgecolor=COLORS["grid"],
        labelcolor=COLORS["labels"],
        fontsize=9,
        handlelength=1.5,
        handletextpad=0.5,
    )


def _style_spines(ax):
    """Apply consistent spine styling."""
    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(COLORS["grid"])
    ax.spines["bottom"].set_color(COLORS["grid"])


def generate_price_snapshot_chart(
    df: pd.DataFrame,
    output_dir: Path,
    chart_date: Optional[datetime] = None,
) -> Optional[Dict[str, str]]:
    """
    Generate horizontal box plot showing price distribution by GPU type.

    Args:
        df: DataFrame with price snapshot data (must have gpu_type, avg_price,
            min_price, max_price columns)
        output_dir: Directory to save the chart
        chart_date: Date for chart title (defaults to today)

    Returns:
        Dict with 'path', 'cid', 'filename' keys, or None if generation fails
    """
    try:
        _setup_dark_style()

        if df is None or df.empty:
            logger.warning("No data for price snapshot chart")
            return None

        # Filter to on_demand only for snapshot
        df_filtered = df[df['pricing_category'] == 'on_demand'].copy()
        if df_filtered.empty:
            df_filtered = df.copy()

        # Group by GPU type and get price stats
        grouped = df_filtered.groupby('gpu_type').agg({
            'avg_price': 'mean',
            'min_price': 'min',
            'max_price': 'max'
        }).reset_index()

        # Sort by avg price ascending (for horizontal chart)
        grouped = grouped.sort_values('avg_price', ascending=True)

        # Filter to focus GPU types if available
        focus_mask = grouped['gpu_type'].isin(FOCUS_GPU_TYPES)
        if focus_mask.sum() >= 3:
            grouped = grouped[focus_mask]

        if grouped.empty:
            logger.warning("No valid GPU types for price snapshot")
            return None

        # Create figure
        fig, ax = plt.subplots(figsize=(CHART_WIDTH, CHART_HEIGHT), dpi=CHART_DPI)

        # Prepare data
        y_pos = np.arange(len(grouped))
        gpu_types = grouped['gpu_type'].tolist()
        avg_prices = grouped['avg_price'].tolist()
        min_prices = grouped['min_price'].tolist()
        max_prices = grouped['max_price'].tolist()

        colors = [get_gpu_color(gpu) for gpu in gpu_types]

        # Create horizontal bar chart with error bars showing range
        bars = ax.barh(y_pos, avg_prices, color=colors, height=0.6, alpha=0.8)

        # Add error bars for min/max range
        for i, (avg, minp, maxp) in enumerate(zip(avg_prices, min_prices, max_prices)):
            ax.plot([minp, maxp], [i, i], color=COLORS["labels"], linewidth=2, alpha=0.7)
            ax.plot([minp, minp], [i-0.1, i+0.1], color=COLORS["labels"], linewidth=2, alpha=0.7)
            ax.plot([maxp, maxp], [i-0.1, i+0.1], color=COLORS["labels"], linewidth=2, alpha=0.7)

        # Add value labels
        for bar, avg_price in zip(bars, avg_prices):
            width = bar.get_width()
            ax.text(
                width + (max(avg_prices) * 0.02),
                bar.get_y() + bar.get_height() / 2,
                f"${avg_price:.2f}",
                va="center",
                ha="left",
                color=COLORS["value_labels"],
                fontsize=9,
                fontweight="bold",
            )

        # Configure axes
        ax.set_yticks(y_pos)
        ax.set_yticklabels(gpu_types, fontsize=10)
        ax.set_xlabel("Avg $/GPU/Hr (On-Demand)", fontsize=11, labelpad=8)
        ax.set_xlim(0, max(max_prices) * 1.25)

        # Grid
        ax.xaxis.grid(True, linestyle="--", alpha=0.3)
        ax.yaxis.grid(False)
        ax.set_axisbelow(True)

        # Format x-axis as currency
        ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f"${x:.2f}"))

        # Title
        date_str = (chart_date or datetime.now()).strftime("%b %d, %Y")
        ax.set_title(
            f"GPU Price Snapshot ({date_str})",
            fontsize=14,
            fontweight="bold",
            color=COLORS["title"],
            pad=12,
        )

        _style_spines(ax)
        plt.tight_layout(pad=1.5)

        # Save
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"weekly_price_snapshot_{datetime.now().strftime('%Y%m%d')}.png"
        filepath = output_dir / filename

        fig.savefig(filepath, dpi=CHART_DPI, facecolor=COLORS["background"], edgecolor="none")
        plt.close(fig)

        logger.info(f"Generated price snapshot chart: {filepath}")

        return {
            "path": str(filepath),
            "cid": "weekly-price-snapshot",
            "filename": filename,
        }

    except Exception as e:
        logger.error(f"Failed to generate price snapshot chart: {e}", exc_info=True)
        return None


def generate_provider_coverage_chart(
    df: pd.DataFrame,
    output_dir: Path,
    chart_date: Optional[datetime] = None,
) -> Optional[Dict[str, str]]:
    """
    Generate horizontal bar chart showing provider count by GPU type.

    Args:
        df: DataFrame with price snapshot data (must have gpu_type, provider_count)
        output_dir: Directory to save the chart
        chart_date: Date for chart title (defaults to today)

    Returns:
        Dict with 'path', 'cid', 'filename' keys, or None if generation fails
    """
    try:
        _setup_dark_style()

        if df is None or df.empty:
            logger.warning("No data for provider coverage chart")
            return None

        # Group by GPU type
        coverage = df.groupby('gpu_type')['provider_count'].max().sort_values(ascending=True)

        # Filter to GPUs with at least 2 providers
        coverage = coverage[coverage >= 2]

        if coverage.empty:
            logger.warning("No GPU types with sufficient provider coverage")
            return None

        # Create figure
        fig, ax = plt.subplots(figsize=(CHART_WIDTH, CHART_HEIGHT), dpi=CHART_DPI)

        y_pos = np.arange(len(coverage))
        colors = [get_gpu_color(gpu) for gpu in coverage.index]

        bars = ax.barh(y_pos, coverage.values, color=colors, height=0.7, alpha=0.9)

        # Add value labels
        for bar, value in zip(bars, coverage.values):
            width = bar.get_width()
            ax.text(
                width + (coverage.max() * 0.02),
                bar.get_y() + bar.get_height() / 2,
                f"{int(value)}",
                va="center",
                ha="left",
                color=COLORS["value_labels"],
                fontsize=9,
                fontweight="bold",
            )

        # Configure axes
        ax.set_yticks(y_pos)
        ax.set_yticklabels(coverage.index, fontsize=10)
        ax.set_xlabel("Number of Providers", fontsize=11, labelpad=8)
        ax.set_xlim(0, coverage.max() * 1.18)

        # Grid
        ax.xaxis.grid(True, linestyle="--", alpha=0.3)
        ax.yaxis.grid(False)
        ax.set_axisbelow(True)

        # Title
        date_str = (chart_date or datetime.now()).strftime("%b %d, %Y")
        ax.set_title(
            f"Provider Coverage by GPU ({date_str})",
            fontsize=14,
            fontweight="bold",
            color=COLORS["title"],
            pad=12,
        )

        _style_spines(ax)
        plt.tight_layout(pad=1.5)

        # Save
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"weekly_provider_coverage_{datetime.now().strftime('%Y%m%d')}.png"
        filepath = output_dir / filename

        fig.savefig(filepath, dpi=CHART_DPI, facecolor=COLORS["background"], edgecolor="none")
        plt.close(fig)

        logger.info(f"Generated provider coverage chart: {filepath}")

        return {
            "path": str(filepath),
            "cid": "weekly-provider-coverage",
            "filename": filename,
        }

    except Exception as e:
        logger.error(f"Failed to generate provider coverage chart: {e}", exc_info=True)
        return None


def generate_price_trend_chart(
    df: pd.DataFrame,
    output_dir: Path,
    focus_types: Optional[List[str]] = None,
) -> Optional[Dict[str, str]]:
    """
    Generate line chart showing median GPU prices over 6 months.

    Args:
        df: DataFrame with time series data (date, gpu_type, avg_price)
        output_dir: Directory to save the chart
        focus_types: List of GPU types to show (default: FOCUS_GPU_TYPES)

    Returns:
        Dict with 'path', 'cid', 'filename' keys, or None if generation fails
    """
    try:
        _setup_dark_style()

        if df is None or df.empty:
            logger.warning("No data for price trend chart")
            return None

        if focus_types is None:
            focus_types = FOCUS_GPU_TYPES

        # Filter to focus GPU types
        df_filtered = df[df['gpu_type'].isin(focus_types)].copy()

        if df_filtered.empty:
            # Fall back to top GPUs by data volume
            top_gpus = df.groupby('gpu_type').size().nlargest(6).index.tolist()
            df_filtered = df[df['gpu_type'].isin(top_gpus)].copy()

        if df_filtered.empty:
            logger.warning("No data for price trend chart after filtering")
            return None

        # Create figure
        fig, ax = plt.subplots(figsize=(CHART_WIDTH, CHART_HEIGHT), dpi=CHART_DPI)

        # Plot each GPU type
        for gpu_type in focus_types:
            gpu_data = df_filtered[df_filtered['gpu_type'] == gpu_type].sort_values('date')
            if not gpu_data.empty:
                color = get_gpu_color(gpu_type)
                ax.plot(
                    gpu_data['date'],
                    gpu_data['avg_price'],
                    linewidth=1.5,
                    color=color,
                    label=gpu_type,
                    alpha=0.9,
                )
                # End-point label
                last_row = gpu_data.iloc[-1]
                ax.annotate(
                    f"${last_row['avg_price']:.2f}",
                    xy=(last_row['date'], last_row['avg_price']),
                    xytext=(5, 0),
                    textcoords="offset points",
                    fontsize=8,
                    fontweight="bold",
                    color=color,
                    va="center",
                )

        # Configure axes
        ax.set_xlabel("")
        ax.set_ylabel("Avg $/GPU/Hr", fontsize=11, labelpad=8)
        ax.xaxis.grid(True, linestyle="--", alpha=0.3)
        ax.yaxis.grid(True, linestyle="--", alpha=0.3)
        ax.set_axisbelow(True)

        # Format y-axis as currency
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f"${x:.2f}"))

        # Format x-axis with bi-weekly ticks
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
        ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO, interval=2))
        plt.xticks(rotation=45, ha="right", fontsize=9)

        # Add margin for end labels
        xlim = ax.get_xlim()
        ax.set_xlim(xlim[0], xlim[1] + (xlim[1] - xlim[0]) * 0.08)

        # Title
        ax.set_title(
            "GPU Price Trend (6-Month On-Demand)",
            fontsize=14,
            fontweight="bold",
            color=COLORS["title"],
            pad=12,
        )

        _add_legend(ax, loc="upper left", ncol=2)
        _style_spines(ax)
        plt.tight_layout(pad=1.5)

        # Save
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"weekly_price_trend_{datetime.now().strftime('%Y%m%d')}.png"
        filepath = output_dir / filename

        fig.savefig(filepath, dpi=CHART_DPI, facecolor=COLORS["background"], edgecolor="none")
        plt.close(fig)

        logger.info(f"Generated price trend chart: {filepath}")

        return {
            "path": str(filepath),
            "cid": "weekly-price-trend",
            "filename": filename,
        }

    except Exception as e:
        logger.error(f"Failed to generate price trend chart: {e}", exc_info=True)
        return None


def generate_coverage_trend_chart(
    df: pd.DataFrame,
    output_dir: Path,
    focus_types: Optional[List[str]] = None,
) -> Optional[Dict[str, str]]:
    """
    Generate line chart showing provider count trends over 6 months.

    Args:
        df: DataFrame with coverage time series (date, gpu_type, provider_count)
        output_dir: Directory to save the chart
        focus_types: List of GPU types to show (default: FOCUS_GPU_TYPES)

    Returns:
        Dict with 'path', 'cid', 'filename' keys, or None if generation fails
    """
    try:
        _setup_dark_style()

        if df is None or df.empty:
            logger.warning("No data for coverage trend chart")
            return None

        if focus_types is None:
            focus_types = FOCUS_GPU_TYPES

        # Filter to focus GPU types
        df_filtered = df[df['gpu_type'].isin(focus_types)].copy()

        if df_filtered.empty:
            top_gpus = df.groupby('gpu_type').size().nlargest(6).index.tolist()
            df_filtered = df[df['gpu_type'].isin(top_gpus)].copy()

        if df_filtered.empty:
            logger.warning("No data for coverage trend chart after filtering")
            return None

        # Create figure
        fig, ax = plt.subplots(figsize=(CHART_WIDTH, CHART_HEIGHT), dpi=CHART_DPI)

        # Plot each GPU type
        for gpu_type in focus_types:
            gpu_data = df_filtered[df_filtered['gpu_type'] == gpu_type].sort_values('date')
            if not gpu_data.empty:
                color = get_gpu_color(gpu_type)
                ax.plot(
                    gpu_data['date'],
                    gpu_data['provider_count'],
                    linewidth=1.5,
                    color=color,
                    label=gpu_type,
                    alpha=0.9,
                )
                # End-point label
                last_row = gpu_data.iloc[-1]
                ax.annotate(
                    f"{int(last_row['provider_count'])}",
                    xy=(last_row['date'], last_row['provider_count']),
                    xytext=(5, 0),
                    textcoords="offset points",
                    fontsize=8,
                    fontweight="bold",
                    color=color,
                    va="center",
                )

        # Configure axes
        ax.set_xlabel("")
        ax.set_ylabel("Provider Count", fontsize=11, labelpad=8)
        ax.xaxis.grid(True, linestyle="--", alpha=0.3)
        ax.yaxis.grid(True, linestyle="--", alpha=0.3)
        ax.set_axisbelow(True)

        # Format x-axis with bi-weekly ticks
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
        ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO, interval=2))
        plt.xticks(rotation=45, ha="right", fontsize=9)

        # Add margin for end labels
        xlim = ax.get_xlim()
        ax.set_xlim(xlim[0], xlim[1] + (xlim[1] - xlim[0]) * 0.08)

        # Title
        ax.set_title(
            "Provider Coverage Trend (6-Month)",
            fontsize=14,
            fontweight="bold",
            color=COLORS["title"],
            pad=12,
        )

        _add_legend(ax, loc="upper left", ncol=2)
        _style_spines(ax)
        plt.tight_layout(pad=1.5)

        # Save
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"weekly_coverage_trend_{datetime.now().strftime('%Y%m%d')}.png"
        filepath = output_dir / filename

        fig.savefig(filepath, dpi=CHART_DPI, facecolor=COLORS["background"], edgecolor="none")
        plt.close(fig)

        logger.info(f"Generated coverage trend chart: {filepath}")

        return {
            "path": str(filepath),
            "cid": "weekly-coverage-trend",
            "filename": filename,
        }

    except Exception as e:
        logger.error(f"Failed to generate coverage trend chart: {e}", exc_info=True)
        return None


def generate_all_charts(
    price_snapshot_df: pd.DataFrame,
    price_time_series_df: pd.DataFrame,
    coverage_time_series_df: pd.DataFrame,
    output_dir: Optional[Path] = None,
) -> List[Dict[str, str]]:
    """
    Generate all charts for the weekly market report.

    Args:
        price_snapshot_df: Today's price snapshot data
        price_time_series_df: 6-month price time series
        coverage_time_series_df: 6-month coverage time series
        output_dir: Directory to save charts (defaults to temp directory)

    Returns:
        List of dicts with 'path', 'cid', 'filename' keys for each chart
    """
    if output_dir is None:
        output_dir = Path(tempfile.mkdtemp(prefix="weekly_market_charts_"))
    else:
        output_dir = Path(output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)

    charts = []
    chart_date = datetime.now()

    # Generate snapshot charts
    price_snapshot = generate_price_snapshot_chart(price_snapshot_df, output_dir, chart_date)
    if price_snapshot:
        charts.append(price_snapshot)

    coverage_snapshot = generate_provider_coverage_chart(price_snapshot_df, output_dir, chart_date)
    if coverage_snapshot:
        charts.append(coverage_snapshot)

    # Generate trend charts
    price_trend = generate_price_trend_chart(price_time_series_df, output_dir)
    if price_trend:
        charts.append(price_trend)

    coverage_trend = generate_coverage_trend_chart(coverage_time_series_df, output_dir)
    if coverage_trend:
        charts.append(coverage_trend)

    logger.info(f"Generated {len(charts)} charts in {output_dir}")

    return charts
