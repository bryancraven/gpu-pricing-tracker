"""
Email Sender for Weekly GPU Market Report

Builds HTML email with embedded charts and sends via Gmail SMTP.
Uses CID embedding for Outlook-compatible chart display.
"""

import logging
import smtplib
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from email.utils import formatdate
from typing import Dict, List, Optional
import os
import sys

# Add parent paths
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

GMAIL_ADDRESS = os.environ.get("GMAIL_ADDRESS", "")
APP_PW = os.environ.get("GMAIL_APP_PASSWORD", "")

from weekly_market_report.report_config import REPORT_CONFIG

logger = logging.getLogger(__name__)


def build_summary_html(stats: Dict) -> str:
    """Build the summary statistics box HTML."""
    h100_price = stats.get('median_h100_price')
    h200_price = stats.get('median_h200_price')
    b200_price = stats.get('median_b200_price')
    mi300x_price = stats.get('median_mi300x_price')
    wow_change = stats.get('week_over_week_change', 0)

    # Format WoW change with color
    if wow_change is not None:
        wow_color = "#28a745" if wow_change < 0 else "#dc3545" if wow_change > 0 else "#666"
        wow_sign = "+" if wow_change > 0 else ""
        wow_text = f'<span style="color: {wow_color}; font-weight: bold;">{wow_sign}{wow_change:.1f}%</span>'
    else:
        wow_text = '<span style="color: #666;">N/A</span>'

    return f"""
    <div style="background-color: #f8f9fa; border-left: 4px solid #007bff; padding: 15px; margin: 15px 0;">
        <h3 style="margin: 0 0 10px 0; color: #333;">Weekly Summary</h3>
        <table style="border-collapse: collapse; font-size: 13px;">
            <tr>
                <td style="padding: 5px 15px 5px 0;"><strong>Providers Tracked:</strong></td>
                <td style="padding: 5px 0;">{stats.get('total_providers', 'N/A')}</td>
            </tr>
            <tr>
                <td style="padding: 5px 15px 5px 0;"><strong>Price Points This Week:</strong></td>
                <td style="padding: 5px 0;">{stats.get('total_records_week', 0):,}</td>
            </tr>
            <tr>
                <td style="padding: 5px 15px 5px 0;"><strong>GPU Types Monitored:</strong></td>
                <td style="padding: 5px 0;">{stats.get('total_gpu_types', 'N/A')}</td>
            </tr>
            <tr>
                <td style="padding: 5px 15px 5px 0;"><strong>Week-over-Week Change:</strong></td>
                <td style="padding: 5px 0;">{wow_text}</td>
            </tr>
        </table>
        <hr style="margin: 15px 0; border: none; border-top: 1px solid #ddd;">
        <table style="border-collapse: collapse; font-size: 13px;">
            <tr>
                <td style="padding: 5px 15px 5px 0;"><strong>Median H100:</strong></td>
                <td style="padding: 5px 0;">${h100_price:.2f}/GPU/hr</td>
                <td style="padding: 5px 15px 5px 20px;"><strong>Median H200:</strong></td>
                <td style="padding: 5px 0;">${h200_price:.2f}/GPU/hr</td>
            </tr>
            <tr>
                <td style="padding: 5px 15px 5px 0;"><strong>Median B200:</strong></td>
                <td style="padding: 5px 0;">{f"${b200_price:.2f}/GPU/hr" if b200_price else "N/A"}</td>
                <td style="padding: 5px 15px 5px 20px;"><strong>Median MI300X:</strong></td>
                <td style="padding: 5px 0;">{f"${mi300x_price:.2f}/GPU/hr" if mi300x_price else "N/A"}</td>
            </tr>
        </table>
    </div>
    """


def build_price_table_html(price_table_df) -> str:
    """Build HTML table showing GPU prices by pricing model."""
    if price_table_df is None or price_table_df.empty:
        return "<p><em>No pricing data available.</em></p>"

    html = """
    <h3 style="color: #333; margin-top: 25px;">Price Summary by GPU Type</h3>
    <table style="border-collapse: collapse; width: 100%; margin: 15px 0; font-size: 13px;">
        <tr style="background-color: #007bff; color: white;">
            <th style="border: 1px solid #ddd; padding: 10px; text-align: left;">GPU Type</th>
            <th style="border: 1px solid #ddd; padding: 10px; text-align: right;">On-Demand</th>
            <th style="border: 1px solid #ddd; padding: 10px; text-align: right;">Spot</th>
            <th style="border: 1px solid #ddd; padding: 10px; text-align: right;">Reserved</th>
        </tr>
    """

    for gpu_type in price_table_df.index:
        row = price_table_df.loc[gpu_type]
        on_demand = f"${row.get('on_demand', 0):.2f}" if row.get('on_demand') else "-"
        spot = f"${row.get('spot', 0):.2f}" if row.get('spot') else "-"
        reserved = f"${row.get('reserved', 0):.2f}" if row.get('reserved') else "-"

        html += f"""
        <tr>
            <td style="border: 1px solid #ddd; padding: 8px;"><strong>{gpu_type}</strong></td>
            <td style="border: 1px solid #ddd; padding: 8px; text-align: right;">{on_demand}</td>
            <td style="border: 1px solid #ddd; padding: 8px; text-align: right; color: #28a745;">{spot}</td>
            <td style="border: 1px solid #ddd; padding: 8px; text-align: right; color: #6c757d;">{reserved}</td>
        </tr>
        """

    html += "</table>"
    return html


def build_notable_changes_html(changes: List[Dict], wow_changes) -> str:
    """Build HTML section for notable price changes."""
    html = """
    <h3 style="color: #333; margin-top: 25px;">Notable Changes This Week</h3>
    """

    # GPU-level WoW changes
    if wow_changes is not None and not wow_changes.empty:
        html += """
        <h4 style="color: #666; margin-top: 15px;">GPU Type Price Changes</h4>
        <table style="border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 13px;">
            <tr style="background-color: #f8f9fa;">
                <th style="border: 1px solid #ddd; padding: 8px; text-align: left;">GPU Type</th>
                <th style="border: 1px solid #ddd; padding: 8px; text-align: right;">Prior Week</th>
                <th style="border: 1px solid #ddd; padding: 8px; text-align: right;">Current</th>
                <th style="border: 1px solid #ddd; padding: 8px; text-align: right;">Change</th>
            </tr>
        """

        for _, row in wow_changes.iterrows():
            pct = row['pct_change']
            color = "#28a745" if pct < 0 else "#dc3545"
            sign = "+" if pct > 0 else ""

            html += f"""
            <tr>
                <td style="border: 1px solid #ddd; padding: 8px;"><strong>{row['gpu_type']}</strong></td>
                <td style="border: 1px solid #ddd; padding: 8px; text-align: right;">${row['prior_price']:.2f}</td>
                <td style="border: 1px solid #ddd; padding: 8px; text-align: right;">${row['current_price']:.2f}</td>
                <td style="border: 1px solid #ddd; padding: 8px; text-align: right; color: {color}; font-weight: bold;">{sign}{pct:.1f}%</td>
            </tr>
            """

        html += "</table>"

    # Provider-level notable changes
    if changes:
        html += """
        <h4 style="color: #666; margin-top: 15px;">Provider-Level Changes (≥5%)</h4>
        <table style="border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 12px;">
            <tr style="background-color: #f8f9fa;">
                <th style="border: 1px solid #ddd; padding: 6px; text-align: left;">Provider</th>
                <th style="border: 1px solid #ddd; padding: 6px; text-align: left;">Instance</th>
                <th style="border: 1px solid #ddd; padding: 6px; text-align: left;">GPU</th>
                <th style="border: 1px solid #ddd; padding: 6px; text-align: right;">Old</th>
                <th style="border: 1px solid #ddd; padding: 6px; text-align: right;">New</th>
                <th style="border: 1px solid #ddd; padding: 6px; text-align: right;">Change</th>
            </tr>
        """

        for item in changes[:15]:  # Limit to top 15
            pct = item['pct_change']
            color = "#28a745" if pct < 0 else "#dc3545"
            sign = "+" if pct > 0 else ""

            html += f"""
            <tr>
                <td style="border: 1px solid #ddd; padding: 6px;">{item['provider']}</td>
                <td style="border: 1px solid #ddd; padding: 6px; font-size: 11px;">{item['instance_type'][:30]}</td>
                <td style="border: 1px solid #ddd; padding: 6px;">{item['gpu_type']}</td>
                <td style="border: 1px solid #ddd; padding: 6px; text-align: right;">${item['old_price']:.2f}</td>
                <td style="border: 1px solid #ddd; padding: 6px; text-align: right;">${item['new_price']:.2f}</td>
                <td style="border: 1px solid #ddd; padding: 6px; text-align: right; color: {color}; font-weight: bold;">{sign}{pct:.1f}%</td>
            </tr>
            """

        html += "</table>"

    if not changes and (wow_changes is None or wow_changes.empty):
        html += "<p><em>No significant price changes detected this week.</em></p>"

    return html


def build_charts_html(charts: List[Dict]) -> str:
    """Build HTML section with embedded charts using CID references."""
    if not charts:
        return ""

    html = """
    <div style="background-color: #0D0D0D; padding: 20px; margin: 20px 0; border-radius: 8px;">
    """

    for chart in charts:
        cid = chart.get('cid', '')
        filename = chart.get('filename', 'chart.png')
        html += f"""
        <div style="text-align: center; margin-bottom: 15px;">
            <img src="cid:{cid}" alt="{filename}" style="width: 100%; max-width: 960px; height: auto; border-radius: 4px;" />
        </div>
        """

    html += "</div>"
    return html


def build_full_email_html(
    stats: Dict,
    price_table_df,
    wow_changes,
    provider_changes: List[Dict],
    charts: List[Dict],
) -> str:
    """Build the complete email HTML body."""
    report_date = datetime.now().strftime("%Y-%m-%d")

    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif;
                margin: 25px;
                color: #333;
                font-size: 14px;
                line-height: 1.5;
            }}
            h2 {{
                color: #007bff;
                margin-bottom: 5px;
            }}
            .subtitle {{
                color: #666;
                font-size: 13px;
                margin-bottom: 20px;
            }}
        </style>
    </head>
    <body>
        <h2>Weekly GPU Market Intelligence Report</h2>
        <p class="subtitle">Report Date: {report_date} | Data Source: price_tracker (36 providers)</p>

        {build_summary_html(stats)}

        {build_charts_html(charts)}

        {build_price_table_html(price_table_df)}

        {build_notable_changes_html(provider_changes, wow_changes)}

        <hr style="margin: 30px 0; border: none; border-top: 1px solid #ddd;">
        <p style="color: #999; font-size: 11px;">
            This is an automated report from the GPU Price Tracker system.<br>
            Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}<br>
            Schedule: Weekly on Mondays at 9:00 AM
        </p>
    </body>
    </html>
    """

    return html


def send_report_email(
    stats: Dict,
    price_table_df,
    wow_changes,
    provider_changes: List[Dict],
    charts: List[Dict],
    recipient: Optional[str] = None,
) -> bool:
    """
    Send the weekly market report email with embedded charts.

    Args:
        stats: Summary statistics dict
        price_table_df: DataFrame with GPU prices by model
        wow_changes: DataFrame with week-over-week changes
        provider_changes: List of notable provider changes
        charts: List of chart dicts with path, cid, filename
        recipient: Email recipient (defaults to config)

    Returns:
        True if email sent successfully, False otherwise
    """
    if recipient is None:
        recipient = REPORT_CONFIG['recipient']

    report_date = datetime.now().strftime("%Y-%m-%d")
    subject = f"{REPORT_CONFIG['subject_prefix']} - {report_date}"

    # Create message container with 'related' for inline images
    msg = MIMEMultipart('related')
    msg['Subject'] = subject
    msg['From'] = GMAIL_ADDRESS
    msg['To'] = recipient
    msg['Date'] = formatdate(localtime=True)

    # Build HTML content
    html_body = build_full_email_html(stats, price_table_df, wow_changes, provider_changes, charts)

    # Create alternative container for HTML
    msg_alternative = MIMEMultipart('alternative')
    msg.attach(msg_alternative)

    # Attach HTML body
    html_part = MIMEText(html_body, 'html', 'utf-8')
    msg_alternative.attach(html_part)

    # Attach inline images (charts)
    for chart in charts:
        try:
            with open(chart['path'], 'rb') as img_file:
                img_part = MIMEImage(img_file.read())
            img_part.add_header('Content-ID', f"<{chart['cid']}>")
            img_part.add_header('Content-Disposition', 'inline', filename=chart['filename'])
            msg.attach(img_part)
            logger.info(f"Attached chart: {chart['filename']} (cid:{chart['cid']})")
        except Exception as e:
            logger.error(f"Failed to attach chart {chart.get('filename')}: {e}")

    # Send email
    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(GMAIL_ADDRESS, APP_PW)
        server.send_message(msg)
        server.quit()
        logger.info(f"Weekly market report sent to {recipient}")
        return True
    except Exception as e:
        logger.error(f"Failed to send weekly market report: {e}")
        return False
