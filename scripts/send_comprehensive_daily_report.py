#!/usr/bin/env python3
"""
Comprehensive Daily GPU Intelligence Report
Combines:
1. Price change analysis (top section)
2. Cloud intelligence report (market overview)
3. CSV attachments (time series data, source data)

Sends daily at 8am to configured recipients
"""
import os
import sys
import sqlite3
import logging
from datetime import datetime, timedelta
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.image import MIMEImage
from email import encoders
import subprocess
import tempfile
import base64
import shutil

# Add parent directories to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
price_tracker_root = os.environ.get('PRICE_TRACKER_ROOT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(price_tracker_root)

# Import centralized configuration
try:
    from config.pricing_config import get_database_path, get_config, get_path_str, get_email_recipients
    CONFIG = get_config()
    config_available = True
except ImportError:
    config_available = False
    CONFIG = {}

from core.processors.daily_summary_v3 import OutlookCompatibleSummaryGenerator
from dotenv import load_dotenv
load_dotenv()
EMAIL_USER = os.environ.get("GMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class ComprehensiveDailyReport:
    def __init__(self):
        # Use centralized database path
        if config_available:
            self.db_path = get_database_path()
            self.recipient = get_email_recipients('daily_report')[0] if isinstance(get_email_recipients('daily_report'), list) else get_email_recipients('daily_report')
        else:
            self.db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
            self.recipient = os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''  # Fallback email
        
    def create_html_sparkline(self, prices):
        """Create an HTML-based sparkline compatible with Outlook - starts from zero"""
        if len(prices) < 2:
            return '<span style="color: #999;">—</span>'
        
        # Extract just the values
        values = [p[1] for p in prices]
        
        # Find max value (min is always 0 for proper scaling)
        max_val = max(values)
        max_height = 20  # Maximum bar height in pixels
        
        if max_val == 0:
            # All zeros
            bars = ''
            for _ in values:
                bars += '<span style="display: inline-block; width: 8px; height: 1px; background-color: #999; margin-right: 1px; vertical-align: bottom;"></span>'
            return f'<span style="display: inline-block; line-height: {max_height}px;">{bars}</span>'
        
        # Determine overall trend color (green for increases, red for decreases)
        trend_color = "#5cb85c" if values[-1] > values[0] else "#d9534f"
        
        # Create bars
        bars = ''
        for i, val in enumerate(values):
            # Scale from 0 to max_height (starting from zero!)
            height = max(1, int((val / max_val) * max_height))
            
            # Use gradient for better visibility
            if i == len(values) - 1:
                # Last bar is darker
                color = trend_color
            else:
                # Previous bars are lighter
                color = "#99cc99" if values[-1] > values[0] else "#ff9999"
            
            bars += f'<span style="display: inline-block; width: 8px; height: {height}px; background-color: {color}; margin-right: 1px; vertical-align: bottom;"></span>'
        
        return f'<span style="display: inline-block; line-height: {max_height}px; white-space: nowrap;">{bars}</span>'

    def get_price_changes(self, days=7):
        """Get GPU instances with price changes in the last N days"""
        conn = sqlite3.connect(self.db_path)
        
        # Get date range
        end_date = datetime.now().date()
        start_date = end_date - timedelta(days=days)
        
        query = """
        WITH daily_prices AS (
            SELECT 
                provider,
                instance_type,
                gpu_type,
                gpu_count,
                region,
                -- Normalize reserved pricing models for comparison
                CASE 
                    WHEN pricing_model LIKE 'reserved_1yr%' THEN 'reserved_1yr'
                    WHEN pricing_model LIKE 'reserved_3yr%' THEN 'reserved_3yr'
                    ELSE pricing_model
                END as pricing_model,
                price_type,
                DATE(snapshot_date) as date,
                CASE 
                    WHEN price_type = 'per_gpu' THEN AVG(price)
                    WHEN price_type = 'total_instance' AND gpu_count > 0 THEN AVG(price / gpu_count)
                    ELSE AVG(price)
                END as avg_price_per_gpu
            FROM pricing_history
            WHERE snapshot_date >= ? 
            AND snapshot_date <= ?
            AND gpu_type IS NOT NULL
            GROUP BY provider, instance_type, gpu_type, gpu_count, region, 
                     CASE 
                         WHEN pricing_model LIKE 'reserved_1yr%' THEN 'reserved_1yr'
                         WHEN pricing_model LIKE 'reserved_3yr%' THEN 'reserved_3yr'
                         ELSE pricing_model
                     END, price_type, DATE(snapshot_date)
        ),
        price_changes AS (
            SELECT 
                provider,
                instance_type,
                gpu_type,
                gpu_count,
                region,
                pricing_model,
                MIN(avg_price_per_gpu) as min_price,
                MAX(avg_price_per_gpu) as max_price,
                COUNT(DISTINCT date) as days_seen,
                GROUP_CONCAT(DISTINCT date || ':' || ROUND(avg_price_per_gpu, 2)) as price_history
            FROM daily_prices
            GROUP BY provider, instance_type, gpu_type, gpu_count, region, pricing_model
            HAVING MIN(avg_price_per_gpu) != MAX(avg_price_per_gpu)
            AND COUNT(DISTINCT date) > 1
        )
        SELECT * FROM price_changes
        ORDER BY (max_price - min_price) / min_price DESC
        """
        
        cursor = conn.cursor()
        cursor.execute(query, (start_date.isoformat(), end_date.isoformat()))
        
        columns = [desc[0] for desc in cursor.description]
        rows = cursor.fetchall()
        conn.close()
        
        return rows, columns

    def analyze_price_changes(self, rows, columns):
        """Analyze price changes and categorize them"""
        increases = []
        decreases = []
        filtered_changes = []  # Track filtered extreme changes
        
        # Create column index map
        col_idx = {col: idx for idx, col in enumerate(columns)}
        
        for row in rows:
            min_price = row[col_idx['min_price']]
            max_price = row[col_idx['max_price']]
            
            # Parse price history to find direction
            prices = []
            price_history = row[col_idx['price_history']]
            for entry in price_history.split(','):
                date_price = entry.split(':')
                if len(date_price) == 2:
                    prices.append((date_price[0], float(date_price[1])))
            
            prices.sort(key=lambda x: x[0])  # Sort by date
            
            if len(prices) >= 2:
                first_price = prices[0][1]
                last_price = prices[-1][1]
                
                # Calculate percentage change
                change_pct = ((last_price - first_price) / first_price) * 100 if first_price > 0 else 0
                
                # Filter out unrealistic price changes (likely data corrections)
                # Skip changes > 200% or < -66% as these are typically data fixes
                pricing_model = row[col_idx['pricing_model']]
                
                # Don't filter AWS reserved pricing - we want to see these changes
                # They represent real contract pricing variations across regions and payment options
                if abs(change_pct) > 200:
                    filtered_record = {
                        'provider': row[col_idx['provider']],
                        'instance': row[col_idx['instance_type']],
                        'gpu_type': row[col_idx['gpu_type']],
                        'region': row[col_idx['region']],
                        'change_pct': change_pct,
                        'old_price': first_price,
                        'new_price': last_price
                    }
                    filtered_changes.append(filtered_record)
                    logger.warning(f"Filtered extreme price change: {row[col_idx['provider']]} {row[col_idx['instance_type']]} "
                                 f"in {row[col_idx['region']]}: {change_pct:.1f}% "
                                 f"(${first_price:.3f} -> ${last_price:.3f} per GPU)")
                    continue
                
                # Create sparklines
                sparkline_html = self.create_html_sparkline(prices[-7:])  # Last 7 days
                
                # Get price values for hover tooltip
                price_values = [f"${p[1]:.3f}" for p in prices[-5:]]
                
                # Include pricing model in instance name for non-on_demand to avoid confusion
                pricing_model = row[col_idx['pricing_model']]
                instance_display = row[col_idx['instance_type']]
                if pricing_model not in ['on_demand', 'on-demand']:
                    # Append pricing model to instance name for clarity
                    instance_display = f"{instance_display} ({pricing_model})"
                
                record = {
                    'provider': row[col_idx['provider']],
                    'instance': instance_display,
                    'instance_base': row[col_idx['instance_type']],  # Keep original for consolidation
                    'gpu_type': row[col_idx['gpu_type']],
                    'gpu_count': row[col_idx['gpu_count']],
                    'region': row[col_idx['region']],
                    'model': pricing_model,
                    'old_price': first_price,
                    'new_price': last_price,
                    'change_pct': change_pct,
                    'change_amt': last_price - first_price,
                    'price_range': f"${min_price:.2f} - ${max_price:.2f}",
                    'days_seen': row[col_idx['days_seen']],
                    'sparkline_html': sparkline_html,
                    'price_values': ', '.join(price_values)
                }
                
                if last_price > first_price:
                    increases.append(record)
                elif last_price < first_price:
                    decreases.append(record)
        
        # Consolidate changes across regions
        increases = self.consolidate_regional_changes(increases)
        decreases = self.consolidate_regional_changes(decreases)
        
        # Sort by absolute change percentage
        increases.sort(key=lambda x: abs(x['change_pct']), reverse=True)
        decreases.sort(key=lambda x: abs(x['change_pct']), reverse=True)
        
        # Store filtered changes for reporting
        self.filtered_extreme_changes = filtered_changes
        
        return increases, decreases
    
    def consolidate_regional_changes(self, changes):
        """Consolidate price changes that affect multiple regions"""
        if not changes:
            return changes
        
        # Group by provider + instance + gpu_type + model + similar price change
        consolidated = {}
        
        for item in changes:
            # Create a key for grouping (without region)
            # Round percentage to nearest 0.5% for grouping similar changes
            change_bucket = round(item['change_pct'] * 2) / 2  # Round to nearest 0.5%
            key = (
                item['provider'],
                item.get('instance_base', item['instance']),
                item['gpu_type'],
                item['gpu_count'],
                item['model'],
                change_bucket
            )
            
            if key not in consolidated:
                # First occurrence - initialize with this item
                consolidated[key] = item.copy()
                consolidated[key]['regions'] = [item['region']]
                consolidated[key]['all_regions'] = [item['region']]
                # Track all prices for proper averaging
                consolidated[key]['_old_prices'] = [item['old_price']]
                consolidated[key]['_new_prices'] = [item['new_price']]
                consolidated[key]['_change_pcts'] = [item['change_pct']]
            else:
                # Add region to existing entry
                consolidated[key]['all_regions'].append(item['region'])
                consolidated[key]['_old_prices'].append(item['old_price'])
                consolidated[key]['_new_prices'].append(item['new_price'])
                consolidated[key]['_change_pcts'].append(item['change_pct'])

                # Use AVERAGE change percentage (not min old / max new which mixes regions)
                avg_change_pct = sum(consolidated[key]['_change_pcts']) / len(consolidated[key]['_change_pcts'])
                consolidated[key]['change_pct'] = avg_change_pct

                # Use representative prices (first region's prices, since % change is what matters)
                # Keep old_price and new_price from first region for display consistency
                consolidated[key]['change_amt'] = consolidated[key]['new_price'] - consolidated[key]['old_price']
        
        # Convert back to list and update region display
        result = []
        for item in consolidated.values():
            regions_count = len(item['all_regions'])
            if regions_count > 3:
                # Show first region and count of others
                item['region'] = f"{item['regions'][0]} (+{regions_count - 1} regions)"
            elif regions_count > 1:
                # List all regions if 3 or fewer
                item['region'] = ', '.join(item['all_regions'][:3])
            # Keep the original region if only one
            result.append(item)
        
        return result

    def create_price_changes_html(self, increases, decreases):
        """Create HTML content for price changes section"""
        # Separate by pricing model
        def categorize_by_model(items):
            on_demand = []
            spot = []
            contract = []
            
            for item in items:
                model = item['model'].lower()
                if 'spot' in model:
                    spot.append(item)
                elif any(term in model for term in ['reserved', 'contract', 'cud', 'sud', 'commitment', '6_month', '2_year', '_month', '_year']):
                    contract.append(item)
                else:
                    on_demand.append(item)
            
            return on_demand, spot, contract
        
        inc_on_demand, inc_spot, inc_contract = categorize_by_model(increases)
        dec_on_demand, dec_spot, dec_contract = categorize_by_model(decreases)
        
        html = f"""
        <div style="font-family: Arial, sans-serif; font-size: 11pt;">
            <h1 style="color: #333; border-bottom: 2px solid #007bff; padding-bottom: 10px; font-size: 16pt;">
                GPU Pricing Changes - Last 7 Days
            </h1>
            <p>Analysis Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            
            <div style="background-color: #f8f9fa; padding: 15px; border-radius: 5px; margin: 20px 0;">
                <h3 style="font-size: 12pt;">Summary by Pricing Model</h3>
                <table style="border-collapse: collapse; font-size: 11pt;">
                    <tr>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Pricing Model</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Price Increases</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Price Decreases</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Total Changes</th>
                    </tr>
                    <tr>
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>On-Demand</strong></td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(inc_on_demand)}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(dec_on_demand)}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(inc_on_demand) + len(dec_on_demand)}</td>
                    </tr>
                    <tr>
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>Contract/Reserved</strong></td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(inc_contract)}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(dec_contract)}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(inc_contract) + len(dec_contract)}</td>
                    </tr>
                    <tr>
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>Spot</strong></td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(inc_spot)}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(dec_spot)}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{len(inc_spot) + len(dec_spot)}</td>
                    </tr>
                    <tr style="border-top: 2px solid #333;">
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>Total</strong></td>
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>{len(increases)}</strong></td>
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>{len(decreases)}</strong></td>
                        <td style="border: 1px solid #ddd; padding: 8px;"><strong>{len(increases) + len(decreases)}</strong></td>
                    </tr>
                </table>
            </div>
        """
        
        # Helper function to create detailed table grouped by CSP
        def create_section_html(items, pricing_model, change_type):
            if not items:
                return ""
            
            # Define T1 CSPs
            t1_csps = ['aws', 'azure', 'gcp', 'oci']
            
            # Group items by provider
            provider_groups = {}
            for item in items:
                provider = item['provider'].lower()
                if provider not in provider_groups:
                    provider_groups[provider] = []
                provider_groups[provider].append(item)
            
            # Sort providers: T1 first (in order), then others alphabetically
            sorted_providers = []
            for t1 in t1_csps:
                if t1 in provider_groups:
                    sorted_providers.append(t1)
            for provider in sorted(provider_groups.keys()):
                if provider not in t1_csps:
                    sorted_providers.append(provider)
            
            # Color classes: green for increase, red for decrease
            color_class = 'color: #5cb85c;' if change_type == 'increase' else 'color: #d9534f;'
            sign = '+' if change_type == 'increase' else ''
            section_title = 'Increases' if change_type == 'increase' else 'Decreases'
            
            section_html = f"""
            <div style="margin-bottom: 40px;">
                <h2 style="color: #555; font-size: 14pt; margin-top: 30px;">
                    {'💰' if pricing_model == 'On-Demand' else '📋' if pricing_model == 'Contract' else '⚡'} {pricing_model} {section_title}
                </h2>
            """
            
            for provider in sorted_providers:
                provider_items = provider_groups[provider]
                # Sort by instance type first, then by region alphabetically
                provider_items.sort(key=lambda x: (x['instance'], x['region']))
                
                section_html += f"""
                <h3 style="color: #666; font-size: 12pt; margin-top: 20px; background-color: #f8f9fa; padding: 10px;">
                    {provider.upper()} {pricing_model} {section_title} ({len(provider_items)} changes)
                </h3>
                <table style="border-collapse: collapse; width: 100%; margin-top: 15px; font-size: 11pt;">
                    <tr>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Instance</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">GPU Type</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">GPU Count</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Region</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Old Price</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">New Price</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Change ($)</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Change (%)</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">Days</th>
                        <th style="border: 1px solid #ddd; padding: 8px; background-color: #f2f2f2;">7-Day Trend</th>
                    </tr>
                """
                
                for item in provider_items:
                    section_html += f"""
                    <tr>
                        <td style="border: 1px solid #ddd; padding: 8px;">{item['instance']}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{item['gpu_type']}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{item['gpu_count']}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{item['region']}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">${item['old_price']:.3f}</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">${item['new_price']:.3f}</td>
                        <td style="border: 1px solid #ddd; padding: 8px; {color_class} font-weight: bold;">{sign}${abs(item['change_amt']):.3f}</td>
                        <td style="border: 1px solid #ddd; padding: 8px; {color_class} font-weight: bold;">{sign}{item['change_pct']:.1f}%</td>
                        <td style="border: 1px solid #ddd; padding: 8px;">{item['days_seen']}</td>
                        <td style="border: 1px solid #ddd; padding: 8px; font-family: monospace; font-size: 10pt;" title="Last 5 prices: {item['price_values']}">{item['sparkline_html']}</td>
                    </tr>
                    """
                
                section_html += "</table>"
            
            section_html += "</div>"
            return section_html
        
        # Add sections
        html += create_section_html(inc_on_demand, 'On-Demand', 'increase')
        html += create_section_html(dec_on_demand, 'On-Demand', 'decrease')
        html += create_section_html(inc_contract, 'Contract/Reserved', 'increase')
        html += create_section_html(dec_contract, 'Contract/Reserved', 'decrease')
        html += create_section_html(inc_spot, 'Spot', 'increase')
        html += create_section_html(dec_spot, 'Spot', 'decrease')
        
        # Add filtered changes section if any were filtered
        if hasattr(self, 'filtered_extreme_changes') and self.filtered_extreme_changes:
            html += f"""
            <hr>
            <div style="background-color: #fff3cd; padding: 15px; border-radius: 5px; margin: 20px 0; border: 1px solid #ffc107;">
                <h3 style="color: #856404; font-size: 12pt;">⚠️ Filtered Extreme Price Changes (Likely Data Corrections)</h3>
                <p style="color: #856404; font-size: 10pt;">
                    The following {len(self.filtered_extreme_changes)} price changes exceeded 200% and were excluded from the main report 
                    as they likely represent data corrections rather than actual market changes:
                </p>
                <table style="border-collapse: collapse; width: 100%; font-size: 10pt;">
                    <tr>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">Provider</th>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">Instance</th>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">GPU Type</th>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">Region</th>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">Old Price</th>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">New Price</th>
                        <th style="border: 1px solid #ddd; padding: 5px; background-color: #f9f9f9;">Change %</th>
                    </tr>
            """
            
            for filtered in self.filtered_extreme_changes:
                html += f"""
                    <tr>
                        <td style="border: 1px solid #ddd; padding: 5px;">{filtered['provider']}</td>
                        <td style="border: 1px solid #ddd; padding: 5px;">{filtered['instance']}</td>
                        <td style="border: 1px solid #ddd; padding: 5px;">{filtered['gpu_type']}</td>
                        <td style="border: 1px solid #ddd; padding: 5px;">{filtered['region']}</td>
                        <td style="border: 1px solid #ddd; padding: 5px;">${filtered['old_price']:.3f}</td>
                        <td style="border: 1px solid #ddd; padding: 5px;">${filtered['new_price']:.3f}</td>
                        <td style="border: 1px solid #ddd; padding: 5px; color: #856404; font-weight: bold;">{filtered['change_pct']:.1f}%</td>
                    </tr>
                """
            
            html += """
                </table>
                <p style="color: #856404; font-size: 9pt; margin-top: 10px;">
                    These changes have been logged and are typically caused by:
                    • Collector fixes transitioning from per-GPU to total instance pricing
                    • Data format corrections in provider APIs
                    • One-time pricing model adjustments
                </p>
            </div>
            """
        
        html += """
            <hr>
            <p style="color: #666; font-size: 10pt;">
                <strong>Notes:</strong><br>
                • This report shows per-GPU/hour pricing changes<br>
                • Only instances with price variations are included<br>
                • Contract pricing includes reserved instances, CUDs, SUDs, and commitment-based pricing<br>
                • Bar charts start from zero to accurately represent price proportions<br>
                • Green bars indicate price increases, red bars indicate price decreases<br>
                • Extreme changes (>200%) are filtered as likely data corrections<br>
            </p>
        </div>
        """
        
        return html

    def generate_time_series_csv(self):
        """Generate time series CSV data"""
        logger.info("Generating time series CSV...")
        
        # Use the existing time series script
        result = subprocess.run([
            'python3', os.path.join(os.path.dirname(os.path.dirname(__file__)), 'gpu_pricing_time_series_pivot.py'),
            '--days', '7',
            '--no-email'
        ], capture_output=True, text=True)
        
        if result.returncode != 0:
            logger.error(f"Failed to generate time series: {result.stderr}")
            return None
        
        # Find the generated CSV file
        import glob
        csv_files = glob.glob('/tmp/gpu_pricing_pivot_*.csv')
        if csv_files:
            # Sort by modification time and get the newest
            csv_files.sort(key=os.path.getmtime, reverse=True)
            return csv_files[0]
        
        return None

    def get_source_data_csv(self):
        """Export source data for the cloud intelligence report"""
        logger.info("Exporting source data CSV...")
        
        conn = sqlite3.connect(self.db_path)
        query = """
        SELECT 
            provider,
            instance_type,
            gpu_type,
            gpu_count,
            region,
            pricing_model,
            price,
            price_type,
            CASE 
                WHEN price_type = 'per_gpu' THEN price
                WHEN price_type = 'total_instance' AND gpu_count > 0 THEN price / gpu_count 
                ELSE price 
            END as price_per_gpu,
            snapshot_date,
            created_at
        FROM pricing_history
        WHERE DATE(snapshot_date) = DATE('now')
        AND gpu_type IS NOT NULL
        ORDER BY provider, gpu_type, pricing_model, region
        """
        
        cursor = conn.cursor()
        cursor.execute(query)
        rows = cursor.fetchall()
        columns = [desc[0] for desc in cursor.description]
        conn.close()
        
        # Save to temporary file
        import csv
        temp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False)
        writer = csv.writer(temp_file)
        writer.writerow(columns)
        writer.writerows(rows)
        temp_file.close()
        
        return temp_file.name
    
    def export_price_changes_csv(self, increases, decreases):
        """Export price changes data to CSV"""
        logger.info("Exporting price changes data to CSV...")

        try:
            import csv
            temp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False)
            writer = csv.writer(temp_file)

            # Write header - added Bundle Type column
            writer.writerow(['Change Type', 'Provider', 'Instance', 'GPU Type', 'GPU Count', 'Bundle Type', 'Region',
                           'Pricing Model', 'Old Price', 'New Price', 'Change %', '7-Day Trend'])

            # Write increases
            for item in increases:
                gpu_count = item['gpu_count']
                bundle_type = 'bundle' if gpu_count > 1 else 'single'
                writer.writerow([
                    'Increase',
                    item['provider'],
                    item['instance'],
                    item['gpu_type'],
                    gpu_count,
                    bundle_type,
                    item['region'],
                    item.get('model', 'on_demand'),  # Use 'model' field
                    f"${item['old_price']:.3f}",
                    f"${item['new_price']:.3f}",
                    f"{item['change_pct']:.1f}%",
                    item.get('price_values', 'See report')  # Include actual price history
                ])

            # Write decreases
            for item in decreases:
                gpu_count = item['gpu_count']
                bundle_type = 'bundle' if gpu_count > 1 else 'single'
                writer.writerow([
                    'Decrease',
                    item['provider'],
                    item['instance'],
                    item['gpu_type'],
                    gpu_count,
                    bundle_type,
                    item['region'],
                    item.get('model', 'on_demand'),  # Use 'model' field
                    f"${item['old_price']:.3f}",
                    f"${item['new_price']:.3f}",
                    f"{item['change_pct']:.1f}%",
                    item.get('price_values', 'See report')  # Include actual price history
                ])
            
            temp_file.close()
            logger.info(f"Exported {len(increases) + len(decreases)} price changes to CSV")
            return temp_file.name
            
        except Exception as e:
            logger.error(f"Failed to export price changes: {e}")
            return None
    
    def generate_exec_summary_screenshots(self):
        """Generate screenshots of executive summary HTML files"""
        logger.info("Generating executive summary screenshots...")
        
        try:
            # First generate the HTML files
            sys.path.append(os.path.dirname(__file__))
            from generate_exec_summary_final import EnhancedExecutiveSummaryGenerator
            
            generator = EnhancedExecutiveSummaryGenerator()
            # Generate all three HTML files
            matrix_html, matrix_data = generator.generate_matrix_slide()
            trend_html = generator.generate_trend_analysis()
            insights_html = generator.generate_executive_insights()
            
            # Save HTML files
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_1.html'), 'w') as f:
                f.write(matrix_html)
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_2.html'), 'w') as f:
                f.write(trend_html)
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_3.html'), 'w') as f:
                f.write(insights_html)
            
            # Export data CSV
            generator.export_data()
            
            # Check if HTML files were created
            html_files = [
                os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_1.html'),
                os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_2.html'), 
                os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_3.html')
            ]
            
            screenshots = []
            
            # Use playwright to capture screenshots
            from playwright.sync_api import sync_playwright
            
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                
                for i, html_file in enumerate(html_files, 1):
                    if os.path.exists(html_file):
                        # Create a page with HD monitor viewport (1920x1080)
                        page = browser.new_page(viewport={'width': 1920, 'height': 1080})
                        
                        # Load the HTML file
                        page.goto(f'file://{html_file}')
                        
                        # Wait for content to render
                        page.wait_for_timeout(1000)
                        
                        # Take screenshot
                        screenshot_path = f'/tmp/exec_slide_{i}.png'
                        page.screenshot(path=screenshot_path, full_page=False)
                        screenshots.append(screenshot_path)
                        
                        page.close()
                        logger.info(f"Generated screenshot: {screenshot_path}")
                
                browser.close()
            
            return screenshots, html_files
            
        except Exception as e:
            import traceback
            logger.error(f"Failed to generate screenshots: {e}")
            logger.error(f"Traceback: {traceback.format_exc()}")
            return [], []
    
    def export_matrix_data_csv(self):
        """Export matrix data to CSV"""
        logger.info("Exporting matrix data to CSV...")
        
        try:
            # Import and run the exec summary generator
            sys.path.append(os.path.dirname(__file__))
            from generate_exec_summary_final import EnhancedExecutiveSummaryGenerator
            
            generator = EnhancedExecutiveSummaryGenerator()
            
            # This generates exec_summary_data.csv
            matrix_html, matrix_data = generator.generate_matrix_slide()
            
            # Check if the CSV was created
            csv_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_summary_data.csv')
            if os.path.exists(csv_path):
                # Copy to temp location
                import shutil
                temp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False)
                temp_file.close()
                shutil.copy(csv_path, temp_file.name)
                return temp_file.name
        except Exception as e:
            logger.error(f"Failed to export matrix data: {e}")
        
        return None

    def generate_pricing_matrix_html(self):
        """Generate the pricing matrix HTML"""
        logger.info("Generating pricing matrix...")
        
        # Import the matrix generator
        sys.path.append(os.path.dirname(__file__))
        from generate_exec_summary_final import EnhancedExecutiveSummaryGenerator
        
        generator = EnhancedExecutiveSummaryGenerator()
        matrix_html, matrix_data = generator.generate_matrix_slide()
        
        # Extract just the body content from the full HTML
        import re
        body_match = re.search(r'<body>(.*?)</body>', matrix_html, re.DOTALL)
        if body_match:
            return body_match.group(1)
        return matrix_html
    
    def generate_compact_matrix_html(self):
        """Generate compact pivoted matrix HTML (providers as rows, GPUs as columns)"""
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
            from generate_exec_summary_final import EnhancedExecutiveSummaryGenerator
            generator = EnhancedExecutiveSummaryGenerator()
            compact_html, matrix_data = generator.generate_compact_matrix()
            return compact_html
        except Exception as e:
            logger.error(f"Failed to generate compact matrix: {e}")
            return "<p>Matrix generation failed</p>"

    def send_comprehensive_report(self):
        """Send the comprehensive daily report"""
        logger.info("Generating comprehensive daily report...")

        # 1. Generate compact matrix HTML (replaces screenshot approach)
        compact_matrix_html = self.generate_compact_matrix_html()
        logger.info("Generated compact pricing matrix")

        # 1b. Still generate full slides for attachments
        screenshots, html_files = self.generate_exec_summary_screenshots()
        
        # 2. Generate price changes analysis
        rows, columns = self.get_price_changes()
        increases, decreases = self.analyze_price_changes(rows, columns)
        
        # Limit the number of price changes shown to keep email size manageable
        MAX_CHANGES_PER_TYPE = 100  # Show top 100 increases and 100 decreases (increased from 50)
        if len(increases) > MAX_CHANGES_PER_TYPE:
            logger.info(f"Limiting price increases from {len(increases)} to {MAX_CHANGES_PER_TYPE}")
            increases = increases[:MAX_CHANGES_PER_TYPE]
        if len(decreases) > MAX_CHANGES_PER_TYPE:
            logger.info(f"Limiting price decreases from {len(decreases)} to {MAX_CHANGES_PER_TYPE}")
            decreases = decreases[:MAX_CHANGES_PER_TYPE]
        
        price_changes_html = self.create_price_changes_html(increases, decreases)
        
        logger.info(f"Found {len(increases)} price increases and {len(decreases)} price decreases (after limiting)")
        
        # 3. Generate cloud intelligence report (with size limit)
        daily_summary = OutlookCompatibleSummaryGenerator()
        cloud_intel_html_full = daily_summary.generate_outlook_compatible_email()

        # Extract just the body content (strip outer HTML/HEAD/BODY tags)
        import re
        body_match = re.search(r'<body[^>]*>(.*?)</body>', cloud_intel_html_full, re.DOTALL)
        if body_match:
            cloud_intel_html = body_match.group(1)
        else:
            # Fallback if body not found
            cloud_intel_html = cloud_intel_html_full

        # Limit HTML size to prevent email rejection (Gmail limit is ~25MB total)
        # Increased to 500KB to accommodate full provider tables
        MAX_HTML_SIZE = 500000  # 500KB for HTML body (still leaves plenty of room for attachments)
        if len(cloud_intel_html) > MAX_HTML_SIZE:
            logger.warning(f"Cloud intelligence HTML too large ({len(cloud_intel_html)} chars), truncating to {MAX_HTML_SIZE}")

            # Find a good break point near the limit - look for table row endings to respect structure
            truncate_point = cloud_intel_html.rfind('</tr>', 0, MAX_HTML_SIZE)
            if truncate_point <= 0:
                truncate_point = cloud_intel_html.rfind('</table>', 0, MAX_HTML_SIZE)
            if truncate_point <= 0:
                truncate_point = cloud_intel_html.rfind('</div>', 0, MAX_HTML_SIZE)

            if truncate_point > 0:
                truncated_html = cloud_intel_html[:truncate_point + 5]  # Include the </tr> tag

                # Count unclosed tables to fix HTML structure
                open_tables = truncated_html.count('<table')
                close_tables = truncated_html.count('</table>')
                unclosed_tables = open_tables - close_tables

                # Add closing tags for any unclosed tables
                closing_tags = '</table>' * unclosed_tables

                cloud_intel_html = truncated_html + closing_tags + '''
                <div style="background-color: #fff3cd; border: 1px solid #ffc107; padding: 10px; margin: 20px 0;">
                    <strong>Note:</strong> Additional details truncated to meet email size limits.
                    Full data available in attached CSV files.
                </div>'''
            else:
                cloud_intel_html = cloud_intel_html[:MAX_HTML_SIZE]
        
        # 4. Generate all CSV attachments
        # 4a. Time series data (7-day price history)
        time_series_csv = self.generate_time_series_csv()
        
        # 4b. Today's raw source data
        source_data_csv = self.get_source_data_csv()
        
        # 4c. Matrix data from executive summary
        matrix_csv = self.export_matrix_data_csv()
        
        # 4d. Price changes data
        price_changes_csv = self.export_price_changes_csv(increases, decreases)
        
        # 6. Combine HTML content with compact matrix table (no screenshot)
        combined_html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 20px; font-size: 11pt; }}
                .section-divider {{
                    margin: 40px 0;
                    border-top: 3px solid #007bff;
                    padding-top: 20px;
                }}
            </style>
        </head>
        <body>
            <h2 style="color: #007bff;">GPU Pricing Intelligence Matrix</h2>
            {compact_matrix_html}

            <div class="section-divider"></div>

            {cloud_intel_html}

            <div class="section-divider"></div>

            {price_changes_html}
        </body>
        </html>
        """
        
        # 7. Create email with mixed content (attachments + related content)
        msg = MIMEMultipart('mixed')
        msg['Subject'] = f"Comprehensive GPU Intelligence Report - {datetime.now().strftime('%Y-%m-%d')}"
        msg['From'] = EMAIL_USER
        msg['To'] = self.recipient

        # Create a related part for HTML (no embedded images needed - using inline table)
        msg_related = MIMEMultipart('related')
        msg.attach(msg_related)

        # Attach HTML content
        html_part = MIMEText(combined_html, 'html')
        msg_related.attach(html_part)
        
        # Attach HTML files as well
        datetime_stamp = datetime.now().strftime('%Y%m%d_%H%M')
        for i, html_file in enumerate(html_files, 1):
            if os.path.exists(html_file):
                with open(html_file, 'rb') as f:
                    part = MIMEBase('application', 'octet-stream')
                    part.set_payload(f.read())
                    encoders.encode_base64(part)
                    filename = f'gpu_matrix_slide_{i}_{datetime_stamp}.html'
                    part.add_header('Content-Disposition', f'attachment; filename={filename}')
                    msg.attach(part)
                    logger.info(f"Attached HTML file: {filename}")
        
        # Attach CSV files (all source data)
        attachments = []
        
        # Add only essential CSV files to stay under size limit
        # Skip time series and raw data which are usually very large
        # if time_series_csv and os.path.exists(time_series_csv):
        #     attachments.append((f'gpu_time_series_7day_{datetime_stamp}.csv', time_series_csv))
        # if source_data_csv and os.path.exists(source_data_csv):
        #     attachments.append((f'gpu_raw_data_today_{datetime_stamp}.csv', source_data_csv))
        if matrix_csv and os.path.exists(matrix_csv):
            # This is the exec_summary_data.csv - contains full 7-day matrix data
            attachments.append((f'gpu_matrix_full_7day_{datetime_stamp}.csv', matrix_csv))
        if price_changes_csv and os.path.exists(price_changes_csv):
            attachments.append((f'gpu_price_changes_7day_{datetime_stamp}.csv', price_changes_csv))
        
        for filename, filepath in attachments:
            if filepath and os.path.exists(filepath):
                with open(filepath, 'rb') as f:
                    part = MIMEBase('application', 'octet-stream')
                    part.set_payload(f.read())
                    encoders.encode_base64(part)
                    part.add_header('Content-Disposition', f'attachment; filename={filename}')
                    msg.attach(part)
                    logger.info(f"Attached CSV: {filename} from {filepath}")
            else:
                logger.warning(f"CSV file not found: {filepath}")
        
        # Send email
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(EMAIL_USER, EMAIL_PASSWORD)
            server.send_message(msg)
        
        logger.info(f"Comprehensive report sent successfully to {self.recipient}")
        
        # Cleanup temporary files
        for _, filepath in attachments:
            if filepath and os.path.exists(filepath) and filepath.startswith('/tmp/'):
                os.remove(filepath)
        
        # Cleanup screenshots
        for screenshot in screenshots:
            if screenshot and os.path.exists(screenshot) and screenshot.startswith('/tmp/'):
                os.remove(screenshot)
                logger.info(f"Cleaned up screenshot: {screenshot}")

def main():
    """Main function"""
    report = ComprehensiveDailyReport()
    report.send_comprehensive_report()

if __name__ == "__main__":
    main()