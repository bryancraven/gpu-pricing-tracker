"""
Data Extractor for Weekly GPU Market Report

SQL queries against pricing.db to extract:
- Price snapshots (latest day)
- 6-month time series
- Week-over-week changes
- Summary statistics
"""

import sqlite3
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import pandas as pd
import sys
import os

# Add parent paths
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.collector_status import get_excluded_from_analysis
from weekly_market_report.report_config import (
    REPORT_CONFIG, FOCUS_GPU_TYPES, normalize_gpu_type, categorize_pricing_model
)

logger = logging.getLogger(__name__)


def _get_excluded_placeholders() -> Tuple[str, List[str]]:
    """Get SQL placeholders and values for excluded providers."""
    excluded = list(get_excluded_from_analysis())
    if not excluded:
        # Return a placeholder that won't match anything
        return "?", ["__none__"]
    placeholders = ",".join(["?" for _ in excluded])
    return placeholders, excluded


def get_price_snapshot(db_path: str) -> pd.DataFrame:
    """
    Get today's GPU pricing snapshot from normalized_pricing view.

    Returns DataFrame with columns:
    - gpu_type, pricing_model, avg_price, min_price, max_price,
      provider_count, providers
    """
    logger.info("Extracting price snapshot...")

    placeholders, excluded = _get_excluded_placeholders()

    query = f"""
    SELECT
        gpu_type,
        CASE
            WHEN pricing_model LIKE '%spot%' THEN 'spot'
            WHEN pricing_model LIKE '%reserved%' OR pricing_model LIKE '%cud%'
                 OR pricing_model LIKE '%commitment%' OR pricing_model LIKE '%month%'
                 OR pricing_model LIKE '%year%' OR pricing_model = 'clustered'
                 OR pricing_model LIKE '%contract%' THEN 'reserved'
            ELSE 'on_demand'
        END as pricing_category,
        AVG(price_per_gpu_usd) as avg_price,
        MIN(price_per_gpu_usd) as min_price,
        MAX(price_per_gpu_usd) as max_price,
        COUNT(*) as record_count,
        COUNT(DISTINCT provider) as provider_count,
        GROUP_CONCAT(DISTINCT provider) as providers
    FROM normalized_pricing
    WHERE snapshot_date >= date('now', '-1 day')
      AND provider NOT IN ({placeholders})
      AND price_per_gpu_usd > ?
      AND price_per_gpu_usd < ?
      AND gpu_type IS NOT NULL
    GROUP BY gpu_type, pricing_category
    ORDER BY gpu_type, pricing_category
    """

    params = excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']]

    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)
        logger.info(f"Extracted {len(df)} price snapshot records")
        return df
    finally:
        conn.close()


def get_price_time_series(db_path: str, days: int = 180) -> pd.DataFrame:
    """
    Get daily price time series for the specified number of days.

    Returns DataFrame with columns:
    - date, gpu_type, avg_price, min_price, max_price, provider_count
    """
    logger.info(f"Extracting {days}-day price time series...")

    placeholders, excluded = _get_excluded_placeholders()

    query = f"""
    SELECT
        DATE(snapshot_date) as date,
        gpu_type,
        AVG(price_per_gpu_usd) as avg_price,
        MIN(price_per_gpu_usd) as min_price,
        MAX(price_per_gpu_usd) as max_price,
        COUNT(DISTINCT provider) as provider_count
    FROM normalized_pricing
    WHERE snapshot_date >= date('now', '-{days} days')
      AND pricing_model IN ('on_demand', 'on-demand', 'standard')
      AND provider NOT IN ({placeholders})
      AND price_per_gpu_usd > ?
      AND price_per_gpu_usd < ?
      AND gpu_type IS NOT NULL
    GROUP BY DATE(snapshot_date), gpu_type
    ORDER BY date, gpu_type
    """

    params = excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']]

    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)
        df['date'] = pd.to_datetime(df['date'])
        logger.info(f"Extracted {len(df)} time series records")
        return df
    finally:
        conn.close()


def get_provider_coverage_time_series(db_path: str, days: int = 180) -> pd.DataFrame:
    """
    Get daily provider coverage (count) time series per GPU type.

    Returns DataFrame with columns:
    - date, gpu_type, provider_count
    """
    logger.info(f"Extracting {days}-day provider coverage time series...")

    placeholders, excluded = _get_excluded_placeholders()

    query = f"""
    SELECT
        DATE(snapshot_date) as date,
        gpu_type,
        COUNT(DISTINCT provider) as provider_count
    FROM normalized_pricing
    WHERE snapshot_date >= date('now', '-{days} days')
      AND pricing_model IN ('on_demand', 'on-demand', 'standard')
      AND provider NOT IN ({placeholders})
      AND price_per_gpu_usd > ?
      AND price_per_gpu_usd < ?
      AND gpu_type IS NOT NULL
    GROUP BY DATE(snapshot_date), gpu_type
    ORDER BY date, gpu_type
    """

    params = excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']]

    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)
        df['date'] = pd.to_datetime(df['date'])
        logger.info(f"Extracted {len(df)} provider coverage records")
        return df
    finally:
        conn.close()


def get_week_over_week_changes(db_path: str) -> pd.DataFrame:
    """
    Calculate week-over-week price changes for each GPU type.

    Returns DataFrame with columns:
    - gpu_type, current_price, prior_price, pct_change
    """
    logger.info("Calculating week-over-week price changes...")

    placeholders, excluded = _get_excluded_placeholders()

    query = f"""
    WITH current_week AS (
        SELECT
            gpu_type,
            AVG(price_per_gpu_usd) as current_price
        FROM normalized_pricing
        WHERE snapshot_date >= date('now', '-7 days')
          AND pricing_model IN ('on_demand', 'on-demand', 'standard')
          AND provider NOT IN ({placeholders})
          AND price_per_gpu_usd > ?
          AND price_per_gpu_usd < ?
        GROUP BY gpu_type
    ),
    prior_week AS (
        SELECT
            gpu_type,
            AVG(price_per_gpu_usd) as prior_price
        FROM normalized_pricing
        WHERE snapshot_date BETWEEN date('now', '-14 days') AND date('now', '-7 days')
          AND pricing_model IN ('on_demand', 'on-demand', 'standard')
          AND provider NOT IN ({placeholders})
          AND price_per_gpu_usd > ?
          AND price_per_gpu_usd < ?
        GROUP BY gpu_type
    )
    SELECT
        c.gpu_type,
        c.current_price,
        p.prior_price,
        ROUND((c.current_price - p.prior_price) / p.prior_price * 100, 2) as pct_change
    FROM current_week c
    LEFT JOIN prior_week p ON c.gpu_type = p.gpu_type
    WHERE p.prior_price IS NOT NULL
      AND ABS((c.current_price - p.prior_price) / p.prior_price * 100) >= 1.0
    ORDER BY ABS((c.current_price - p.prior_price) / p.prior_price * 100) DESC
    """

    # Need excluded list twice for both CTEs
    params = (excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']] +
              excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']])

    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)
        logger.info(f"Found {len(df)} GPU types with notable price changes")
        return df
    finally:
        conn.close()


def get_notable_provider_changes(db_path: str) -> List[Dict]:
    """
    Get notable provider-level price changes this week.

    Returns list of dicts with provider, instance, gpu_type, old_price,
    new_price, pct_change.
    """
    logger.info("Finding notable provider price changes...")

    placeholders, excluded = _get_excluded_placeholders()

    query = f"""
    WITH current_prices AS (
        SELECT
            provider,
            instance_type,
            gpu_type,
            AVG(price_per_gpu_usd) as current_price
        FROM normalized_pricing
        WHERE snapshot_date >= date('now', '-3 days')
          AND pricing_model IN ('on_demand', 'on-demand', 'standard')
          AND provider NOT IN ({placeholders})
          AND price_per_gpu_usd > ?
          AND price_per_gpu_usd < ?
        GROUP BY provider, instance_type, gpu_type
    ),
    prior_prices AS (
        SELECT
            provider,
            instance_type,
            gpu_type,
            AVG(price_per_gpu_usd) as prior_price
        FROM normalized_pricing
        WHERE snapshot_date BETWEEN date('now', '-10 days') AND date('now', '-3 days')
          AND pricing_model IN ('on_demand', 'on-demand', 'standard')
          AND provider NOT IN ({placeholders})
          AND price_per_gpu_usd > ?
          AND price_per_gpu_usd < ?
        GROUP BY provider, instance_type, gpu_type
    )
    SELECT
        c.provider,
        c.instance_type,
        c.gpu_type,
        p.prior_price as old_price,
        c.current_price as new_price,
        ROUND((c.current_price - p.prior_price) / p.prior_price * 100, 1) as pct_change
    FROM current_prices c
    JOIN prior_prices p
        ON c.provider = p.provider
        AND c.instance_type = p.instance_type
        AND c.gpu_type = p.gpu_type
    WHERE ABS((c.current_price - p.prior_price) / p.prior_price * 100) >= 5.0
    ORDER BY ABS((c.current_price - p.prior_price) / p.prior_price * 100) DESC
    LIMIT 20
    """

    params = (excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']] +
              excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']])

    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)
        logger.info(f"Found {len(df)} notable provider price changes")
        return df.to_dict('records')
    finally:
        conn.close()


def get_summary_stats(db_path: str) -> Dict:
    """
    Get overall summary statistics for the report header.

    Returns dict with:
    - total_providers, total_records_week, total_gpu_types,
      median_h100_price, median_h200_price, etc.
    """
    logger.info("Calculating summary statistics...")

    placeholders, excluded = _get_excluded_placeholders()

    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.cursor()

        # Total active providers
        cursor.execute(f"""
            SELECT COUNT(DISTINCT provider)
            FROM normalized_pricing
            WHERE snapshot_date >= date('now', '-7 days')
              AND provider NOT IN ({placeholders})
        """, excluded)
        total_providers = cursor.fetchone()[0]

        # Total records this week
        cursor.execute(f"""
            SELECT COUNT(*)
            FROM normalized_pricing
            WHERE snapshot_date >= date('now', '-7 days')
              AND provider NOT IN ({placeholders})
        """, excluded)
        total_records = cursor.fetchone()[0]

        # Unique GPU types
        cursor.execute(f"""
            SELECT COUNT(DISTINCT gpu_type)
            FROM normalized_pricing
            WHERE snapshot_date >= date('now', '-7 days')
              AND provider NOT IN ({placeholders})
              AND gpu_type IS NOT NULL
        """, excluded)
        total_gpu_types = cursor.fetchone()[0]

        # Median prices for key GPUs (on-demand only)
        median_prices = {}
        for gpu in ['H100', 'H200', 'B200', 'A100', 'MI300X']:
            cursor.execute(f"""
                SELECT AVG(price_per_gpu_usd)
                FROM (
                    SELECT price_per_gpu_usd
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-3 days')
                      AND pricing_model IN ('on_demand', 'on-demand', 'standard')
                      AND provider NOT IN ({placeholders})
                      AND gpu_type = ?
                      AND price_per_gpu_usd > ?
                      AND price_per_gpu_usd < ?
                    ORDER BY price_per_gpu_usd
                    LIMIT 2 OFFSET (
                        SELECT COUNT(*) / 2
                        FROM normalized_pricing
                        WHERE snapshot_date >= date('now', '-3 days')
                          AND pricing_model IN ('on_demand', 'on-demand', 'standard')
                          AND provider NOT IN ({placeholders})
                          AND gpu_type = ?
                          AND price_per_gpu_usd > ?
                          AND price_per_gpu_usd < ?
                    )
                )
            """, excluded + [gpu, REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']] +
                 excluded + [gpu, REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']])
            result = cursor.fetchone()[0]
            median_prices[f'median_{gpu.lower()}_price'] = result

        # Overall WoW change
        cursor.execute(f"""
            WITH current_avg AS (
                SELECT AVG(price_per_gpu_usd) as avg_price
                FROM normalized_pricing
                WHERE snapshot_date >= date('now', '-7 days')
                  AND pricing_model IN ('on_demand', 'on-demand', 'standard')
                  AND provider NOT IN ({placeholders})
                  AND price_per_gpu_usd > ?
                  AND price_per_gpu_usd < ?
            ),
            prior_avg AS (
                SELECT AVG(price_per_gpu_usd) as avg_price
                FROM normalized_pricing
                WHERE snapshot_date BETWEEN date('now', '-14 days') AND date('now', '-7 days')
                  AND pricing_model IN ('on_demand', 'on-demand', 'standard')
                  AND provider NOT IN ({placeholders})
                  AND price_per_gpu_usd > ?
                  AND price_per_gpu_usd < ?
            )
            SELECT
                ROUND((c.avg_price - p.avg_price) / p.avg_price * 100, 1)
            FROM current_avg c, prior_avg p
        """, excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']] +
             excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']])
        wow_change = cursor.fetchone()[0]

        stats = {
            'total_providers': total_providers,
            'total_records_week': total_records,
            'total_gpu_types': total_gpu_types,
            'week_over_week_change': wow_change,
            'report_date': datetime.now().strftime('%Y-%m-%d'),
            **median_prices
        }

        logger.info(f"Summary stats: {total_providers} providers, {total_records} records")
        return stats

    finally:
        conn.close()


def get_price_table_by_gpu_and_model(db_path: str) -> pd.DataFrame:
    """
    Get a pivoted price table: GPU types vs pricing models.

    Returns DataFrame with gpu_type as index and on_demand, spot, reserved as columns.
    """
    logger.info("Building GPU x Pricing Model price table...")

    placeholders, excluded = _get_excluded_placeholders()

    query = f"""
    SELECT
        gpu_type,
        CASE
            WHEN pricing_model LIKE '%spot%' THEN 'spot'
            WHEN pricing_model LIKE '%reserved%' OR pricing_model LIKE '%cud%'
                 OR pricing_model LIKE '%commitment%' OR pricing_model LIKE '%month%'
                 OR pricing_model LIKE '%year%' OR pricing_model = 'clustered'
                 OR pricing_model LIKE '%contract%' THEN 'reserved'
            ELSE 'on_demand'
        END as pricing_category,
        ROUND(AVG(price_per_gpu_usd), 2) as avg_price
    FROM normalized_pricing
    WHERE snapshot_date >= date('now', '-3 days')
      AND provider NOT IN ({placeholders})
      AND price_per_gpu_usd > ?
      AND price_per_gpu_usd < ?
      AND gpu_type IS NOT NULL
    GROUP BY gpu_type, pricing_category
    """

    params = excluded + [REPORT_CONFIG['price_floor'], REPORT_CONFIG['price_ceiling']]

    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn, params=params)

        # Pivot to GPU x Model format
        if not df.empty:
            pivot = df.pivot(index='gpu_type', columns='pricing_category', values='avg_price')
            # Reorder columns
            cols = ['on_demand', 'spot', 'reserved']
            pivot = pivot.reindex(columns=[c for c in cols if c in pivot.columns])

            # Sort by on_demand price if available
            if 'on_demand' in pivot.columns:
                pivot = pivot.sort_values('on_demand', ascending=False, na_position='last')

            logger.info(f"Built price table with {len(pivot)} GPU types")
            return pivot

        return pd.DataFrame()

    finally:
        conn.close()
