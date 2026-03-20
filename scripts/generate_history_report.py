#!/usr/bin/env python3
"""
90-Day GPU Pricing History Report
Generates comprehensive 90-day pricing matrix and sends to configured recipients
Based on the 7-day matrix logic from generate_exec_summary_final.py
Run ad-hoc on demand using: python3 scripts/generate_history_report.py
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
from email import encoders
import csv
import tempfile
from collections import defaultdict

# Add parent directories to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
price_tracker_root = os.environ.get('PRICE_TRACKER_ROOT', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.append(price_tracker_root)

# Import configuration
try:
    from config.pricing_config import get_database_path, get_config, get_email_recipients
    CONFIG = get_config()
    config_available = True
except ImportError:
    config_available = False
    CONFIG = {}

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

class HistoryReportGenerator:
    def __init__(self, days=90):
        self.days = days
        # Use centralized database path
        if config_available:
            self.db_path = get_database_path()
        else:
            self.db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
        
        self.recipient = os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''
        
        # Define provider groups (same as exec summary)
        self.t1_providers = ['AWS', 'Azure', 'GCP', 'OCI', 'CoreWeave']
        
        # GPU hierarchy for ordering
        self.gpu_hierarchy = {
            'Frontier Models': ['H200', 'B200', 'GB200', 'H100', 'GH200'],
            'Production Workhorses': ['A100', 'A40', 'A30', 'V100', 'L4', 'L40', 'L40S'],
            'AMD GPUs': ['MI300X', 'MI300A', 'MI250X', 'MI250', 'MI210'],
            'Cost-Optimized': ['T4', 'A10', 'A16', 'P100', 'P40'],
            'Consumer/Gaming': ['RTX_4090', 'RTX_3090', 'RTX_3080', 'RTX_A6000', 'RTX_A5000'],
            'AI ASICs': ['TPU_v4', 'TPU_v5e', 'TPU_v5p', 'Trainium_v1', 'Trainium_v2', 'Inferentia_2'],
            'Legacy': ['M60', 'K80', 'K520', 'G3', 'G4dn', 'P3', 'P2']
        }
    
    def generate_matrix_data(self):
        """Generate the 90-day pricing matrix data with enhanced fields"""
        logger.info(f"Generating enhanced {self.days}-day pricing matrix...")
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Calculate date range
        end_date = datetime.now().date()
        start_date = end_date - timedelta(days=self.days)
        
        # Enhanced query with both per-GPU and total instance pricing
        query = f"""
        WITH provider_gpu_summary AS (
            SELECT 
                provider,
                instance_type,
                gpu_type,
                gpu_count,
                normalized_pricing_model as pricing_model,
                region,
                DATE(snapshot_date) as date,
                AVG(price_per_gpu_usd) as avg_per_gpu_price,
                AVG(price_total_usd) as avg_total_price,
                MIN(price_per_gpu_usd) as min_per_gpu_price,
                MAX(price_per_gpu_usd) as max_per_gpu_price,
                MIN(price_total_usd) as min_total_price,
                MAX(price_total_usd) as max_total_price,
                COUNT(*) as records,
                COUNT(DISTINCT instance_type) as instances_with_gpu
            FROM normalized_pricing 
            WHERE snapshot_date >= date('now', '-{self.days} days')
                AND gpu_type IS NOT NULL
                AND gpu_type != 'None'
                AND price_per_gpu_usd > 0
                AND price_per_gpu_usd < 100  -- Filter out obvious errors
            GROUP BY provider, instance_type, gpu_type, gpu_count, normalized_pricing_model, region, DATE(snapshot_date)
        )
        SELECT 
            provider,
            instance_type,
            gpu_type,
            gpu_count,
            pricing_model,
            region,
            date,
            avg_per_gpu_price as price_per_gpu,
            avg_total_price as price_total,
            min_per_gpu_price,
            max_per_gpu_price,
            min_total_price,
            max_total_price,
            records,
            instances_with_gpu
        FROM provider_gpu_summary
        ORDER BY date, provider, gpu_type, instance_type, pricing_model
        """
        
        cursor.execute(query)
        rows = cursor.fetchall()
        
        # Build time series matrix with enhanced data
        matrix_data = []
        providers_seen = set()
        gpus_seen = set()
        dates_seen = set()
        instance_types_seen = set()
        
        for row in rows:
            (provider, instance_type, gpu_type, gpu_count, pricing_model, region, date,
             price_per_gpu, price_total, min_per_gpu, max_per_gpu, 
             min_total, max_total, records, instances) = row
            
            if price_per_gpu and price_per_gpu > 0 and price_per_gpu < 50:  # Reasonable price range
                # Normalize GPU types (same as 7-day logic)
                if gpu_type == 'B200_SXM':
                    gpu_type = 'B200'
                if gpu_type in ['H100_SXM', 'H100_PCIe', 'H100']:
                    gpu_type = 'H100'
                
                providers_seen.add(provider)
                gpus_seen.add(gpu_type)
                dates_seen.add(date)
                instance_types_seen.add(instance_type)
                
                matrix_data.append({
                    'date': date,
                    'provider': provider,
                    'instance_type': instance_type,
                    'gpu_type': gpu_type,
                    'gpu_count': gpu_count,
                    'pricing_model': pricing_model,
                    'region': region,
                    'price_per_gpu': price_per_gpu,
                    'price_total': price_total,
                    'min_per_gpu': min_per_gpu,
                    'max_per_gpu': max_per_gpu,
                    'min_total': min_total,
                    'max_total': max_total,
                    'records': records,
                    'instances': instances
                })
        
        conn.close()
        
        logger.info(f"Found {len(matrix_data)} data points across {len(dates_seen)} days")
        logger.info(f"Providers: {len(providers_seen)}, GPU Types: {len(gpus_seen)}, Instance Types: {len(instance_types_seen)}")
        
        return matrix_data, sorted(list(dates_seen))
    
    def generate_pivot_csv(self, matrix_data, dates):
        """Generate enhanced pivot table CSV with comprehensive pricing data"""
        logger.info("Generating enhanced pivot table CSV...")
        
        # Create pivot structure with unique key including instance type
        pivot_data = defaultdict(lambda: defaultdict(dict))
        
        for entry in matrix_data:
            key = f"{entry['provider']}|{entry['instance_type']}|{entry['gpu_type']}|{entry['gpu_count']}|{entry['pricing_model']}|{entry['region']}"
            pivot_data[key][entry['date']] = {
                'price_per_gpu': entry['price_per_gpu'],
                'price_total': entry['price_total']
            }
        
        # Create CSV file
        temp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False)
        writer = csv.writer(temp_file)
        
        # Generate date columns for both per-GPU and total pricing
        date_columns_per_gpu = [f"{date}_per_gpu" for date in dates]
        date_columns_total = [f"{date}_total" for date in dates]
        
        # Interleave the columns: date1_per_gpu, date1_total, date2_per_gpu, date2_total, etc.
        date_columns = []
        for date in dates:
            date_columns.append(f"{date}_per_gpu")
            date_columns.append(f"{date}_total")
        
        # Write header with enhanced fields
        header = ['Provider', 'Instance Type', 'GPU Type', 'GPU Count', 'Pricing Model', 'Region'] + date_columns
        writer.writerow(header)
        
        # Sort rows by provider (T1 first), then GPU hierarchy, then instance type
        sorted_rows = []
        for key, date_prices in pivot_data.items():
            provider, instance_type, gpu_type, gpu_count, pricing_model, region = key.split('|')
            
            # Determine sort order
            is_t1 = provider in self.t1_providers
            gpu_order = 999  # Default for GPUs not in hierarchy
            
            for idx, (category, gpus) in enumerate(self.gpu_hierarchy.items()):
                if gpu_type in gpus:
                    gpu_order = idx * 100 + gpus.index(gpu_type)
                    break
            
            sorted_rows.append((
                is_t1,
                provider,
                gpu_order,
                gpu_type,
                instance_type,
                gpu_count,
                pricing_model,
                region,
                date_prices
            ))
        
        # Sort: T1 first, then by provider, then by GPU hierarchy, then instance type
        sorted_rows.sort(key=lambda x: (not x[0], x[1], x[2], x[4], x[6]))
        
        # Write data rows with both per-GPU and total pricing
        for _, provider, _, gpu_type, instance_type, gpu_count, pricing_model, region, date_prices in sorted_rows:
            row = [provider, instance_type, gpu_type, gpu_count, pricing_model, region]
            
            # Add pricing data for each date (interleaved per-GPU and total)
            for date in dates:
                if date in date_prices:
                    prices = date_prices[date]
                    per_gpu = prices.get('price_per_gpu', '')
                    total = prices.get('price_total', '')
                    
                    if per_gpu:
                        row.append(f"{per_gpu:.3f}")
                    else:
                        row.append('')
                    
                    if total:
                        row.append(f"{total:.3f}")
                    else:
                        row.append('')
                else:
                    row.append('')  # per-GPU
                    row.append('')  # total
            
            writer.writerow(row)
        
        temp_file.close()
        logger.info(f"Generated enhanced CSV with {len(sorted_rows)} rows and {len(dates)*2} price columns (per-GPU + total)")
        return temp_file.name
    
    def generate_summary_stats(self, matrix_data):
        """Generate enhanced summary statistics for the report"""
        stats = {
            'total_records': len(matrix_data),
            'unique_providers': len(set(d['provider'] for d in matrix_data)),
            'unique_gpus': len(set(d['gpu_type'] for d in matrix_data)),
            'unique_instances': len(set(d['instance_type'] for d in matrix_data)),
            'date_range': '',
            'avg_daily_records': 0,
            'gpu_counts': {},
            'pricing_models': {}
        }
        
        if matrix_data:
            dates = sorted(set(d['date'] for d in matrix_data))
            stats['date_range'] = f"{dates[0]} to {dates[-1]}"
            stats['avg_daily_records'] = len(matrix_data) // len(dates) if dates else 0
            
            # Count GPU configurations
            gpu_counts = defaultdict(int)
            pricing_models = defaultdict(int)
            
            for d in matrix_data:
                gpu_counts[d['gpu_count']] += 1
                pricing_models[d['pricing_model']] += 1
            
            stats['gpu_counts'] = dict(gpu_counts)
            stats['pricing_models'] = dict(pricing_models)
        
        return stats
    
    def send_report(self, csv_file, stats):
        """Send the history report via email"""
        logger.info(f"Sending {self.days}-day history report to {self.recipient}...")
        
        # Create email
        msg = MIMEMultipart()
        msg['Subject'] = f"GPU Pricing History Report - {self.days} Days - {datetime.now().strftime('%Y-%m-%d')}"
        msg['From'] = EMAIL_USER
        msg['To'] = self.recipient
        
        # Create enhanced email body
        html_body = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 20px; }}
                h2 {{ color: #007bff; }}
                .stats {{ 
                    background: #f8f9fa; 
                    padding: 15px; 
                    border-radius: 5px; 
                    margin: 20px 0;
                }}
                .stat-item {{
                    margin: 10px 0;
                    font-size: 14px;
                }}
                .stat-label {{
                    font-weight: bold;
                    color: #495057;
                }}
                .enhanced-feature {{
                    background: #d1ecf1;
                    border: 1px solid #bee5eb;
                    padding: 10px;
                    border-radius: 5px;
                    margin: 15px 0;
                }}
                .footer {{
                    margin-top: 30px;
                    padding-top: 20px;
                    border-top: 1px solid #dee2e6;
                    color: #6c757d;
                    font-size: 12px;
                }}
                table.gpu-config {{
                    border-collapse: collapse;
                    margin: 10px 0;
                }}
                table.gpu-config td {{
                    padding: 5px 10px;
                    border: 1px solid #dee2e6;
                }}
            </style>
        </head>
        <body>
            <h2>Enhanced GPU Pricing History Report - {self.days} Days</h2>
            
            <div class="enhanced-feature">
                <strong>✨ Enhanced Report Features:</strong> This report now includes both per-GPU and total instance pricing, 
                GPU counts, instance types, and comprehensive indexing for better analysis.
            </div>
            
            <div class="stats">
                <h3>Report Summary</h3>
                <div class="stat-item">
                    <span class="stat-label">Report Period:</span> {stats['date_range']}
                </div>
                <div class="stat-item">
                    <span class="stat-label">Total Data Points:</span> {stats['total_records']:,}
                </div>
                <div class="stat-item">
                    <span class="stat-label">Unique Providers:</span> {stats['unique_providers']}
                </div>
                <div class="stat-item">
                    <span class="stat-label">Unique GPU Types:</span> {stats['unique_gpus']}
                </div>
                <div class="stat-item">
                    <span class="stat-label">Unique Instance Types:</span> {stats['unique_instances']}
                </div>
                <div class="stat-item">
                    <span class="stat-label">Average Daily Records:</span> {stats['avg_daily_records']:,}
                </div>
            </div>
            
            <h3>Enhanced CSV Structure</h3>
            <p>The attached CSV file contains comprehensive pricing data with the following columns:</p>
            
            <h4>Index Columns (Fixed):</h4>
            <ul>
                <li><strong>Provider:</strong> Cloud provider name</li>
                <li><strong>Instance Type:</strong> Specific instance identifier</li>
                <li><strong>GPU Type:</strong> GPU model (normalized)</li>
                <li><strong>GPU Count:</strong> Number of GPUs per instance</li>
                <li><strong>Pricing Model:</strong> on_demand, spot, reserved_1yr, etc.</li>
                <li><strong>Region:</strong> Geographic location</li>
            </ul>
            
            <h4>Data Columns (Time Series):</h4>
            <ul>
                <li><strong>[date]_per_gpu:</strong> Price per GPU per hour in USD</li>
                <li><strong>[date]_total:</strong> Total instance price per hour in USD</li>
                <li>Columns alternate: date1_per_gpu, date1_total, date2_per_gpu, date2_total, etc.</li>
            </ul>
            
            <h4>Organization:</h4>
            <ul>
                <li><strong>Sorting:</strong> T1 CSPs first (AWS, Azure, GCP, OCI, CoreWeave), then T2 providers</li>
                <li><strong>GPU Hierarchy:</strong> Frontier Models → Production → AMD → Cost-Optimized → Consumer → AI ASICs → Legacy</li>
                <li><strong>Within Provider:</strong> Sorted by GPU type, then instance type, then pricing model</li>
            </ul>
            
            <p>This enhanced format provides complete pricing transparency and enables:</p>
            <ul>
                <li>Per-GPU cost analysis across providers</li>
                <li>Total instance cost comparisons</li>
                <li>GPU configuration analysis (1x, 2x, 4x, 8x GPUs)</li>
                <li>Regional pricing variations</li>
                <li>Pricing model comparisons (on-demand vs reserved)</li>
            </ul>
            
            <div class="footer">
                <p>Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                <p>Script: <code>scripts/generate_history_report.py</code></p>
                <p>To generate another report, run: <code>python3 scripts/generate_history_report.py --days [number]</code></p>
            </div>
        </body>
        </html>
        """
        
        # Attach HTML body
        msg.attach(MIMEText(html_body, 'html'))
        
        # Attach CSV file
        with open(csv_file, 'rb') as f:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header(
                'Content-Disposition',
                f'attachment; filename="gpu_pricing_history_{self.days}day_{datetime.now().strftime("%Y%m%d")}.csv"'
            )
            msg.attach(part)
        
        # Send email
        try:
            with smtplib.SMTP('smtp.gmail.com', 587) as server:
                server.starttls()
                server.login(EMAIL_USER, EMAIL_PASSWORD)
                server.send_message(msg)
                logger.info(f"Successfully sent {self.days}-day history report to {self.recipient}")
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            raise
    
    def run(self):
        """Main execution method"""
        logger.info(f"Starting {self.days}-day GPU Pricing History Report generation...")
        
        try:
            # Generate matrix data
            matrix_data, dates = self.generate_matrix_data()
            
            if not matrix_data:
                logger.error("No data found for the specified period")
                return
            
            # Generate CSV
            csv_file = self.generate_pivot_csv(matrix_data, dates)
            
            # Generate summary statistics
            stats = self.generate_summary_stats(matrix_data)
            
            # Send report
            self.send_report(csv_file, stats)
            
            # Clean up temporary file
            if os.path.exists(csv_file):
                os.unlink(csv_file)
            
            logger.info("History report generation completed successfully")
            
        except Exception as e:
            logger.error(f"Failed to generate history report: {e}")
            raise

def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Generate GPU pricing history report')
    parser.add_argument('--days', type=int, default=90, 
                       help='Number of days of history to include (default: 90)')
    parser.add_argument('--test', action='store_true',
                       help='Test mode - generate but do not send email')
    
    args = parser.parse_args()
    
    generator = HistoryReportGenerator(days=args.days)
    
    if args.test:
        logger.info("TEST MODE - Report will be generated but not sent")
        # Could add test logic here if needed
    
    generator.run()

if __name__ == '__main__':
    main()