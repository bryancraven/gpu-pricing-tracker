#!/usr/bin/env python3
"""
Enhanced executive summary with consultancy-grade visualization
Black background, row-based ranking, comprehensive GPU coverage
"""

import sqlite3
from datetime import datetime, timedelta
import csv
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
import sys
import os
from collections import defaultdict
import json

# (removed: parent repo path no longer needed)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    from email_config import EMAIL_FROM as EMAIL_SENDER, EMAIL_PASSWORD
except ImportError:
    EMAIL_SENDER = "rss.monitor.alert@gmail.com"
    EMAIL_PASSWORD = "placeholder"

# Import provider exclusion list from centralized registry
try:
    from config.collector_status import get_excluded_from_analysis
    EXCLUDED_PROVIDERS = get_excluded_from_analysis()
except ImportError:
    # Fallback - synced with config/collector_status.py (Jan 10, 2026)
    EXCLUDED_PROVIDERS = {
        'sfcompute', 'primeintellect', 'paperspace', 'sesterce',
        'togetherai', 'baseten', 'ibm_cloud'
    }

def get_provider_display_name(provider: str) -> str:
    """Convert provider internal name to professional display name."""
    # Explicit mappings for providers that need special formatting
    display_names = {
        'aws': 'AWS',
        'gcp': 'GCP',
        'oci': 'OCI',
        'azure': 'Azure',
        'coreweave': 'CoreWeave',
        'lambda_labs': 'Lambda Labs',
        'lambda': 'Lambda Labs',
        'runpod': 'RunPod',
        'vastai': 'Vast.ai',
        'digitalocean': 'DigitalOcean',
        'fluidstack': 'FluidStack',
        'tensorwave': 'TensorWave',
        'voltagepark': 'Voltage Park',
        'jarvislabs': 'Jarvis Labs',
        'sfcompute': 'SF Compute',
        'togetherai': 'Together AI',
        'primeintellect': 'PrimeIntellect',
        'hotaisle': 'Hotaisle',
        'hyperstack': 'Hyperstack',
        'hyperbolic': 'Hyperbolic',
        'oblivus': 'Oblivus',
        'cirrascale': 'Cirrascale',
        'seeweb': 'Seeweb',
        'ionstream': 'Ionstream',
        'ovh': 'OVH',
        'scaleway': 'Scaleway',
        'nebius': 'Nebius',
        'verda': 'Verda',
        'crusoe': 'Crusoe',
        'vultr': 'Vultr',
        'genesis': 'Genesis',
        'modal': 'Modal',
        'paperspace': 'Paperspace',
        'baseten': 'Baseten',
        'sesterce': 'Sesterce',
        'ibm_cloud': 'IBM Cloud',
    }

    if provider.lower() in display_names:
        return display_names[provider.lower()]

    # Default: Title case with underscore replacement
    return provider.replace('_', ' ').title()


class EnhancedExecutiveSummaryGenerator:
    """Generate consultancy-grade executive summaries"""

    def __init__(self):
        self.db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
        
        # Comprehensive provider list
        self.t1_providers = ['aws', 'azure', 'gcp', 'oci']  # Major CSPs only
        self.t2_providers = [
            'lambda_labs', 'vultr', 'crusoe', 'vastai',
            'paperspace', 'runpod', 'verda', 'nebius', 'fluidstack',
            'modal', 'baseten', 'sfcompute', 'genesis', 'oblivus',
            'voltagepark', 'jarvislabs', 'hyperbolic', 'cirrascale',
            'scaleway', 'ovh', 'digitalocean', 'seeweb', 'hotaisle',
            'ionstream'
        ]
        
        # GPU Hierarchy (ordered by importance)
        self.gpu_hierarchy = {
            'Blackwell': ['B300', 'GB200', 'B200'],  # B300 first (newest), B200_SXM will be combined with B200 in display
            'Hopper': ['H200', 'H100'],  # H100_SXM and H100_PCIe will be combined into H100
            'AMD MI Series': ['MI325X', 'MI300X', 'MI300A', 'MI250X', 'MI210'],
            'AI ASICs': ['TPU_v6e', 'TPU_v5p', 'TPU_v5e', 'TPU_v4', 
                        'Trainium_v1', 'Trainium_v2', 'Inferentia_2', 
                        'Gaudi_3', 'Gaudi_2'],
            # Ampere section removed
            'Professional': ['L40S', 'L40', 'L4', 'RTX_6000_Ada', 'RTX_6000', 'RTX_PRO_6000_WS', 
                           'RTX_PRO_6000_Server', 'RTX_A6000', 'RTX6000 Ada', 'RTX 6000ADA']  # All RTX 6000 variants
            # Volta/Pascal and Entry/Other sections removed
        }
        
        # Flatten for easy lookup
        self.all_gpus = []
        for category, gpus in self.gpu_hierarchy.items():
            self.all_gpus.extend(gpus)
    
    def get_gpu_category(self, gpu_type):
        """Get category for a GPU"""
        if not gpu_type:
            return 'Other'
        for category, gpus in self.gpu_hierarchy.items():
            if gpu_type in gpus:
                return category
        # Try partial matching
        gpu_upper = gpu_type.upper()
        if 'B300' in gpu_upper or 'B200' in gpu_upper or 'GB200' in gpu_upper:
            return 'Blackwell'
        elif 'H100' in gpu_upper or 'H200' in gpu_upper:
            return 'Hopper'
        elif 'MI3' in gpu_upper or 'MI2' in gpu_upper:
            return 'AMD MI Series'
        elif 'TPU' in gpu_upper or 'TRAINIUM' in gpu_upper or 'INFERENTIA' in gpu_upper or 'GAUDI' in gpu_upper:
            return 'AI ASICs'
        elif 'L40' in gpu_upper or 'L4' in gpu_upper or ('RTX' in gpu_upper and '6000' in gpu_upper) or 'A6000' in gpu_upper:
            return 'Professional'
        # All other GPUs go to 'Other' - Volta/Pascal and Entry sections removed
        return 'Other'
    
    def generate_compact_matrix(self):
        """Generate a compact pivoted pricing matrix - providers as rows, GPUs as columns"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # Build exclusion clause
        excluded_list = ', '.join(f"'{p}'" for p in EXCLUDED_PROVIDERS)

        # Get pricing data - aligned with Provider Performance methodology
        # 1. Group by instance to get AVG per instance
        # 2. Pick best instance per region (prefer bundles)
        # 3. Pick best region by priority
        query = f"""
        WITH provider_gpu_summary AS (
            SELECT
                provider,
                gpu_type,
                normalized_pricing_model as pricing_model,
                region,
                instance_type,
                gpu_count,
                COUNT(*) as records,
                AVG(price_per_gpu_usd) as avg_per_gpu_price
            FROM normalized_pricing
            WHERE snapshot_date >= date('now', '-7 days')
                AND gpu_type IS NOT NULL
                AND gpu_type != 'None'
                AND price_per_gpu_usd > 0
                AND price_per_gpu_usd < 100
                AND provider NOT IN ({excluded_list})
            GROUP BY provider, gpu_type, normalized_pricing_model, region, instance_type, gpu_count
        ),
        -- Pick best instance per provider/gpu/pricing/region (prefer bundles like Provider Performance)
        best_instance_per_region AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY provider, gpu_type, pricing_model, region
                       ORDER BY gpu_count DESC, records DESC
                   ) as instance_rn
            FROM provider_gpu_summary
        ),
        region_summary AS (
            SELECT provider, gpu_type, pricing_model, region, avg_per_gpu_price
            FROM best_instance_per_region
            WHERE instance_rn = 1
        ),
        ranked_regions AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY provider, gpu_type, pricing_model
                       ORDER BY
                           CASE
                               WHEN region = 'us-east-1' THEN 1
                               WHEN region = 'us-east-2' THEN 2
                               WHEN region LIKE '%us-east%' THEN 3
                               WHEN region = 'us-west-2' THEN 4
                               WHEN region LIKE '%us-west%' THEN 5
                               WHEN region LIKE '%east-us%' OR region = 'eastus' THEN 3
                               WHEN region LIKE '%europe%' THEN 6
                               ELSE 7
                           END
                   ) as rn
            FROM region_summary
        )
        SELECT provider, gpu_type, pricing_model, avg_per_gpu_price
        FROM ranked_regions
        WHERE rn = 1
        ORDER BY provider, gpu_type
        """

        cursor.execute(query)
        rows = cursor.fetchall()

        # Build matrix: provider -> gpu_type -> {on_demand, contract}
        matrix = defaultdict(lambda: defaultdict(dict))
        all_providers = set()

        for provider, gpu_type, pricing_model, price in rows:
            if price and price > 0 and price < 50:
                # Normalize GPU types
                if gpu_type == 'B200_SXM':
                    gpu_type = 'B200'
                elif gpu_type in ['H100_SXM', 'H100_PCIe']:
                    gpu_type = 'H100'
                elif gpu_type == 'H200_SXM':
                    gpu_type = 'H200'
                elif gpu_type == 'B300_SXM':
                    gpu_type = 'B300'

                all_providers.add(provider)
                if pricing_model == 'on_demand':
                    if 'on_demand' not in matrix[provider][gpu_type]:
                        matrix[provider][gpu_type]['on_demand'] = price
                elif pricing_model not in ('on_demand',):
                    if 'contract' not in matrix[provider][gpu_type]:
                        matrix[provider][gpu_type]['contract'] = price

        conn.close()

        # Define GPU columns in standardized priority order (matching daily_summary_v3.py)
        # MI355X goes right after B200 as the latest AMD GPU
        gpu_columns_priority = ['GB300', 'B300', 'GB200', 'B200', 'MI355X', 'H200', 'MI325X', 'H100', 'MI300X', 'GH200', 'A100', 'L40S']
        # Filter to GPUs that have data
        gpu_columns = [g for g in gpu_columns_priority if any(g in matrix[p] for p in all_providers)]

        # Organize providers: T1 (CSPs) first, then T2 with Verda/CoreWeave first, then alphabetical
        t1_providers = [p for p in ['aws', 'azure', 'gcp', 'oci'] if p in all_providers]
        t2_priority = ['verda', 'coreweave', 'lambda', 'crusoe']  # Featured T2 providers first
        t2_priority_present = [p for p in t2_priority if p in all_providers and p not in t1_providers]
        t2_other = sorted([p for p in all_providers if p not in t1_providers and p not in t2_priority])
        t2_providers = t2_priority_present + t2_other
        all_provider_list = t1_providers + t2_providers

        # Calculate best prices per GPU for color coding
        gpu_best_prices = {}
        for gpu in gpu_columns:
            prices = []
            for provider in all_provider_list:
                if gpu in matrix[provider] and 'on_demand' in matrix[provider][gpu]:
                    prices.append(matrix[provider][gpu]['on_demand'])
            if prices:
                sorted_prices = sorted(prices)
                gpu_best_prices[gpu] = {
                    'best': sorted_prices[0] if len(sorted_prices) > 0 else None,
                    'second': sorted_prices[1] if len(sorted_prices) > 1 else None,
                    'third': sorted_prices[2] if len(sorted_prices) > 2 else None,
                }

        # Generate compact HTML table
        html = f"""
        <div style="margin: 15px 0; padding: 12px; background: #f8f9fa; border-radius: 4px; border-left: 3px solid #3498db;">
            <strong style="color: #2c3e50; font-size: 12px;">GPU Pricing Matrix</strong>
            <span style="color: #666; font-size: 11px; margin-left: 10px;">On-demand pricing shown (contract fallback in grey) · $/GPU/hour · Scroll down for provider details</span>
        </div>
        <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid #dee2e6; font-size: 11px; margin-bottom: 20px;">
            <thead>
                <tr style="background: #2c3e50;">
                    <th style="padding: 8px; text-align: left; color: white; font-size: 10px; font-weight: 600; border: 1px solid #2c3e50; min-width: 100px;">Provider</th>
        """

        # Add GPU column headers
        for gpu in gpu_columns:
            html += f'<th style="padding: 8px; text-align: center; color: white; font-size: 10px; font-weight: 600; border: 1px solid #2c3e50; min-width: 65px;">{gpu}</th>'

        html += """
                </tr>
            </thead>
            <tbody>
        """

        # Add provider rows
        for i, provider in enumerate(all_provider_list):
            is_t1 = provider in t1_providers
            tier_badge = '<span style="background:#3498db;color:white;padding:1px 4px;border-radius:2px;font-size:8px;margin-left:4px;">T1</span>' if is_t1 else ''
            row_bg = '#f8f9fa' if i % 2 == 0 else '#ffffff'

            # Add separator row after T1 providers
            if i == len(t1_providers) and len(t1_providers) > 0:
                html += f'<tr><td colspan="{len(gpu_columns) + 1}" style="background:#e9ecef;padding:4px 8px;font-size:9px;color:#666;border:1px solid #dee2e6;"><strong>GPU Cloud Providers</strong></td></tr>'

            html += f'<tr style="background:{row_bg};">'
            html += f'<td style="padding: 6px 8px; border: 1px solid #dee2e6; font-weight: 500; color: #2c3e50;">{get_provider_display_name(provider)}{tier_badge}</td>'

            for gpu in gpu_columns:
                cell_content = '—'
                cell_style = 'color: #ccc;'
                cell_bg = ''

                if gpu in matrix[provider]:
                    gpu_data = matrix[provider][gpu]
                    if 'on_demand' in gpu_data:
                        price = gpu_data['on_demand']
                        cell_content = f'${price:.2f}'
                        # Color code based on ranking within this GPU column
                        best = gpu_best_prices.get(gpu, {})
                        if best.get('best') and price <= best['best'] * 1.01:  # Within 1% of best
                            cell_style = 'color: #155724; font-weight: 600;'
                            cell_bg = 'background: #d4edda;'  # Light green
                        elif best.get('second') and price <= best['second'] * 1.01:
                            cell_style = 'color: #1e7e34; font-weight: 500;'
                            cell_bg = 'background: #e8f5e9;'  # Very light green
                        elif best.get('third') and price <= best['third'] * 1.01:
                            cell_style = 'color: #28a745; font-weight: 500;'
                            cell_bg = ''
                        else:
                            cell_style = 'color: #2c3e50; font-weight: 500;'
                    elif 'contract' in gpu_data:
                        price = gpu_data['contract']
                        cell_content = f'<span style="color:#888;">${price:.2f}*</span>'
                        cell_style = ''

                html += f'<td style="padding: 6px 8px; border: 1px solid #dee2e6; text-align: center; {cell_bg} {cell_style}">{cell_content}</td>'

            html += '</tr>'

        html += """
            </tbody>
        </table>
        <div style="font-size: 10px; color: #666; margin-top: 5px; margin-bottom: 20px;">
            <span style="background:#d4edda;padding:2px 6px;border-radius:2px;">Green</span> = Best 1-3 prices per GPU &nbsp;|&nbsp;
            <span style="color:#888;">*</span> Contract/reserved pricing (no on-demand available)
        </div>
        """

        return html, matrix

    def generate_matrix_slide(self):
        """Generate the comprehensive pricing matrix with all providers"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # Build exclusion clause for excluded providers (from config/collector_status.py)
        excluded_list = ', '.join(f"'{p}'" for p in EXCLUDED_PROVIDERS)

        # Get pricing data using EXACT same logic as daily report - AVG prices from best regions
        query = f"""
        WITH provider_gpu_summary AS (
            SELECT
                provider,
                gpu_type,
                normalized_pricing_model as pricing_model,
                region,
                COUNT(*) as records,
                AVG(price_per_gpu_usd) as avg_per_gpu_price,
                MIN(price_per_gpu_usd) as min_per_gpu_price,
                COUNT(DISTINCT instance_type) as instances_with_gpu
            FROM normalized_pricing
            WHERE snapshot_date >= date('now', '-7 days')
                AND gpu_type IS NOT NULL
                AND gpu_type != 'None'
                AND price_per_gpu_usd > 0
                AND price_per_gpu_usd < 100  -- Filter out obvious errors
                AND provider NOT IN ({excluded_list})  -- Exclude providers with data quality issues
            GROUP BY provider, gpu_type, normalized_pricing_model, region
        ),
        ranked_regions AS (
            SELECT *,
                   -- Region priority: US East > US West > Europe > Asia > Others (same as daily report)
                   ROW_NUMBER() OVER (
                       PARTITION BY provider, gpu_type, pricing_model 
                       ORDER BY
                           CASE -- Prioritize by region importance (us-east-1 > us-east-2 > other regions)
                               WHEN region = 'us-east-1' THEN 1  -- Virginia (primary)
                               WHEN region = 'us-east-2' THEN 2  -- Ohio (secondary)
                               WHEN region LIKE '%us-east%' OR region LIKE '%useast%' THEN 3  -- Other us-east
                               WHEN region = 'us-west-2' THEN 4  -- Oregon (primary west)
                               WHEN region = 'us-west-1' THEN 5  -- California (secondary west)
                               WHEN region LIKE '%us-west%' OR region LIKE '%uswest%' THEN 6  -- Other us-west
                               WHEN region LIKE '%east-us%' OR region = 'eastus' THEN 3  -- Azure East US
                               WHEN region LIKE '%west-us%' OR region = 'westus' THEN 6  -- Azure West US
                               WHEN region LIKE '%europe%' OR region LIKE '%eu-%' THEN 7
                               WHEN region LIKE '%asia%' OR region LIKE '%ap-%' THEN 8
                               ELSE 9
                           END,
                           records DESC -- Within same priority, prefer regions with more data
                   ) as rn
            FROM provider_gpu_summary
        )
        SELECT 
            provider,
            gpu_type,
            pricing_model,
            region,
            avg_per_gpu_price as min_price  -- Using AVG like daily report, aliased as min_price for compatibility
        FROM ranked_regions
        WHERE rn = 1  -- Take highest priority region for each gpu/pricing combo
        ORDER BY provider, gpu_type, 
            CASE pricing_model 
                WHEN 'on_demand' THEN 1
                WHEN 'spot' THEN 2
                WHEN 'reserved_1yr' THEN 3
                WHEN 'reserved_3yr' THEN 4
                ELSE 5
            END
        """
        
        cursor.execute(query)
        rows = cursor.fetchall()
        
        # Build matrix data
        matrix = defaultdict(lambda: defaultdict(dict))
        all_providers = set()
        regions_used = defaultdict(set)
        
        for provider, gpu_type, pricing_model, region, price in rows:
            if price and price > 0 and price < 50:  # Reasonable price range
                # Combine B200_SXM with B200
                if gpu_type == 'B200_SXM':
                    gpu_type = 'B200'
                    
                # Track if this is H100_PCIe for double asterisk
                is_h100_pcie = (gpu_type == 'H100_PCIe')
                
                # Combine H100 variants
                if gpu_type in ['H100_SXM', 'H100_PCIe', 'H100']:
                    gpu_type = 'H100'
                    
                all_providers.add(provider)
                if pricing_model == 'on_demand':
                    # Use the price from best region (already selected by query)
                    if 'on_demand' not in matrix[gpu_type][provider]:
                        matrix[gpu_type][provider]['on_demand'] = price
                        matrix[gpu_type][provider]['region'] = region
                        regions_used[provider].add(region)
                        # Mark if this is H100_PCIe for double asterisk
                        if is_h100_pcie:
                            matrix[gpu_type][provider]['h100_pcie'] = True
                elif pricing_model in ['spot', 'reserved_1yr', 'reserved_3yr']:
                    if 'contract' not in matrix[gpu_type][provider]:
                        matrix[gpu_type][provider]['contract'] = price
                        matrix[gpu_type][provider]['contract_type'] = pricing_model
                        # Mark if this is H100_PCIe for double asterisk
                        if is_h100_pcie:
                            matrix[gpu_type][provider]['h100_pcie_contract'] = True
        
        # Organize providers
        t1_active = [p for p in self.t1_providers if p in all_providers]
        t2_active = sorted([p for p in all_providers if p not in self.t1_providers])
        
        # Select GPUs to display (prioritized)
        display_gpus = []
        for category, gpu_list in self.gpu_hierarchy.items():
            for gpu in gpu_list:
                if gpu in matrix and len(display_gpus) < 30:  # Increased limit to ensure all GPUs
                    display_gpus.append((category, gpu))
        
        # Ensure Trainium and Inferentia are included in AI ASICs
        for gpu in ['Trainium_v1', 'Trainium_v2', 'Inferentia_2']:
            if gpu in matrix and not any(g == gpu for c, g in display_gpus):
                display_gpus.append(('AI ASICs', gpu))
        
        # Generate HTML with black background
        html = """
        <html>
        <head>
            <style>
                body { 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
                    margin: 0; 
                    padding: 0; 
                    background: #000000;
                    color: #ffffff;
                }
                .slide { 
                    background: #0a0a0a;
                    padding: 25px;
                    padding-bottom: 60px;  /* More space at bottom */
                    max-width: 1920px;
                    margin: 0 auto;
                    min-height: 1080px;
                }
                h1 { 
                    color: #ffffff;
                    font-size: 32px;
                    margin: 0 0 5px 0;
                    font-weight: 300;
                    letter-spacing: -0.5px;
                }
                .subtitle {
                    color: #888888;
                    font-size: 14px;
                    margin-bottom: 25px;
                }
                .matrix-container {
                    overflow-x: auto;
                    margin: 20px 0;
                }
                table {
                    width: 100%;
                    border-collapse: separate;
                    border-spacing: 1px;
                    background: #1a1a1a;
                }
                th {
                    background: #1a1a1a;
                    color: #ffffff;
                    padding: 8px 4px;
                    font-size: 11px;
                    font-weight: 500;
                    text-align: center;
                    white-space: nowrap;
                    border-right: 1px solid #333;
                }
                th.rotate {
                    height: 100px;
                    white-space: nowrap;
                    vertical-align: bottom;
                }
                th.rotate > div {
                    transform: rotate(-70deg);
                    width: 30px;
                }
                th.rotate > div > span {
                    padding: 5px 10px;
                }
                .category-header {
                    background: rgba(26, 44, 68, 0.6) !important;  /* Darker blue with transparency */
                    color: #cccccc;  /* Slightly dimmer text */
                    font-weight: 500;  /* Less bold */
                    text-align: left;
                    padding-left: 15px;
                    font-size: 12px;
                }
                .gpu-name {
                    background: #1a1a1a;
                    color: #ffffff;
                    padding: 6px 10px;
                    font-size: 12px;
                    font-weight: 500;
                    text-align: left;
                    border-right: 2px solid #333;
                    white-space: nowrap;
                }
                td {
                    padding: 4px;
                    text-align: center;
                    font-size: 11px;
                    background: #0a0a0a;
                    position: relative;
                    min-width: 45px;
                    height: 28px;
                }
                .price-cell {
                    position: relative;
                    font-weight: 600;
                }
                .t1-divider {
                    border-right: 3px solid #2a4a7c !important;
                }
                .on-demand {
                    color: #ffffff;
                    font-size: 12px;
                }
                .contract {
                    color: #666666;
                    font-size: 10px;
                    position: absolute;
                    bottom: 2px;
                    right: 2px;
                }
                .contract-only {
                    background: #2a2a2a !important;
                    color: #666666;
                }
                /* Text-based coloring instead of background */
                .rank-1 .on-demand { color: #00ff00 !important; font-weight: 700; }
                .rank-2 .on-demand { color: #40ff00 !important; font-weight: 700; }
                .rank-3 .on-demand { color: #80ff00 !important; font-weight: 600; }
                .rank-4 .on-demand { color: #bfff00 !important; font-weight: 600; }
                .rank-5 .on-demand { color: #ffff00 !important; font-weight: 600; }
                .rank-6 .on-demand { color: #ffbf00 !important; font-weight: 600; }
                .rank-7 .on-demand { color: #ff8000 !important; font-weight: 600; }
                .rank-8 .on-demand { color: #ff4000 !important; font-weight: 700; }
                .rank-9 .on-demand { color: #ff0000 !important; font-weight: 700; }
                .rank-10 .on-demand { color: #cc0000 !important; font-weight: 700; }
                .no-data { 
                    background: #1a1a1a !important;
                    color: #333333;
                }
                .t1-section {
                    border-right: 3px solid #2a4a7c;
                }
                /* Keep cell backgrounds dark */
                .price-cell {
                    background: #0a0a0a !important;
                }
                .legend {
                    margin-top: 20px;
                    padding: 15px;
                    background: #1a1a1a;
                    border-radius: 4px;
                    display: flex;
                    gap: 30px;
                    align-items: center;
                    flex-wrap: wrap;
                }
                .legend-item {
                    display: flex;
                    align-items: center;
                    gap: 8px;
                    font-size: 12px;
                    color: #cccccc;
                }
                .legend-box {
                    width: 20px;
                    height: 20px;
                    border: 1px solid #333;
                }
                .footer-notes {
                    margin-top: 20px;
                    padding: 15px;
                    background: #0a0a0a;
                    border-top: 1px solid #333;
                    font-size: 11px;
                    color: #666666;
                    line-height: 1.6;
                }
                .stats-bar {
                    display: flex;
                    gap: 30px;
                    margin: 20px 0;
                    padding: 15px;
                    background: #1a1a1a;
                    border-radius: 4px;
                }
                .stat {
                    flex: 1;
                    text-align: center;
                }
                .stat-value {
                    font-size: 28px;
                    font-weight: 300;
                    color: #0099ff;
                }
                .stat-label {
                    font-size: 11px;
                    color: #666666;
                    margin-top: 5px;
                    text-transform: uppercase;
                    letter-spacing: 1px;
                }
            </style>
        </head>
        <body>
            <div class="slide">
                <h1>GPU Cloud Pricing Intelligence Matrix</h1>
                <div class="subtitle">""" + datetime.now().strftime('%B %d, %Y') + """ · Tier 1 CSPs + """ + str(len(t2_active)) + """ GPU Cloud Providers · On-Demand + Contract Pricing</div>
                
                <div class="stats-bar">
                    <div class="stat">
                        <div class="stat-value">""" + str(len(t1_active)) + """</div>
                        <div class="stat-label">T1 CSPs</div>
                    </div>
                    <div class="stat">
                        <div class="stat-value">""" + str(len(t2_active)) + """</div>
                        <div class="stat-label">T2 Providers</div>
                    </div>
                    <div class="stat">
                        <div class="stat-value">""" + str(len(display_gpus)) + """</div>
                        <div class="stat-label">GPU Models</div>
                    </div>
                    <div class="stat">
                        <div class="stat-value">""" + str(sum(len(providers) for providers in matrix.values())) + """</div>
                        <div class="stat-label">Price Points</div>
                    </div>
                </div>
                
                <div class="matrix-container">
                    <table>
                        <thead>
                            <tr>
                                <th style="width: 150px;">GPU Model</th>
        """
        
        # Add T1 headers
        for provider in t1_active:
            divider_class = ' t1-divider' if provider == 'coreweave' else ''
            html += f'<th class="rotate t1-section{divider_class}"><div><span>{provider.upper()}</span></div></th>'
        
        # Add T2 headers (vertical)
        for provider in t2_active:  # Show all providers
            label = provider.replace('_', ' ').title()
            if len(label) > 12:
                label = label[:12]
            html += f'<th class="rotate"><div><span>{label}</span></div></th>'
        
        html += """
                            </tr>
                        </thead>
                        <tbody>
        """
        
        # Add GPU rows by category
        current_category = None
        for category, gpu in display_gpus:
            # Add category header
            if category != current_category:
                html += f"""
                            <tr>
                                <td colspan="{len(t1_active) + len(t2_active) + 1}" class="category-header">{category.upper()}</td>
                            </tr>
                """
                current_category = category
            
            # Get prices for ranking (row-based) - ONLY on-demand prices
            row_prices = []
            for provider in t1_active + t2_active:
                if provider in matrix[gpu] and 'on_demand' in matrix[gpu][provider]:
                    row_prices.append(matrix[gpu][provider]['on_demand'])
            
            # Calculate rank thresholds for this row - ensure proper distribution
            rank_thresholds = []
            if row_prices and len(row_prices) > 1:
                row_prices_sorted = sorted(row_prices)
                # Create 10 buckets with proper distribution
                for i in range(10):
                    # Use percentile-based distribution
                    percentile = (i + 1) * 10  # 10%, 20%, ..., 100%
                    idx = max(0, min(int(len(row_prices_sorted) * percentile / 100) - 1, len(row_prices_sorted) - 1))
                    rank_thresholds.append(row_prices_sorted[idx])
            elif row_prices:  # Only one price
                rank_thresholds = [row_prices[0]] * 10
            
            html += f"""
                            <tr>
                                <td class="gpu-name">{gpu}</td>
            """
            
            # Add T1 prices
            for provider in t1_active:
                cell_content = ''
                cell_class = 'no-data'
                
                if provider in matrix[gpu]:
                    if 'on_demand' in matrix[gpu][provider]:
                        price = matrix[gpu][provider]['on_demand']
                        # Get rank for this price in this row
                        if row_prices and len(row_prices) > 1:
                            # Find which decile this price falls into
                            rank = 1
                            for i, threshold in enumerate(rank_thresholds):
                                if price <= threshold:
                                    rank = i + 1
                                    break
                            else:
                                rank = 10
                            cell_class = f'rank-{min(rank, 10)}'
                        elif row_prices:  # Single price - make it median
                            cell_class = 'rank-5'
                        else:
                            cell_class = 'no-data'
                        
                        # Check if this is H100_PCIe data (needs double asterisk)
                        asterisk = '**' if gpu == 'H100' and matrix[gpu][provider].get('h100_pcie', False) else ''
                        cell_content = f'<span class="on-demand">${price:.2f}{asterisk}</span>'
                        # Don't show contract when on-demand exists
                    elif 'contract' in matrix[gpu][provider]:
                        # Contract only - show in grey, no ranking
                        contract_price = matrix[gpu][provider]['contract']
                        # Check if this is H100_PCIe data (needs double asterisk)
                        asterisk = '**' if gpu == 'H100' and matrix[gpu][provider].get('h100_pcie_contract', False) else '*'
                        cell_content = f'<span style="color: #666666;">${contract_price:.2f}{asterisk}</span>'
                        cell_class = 'contract-only'
                
                # Add divider after CoreWeave (last T1 provider)
                divider_class = ' t1-divider' if provider == 'coreweave' else ''
                html += f'<td class="price-cell {cell_class} t1-section{divider_class}">{cell_content if cell_content else "-"}</td>'
            
            # Add T2 prices
            for provider in t2_active:
                cell_content = ''
                cell_class = 'no-data'
                
                if provider in matrix[gpu]:
                    if 'on_demand' in matrix[gpu][provider]:
                        price = matrix[gpu][provider]['on_demand']
                        # Get rank for this price in this row
                        if row_prices and len(row_prices) > 1:
                            # Find which decile this price falls into
                            rank = 1
                            for i, threshold in enumerate(rank_thresholds):
                                if price <= threshold:
                                    rank = i + 1
                                    break
                            else:
                                rank = 10
                            cell_class = f'rank-{min(rank, 10)}'
                        elif row_prices:  # Single price - make it median
                            cell_class = 'rank-5'
                        else:
                            cell_class = 'no-data'
                        
                        # Check if this is H100_PCIe data (needs double asterisk)
                        asterisk = '**' if gpu == 'H100' and matrix[gpu][provider].get('h100_pcie', False) else ''
                        cell_content = f'<span class="on-demand">${price:.2f}{asterisk}</span>'
                        # Don't show contract when on-demand exists
                    elif 'contract' in matrix[gpu][provider]:
                        # Contract only - show in grey, no ranking
                        contract_price = matrix[gpu][provider]['contract']
                        # Check if this is H100_PCIe data (needs double asterisk)
                        asterisk = '**' if gpu == 'H100' and matrix[gpu][provider].get('h100_pcie_contract', False) else '*'
                        cell_content = f'<span style="color: #666666;">${contract_price:.2f}{asterisk}</span>'
                        cell_class = 'contract-only'
                
                html += f'<td class="price-cell {cell_class}">{cell_content if cell_content else "-"}</td>'
            
            html += """
                            </tr>
            """
        
        html += """
                        </tbody>
                    </table>
                </div>
                
                <div class="legend">
                    <div class="legend-item">
                        <span style="color: #00ff00; font-weight: 700; font-size: 18px;">●</span>
                        <span>Lowest 10% (Best Price)</span>
                    </div>
                    <div class="legend-item">
                        <span style="color: #ffff00; font-weight: 600; font-size: 18px;">●</span>
                        <span>Median Price</span>
                    </div>
                    <div class="legend-item">
                        <span style="color: #cc0000; font-weight: 700; font-size: 18px;">●</span>
                        <span>Highest 10%</span>
                    </div>
                    <div class="legend-item">
                        <div class="legend-box no-data"></div>
                        <span>Not Available</span>
                    </div>
                    <div class="legend-item" style="margin-left: auto;">
                        <span style="color: #666666;">* Contract/Reserved pricing (grey text)</span>
                    </div>
                </div>
                
                <div class="footer-notes">
                    <strong>Data Intelligence Notes:</strong><br>
        """
        
        # Add region information for major CSPs
        for provider in t1_active:
            if provider in regions_used and regions_used[provider]:
                regions_list = list(regions_used[provider])[:3]  # Top 3 regions
                html += f"• {provider.upper()}: {', '.join(regions_list)}<br>"
        
        html += """
                    <br>
                    <strong>Methodology:</strong> Pricing shown as $/GPU/hour. On-demand pricing in white, contract/reserved in grey with asterisk. 
                    Color ranking is row-relative (per GPU type) for accurate cross-provider comparison. 
                    Data collected """ + datetime.now().strftime('%B %d, %Y') + """ from """ + str(len(all_providers)) + """ providers.
                </div>
            </div>
        </body>
        </html>
        """
        
        conn.close()
        return html, matrix
    
    def generate_trend_analysis(self):
        """Generate trend analysis slide"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Get price movements
        query = """
        WITH current_week AS (
            SELECT 
                provider,
                gpu_type,
                MIN(CASE 
                    WHEN price_type = 'per_gpu' THEN price
                    WHEN gpu_count > 0 THEN price / gpu_count
                    ELSE price
                END) as price
            FROM pricing_history
            WHERE DATE(snapshot_date) >= DATE('now', '-7 days')
            AND pricing_model = 'on_demand'
            AND gpu_type IS NOT NULL
            AND price > 0
            GROUP BY provider, gpu_type
        ),
        previous_week AS (
            SELECT 
                provider,
                gpu_type,
                MIN(CASE 
                    WHEN price_type = 'per_gpu' THEN price
                    WHEN gpu_count > 0 THEN price / gpu_count
                    ELSE price
                END) as price
            FROM pricing_history
            WHERE DATE(snapshot_date) BETWEEN DATE('now', '-14 days') AND DATE('now', '-8 days')
            AND pricing_model = 'on_demand'
            AND gpu_type IS NOT NULL
            AND price > 0
            GROUP BY provider, gpu_type
        )
        SELECT 
            c.provider,
            c.gpu_type,
            c.price as current_price,
            p.price as previous_price,
            ROUND(((c.price - p.price) / p.price * 100), 1) as change_pct
        FROM current_week c
        JOIN previous_week p ON c.provider = p.provider AND c.gpu_type = p.gpu_type
        WHERE ABS((c.price - p.price) / p.price) > 0.01
        ORDER BY ABS(change_pct) DESC
        LIMIT 50
        """
        
        cursor.execute(query)
        movements = cursor.fetchall()
        
        # Categorize movements
        increases = []
        decreases = []
        
        for provider, gpu_type, current, previous, change in movements:
            if change > 0:
                increases.append((provider, gpu_type, current, previous, change))
            else:
                decreases.append((provider, gpu_type, current, previous, change))
        
        # Generate HTML
        html = """
        <html>
        <head>
            <style>
                body { 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
                    margin: 0; 
                    padding: 0; 
                    background: #000000;
                    color: #ffffff;
                }
                .slide { 
                    background: #0a0a0a;
                    padding: 25px;
                    padding-bottom: 60px;  /* More space at bottom */
                    max-width: 1920px;
                    margin: 0 auto;
                    min-height: 1080px;
                }
                h1 { 
                    color: #ffffff;
                    font-size: 32px;
                    margin: 0 0 5px 0;
                    font-weight: 300;
                    letter-spacing: -0.5px;
                }
                .subtitle {
                    color: #888888;
                    font-size: 14px;
                    margin-bottom: 25px;
                }
                .movement-grid {
                    display: grid;
                    grid-template-columns: 1fr 1fr;
                    gap: 30px;
                    margin: 30px 0;
                }
                .movement-section {
                    background: #1a1a1a;
                    padding: 20px;
                    border-radius: 4px;
                }
                .section-title {
                    font-size: 18px;
                    font-weight: 500;
                    margin-bottom: 20px;
                    padding-bottom: 10px;
                    border-bottom: 2px solid;
                }
                .increases-title {
                    color: #ff4444;
                    border-color: #ff4444;
                }
                .decreases-title {
                    color: #44ff44;
                    border-color: #44ff44;
                }
                .movement-item {
                    display: flex;
                    justify-content: space-between;
                    align-items: center;
                    padding: 10px 0;
                    border-bottom: 1px solid #333;
                }
                .movement-item:last-child {
                    border-bottom: none;
                }
                .gpu-info {
                    flex: 1;
                }
                .gpu-model {
                    font-weight: 500;
                    color: #ffffff;
                    font-size: 14px;
                }
                .provider-info {
                    font-size: 11px;
                    color: #666666;
                    margin-top: 2px;
                }
                .price-info {
                    text-align: right;
                }
                .price-change {
                    font-size: 14px;
                    font-weight: 600;
                }
                .price-values {
                    font-size: 11px;
                    color: #888888;
                    margin-top: 2px;
                }
                .increase { color: #ff4444; }
                .decrease { color: #44ff44; }
                .summary-stats {
                    display: flex;
                    gap: 40px;
                    margin: 30px 0;
                    padding: 20px;
                    background: #1a1a1a;
                    border-radius: 4px;
                    justify-content: center;
                }
                .summary-stat {
                    text-align: center;
                }
                .stat-number {
                    font-size: 48px;
                    font-weight: 300;
                    color: #0099ff;
                }
                .stat-desc {
                    font-size: 12px;
                    color: #666666;
                    margin-top: 5px;
                    text-transform: uppercase;
                    letter-spacing: 1px;
                }
            </style>
        </head>
        <body>
            <div class="slide">
                <h1>GPU Market Price Movements</h1>
                <div class="subtitle">Week-over-Week Analysis · """ + datetime.now().strftime('%B %d, %Y') + """</div>
                
                <div class="summary-stats">
                    <div class="summary-stat">
                        <div class="stat-number increase">""" + str(len(increases)) + """</div>
                        <div class="stat-desc">Price Increases</div>
                    </div>
                    <div class="summary-stat">
                        <div class="stat-number decrease">""" + str(len(decreases)) + """</div>
                        <div class="stat-desc">Price Decreases</div>
                    </div>
                    <div class="summary-stat">
                        <div class="stat-number">""" + str(len(set(m[1] for m in movements))) + """</div>
                        <div class="stat-desc">GPUs Affected</div>
                    </div>
                </div>
                
                <div class="movement-grid">
                    <div class="movement-section">
                        <div class="section-title increases-title">Price Increases</div>
        """
        
        # Add top increases
        for provider, gpu, current, previous, change in sorted(increases, key=lambda x: x[4], reverse=True)[:10]:
            tier = 'T1' if provider in self.t1_providers else 'T2'
            html += f"""
                        <div class="movement-item">
                            <div class="gpu-info">
                                <div class="gpu-model">{gpu}</div>
                                <div class="provider-info">{provider} ({tier})</div>
                            </div>
                            <div class="price-info">
                                <div class="price-change increase">+{change:.1f}%</div>
                                <div class="price-values">${previous:.2f} → ${current:.2f}</div>
                            </div>
                        </div>
            """
        
        html += """
                    </div>
                    <div class="movement-section">
                        <div class="section-title decreases-title">Price Decreases</div>
        """
        
        # Add top decreases
        for provider, gpu, current, previous, change in sorted(decreases, key=lambda x: x[4])[:10]:
            tier = 'T1' if provider in self.t1_providers else 'T2'
            html += f"""
                        <div class="movement-item">
                            <div class="gpu-info">
                                <div class="gpu-model">{gpu}</div>
                                <div class="provider-info">{provider} ({tier})</div>
                            </div>
                            <div class="price-info">
                                <div class="price-change decrease">{change:.1f}%</div>
                                <div class="price-values">${previous:.2f} → ${current:.2f}</div>
                            </div>
                        </div>
            """
        
        html += """
                    </div>
                </div>
            </div>
        </body>
        </html>
        """
        
        conn.close()
        return html
    
    def generate_executive_insights(self):
        """Generate executive insights slide"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Get key metrics
        metrics_query = """
        SELECT 
            COUNT(DISTINCT provider) as providers,
            COUNT(DISTINCT gpu_type) as gpu_types,
            COUNT(*) as total_records
        FROM pricing_history
        WHERE DATE(snapshot_date) >= DATE('now', '-7 days')
        AND gpu_type IS NOT NULL
        """
        
        cursor.execute(metrics_query)
        providers, gpu_types, total_records = cursor.fetchone()
        
        # Get best prices for key GPUs
        best_prices_query = """
        SELECT 
            gpu_type,
            provider,
            MIN(CASE 
                WHEN price_type = 'per_gpu' THEN price
                WHEN gpu_count > 0 THEN price / gpu_count
                ELSE price
            END) as min_price
        FROM pricing_history
        WHERE DATE(snapshot_date) >= DATE('now', '-7 days')
        AND pricing_model = 'on_demand'
        AND gpu_type IN ('H100_SXM', 'H100', 'A100', 'H200', 'B200', 'MI300X', 'L40S')
        AND price > 0
        GROUP BY gpu_type
        ORDER BY gpu_type
        """
        
        cursor.execute(best_prices_query)
        best_prices = cursor.fetchall()
        
        html = """
        <html>
        <head>
            <style>
                body { 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif;
                    margin: 0; 
                    padding: 0; 
                    background: #000000;
                    color: #ffffff;
                }
                .slide { 
                    background: #0a0a0a;
                    padding: 25px;
                    padding-bottom: 60px;  /* More space at bottom */
                    max-width: 1920px;
                    margin: 0 auto;
                    min-height: 1080px;
                }
                h1 { 
                    color: #ffffff;
                    font-size: 32px;
                    margin: 0 0 5px 0;
                    font-weight: 300;
                    letter-spacing: -0.5px;
                }
                .subtitle {
                    color: #888888;
                    font-size: 14px;
                    margin-bottom: 30px;
                }
                .insights-grid {
                    display: grid;
                    grid-template-columns: 2fr 1fr;
                    gap: 30px;
                    margin: 30px 0;
                }
                .key-findings {
                    background: #1a1a1a;
                    padding: 25px;
                    border-radius: 4px;
                }
                .findings-title {
                    font-size: 20px;
                    color: #0099ff;
                    margin-bottom: 20px;
                    font-weight: 500;
                }
                .finding-item {
                    padding: 15px 0;
                    border-bottom: 1px solid #333;
                }
                .finding-item:last-child {
                    border-bottom: none;
                }
                .finding-title {
                    font-size: 16px;
                    color: #ffffff;
                    margin-bottom: 5px;
                    font-weight: 500;
                }
                .finding-detail {
                    font-size: 13px;
                    color: #888888;
                    line-height: 1.5;
                }
                .best-prices {
                    background: #1a1a1a;
                    padding: 25px;
                    border-radius: 4px;
                }
                .prices-title {
                    font-size: 18px;
                    color: #44ff44;
                    margin-bottom: 20px;
                    font-weight: 500;
                }
                .price-item {
                    display: flex;
                    justify-content: space-between;
                    padding: 8px 0;
                    border-bottom: 1px solid #333;
                    font-size: 13px;
                }
                .price-item:last-child {
                    border-bottom: none;
                }
                .gpu-label {
                    color: #ffffff;
                    font-weight: 500;
                }
                .price-value {
                    color: #44ff44;
                    font-weight: 600;
                }
                .provider-label {
                    color: #666666;
                    font-size: 11px;
                    margin-left: 5px;
                }
                .footer-insight {
                    margin-top: 30px;
                    padding: 20px;
                    background: #0066cc;
                    border-radius: 4px;
                    text-align: center;
                }
                .footer-text {
                    font-size: 16px;
                    color: #ffffff;
                    line-height: 1.6;
                }
            </style>
        </head>
        <body>
            <div class="slide">
                <h1>Executive Intelligence Summary</h1>
                <div class="subtitle">GPU Cloud Market Analysis · """ + datetime.now().strftime('%B %d, %Y') + """</div>
                
                <div class="insights-grid">
                    <div class="key-findings">
                        <div class="findings-title">Key Market Intelligence</div>
                        
                        <div class="finding-item">
                            <div class="finding-title">Market Coverage</div>
                            <div class="finding-detail">
                                Tracking """ + str(providers) + """ cloud providers with """ + str(gpu_types) + """ distinct GPU models.
                                """ + str(total_records) + """ pricing data points collected this week.
                            </div>
                        </div>
                        
                        <div class="finding-item">
                            <div class="finding-title">H100 Market Leadership</div>
                            <div class="finding-detail">
                                H100 SXM available from multiple providers with significant price variance.
                                Tier 2 providers offering competitive alternatives to major CSPs.
                            </div>
                        </div>
                        
                        <div class="finding-item">
                            <div class="finding-title">Emerging GPU Technologies</div>
                            <div class="finding-detail">
                                B200 and H200 gaining availability. MI300X showing strong AMD presence.
                                AI ASICs (TPU, Trainium) expanding in specialized workloads.
                            </div>
                        </div>
                        
                        <div class="finding-item">
                            <div class="finding-title">Contract vs On-Demand</div>
                            <div class="finding-detail">
                                Reserved/contract pricing offering 20-60% savings over on-demand.
                                Spot instances providing further 30-70% discounts where available.
                            </div>
                        </div>
                    </div>
                    
                    <div class="best-prices">
                        <div class="prices-title">Best Market Prices</div>
        """
        
        # Add best prices
        for gpu_type, provider, price in best_prices:
            if price and price > 0:
                html += f"""
                        <div class="price-item">
                            <span class="gpu-label">{gpu_type}</span>
                            <span>
                                <span class="price-value">${price:.2f}</span>
                                <span class="provider-label">({provider})</span>
                            </span>
                        </div>
                """
        
        html += """
                    </div>
                </div>
                
                <div class="footer-insight">
                    <div class="footer-text">
                        <strong>Strategic Recommendation:</strong> 
                        Leverage multi-cloud strategy combining T1 CSP reliability with T2 provider cost advantages.
                        Consider reserved/contract pricing for predictable workloads to optimize TCO.
                    </div>
                </div>
            </div>
        </body>
        </html>
        """
        
        conn.close()
        return html
    
    def export_data(self):
        """Export comprehensive data for analysis"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        query = """
        SELECT
            provider,
            CASE WHEN provider IN ('aws','azure','gcp','oci') THEN 'T1' ELSE 'T2' END as tier,
            gpu_type,
            instance_type,
            region,
            pricing_model,
            price,
            price_type,
            gpu_count,
            CASE WHEN gpu_count > 1 THEN 'bundle' ELSE 'single' END as bundle_type,
            CASE
                WHEN price_type = 'per_gpu' THEN price
                WHEN gpu_count > 0 THEN price / gpu_count
                ELSE price
            END as price_per_gpu,
            DATE(snapshot_date) as date
        FROM pricing_history
        WHERE DATE(snapshot_date) >= DATE('now', '-7 days')
        AND gpu_type IS NOT NULL
        ORDER BY tier, provider, gpu_type, price_per_gpu
        """

        cursor.execute(query)

        csv_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_summary_data.csv')
        with open(csv_path, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['Provider', 'Tier', 'GPU Type', 'Instance', 'Region',
                           'Pricing Model', 'Total Price', 'Price Type', 'GPU Count', 'Bundle Type',
                           'Price per GPU/hr', 'Date'])
            writer.writerows(cursor.fetchall())
        
        conn.close()
        return csv_path
    
    def send_summary(self, recipient=os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''):
        """Generate and send enhanced summary"""
        
        print("Generating enhanced executive summary...")
        
        # Generate slides
        matrix_html, matrix_data = self.generate_matrix_slide()
        trends_html = self.generate_trend_analysis()
        insights_html = self.generate_executive_insights()
        
        # Export data
        csv_path = self.export_data()
        
        # Save HTML files
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_1.html'), 'w') as f:
            f.write(matrix_html)
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_2.html'), 'w') as f:
            f.write(trends_html)
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'exec_proposal_3.html'), 'w') as f:
            f.write(insights_html)
        
        print("✅ Enhanced executive summary generated")
        print("   - Matrix slide with all providers")
        print("   - Trend analysis with movements")
        print("   - Executive insights summary")
        print(f"   - Data export: {csv_path}")
        
        return True

def main():
    generator = EnhancedExecutiveSummaryGenerator()
    generator.send_summary()

if __name__ == "__main__":
    main()