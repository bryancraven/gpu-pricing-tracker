#!/usr/bin/env python3
"""
Weekly GPU Market Report - Main Orchestrator

Generates and sends comprehensive weekly GPU pricing intelligence report including:
- Point-in-time pricing snapshots across all providers
- 6-month trend charts for key GPU types
- Provider coverage analysis
- Week-over-week price changes

Run manually:
    python3 weekly_market_report/send_weekly_market_report.py

Or schedule via cron:
    0 9 * * 1 python3 weekly_market_report/send_weekly_market_report.py

Options:
    --test: Send to test recipient instead of production
    --no-email: Generate report but don't send email (for testing)
"""

import argparse
import logging
import os
import sys
import tempfile
import shutil
from datetime import datetime

# Set up paths - must be done before any price_tracker imports
script_dir = os.path.dirname(os.path.abspath(__file__))
price_tracker_root = os.path.dirname(script_dir)
rpi_deploy_root = os.path.dirname(price_tracker_root)

# Insert at position 0 to ensure our paths take precedence
sys.path.insert(0, rpi_deploy_root)
sys.path.insert(0, price_tracker_root)

# Change working directory to price_tracker root for relative imports
os.chdir(price_tracker_root)

# Configure logging
log_dir = os.path.join(price_tracker_root, 'logs')
os.makedirs(log_dir, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(log_dir, 'weekly_market_report.log')),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Import modules after path setup
from config.pricing_config import get_database_path
from weekly_market_report.report_config import REPORT_CONFIG
from weekly_market_report.data_extractor import (
    get_price_snapshot,
    get_price_time_series,
    get_provider_coverage_time_series,
    get_week_over_week_changes,
    get_notable_provider_changes,
    get_summary_stats,
    get_price_table_by_gpu_and_model,
)
from weekly_market_report.chart_generator import generate_all_charts
from weekly_market_report.email_sender import send_report_email


def main():
    """Main entry point for weekly market report generation."""
    parser = argparse.ArgumentParser(description='Generate and send weekly GPU market report')
    parser.add_argument('--test', action='store_true',
                        help='Send to test recipient instead of production')
    parser.add_argument('--no-email', action='store_true',
                        help='Generate report but do not send email')
    parser.add_argument('--output-dir', type=str, default=None,
                        help='Directory to save generated charts (default: temp dir)')
    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info("Starting Weekly GPU Market Report Generation")
    logger.info("=" * 60)

    start_time = datetime.now()

    # Get database path
    db_path = get_database_path()
    logger.info(f"Database: {db_path}")

    # Set up output directory
    if args.output_dir:
        output_dir = args.output_dir
        os.makedirs(output_dir, exist_ok=True)
        cleanup_output = False
    else:
        output_dir = tempfile.mkdtemp(prefix="weekly_market_charts_")
        cleanup_output = True

    logger.info(f"Charts output directory: {output_dir}")

    try:
        # 1. Extract data
        logger.info("-" * 40)
        logger.info("Step 1: Extracting pricing data...")

        price_snapshot = get_price_snapshot(db_path)
        logger.info(f"  - Price snapshot: {len(price_snapshot)} records")

        price_time_series = get_price_time_series(db_path, days=REPORT_CONFIG['time_series_days'])
        logger.info(f"  - Price time series: {len(price_time_series)} records")

        coverage_time_series = get_provider_coverage_time_series(db_path, days=REPORT_CONFIG['time_series_days'])
        logger.info(f"  - Coverage time series: {len(coverage_time_series)} records")

        wow_changes = get_week_over_week_changes(db_path)
        logger.info(f"  - Week-over-week changes: {len(wow_changes)} GPU types")

        provider_changes = get_notable_provider_changes(db_path)
        logger.info(f"  - Notable provider changes: {len(provider_changes)} changes")

        summary_stats = get_summary_stats(db_path)
        logger.info(f"  - Summary stats: {summary_stats['total_providers']} providers, {summary_stats['total_records_week']:,} records")

        price_table = get_price_table_by_gpu_and_model(db_path)
        logger.info(f"  - Price table: {len(price_table)} GPU types")

        # 2. Generate charts
        logger.info("-" * 40)
        logger.info("Step 2: Generating charts...")

        charts = generate_all_charts(
            price_snapshot,
            price_time_series,
            coverage_time_series,
            output_dir,
        )
        logger.info(f"  - Generated {len(charts)} charts")

        for chart in charts:
            logger.info(f"    - {chart['filename']}")

        # 3. Send email
        if not args.no_email:
            logger.info("-" * 40)
            logger.info("Step 3: Sending email report...")

            recipient = os.environ.get('TEST_EMAIL', '') if args.test else REPORT_CONFIG['recipient']
            logger.info(f"  - Recipient: {recipient}")

            success = send_report_email(
                stats=summary_stats,
                price_table_df=price_table,
                wow_changes=wow_changes,
                provider_changes=provider_changes,
                charts=charts,
                recipient=recipient,
            )

            if success:
                logger.info("  - Email sent successfully!")
            else:
                logger.error("  - Failed to send email")
                return 1
        else:
            logger.info("-" * 40)
            logger.info("Step 3: Skipping email (--no-email flag)")

        # Summary
        elapsed = (datetime.now() - start_time).total_seconds()
        logger.info("=" * 60)
        logger.info(f"Weekly Market Report completed in {elapsed:.1f}s")
        logger.info(f"  - Providers: {summary_stats['total_providers']}")
        logger.info(f"  - Records: {summary_stats['total_records_week']:,}")
        logger.info(f"  - Charts: {len(charts)}")
        if summary_stats.get('median_h100_price'):
            logger.info(f"  - Median H100: ${summary_stats['median_h100_price']:.2f}/GPU/hr")
        if summary_stats.get('week_over_week_change'):
            wow = summary_stats['week_over_week_change']
            sign = "+" if wow > 0 else ""
            logger.info(f"  - WoW Change: {sign}{wow:.1f}%")
        logger.info("=" * 60)

        return 0

    except Exception as e:
        logger.error(f"Failed to generate weekly market report: {e}", exc_info=True)
        return 1

    finally:
        # Cleanup temp directory
        if cleanup_output and os.path.exists(output_dir):
            try:
                shutil.rmtree(output_dir)
                logger.info(f"Cleaned up temp directory: {output_dir}")
            except Exception as e:
                logger.warning(f"Failed to cleanup temp directory: {e}")


if __name__ == '__main__':
    sys.exit(main())
