#!/usr/bin/env python3
"""
GPU Pricing Time Series Pivot Table Generator
Generates a 7-day time series pivot table for GPU pricing data
"""

import os
import sys
import sqlite3
import csv
import tempfile
import logging
from datetime import datetime
from collections import defaultdict
import argparse

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def get_db_path():
    """Get database path from environment or default"""
    price_tracker_home = os.environ.get('PRICE_TRACKER_HOME', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(price_tracker_home, 'data', 'pricing.db')

def fetch_time_series_data(days=7):
    """Fetch time series data from normalized_pricing view"""
    db_path = get_db_path()
    logger.info(f"Connecting to database: {db_path}")
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    query = f"""
    WITH provider_gpu_summary AS (
        SELECT 
            provider,
            instance_type,
            gpu_type,
            gpu_count,
            CASE 
                WHEN pricing_model IN ('spot', 'preemptible') THEN 'spot'
                WHEN pricing_model IN ('on_demand', 'on-demand', 'pay-as-you-go', 'capacity-block-demand', 'capacity_block') THEN 'on_demand'
                WHEN pricing_model IN ('reserved', 'reserved_1yr', 'reserved_3yr', '1_year', '3_year', '3_month', '6_month', '2_year', 'monthly_contract', 'weekly_contract', 'daily_contract', 'clustered', 'hourly', 'monthly') THEN 'contract'
                ELSE pricing_model
            END as normalized_pricing_model,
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
        WHERE snapshot_date >= date('now', '-{days} days')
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
        normalized_pricing_model as pricing_model,
        region,
        date,
        avg_per_gpu_price as price_per_gpu,
        avg_total_price as price_total
    FROM provider_gpu_summary
    ORDER BY date, provider, gpu_type, instance_type, pricing_model
    """
    
    cursor.execute(query)
    rows = cursor.fetchall()
    conn.close()
    
    # Build time series matrix
    matrix_data = []
    dates_seen = set()
    
    for row in rows:
        (provider, instance_type, gpu_type, gpu_count, pricing_model, 
         region, date, price_per_gpu, price_total) = row
        
        if price_per_gpu and price_per_gpu > 0 and price_per_gpu < 50:
            # Normalize GPU types
            if gpu_type == 'B200_SXM':
                gpu_type = 'B200'
            if gpu_type in ['H100_SXM', 'H100_PCIe', 'H100']:
                gpu_type = 'H100'
            
            dates_seen.add(date)
            
            matrix_data.append({
                'date': date,
                'provider': provider,
                'instance_type': instance_type,
                'gpu_type': gpu_type,
                'gpu_count': gpu_count,
                'pricing_model': pricing_model,
                'region': region,
                'price_per_gpu': price_per_gpu,
                'price_total': price_total
            })
    
    logger.info(f"Found {len(matrix_data)} data points across {len(dates_seen)} days")
    
    return matrix_data, sorted(list(dates_seen))

def generate_pivot_csv(matrix_data, dates):
    """Generate pivot table CSV"""
    logger.info("Generating pivot table CSV...")
    
    # Create pivot structure
    pivot_data = defaultdict(lambda: defaultdict(dict))
    
    for entry in matrix_data:
        key = f"{entry['provider']}|{entry['instance_type']}|{entry['gpu_type']}|{entry['gpu_count']}|{entry['pricing_model']}|{entry['region']}"
        pivot_data[key][entry['date']] = {
            'price_per_gpu': entry['price_per_gpu'],
            'price_total': entry['price_total']
        }
    
    # Create CSV file
    timestamp = datetime.now().strftime('%Y%m%d_%H%M')
    temp_file = tempfile.NamedTemporaryFile(
        mode='w', 
        suffix='.csv', 
        delete=False,
        prefix=f'gpu_pricing_pivot_{timestamp}_',
        dir='/tmp'
    )
    
    writer = csv.writer(temp_file)
    
    # Generate header
    header = ['Provider', 'Instance Type', 'GPU Type', 'GPU Count', 'Pricing Model', 'Region']
    for date in dates:
        header.extend([f"{date}_per_gpu", f"{date}_total"])
    writer.writerow(header)
    
    # Define provider order (T1 first, then alphabetical)
    t1_providers = ['aws', 'azure', 'gcp', 'oci', 'coreweave']
    
    def sort_key(item):
        parts = item[0].split('|')
        provider = parts[0].lower()
        gpu_type = parts[2]
        instance_type = parts[1]
        pricing_model = parts[4]
        
        # Provider tier (T1=0, T2=1)
        provider_tier = 0 if provider in t1_providers else 1
        # Provider index within tier
        provider_idx = t1_providers.index(provider) if provider in t1_providers else provider
        
        return (provider_tier, provider_idx, gpu_type, instance_type, pricing_model)
    
    # Write data rows
    for key, date_data in sorted(pivot_data.items(), key=sort_key):
        parts = key.split('|')
        row = parts  # Provider, Instance Type, GPU Type, GPU Count, Pricing Model, Region
        
        for date in dates:
            if date in date_data:
                row.append(f"{date_data[date]['price_per_gpu']:.3f}")
                row.append(f"{date_data[date]['price_total']:.3f}")
            else:
                row.extend(['', ''])
        
        writer.writerow(row)
    
    temp_file.close()
    logger.info(f"Generated pivot table CSV: {temp_file.name}")
    
    return temp_file.name

def main():
    """Main function"""
    parser = argparse.ArgumentParser(description='Generate GPU pricing time series pivot table')
    parser.add_argument('--days', type=int, default=7, help='Number of days to include')
    parser.add_argument('--no-email', action='store_true', help='Skip email sending')
    
    args = parser.parse_args()
    
    try:
        # Fetch data
        matrix_data, dates = fetch_time_series_data(args.days)
        
        if not matrix_data:
            logger.warning("No data found for time series")
            return 1
        
        # Generate CSV
        csv_file = generate_pivot_csv(matrix_data, dates)
        
        print(f"Generated time series CSV: {csv_file}")
        return 0
        
    except Exception as e:
        logger.error(f"Error generating time series: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())