#!/usr/bin/env python3
"""
Simple, deterministic health check for GPU pricing collection.

Replaces complex Claude Code analysis with behavior-aware thresholds:
- STABLE (CSPs): Alert if <50% of yesterday
- VARIABLE (established): Alert if <30% of 7-day avg
- MARKETPLACE (VastAI): Any records is success
- VOLATILE (tier 3): Alert below expected_min

Run: python3 scripts/health_check_simple.py [--no-email]
"""

import os
import sys
import sqlite3
import smtplib
import argparse
from datetime import date, datetime
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Dict, List, Any

# Add parent directories to path
sys.path.insert(0, str(Path(__file__).parent.parent))
# (removed: parent repo path no longer needed)

from config.collector_status import (
    COLLECTOR_REGISTRY, CollectorStatus, get_enabled_collectors
)

# Load email config from environment
from dotenv import load_dotenv
load_dotenv()

_gmail = os.environ.get('GMAIL_ADDRESS', '')
_pw = os.environ.get('GMAIL_APP_PASSWORD', '')
_recipients = os.environ.get('EMAIL_RECIPIENTS', '')
if _gmail and _pw:
    EMAIL_CONFIG = {
        'smtp_server': 'smtp.gmail.com',
        'smtp_port': 587,
        'username': _gmail,
        'password': _pw,
        'from': _gmail,
        'to': _recipients.split(',')[0].strip() if _recipients else ''
    }
else:
    EMAIL_CONFIG = None

# Paths
BASE_DIR = Path(__file__).parent.parent
DB_PATH = BASE_DIR / 'data' / 'pricing.db'
LOG_DIR = BASE_DIR / 'logs'


def get_collection_counts(conn: sqlite3.Connection) -> Dict[str, Dict]:
    """Get today's, yesterday's, and 7-day avg counts per provider."""
    cursor = conn.cursor()

    # Today's counts
    cursor.execute("""
        SELECT provider, COUNT(*) as count
        FROM pricing_history
        WHERE snapshot_date = date('now')
        GROUP BY provider
    """)
    today = {row[0]: row[1] for row in cursor.fetchall()}

    # Yesterday's counts
    cursor.execute("""
        SELECT provider, COUNT(*) as count
        FROM pricing_history
        WHERE snapshot_date = date('now', '-1 day')
        GROUP BY provider
    """)
    yesterday = {row[0]: row[1] for row in cursor.fetchall()}

    # 7-day average (excluding today)
    cursor.execute("""
        SELECT provider, AVG(daily_count) as avg_count
        FROM (
            SELECT provider, snapshot_date, COUNT(*) as daily_count
            FROM pricing_history
            WHERE snapshot_date >= date('now', '-7 days')
            AND snapshot_date < date('now')
            GROUP BY provider, snapshot_date
        )
        GROUP BY provider
    """)
    week_avg = {row[0]: row[1] or 0 for row in cursor.fetchall()}

    # Total records today
    cursor.execute("SELECT COUNT(*) FROM pricing_history WHERE snapshot_date = date('now')")
    total_today = cursor.fetchone()[0]

    # Total database records
    cursor.execute("SELECT COUNT(*) FROM pricing_history")
    total_all = cursor.fetchone()[0]

    # Database size
    db_size_mb = DB_PATH.stat().st_size / (1024 * 1024) if DB_PATH.exists() else 0

    return {
        'today': today,
        'yesterday': yesterday,
        'week_avg': week_avg,
        'total_today': total_today,
        'total_all': total_all,
        'db_size_mb': db_size_mb
    }


def check_absurd_prices(conn: sqlite3.Connection) -> List[Dict]:
    """Check for absurdly low prices (data corruption indicator)."""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT provider, gpu_type, instance_type, price_per_gpu_usd, gpu_count
        FROM normalized_pricing
        WHERE price_per_gpu_usd < 0.01
        AND gpu_type IN ('H100', 'H100_SXM', 'H200', 'H200_SXM', 'A100', 'A100_SXM',
                         'MI300X', 'MI325X', 'B200', 'B200_SXM', 'B300_SXM', 'L40S', 'GH200', 'GB200')
        AND snapshot_date = date('now')
        LIMIT 10
    """)
    return [
        {'provider': row[0], 'gpu_type': row[1], 'instance_type': row[2],
         'price_per_gpu': row[3], 'gpu_count': row[4]}
        for row in cursor.fetchall()
    ]


def check_health(counts: Dict) -> Dict[str, List[Dict]]:
    """Evaluate each provider against behavior-specific thresholds."""
    results = {
        'critical': [],
        'warning': [],
        'info': [],
        'ok': [],
        'skipped': []
    }

    enabled = get_enabled_collectors()

    for name in enabled:
        info = COLLECTOR_REGISTRY.get(name)
        if not info:
            continue

        today_count = counts['today'].get(name, 0)
        yesterday_count = counts['yesterday'].get(name, 0)
        week_avg = counts['week_avg'].get(name, 0)

        # Get behavior (default to 'variable')
        behavior = getattr(info, 'behavior', 'variable')
        expected_min = getattr(info, 'expected_min', 0)

        # Critical: 0 records from enabled provider that has history
        if today_count == 0:
            # Check if provider usually has data
            if yesterday_count > 0 or week_avg > 0:
                results['critical'].append({
                    'provider': name,
                    'display_name': info.display_name,
                    'count': 0,
                    'yesterday': yesterday_count,
                    'reason': f'0 records (yesterday: {yesterday_count})'
                })
            else:
                # New provider or consistently empty - just info
                results['info'].append({
                    'provider': name,
                    'display_name': info.display_name,
                    'count': 0,
                    'reason': 'No data (new or consistently empty)'
                })
            continue

        # Behavior-specific checks
        if behavior == 'stable':
            # Stable providers: alert if <50% of yesterday
            if yesterday_count > 0 and today_count < yesterday_count * 0.5:
                drop_pct = int(100 - (today_count * 100 / yesterday_count))
                results['warning'].append({
                    'provider': name,
                    'display_name': info.display_name,
                    'count': today_count,
                    'yesterday': yesterday_count,
                    'reason': f'{today_count} records vs {yesterday_count} yesterday ({drop_pct}% drop)'
                })
            elif expected_min > 0 and today_count < expected_min:
                results['warning'].append({
                    'provider': name,
                    'display_name': info.display_name,
                    'count': today_count,
                    'reason': f'{today_count} records (expected min: {expected_min})'
                })
            else:
                results['ok'].append({'provider': name, 'display_name': info.display_name, 'count': today_count})

        elif behavior == 'variable':
            # Variable providers: alert if <30% of 7-day average
            if week_avg > 10 and today_count < week_avg * 0.3:
                drop_pct = int(100 - (today_count * 100 / week_avg))
                results['warning'].append({
                    'provider': name,
                    'display_name': info.display_name,
                    'count': today_count,
                    'week_avg': int(week_avg),
                    'reason': f'{today_count} records vs {int(week_avg)} 7-day avg ({drop_pct}% drop)'
                })
            else:
                results['ok'].append({'provider': name, 'display_name': info.display_name, 'count': today_count})

        elif behavior == 'marketplace':
            # Marketplace: any records is success (0 handled above)
            results['ok'].append({'provider': name, 'display_name': info.display_name, 'count': today_count})

        elif behavior == 'volatile':
            # Volatile: only alert below explicit minimum
            if expected_min > 0 and today_count < expected_min:
                results['info'].append({
                    'provider': name,
                    'display_name': info.display_name,
                    'count': today_count,
                    'reason': f'{today_count} records (expected min: {expected_min})'
                })
            else:
                results['ok'].append({'provider': name, 'display_name': info.display_name, 'count': today_count})
        else:
            # Unknown behavior - treat as OK if has data
            results['ok'].append({'provider': name, 'display_name': info.display_name, 'count': today_count})

    return results


def generate_html_report(results: Dict, counts: Dict, absurd_prices: List[Dict]) -> str:
    """Generate Outlook-compatible HTML report."""

    # Determine overall status
    if results['critical'] or absurd_prices:
        status_emoji = "&#x1F534;"  # Red circle
        status_text = "CRITICAL"
        status_bg = "#f8d7da"
        status_color = "#721c24"
    elif results['warning']:
        status_emoji = "&#x26A0;&#xFE0F;"  # Warning
        status_text = "WARNING"
        status_bg = "#fff3cd"
        status_color = "#856404"
    else:
        status_emoji = "&#x2705;"  # Green check
        status_text = "HEALTHY"
        status_bg = "#d4edda"
        status_color = "#155724"

    # Count collectors
    enabled_count = len(get_enabled_collectors())
    ok_count = len(results['ok'])

    # Build HTML
    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>GPU Price Tracker Health Check</title>
</head>
<body style="font-family: Arial, sans-serif; margin: 0; padding: 20px; background-color: #f5f5f5;">

<table cellpadding="0" cellspacing="0" border="0" width="100%" style="max-width: 700px; margin: 0 auto;">
<tr>
<td style="background-color: {status_bg}; padding: 20px; border-radius: 8px 8px 0 0;">
    <table cellpadding="0" cellspacing="0" border="0" width="100%">
    <tr>
        <td style="font-size: 24px; font-weight: bold; color: {status_color};">
            {status_emoji} GPU Price Tracker - Daily Health Check
        </td>
    </tr>
    <tr>
        <td style="font-size: 16px; color: {status_color}; padding-top: 8px;">
            {date.today().strftime('%Y-%m-%d')} | Status: <strong>{status_text}</strong>
        </td>
    </tr>
    </table>
</td>
</tr>

<tr>
<td style="background-color: white; padding: 20px;">

<!-- Summary -->
<table cellpadding="10" cellspacing="0" border="0" width="100%" style="margin-bottom: 20px; background-color: #f8f9fa; border-radius: 4px;">
<tr>
    <td style="font-size: 14px; color: #333;">
        <strong>SUMMARY:</strong> {ok_count}/{enabled_count} collectors passed |
        Records today: {counts['total_today']:,} |
        Database: {counts['total_all']:,} records ({counts['db_size_mb']:.0f} MB)
    </td>
</tr>
</table>
"""

    # Critical issues
    if results['critical'] or absurd_prices:
        html += """
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom: 20px;">
<tr>
    <td style="background-color: #f8d7da; padding: 15px; border-radius: 4px; border-left: 4px solid #dc3545;">
        <div style="font-weight: bold; color: #721c24; margin-bottom: 10px;">&#x1F534; CRITICAL ISSUES</div>
"""
        for item in results['critical']:
            html += f"""        <div style="color: #721c24; margin: 5px 0;">
            &bull; <strong>{item['display_name']}</strong>: {item['reason']}
        </div>
"""
        for item in absurd_prices:
            html += f"""        <div style="color: #721c24; margin: 5px 0;">
            &bull; <strong>Absurd Price</strong>: {item['provider']} {item['gpu_type']} = ${item['price_per_gpu']:.4f}/GPU
        </div>
"""
        html += """    </td>
</tr>
</table>
"""

    # Warnings
    if results['warning']:
        html += """
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom: 20px;">
<tr>
    <td style="background-color: #fff3cd; padding: 15px; border-radius: 4px; border-left: 4px solid #ffc107;">
        <div style="font-weight: bold; color: #856404; margin-bottom: 10px;">&#x26A0;&#xFE0F; WARNINGS</div>
"""
        for item in results['warning']:
            html += f"""        <div style="color: #856404; margin: 5px 0;">
            &bull; <strong>{item['display_name']}</strong>: {item['reason']}
        </div>
"""
        html += """    </td>
</tr>
</table>
"""

    # Info (low priority)
    if results['info']:
        html += """
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom: 20px;">
<tr>
    <td style="background-color: #d1ecf1; padding: 15px; border-radius: 4px; border-left: 4px solid #17a2b8;">
        <div style="font-weight: bold; color: #0c5460; margin-bottom: 10px;">&#x2139;&#xFE0F; INFO</div>
"""
        for item in results['info']:
            html += f"""        <div style="color: #0c5460; margin: 5px 0;">
            &bull; <strong>{item['display_name']}</strong>: {item.get('reason', f"{item.get('count', 0)} records")}
        </div>
"""
        html += """    </td>
</tr>
</table>
"""

    # OK providers (compact)
    if results['ok']:
        html += """
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-bottom: 20px;">
<tr>
    <td style="background-color: #d4edda; padding: 15px; border-radius: 4px; border-left: 4px solid #28a745;">
        <div style="font-weight: bold; color: #155724; margin-bottom: 10px;">&#x2705; PASSING ({count})</div>
        <div style="color: #155724; font-size: 13px;">
""".format(count=len(results['ok']))

        # Group into rows of 4
        ok_items = [f"{item['provider']}: {item['count']}" for item in sorted(results['ok'], key=lambda x: -x['count'])]
        html += " | ".join(ok_items)

        html += """
        </div>
    </td>
</tr>
</table>
"""

    # Footer
    html += f"""
<table cellpadding="0" cellspacing="0" border="0" width="100%" style="margin-top: 20px; border-top: 1px solid #dee2e6; padding-top: 15px;">
<tr>
    <td style="font-size: 12px; color: #6c757d;">
        Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S UTC')} |
        System: GPU Price Tracker (Raspberry Pi) |
        Next collection: Tomorrow 6:00 AM
    </td>
</tr>
</table>

</td>
</tr>
</table>

</body>
</html>
"""
    return html


def send_email(html: str, subject: str) -> bool:
    """Send health report via email."""
    if not EMAIL_CONFIG or not EMAIL_CONFIG.get('password'):
        print("Warning: Email not configured, skipping send")
        return False

    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = EMAIL_CONFIG['from']
        msg['To'] = EMAIL_CONFIG['to']

        html_part = MIMEText(html, 'html')
        msg.attach(html_part)

        with smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port']) as server:
            server.starttls()
            server.login(EMAIL_CONFIG['username'], EMAIL_CONFIG['password'])
            server.send_message(msg)

        print(f"Health report sent to {EMAIL_CONFIG['to']}")
        return True

    except Exception as e:
        print(f"Failed to send email: {e}")
        return False


def run_simple_health_check(send_email_flag: bool = True) -> str:
    """Main entry point for simple health check."""
    print("=" * 60)
    print("Running Simple Health Check")
    print("=" * 60)

    # Connect to database
    if not DB_PATH.exists():
        print(f"ERROR: Database not found at {DB_PATH}")
        return None

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    # Gather data
    print("\n[1/4] Gathering collection counts...")
    counts = get_collection_counts(conn)
    print(f"      Today: {counts['total_today']:,} records from {len(counts['today'])} providers")

    print("[2/4] Checking for absurd prices...")
    absurd_prices = check_absurd_prices(conn)
    print(f"      Found: {len(absurd_prices)} absurd prices")

    print("[3/4] Evaluating provider health...")
    results = check_health(counts)
    print(f"      Critical: {len(results['critical'])} | Warning: {len(results['warning'])} | OK: {len(results['ok'])}")

    conn.close()

    print("[4/4] Generating report...")
    html = generate_html_report(results, counts, absurd_prices)

    # Determine status for subject
    if results['critical'] or absurd_prices:
        status = "CRITICAL"
        issues = len(results['critical']) + len(absurd_prices)
        subject = f"[GPU Tracker] {status} - {issues} critical issue(s)"
    elif results['warning']:
        status = "WARNING"
        subject = f"[GPU Tracker] {status} - {len(results['warning'])} warning(s)"
    else:
        status = "HEALTHY"
        subject = f"[GPU Tracker] {status} - {len(results['ok'])}/{len(get_enabled_collectors())} collectors"

    # Send or save
    if send_email_flag:
        send_email(html, subject)

    # Always save locally
    report_path = LOG_DIR / f"health_simple_{date.today().strftime('%Y%m%d')}.html"
    report_path.write_text(html)
    print(f"\nReport saved to: {report_path}")

    print("\n" + "=" * 60)
    print(f"Health Check Complete: {status}")
    print("=" * 60)

    return html


def main():
    parser = argparse.ArgumentParser(description='Simple GPU Pricing Health Check')
    parser.add_argument('--no-email', action='store_true', help='Save report locally only')
    args = parser.parse_args()

    run_simple_health_check(send_email_flag=not args.no_email)


if __name__ == '__main__':
    main()
