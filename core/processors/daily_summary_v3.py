#!/usr/bin/env python3
"""
Outlook-Compatible Daily Summary Email Generator for GPU Pricing Tracker
Fixed for Outlook compatibility with table-based layout and new instances at top
"""

import logging
import os
import sqlite3
import smtplib
import json
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Any, Optional, Tuple
import statistics
import sys

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import config
try:
    from config.pricing_config import get_database_path
except ImportError:
    # Fallback if config not available
    def get_database_path():
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pricing.db")

# Import provider exclusion list from centralized config
try:
    from config.provider_tiers import get_excluded_providers
    EXCLUDED_PROVIDERS = get_excluded_providers()
except ImportError:
    # Fallback if config not available - synced with config/collector_status.py (Jan 9, 2026)
    # NOTE: crusoe, jarvislabs, genesis, cudo, cirrascale were re-enabled in Dec 2025/Jan 2026
    EXCLUDED_PROVIDERS = {
        'sfcompute', 'primeintellect', 'paperspace', 'sesterce',
        'togetherai', 'baseten', 'ibm_cloud'
    }

# Import collector status registry for status table
try:
    from config.collector_status import (
        COLLECTOR_REGISTRY, CollectorStatus, AnalysisStatus,
        get_collector_summary
    )
    COLLECTOR_STATUS_AVAILABLE = True
except ImportError:
    COLLECTOR_STATUS_AVAILABLE = False


def get_provider_display_name(provider: str) -> str:
    """Convert provider internal name to professional display name."""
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


class OutlookCompatibleSummaryGenerator:
    """Outlook-compatible daily summary with table-based layout"""

    # Use centralized exclusion list from config/provider_tiers.py
    # Includes disabled collectors + data quality concerns (updated Dec 10, 2025)
    DISABLED_PROVIDERS = list(EXCLUDED_PROVIDERS)

    # Providers with significant bundle vs single-GPU pricing differences (>10%)
    # Used to display both bundle and single-GPU prices for fair comparison
    BUNDLE_PRICING_PROVIDERS = {
        'gcp': {
            'gpus': ['H100'],
            'pricing_models': ['cud_1yr', 'cud_3yr'],
            'bundle_size': 8,
        },
        'digitalocean': {
            'gpus': ['H100_SXM'],
            'pricing_models': ['on_demand'],
            'bundle_size': 8,
        },
        'aws': {
            'gpus': ['H100_SXM'],
            'pricing_models': ['on_demand', 'spot'],
            'bundle_size': 8,
        },
        'nebius': {
            'gpus': ['B200'],
            'pricing_models': ['on_demand'],
            'bundle_size': 4,
        },
    }

    def __init__(self, db_path: str = None):
        self.db_path = db_path or get_database_path()
        self.logger = logging.getLogger(__name__)

        # Email configuration from environment
        from dotenv import load_dotenv
        load_dotenv()
        _recipients = os.environ.get("EMAIL_RECIPIENTS", "")
        self.email_recipient = _recipients.split(",")[0].strip() if _recipients else ""
        self.email_enabled = True

        # T1 CSP providers
        self.t1_providers = ['aws', 'gcp', 'azure', 'oci']

        # Load configurations
        _gmail = os.environ.get("GMAIL_ADDRESS", "")
        _pw = os.environ.get("GMAIL_APP_PASSWORD", "")
        _oai_key = os.environ.get("OPENAI_API_KEY", "")
        try:
            if _gmail and _pw:
                self.email_config = {
                    'smtp_server': 'smtp.gmail.com',
                    'smtp_port': 587,
                    'smtp_username': _gmail,
                    'smtp_password': _pw
                }
            else:
                self.email_config = None
                self.email_enabled = False

            # Initialize OpenAI client
            if _oai_key:
                from openai import OpenAI
                self.openai_client = OpenAI(api_key=_oai_key)
                self.openai_enabled = True
            else:
                self.openai_enabled = False
            self.logger.info("Email and OpenAI configurations loaded successfully")
        except ImportError as e:
            self.logger.error(f"Configuration import failed: {e}")
            self.email_enabled = False
            self.openai_enabled = False
    
    def get_db_connection(self):
        """Get database connection with proper error handling"""
        try:
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            return conn
        except Exception as e:
            self.logger.error(f"Database connection failed: {e}")
            return None

    def get_disabled_providers_sql(self) -> str:
        """Return SQL exclusion clause for disabled providers"""
        return ', '.join(f"'{p}'" for p in self.DISABLED_PROVIDERS)

    def generate_collector_status_html(self) -> str:
        """Generate HTML table showing collector status from registry"""
        if not COLLECTOR_STATUS_AVAILABLE:
            return ""

        try:
            summary = get_collector_summary()

            # Build compact status table
            html = """
                    <!-- COLLECTOR STATUS -->
                    <tr>
                        <td style="padding: 18px; background-color: #f8f9fa;">
                            <h2 style="margin: 0 0 12px 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #9b59b6; padding-left: 8px;">
                                Collector Status Summary
                            </h2>

                            <!-- Stats Row -->
                            <table width="100%" cellpadding="6" cellspacing="0" border="0" style="margin-bottom: 12px;">
                                <tr>
                                    <td width="20%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 10px;">
                                        <strong style="font-size: 16px; color: #27ae60;">""" + str(summary['enabled_count']) + """</strong><br>
                                        <span style="font-size: 9px; color: #7f8c8d; text-transform: uppercase;">Enabled</span>
                                    </td>
                                    <td width="20%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 10px;">
                                        <strong style="font-size: 16px; color: #e74c3c;">""" + str(summary['disabled_count']) + """</strong><br>
                                        <span style="font-size: 9px; color: #7f8c8d; text-transform: uppercase;">Disabled</span>
                                    </td>
                                    <td width="20%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 10px;">
                                        <strong style="font-size: 16px; color: #3498db;">""" + str(summary['included_in_analysis']) + """</strong><br>
                                        <span style="font-size: 9px; color: #7f8c8d; text-transform: uppercase;">In Analysis</span>
                                    </td>
                                    <td width="20%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 10px;">
                                        <strong style="font-size: 16px; color: #f39c12;">""" + str(summary['excluded_from_analysis']) + """</strong><br>
                                        <span style="font-size: 9px; color: #7f8c8d; text-transform: uppercase;">Excluded</span>
                                    </td>
                                    <td width="20%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 10px;">
                                        <strong style="font-size: 16px; color: #2c3e50;">""" + str(summary['total_collectors']) + """</strong><br>
                                        <span style="font-size: 9px; color: #7f8c8d; text-transform: uppercase;">Total</span>
                                    </td>
                                </tr>
                            </table>

                            <!-- Detailed Table -->
                            <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid #dee2e6; font-size: 10px;">
                                <tr style="background-color: #f1f3f5;">
                                    <th style="padding: 6px; text-align: left; border: 1px solid #dee2e6; font-size: 9px; color: #2c3e50; font-weight: 600;">Collector</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; color: #2c3e50; font-weight: 600;">Status</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; color: #2c3e50; font-weight: 600;">Analysis</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; color: #2c3e50; font-weight: 600;">Tier</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; color: #2c3e50; font-weight: 600;">Last Modified</th>
                                    <th style="padding: 6px; text-align: left; border: 1px solid #dee2e6; font-size: 9px; color: #2c3e50; font-weight: 600;">Notes</th>
                                </tr>
            """

            # Sort collectors by tier then name
            sorted_collectors = sorted(
                COLLECTOR_REGISTRY.items(),
                key=lambda x: (x[1].tier, x[0])
            )

            for name, info in sorted_collectors:
                # Status badge
                if info.status == CollectorStatus.ENABLED:
                    status_badge = '<span style="background: #27ae60; color: white; padding: 2px 6px; border-radius: 3px; font-size: 9px;">ON</span>'
                else:
                    status_badge = '<span style="background: #e74c3c; color: white; padding: 2px 6px; border-radius: 3px; font-size: 9px;">OFF</span>'

                # Analysis badge
                if info.analysis_status == AnalysisStatus.INCLUDED:
                    analysis_badge = '<span style="background: #3498db; color: white; padding: 2px 6px; border-radius: 3px; font-size: 9px;">IN</span>'
                else:
                    analysis_badge = '<span style="background: #f39c12; color: white; padding: 2px 6px; border-radius: 3px; font-size: 9px;">OUT</span>'

                # Tier badge
                tier_colors = {1: '#9b59b6', 2: '#3498db', 3: '#95a5a6'}
                tier_badge = f'<span style="background: {tier_colors.get(info.tier, "#95a5a6")}; color: white; padding: 2px 6px; border-radius: 3px; font-size: 9px;">T{info.tier}</span>'

                # Truncate notes if too long
                notes = info.notes or ''
                if len(notes) > 50:
                    notes = notes[:47] + '...'

                # Row background - highlight disabled or excluded
                row_bg = '#ffffff'
                if info.status == CollectorStatus.DISABLED:
                    row_bg = '#fdf2f2'  # Light red
                elif info.analysis_status == AnalysisStatus.EXCLUDED:
                    row_bg = '#fef9e7'  # Light yellow

                html += f"""
                                <tr style="background-color: {row_bg};">
                                    <td style="padding: 5px; border: 1px solid #dee2e6;"><strong>{info.display_name}</strong></td>
                                    <td style="padding: 5px; text-align: center; border: 1px solid #dee2e6;">{status_badge}</td>
                                    <td style="padding: 5px; text-align: center; border: 1px solid #dee2e6;">{analysis_badge}</td>
                                    <td style="padding: 5px; text-align: center; border: 1px solid #dee2e6;">{tier_badge}</td>
                                    <td style="padding: 5px; text-align: center; border: 1px solid #dee2e6; font-size: 9px;">{info.last_modified}</td>
                                    <td style="padding: 5px; border: 1px solid #dee2e6; font-size: 9px; color: #7f8c8d;">{notes}</td>
                                </tr>
                """

            html += """
                            </table>
                            <p style="margin: 8px 0 0 0; font-size: 9px; color: #7f8c8d; text-align: center;">
                                Source: config/collector_status.py | <span style="background: #27ae60; color: white; padding: 1px 4px; border-radius: 2px;">ON</span> = Enabled
                                <span style="background: #e74c3c; color: white; padding: 1px 4px; border-radius: 2px;">OFF</span> = Disabled
                                <span style="background: #3498db; color: white; padding: 1px 4px; border-radius: 2px;">IN</span> = In Analysis
                                <span style="background: #f39c12; color: white; padding: 1px 4px; border-radius: 2px;">OUT</span> = Excluded
                            </p>
                        </td>
                    </tr>
            """

            return html

        except Exception as e:
            self.logger.error(f"Error generating collector status table: {e}")
            return ""

    def get_new_instances_detailed(self, days_back: int = 2) -> List[Dict[str, Any]]:
        """Get detailed information about new instances"""
        new_instances = []
        
        conn = self.get_db_connection()
        if not conn:
            return new_instances
            
        try:
            cursor = conn.cursor()
            
            # Build exclusion clause for disabled providers
            disabled_list = ', '.join(f"'{p}'" for p in self.DISABLED_PROVIDERS)

            # Get new instances with per-GPU pricing using normalized_pricing view
            cursor.execute(f"""
                SELECT DISTINCT p1.provider, p1.instance_type, p1.gpu_type, p1.region,
                       MIN(p1.price_per_gpu_usd) as min_per_gpu_price,
                       AVG(p1.price_per_gpu_usd) as avg_per_gpu_price,
                       MAX(p1.price_per_gpu_usd) as max_per_gpu_price,
                       MIN(p1.price_total_usd) as min_total_price,
                       AVG(p1.gpu_count) as avg_gpu_count,
                       COUNT(*) as sightings,
                       MAX(p1.snapshot_date) as last_seen
                FROM normalized_pricing p1
                WHERE p1.snapshot_date >= date('now', '-{days_back} days')
                  AND p1.price_per_gpu_usd > 0
                  AND p1.gpu_type IS NOT NULL
                  AND p1.gpu_type != 'None'
                  AND p1.provider NOT IN ({disabled_list})
                  AND NOT EXISTS (
                    SELECT 1 FROM normalized_pricing p2
                    WHERE p2.provider = p1.provider
                      AND p2.instance_type = p1.instance_type
                      AND p2.region = p1.region
                      AND p2.snapshot_date < date('now', '-{days_back} days')
                  )
                GROUP BY p1.provider, p1.instance_type, p1.region
                HAVING COUNT(*) >= 2
                ORDER BY p1.gpu_type, MIN(p1.price_per_gpu_usd)
            """)
            
            rows = cursor.fetchall()
            for row in rows:
                # Validate per-GPU prices to prevent extreme values
                min_per_gpu = row['min_per_gpu_price']
                avg_per_gpu = row['avg_per_gpu_price']
                max_per_gpu = row['max_per_gpu_price']
                
                # Skip if any per-GPU price is unreasonable (> $100/GPU/hr)
                if any(price and price > 100 for price in [min_per_gpu, avg_per_gpu, max_per_gpu]):
                    self.logger.warning(f"Skipping instance with extreme per-GPU price: {row['provider']} {row['instance_type']}")
                    continue
                
                new_instances.append({
                    'provider': row['provider'],
                    'instance_type': row['instance_type'],
                    'gpu_type': row['gpu_type'] or 'Unknown GPU',
                    'region': row['region'],
                    'min_per_gpu_price': min_per_gpu,
                    'avg_per_gpu_price': avg_per_gpu,
                    'max_per_gpu_price': max_per_gpu,
                    'min_total_price': row['min_total_price'],
                    'avg_gpu_count': row['avg_gpu_count'] or 1,
                    'sightings': row['sightings'],
                    'last_seen': row['last_seen']
                })
                
        except Exception as e:
            self.logger.error(f"Error getting new instances: {e}")
        finally:
            conn.close()
            
        return new_instances
    
    def get_provider_summary_data(self, days_back: int = 7) -> List[Dict[str, Any]]:
        """Get provider summary data with GPU-type controlled pricing"""
        providers = []
        
        conn = self.get_db_connection()
        if not conn:
            return providers
            
        try:
            cursor = conn.cursor()

            # Build exclusion clause for disabled providers
            disabled_list = ', '.join(f"'{p}'" for p in self.DISABLED_PROVIDERS)

            # First get provider basic metrics using normalized_pricing view
            cursor.execute(f"""
                WITH provider_metrics AS (
                    SELECT
                        provider,
                        COUNT(DISTINCT instance_type) as unique_instances,
                        COUNT(DISTINCT region) as unique_regions,
                        COUNT(DISTINCT gpu_type) as unique_gpu_types,
                        COUNT(*) as total_records,
                        MAX(snapshot_date) as latest_update,
                        COUNT(DISTINCT snapshot_date) as days_active,
                        GROUP_CONCAT(DISTINCT gpu_type) as gpu_types_list
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-{days_back} days')
                        AND price_per_gpu_usd > 0
                        AND gpu_type IS NOT NULL
                        AND gpu_type != 'None'
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider
                ),
                provider_today AS (
                    SELECT provider, COUNT(*) as records_today
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now')
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider
                )
                SELECT pm.*,
                       COALESCE(pt.records_today, 0) as records_today,
                       CAST(pm.days_active AS FLOAT) / {days_back} as availability_score
                FROM provider_metrics pm
                LEFT JOIN provider_today pt ON pm.provider = pt.provider
                ORDER BY pm.total_records DESC
            """)
            
            provider_rows = cursor.fetchall()
            
            # Get comprehensive provider data with single efficient query per provider
            for row in provider_rows:
                provider_name = row['provider']
                
                # Get GPU pricing split by on-demand and contract/reserved with regions using normalized_pricing
                cursor.execute("""
                    WITH provider_gpu_summary AS (
                        SELECT gpu_type,
                               pricing_model,
                               region,
                               instance_type,
                               MAX(gpu_count) as gpu_count,  -- Get gpu_count for ordering
                               COUNT(*) as records,
                               AVG(price_per_gpu_usd) as avg_per_gpu_price,
                               MIN(price_per_gpu_usd) as min_per_gpu_price
                        FROM normalized_pricing
                        WHERE provider = ?
                            AND snapshot_date >= date('now', '-7 days')
                            AND gpu_type IS NOT NULL
                            AND gpu_type != 'None'
                            AND price_per_gpu_usd > 0
                        GROUP BY gpu_type, pricing_model, region, instance_type
                    ),
                    -- Select best instance per gpu/pricing/region (prefer bundles, then most records)
                    best_instance_per_region AS (
                        SELECT gpu_type, pricing_model, region, instance_type, gpu_count, records, avg_per_gpu_price, min_per_gpu_price,
                               ROW_NUMBER() OVER (
                                   PARTITION BY gpu_type, pricing_model, region
                                   ORDER BY gpu_count DESC, records DESC  -- Prefer multi-GPU bundles
                               ) as instance_rn
                        FROM provider_gpu_summary
                    ),
                    region_summary AS (
                        SELECT gpu_type, pricing_model, region, instance_type, records, avg_per_gpu_price, min_per_gpu_price
                        FROM best_instance_per_region
                        WHERE instance_rn = 1
                    ),
                    ranked_regions AS (
                        SELECT *,
                               -- Region priority: us-east-1 > us-east-2 > other regions
                               CASE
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
                               END as region_priority,
                               ROW_NUMBER() OVER (
                                   PARTITION BY gpu_type, pricing_model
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
                        FROM region_summary
                    )
                    SELECT gpu_type, pricing_model, region, instance_type, records, avg_per_gpu_price, min_per_gpu_price
                    FROM ranked_regions
                    WHERE rn = 1  -- Take highest priority region for each gpu/pricing combo
                    ORDER BY gpu_type, pricing_model
                """, (provider_name,))
                
                gpu_pricing_raw = cursor.fetchall()

                # Organize by GPU type with both on-demand and contract pricing
                gpu_pricing_dict = {}
                for row in gpu_pricing_raw:
                    gpu_type = row[0]  # gpu_type
                    pricing_model_value = row[1]  # pricing_model
                    region = row[2]  # region
                    instance_type = row[3]  # instance_type
                    records = row[4]  # records
                    avg_price = row[5]  # avg_per_gpu_price
                    min_price = row[6]  # min_per_gpu_price

                    if gpu_type not in gpu_pricing_dict:
                        gpu_pricing_dict[gpu_type] = {
                            'gpu_type': gpu_type,
                            'on_demand_price': None,
                            'on_demand_region': None,
                            'on_demand_instance': None,
                            'on_demand_single_price': None,  # Single-GPU on-demand (for fair comparison)
                            'on_demand_single_instance': None,
                            'spot_price': None,
                            'spot_region': None,
                            'spot_instance': None,
                            'spot_single_price': None,  # Single-GPU spot (for fair comparison)
                            'spot_single_instance': None,
                            'contract_price': None,  # Keep for backward compatibility (best overall)
                            'contract_region': None,
                            'contract_instance': None,
                            'contract_1yr_price': None,  # New: 1-year contract (best/bundle)
                            'contract_1yr_region': None,
                            'contract_1yr_instance': None,
                            'contract_1yr_single_price': None,  # Single-GPU contract pricing (for fair comparison)
                            'contract_1yr_single_instance': None,
                            'contract_2yr_price': None,  # 2-year contract (best/bundle)
                            'contract_2yr_region': None,
                            'contract_2yr_instance': None,
                            'contract_2yr_single_price': None,  # Single-GPU 2yr contract pricing
                            'contract_2yr_single_instance': None,
                            'contract_3yr_price': None,  # New: 3-year contract (best/bundle)
                            'contract_3yr_region': None,
                            'contract_3yr_instance': None,
                            'contract_3yr_single_price': None,  # Single-GPU contract pricing (for fair comparison)
                            'contract_3yr_single_instance': None,
                            'capacity_block_price': None,  # AWS Capacity Block pricing
                            'capacity_block_region': None,
                            'capacity_block_instance': None,
                            'total_records': 0,
                            'avg_per_gpu_price': avg_price  # For backward compatibility
                        }
                    
                    if pricing_model_value == 'on_demand':
                        gpu_pricing_dict[gpu_type]['on_demand_price'] = avg_price
                        gpu_pricing_dict[gpu_type]['on_demand_region'] = region
                        gpu_pricing_dict[gpu_type]['on_demand_instance'] = instance_type
                    elif pricing_model_value == 'spot':
                        gpu_pricing_dict[gpu_type]['spot_price'] = avg_price
                        gpu_pricing_dict[gpu_type]['spot_region'] = region
                        gpu_pricing_dict[gpu_type]['spot_instance'] = instance_type
                    elif pricing_model_value == 'capacity_block':
                        # AWS Capacity Block pricing (short-term reserved capacity)
                        gpu_pricing_dict[gpu_type]['capacity_block_price'] = avg_price
                        gpu_pricing_dict[gpu_type]['capacity_block_region'] = region
                        gpu_pricing_dict[gpu_type]['capacity_block_instance'] = instance_type
                    # Handle contract/reserved pricing - dynamically categorize by term
                    elif pricing_model_value not in ['on_demand', 'spot', 'capacity_block']:
                        # Categorize contract by term based on naming patterns
                        is_1yr = False
                        is_2yr = False
                        is_3yr = False

                        # Check if it's a 1-year contract
                        if ('1yr' in pricing_model_value or '1_yr' in pricing_model_value or
                            '_1yr' in pricing_model_value or 'cud_1' in pricing_model_value or
                            '6_month' in pricing_model_value):
                            is_1yr = True

                        # Check if it's a 2-year contract
                        elif ('2yr' in pricing_model_value or '2_yr' in pricing_model_value or
                              '_2yr' in pricing_model_value or 'reserved_2yr' in pricing_model_value or
                              '2_year' == pricing_model_value):
                            is_2yr = True

                        # Check if it's a 3-year contract
                        elif ('3yr' in pricing_model_value or '3_yr' in pricing_model_value or
                              '_3yr' in pricing_model_value or 'cud_3' in pricing_model_value):
                            is_3yr = True

                        # Update 1-year contract price if applicable
                        if is_1yr:
                            if gpu_pricing_dict[gpu_type]['contract_1yr_price'] is None or min_price < gpu_pricing_dict[gpu_type]['contract_1yr_price']:
                                gpu_pricing_dict[gpu_type]['contract_1yr_price'] = min_price
                                gpu_pricing_dict[gpu_type]['contract_1yr_region'] = region
                                gpu_pricing_dict[gpu_type]['contract_1yr_instance'] = instance_type

                        # Update 2-year contract price if applicable
                        if is_2yr:
                            if gpu_pricing_dict[gpu_type]['contract_2yr_price'] is None or min_price < gpu_pricing_dict[gpu_type]['contract_2yr_price']:
                                gpu_pricing_dict[gpu_type]['contract_2yr_price'] = min_price
                                gpu_pricing_dict[gpu_type]['contract_2yr_region'] = region
                                gpu_pricing_dict[gpu_type]['contract_2yr_instance'] = instance_type

                        # Update 3-year contract price if applicable
                        if is_3yr:
                            if gpu_pricing_dict[gpu_type]['contract_3yr_price'] is None or min_price < gpu_pricing_dict[gpu_type]['contract_3yr_price']:
                                gpu_pricing_dict[gpu_type]['contract_3yr_price'] = min_price
                                gpu_pricing_dict[gpu_type]['contract_3yr_region'] = region
                                gpu_pricing_dict[gpu_type]['contract_3yr_instance'] = instance_type

                        # Always update overall contract price (best of any term)
                        if gpu_pricing_dict[gpu_type]['contract_price'] is None or min_price < gpu_pricing_dict[gpu_type]['contract_price']:
                            gpu_pricing_dict[gpu_type]['contract_price'] = min_price
                            gpu_pricing_dict[gpu_type]['contract_region'] = region
                            gpu_pricing_dict[gpu_type]['contract_instance'] = instance_type
                    
                    gpu_pricing_dict[gpu_type]['total_records'] += records

                # Merge GPU variants (e.g., H200_SXM -> H200) for capacity block pricing
                # This ensures H200 capacity block data shows up on the H200 row, not a separate H200_SXM row
                gpu_types_to_merge = {
                    'H200_SXM': 'H200',
                    'H100_SXM': 'H100_SXM',  # Keep H100_SXM separate (explicit preference)
                    'A100_SXM': 'A100_SXM',  # Keep A100_SXM separate (explicit preference)
                }

                for variant_gpu, base_gpu in gpu_types_to_merge.items():
                    if variant_gpu in gpu_pricing_dict and base_gpu in gpu_pricing_dict and variant_gpu != base_gpu:
                        # Merge capacity block pricing from variant into base
                        if gpu_pricing_dict[variant_gpu].get('capacity_block_price'):
                            if not gpu_pricing_dict[base_gpu].get('capacity_block_price'):
                                gpu_pricing_dict[base_gpu]['capacity_block_price'] = gpu_pricing_dict[variant_gpu]['capacity_block_price']
                                gpu_pricing_dict[base_gpu]['capacity_block_region'] = gpu_pricing_dict[variant_gpu]['capacity_block_region']
                                gpu_pricing_dict[base_gpu]['capacity_block_instance'] = gpu_pricing_dict[variant_gpu].get('capacity_block_instance')

                        # Also merge any other pricing if base doesn't have it
                        for pricing_field in ['on_demand_price', 'spot_price', 'contract_1yr_price', 'contract_2yr_price', 'contract_3yr_price']:
                            if gpu_pricing_dict[variant_gpu].get(pricing_field) and not gpu_pricing_dict[base_gpu].get(pricing_field):
                                region_field = pricing_field.replace('_price', '_region')
                                instance_field = pricing_field.replace('_price', '_instance')
                                gpu_pricing_dict[base_gpu][pricing_field] = gpu_pricing_dict[variant_gpu][pricing_field]
                                gpu_pricing_dict[base_gpu][region_field] = gpu_pricing_dict[variant_gpu].get(region_field)
                                gpu_pricing_dict[base_gpu][instance_field] = gpu_pricing_dict[variant_gpu].get(instance_field)

                        # Remove variant from dict (we've merged it)
                        del gpu_pricing_dict[variant_gpu]

                # Get single-GPU pricing for providers with bundle discounts
                # This addresses the issue where bundle pricing (multi-GPU) is much cheaper per-GPU
                # than single-GPU pricing, creating unfair comparisons
                provider_lower = provider_name.lower()
                if provider_lower in self.BUNDLE_PRICING_PROVIDERS:
                    config = self.BUNDLE_PRICING_PROVIDERS[provider_lower]
                    gpu_list = ', '.join(f"'{g}'" for g in config['gpus'])
                    model_list = ', '.join(f"'{m}'" for m in config['pricing_models'])

                    # Try US regions first, then fall back to any region
                    cursor.execute(f"""
                        SELECT gpu_type, pricing_model, MIN(price_per_gpu_usd) as min_price, instance_type
                        FROM normalized_pricing
                        WHERE provider = ?
                            AND snapshot_date >= date('now', '-7 days')
                            AND gpu_type IN ({gpu_list})
                            AND gpu_count = 1  -- Single-GPU instances only
                            AND pricing_model IN ({model_list})
                            AND price_per_gpu_usd > 0
                            AND (region LIKE 'us-%' OR region = 'global')  -- US regions or global
                        GROUP BY gpu_type, pricing_model
                        ORDER BY gpu_type, pricing_model
                    """, (provider_lower,))

                    single_gpu_rows = cursor.fetchall()

                    # If no US/global results, fall back to any region
                    if not single_gpu_rows:
                        cursor.execute(f"""
                            SELECT gpu_type, pricing_model, MIN(price_per_gpu_usd) as min_price, instance_type
                            FROM normalized_pricing
                            WHERE provider = ?
                                AND snapshot_date >= date('now', '-7 days')
                                AND gpu_type IN ({gpu_list})
                                AND gpu_count = 1  -- Single-GPU instances only
                                AND pricing_model IN ({model_list})
                                AND price_per_gpu_usd > 0
                            GROUP BY gpu_type, pricing_model
                            ORDER BY gpu_type, pricing_model
                        """, (provider_lower,))
                        single_gpu_rows = cursor.fetchall()
                    for row in single_gpu_rows:
                        gpu_type_single = row[0]
                        pricing_model_single = row[1]
                        single_price = row[2]
                        single_instance = row[3]

                        if gpu_type_single in gpu_pricing_dict:
                            # Map pricing model to appropriate single-GPU field
                            if pricing_model_single == 'on_demand':
                                gpu_pricing_dict[gpu_type_single]['on_demand_single_price'] = single_price
                                gpu_pricing_dict[gpu_type_single]['on_demand_single_instance'] = single_instance
                            elif pricing_model_single == 'spot':
                                gpu_pricing_dict[gpu_type_single]['spot_single_price'] = single_price
                                gpu_pricing_dict[gpu_type_single]['spot_single_instance'] = single_instance
                            elif 'cud_1' in pricing_model_single or '1yr' in pricing_model_single:
                                gpu_pricing_dict[gpu_type_single]['contract_1yr_single_price'] = single_price
                                gpu_pricing_dict[gpu_type_single]['contract_1yr_single_instance'] = single_instance
                            elif '2yr' in pricing_model_single or 'reserved_2yr' in pricing_model_single:
                                gpu_pricing_dict[gpu_type_single]['contract_2yr_single_price'] = single_price
                                gpu_pricing_dict[gpu_type_single]['contract_2yr_single_instance'] = single_instance
                            elif 'cud_3' in pricing_model_single or '3yr' in pricing_model_single:
                                gpu_pricing_dict[gpu_type_single]['contract_3yr_single_price'] = single_price
                                gpu_pricing_dict[gpu_type_single]['contract_3yr_single_instance'] = single_instance

                # Convert to list using consistent GPU priority ranking
                # Order: GB300/B300 → GB200/B200 → MI355X → H200 → MI325X → H100 → MI300X → GH200 → A100 → L40 → others
                gpu_priority_order = [
                    'GB300', 'B300',                          # Blackwell Ultra (Grace variant first)
                    'GB200', 'B200',                          # Blackwell (Grace variant first)
                    'MI355X',                                 # AMD Instinct MI355X (latest, after B200)
                    'H200', 'H200_SXM',                       # Hopper refresh
                    'MI325X',                                 # AMD MI325X (after H200)
                    'H100_SXM', 'H100_PCIe', 'H100',          # Hopper
                    'MI300X',                                 # AMD flagship (after H100)
                    'GH200',                                  # Grace Hopper
                    'A100_SXM', 'A100_PCIe', 'A100',          # Ampere
                    'L40S', 'L40',                            # Ada Lovelace datacenter
                    'RTX_PRO_6000_Server', 'RTX_4090', 'A10', 'V100',
                    'T4', 'A10G', 'A6000', 'RTX_PRO_6000', 'RTX_PRO_6000_WS'
                ]
                
                def gpu_sort_key(gpu_info):
                    gpu_type = gpu_info['gpu_type']
                    try:
                        # Use priority index if GPU is in our priority list
                        return (gpu_priority_order.index(gpu_type), -gpu_info['total_records'])
                    except ValueError:
                        # If not in priority list, put at end sorted by record count
                        return (999, -gpu_info['total_records'])
                
                top_gpus = sorted(gpu_pricing_dict.values(), key=gpu_sort_key)
                
                # Find the original provider row
                provider_row = next((r for r in provider_rows if r['provider'] == provider_name), None)
                if provider_row:
                    providers.append({
                        'name': provider_name,
                        'unique_instances': provider_row['unique_instances'],
                        'unique_regions': provider_row['unique_regions'],
                        'unique_gpu_types': provider_row['unique_gpu_types'],
                        'total_records': provider_row['total_records'],
                        'records_today': provider_row['records_today'],
                        'top_gpus': top_gpus,
                        'gpu_types_list': provider_row['gpu_types_list'],
                        'latest_update': provider_row['latest_update'],
                        'availability_score': provider_row['availability_score']
                    })
                
        except Exception as e:
            self.logger.error(f"Error getting provider summary data: {e}")
        finally:
            conn.close()

        return providers

    def get_primeintellect_data(self, days_back: int = 7) -> List[Dict[str, Any]]:
        """Get PrimeIntellect marketplace data separately (excluded from main analysis).

        PrimeIntellect is a GPU marketplace aggregator - their instance names reflect
        the underlying cloud providers they're reselling from.
        """
        providers = []

        conn = self.get_db_connection()
        if not conn:
            return providers

        try:
            cursor = conn.cursor()

            # Get PrimeIntellect basic metrics
            cursor.execute(f"""
                WITH provider_metrics AS (
                    SELECT
                        provider,
                        COUNT(DISTINCT instance_type) as unique_instances,
                        COUNT(DISTINCT region) as unique_regions,
                        COUNT(DISTINCT gpu_type) as unique_gpu_types,
                        COUNT(*) as total_records,
                        MAX(snapshot_date) as latest_update,
                        COUNT(DISTINCT snapshot_date) as days_active,
                        GROUP_CONCAT(DISTINCT gpu_type) as gpu_types_list
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-{days_back} days')
                        AND price_per_gpu_usd > 0
                        AND gpu_type IS NOT NULL
                        AND gpu_type != 'None'
                        AND provider = 'primeintellect'
                    GROUP BY provider
                ),
                provider_today AS (
                    SELECT provider, COUNT(*) as records_today
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now')
                        AND provider = 'primeintellect'
                    GROUP BY provider
                )
                SELECT pm.*,
                       COALESCE(pt.records_today, 0) as records_today,
                       CAST(pm.days_active AS FLOAT) / {days_back} as availability_score
                FROM provider_metrics pm
                LEFT JOIN provider_today pt ON pm.provider = pt.provider
            """)

            provider_rows = cursor.fetchall()

            for row in provider_rows:
                provider_name = row['provider']

                # Get GPU pricing for PrimeIntellect - show multiple instances per GPU type
                # (instance names reflect underlying clouds they're reselling from)
                cursor.execute("""
                    WITH gpu_pricing AS (
                        SELECT gpu_type,
                               pricing_model,
                               region,
                               instance_type,
                               MAX(gpu_count) as gpu_count,
                               COUNT(*) as records,
                               AVG(price_per_gpu_usd) as avg_per_gpu_price,
                               MIN(price_per_gpu_usd) as min_per_gpu_price
                        FROM normalized_pricing
                        WHERE provider = 'primeintellect'
                            AND snapshot_date >= date('now', '-7 days')
                            AND gpu_type IS NOT NULL
                            AND gpu_type != 'None'
                            AND price_per_gpu_usd > 0
                        GROUP BY gpu_type, pricing_model, region, instance_type
                    ),
                    ranked_per_gpu AS (
                        SELECT gpu_type, pricing_model, region, instance_type, gpu_count, records,
                               avg_per_gpu_price, min_per_gpu_price,
                               ROW_NUMBER() OVER (
                                   PARTITION BY gpu_type, pricing_model
                                   ORDER BY min_per_gpu_price ASC, records DESC
                               ) as rn
                        FROM gpu_pricing
                    )
                    SELECT gpu_type, pricing_model, region, instance_type, gpu_count, records,
                           avg_per_gpu_price, min_per_gpu_price, rn
                    FROM ranked_per_gpu
                    WHERE rn <= 3
                    ORDER BY
                        CASE gpu_type
                            WHEN 'GB300' THEN 1
                            WHEN 'B300' THEN 2
                            WHEN 'B300_SXM' THEN 3
                            WHEN 'GB200' THEN 4
                            WHEN 'B200' THEN 5
                            WHEN 'B200_SXM' THEN 6
                            WHEN 'MI355X' THEN 7
                            WHEN 'H200' THEN 8
                            WHEN 'H200_SXM' THEN 9
                            WHEN 'MI325X' THEN 10
                            WHEN 'H100' THEN 11
                            WHEN 'H100_SXM' THEN 12
                            WHEN 'H100_PCIe' THEN 13
                            WHEN 'MI300X' THEN 14
                            WHEN 'GH200' THEN 15
                            WHEN 'A100' THEN 16
                            WHEN 'A100_SXM' THEN 17
                            WHEN 'A100_PCIe' THEN 18
                            WHEN 'L40S' THEN 19
                            WHEN 'L40' THEN 20
                            ELSE 99
                        END,
                        rn,
                        pricing_model
                """)

                gpu_rows = cursor.fetchall()

                # Build GPU pricing dictionary with unique keys for each instance
                # Use (gpu_type, instance_type) as key to allow multiple rows per GPU type
                gpu_pricing_dict = {}
                for gpu_row in gpu_rows:
                    gpu_type = gpu_row['gpu_type']
                    pricing_model = gpu_row['pricing_model']
                    price = gpu_row['min_per_gpu_price']
                    region = gpu_row['region']
                    instance_type = gpu_row['instance_type']
                    rank = gpu_row['rn']

                    # Create unique key: gpu_type + instance for on_demand (primary key)
                    # This ensures each underlying provider gets its own row
                    if pricing_model == 'on_demand':
                        # Extract underlying provider from instance name (e.g., "hyperstack:n3-H100x1" -> "hyperstack")
                        underlying_provider = instance_type.split(':')[0] if ':' in instance_type else instance_type.split('_')[0]
                        unique_key = f"{gpu_type}:{underlying_provider}:{rank}"

                        if unique_key not in gpu_pricing_dict:
                            gpu_pricing_dict[unique_key] = {
                                'gpu_type': gpu_type,
                                'records': gpu_row['records'],
                                'underlying_provider': underlying_provider,
                                'rank': rank,
                            }

                        gpu_pricing_dict[unique_key]['on_demand_price'] = price
                        gpu_pricing_dict[unique_key]['on_demand_region'] = region
                        gpu_pricing_dict[unique_key]['on_demand_instance'] = instance_type
                    elif pricing_model == 'spot':
                        # Find existing entry for this gpu_type to add spot pricing
                        # Try to match by gpu_type and rank
                        matching_key = None
                        for key in gpu_pricing_dict:
                            if key.startswith(f"{gpu_type}:") and gpu_pricing_dict[key].get('rank') == rank:
                                matching_key = key
                                break
                        if matching_key:
                            gpu_pricing_dict[matching_key]['spot_price'] = price
                            gpu_pricing_dict[matching_key]['spot_region'] = region
                            gpu_pricing_dict[matching_key]['spot_instance'] = instance_type
                    elif pricing_model in ('reserved_1yr', 'cud_1yr', 'savings_plan_1yr'):
                        matching_key = None
                        for key in gpu_pricing_dict:
                            if key.startswith(f"{gpu_type}:") and gpu_pricing_dict[key].get('rank') == rank:
                                matching_key = key
                                break
                        if matching_key:
                            gpu_pricing_dict[matching_key]['contract_1yr_price'] = price
                            gpu_pricing_dict[matching_key]['contract_1yr_region'] = region
                            gpu_pricing_dict[matching_key]['contract_1yr_instance'] = instance_type
                    elif pricing_model in ('2_year', 'reserved_2yr'):
                        matching_key = None
                        for key in gpu_pricing_dict:
                            if key.startswith(f"{gpu_type}:") and gpu_pricing_dict[key].get('rank') == rank:
                                matching_key = key
                                break
                        if matching_key:
                            gpu_pricing_dict[matching_key]['contract_2yr_price'] = price
                            gpu_pricing_dict[matching_key]['contract_2yr_region'] = region
                            gpu_pricing_dict[matching_key]['contract_2yr_instance'] = instance_type
                    elif pricing_model in ('reserved_3yr', 'cud_3yr', 'savings_plan_3yr'):
                        matching_key = None
                        for key in gpu_pricing_dict:
                            if key.startswith(f"{gpu_type}:") and gpu_pricing_dict[key].get('rank') == rank:
                                matching_key = key
                                break
                        if matching_key:
                            gpu_pricing_dict[matching_key]['contract_3yr_price'] = price
                            gpu_pricing_dict[matching_key]['contract_3yr_region'] = region
                            gpu_pricing_dict[matching_key]['contract_3yr_instance'] = instance_type

                # Sort GPUs by importance and rank within each GPU type
                gpu_order = ['B200', 'B200_SXM', 'B300_SXM', 'H200', 'H200_SXM', 'H100', 'H100_SXM',
                             'MI300X', 'A100', 'A100_SXM', 'GH200_SXM', 'L40S', 'V100', 'A6000']
                sorted_gpus = sorted(
                    gpu_pricing_dict.values(),
                    key=lambda x: (
                        gpu_order.index(x['gpu_type']) if x['gpu_type'] in gpu_order else 99,
                        x.get('rank', 1)  # Then by rank within GPU type
                    )
                )

                providers.append({
                    'name': provider_name,
                    'unique_instances': row['unique_instances'],
                    'unique_regions': row['unique_regions'],
                    'unique_gpu_types': row['unique_gpu_types'],
                    'total_records': row['total_records'],
                    'records_today': row['records_today'],
                    'availability_score': row['availability_score'],
                    'gpu_types_list': row['gpu_types_list'],
                    'top_gpus': sorted_gpus
                })

        except Exception as e:
            self.logger.error(f"Error getting PrimeIntellect data: {e}")
        finally:
            conn.close()

        return providers

    def get_detailed_gpu_pricing(self, gpu_type: str, pricing_model: str = 'on_demand') -> List[Dict[str, Any]]:
        """Get detailed provider pricing for a specific GPU type"""
        conn = self.get_db_connection()
        if not conn:
            return []

        try:
            cursor = conn.cursor()

            # Get today's data
            today = datetime.now().strftime('%Y-%m-%d')
            disabled_list = self.get_disabled_providers_sql()

            # Get detailed price per provider for this GPU type using normalized_pricing
            query = f"""
            SELECT
                provider,
                AVG(price_per_gpu_usd) as avg_per_gpu_price,
                COUNT(*) as count,
                MIN(price_per_gpu_usd) as min_per_gpu_price,
                MAX(price_per_gpu_usd) as max_per_gpu_price
            FROM normalized_pricing
            WHERE DATE(snapshot_date) = ?
                AND gpu_type LIKE ?
                AND pricing_model = ?
                AND price_per_gpu_usd > 0
                AND gpu_type IS NOT NULL
                AND provider NOT IN ({disabled_list})
            GROUP BY provider
            ORDER BY avg_per_gpu_price ASC
            """

            cursor.execute(query, (today, f'%{gpu_type}%', pricing_model))
            provider_data = cursor.fetchall()
            
            providers = []
            for row in provider_data:
                provider = row['provider']
                avg_price = row['avg_per_gpu_price']
                
                # Add safeguards for extreme prices
                if avg_price is None or avg_price <= 0 or avg_price > 100:  # $100/GPU/hr is extreme
                    self.logger.warning(f"Skipping extreme price for {provider} {gpu_type}: ${avg_price}")
                    continue
                
                providers.append({
                    'provider': provider,
                    'avg_per_gpu_price': avg_price,
                    'min_per_gpu_price': row['min_per_gpu_price'],
                    'max_per_gpu_price': row['max_per_gpu_price'],
                    'count': row['count'],
                    'is_t1': provider.lower() in self.t1_providers
                })
            
            # Custom sorting: T1 CSPs first by price, then others by price
            def provider_sort_key(p):
                provider_lower = p['provider'].lower()
                
                # T1 CSPs first (sorted by price)
                if p['is_t1']:
                    return (0, p['avg_per_gpu_price'])
                # All others (sorted by price)
                else:
                    return (1, p['avg_per_gpu_price'])
            
            providers.sort(key=provider_sort_key)
            
            return providers
            
        except Exception as e:
            self.logger.error(f"Error getting detailed GPU pricing: {e}")
            return []
        finally:
            conn.close()
    
    def calculate_provider_averages(self, gpu_type: str, pricing_model: str = 'on_demand') -> Dict[str, Any]:
        """Calculate T1 vs Others averages using provider-first averaging"""
        conn = self.get_db_connection()
        if not conn:
            return {}

        try:
            cursor = conn.cursor()

            # Get today's data
            today = datetime.now().strftime('%Y-%m-%d')
            disabled_list = self.get_disabled_providers_sql()

            # First, get average price per provider for this GPU type using normalized_pricing
            query = f"""
            SELECT
                provider,
                AVG(price_per_gpu_usd) as avg_per_gpu_price,
                COUNT(*) as count,
                MIN(price_per_gpu_usd) as min_per_gpu_price,
                MAX(price_per_gpu_usd) as max_per_gpu_price
            FROM normalized_pricing
            WHERE DATE(snapshot_date) = ?
                AND gpu_type LIKE ?
                AND pricing_model = ?
                AND price_per_gpu_usd > 0
                AND gpu_type IS NOT NULL
                AND provider NOT IN ({disabled_list})
            GROUP BY provider
            """

            cursor.execute(query, (today, f'%{gpu_type}%', pricing_model))
            provider_data = cursor.fetchall()
            
            # Separate T1 and Others
            t1_prices = []
            other_prices = []
            t1_providers_found = []
            other_providers_found = []
            
            for row in provider_data:
                provider = row['provider']
                avg_price = row['avg_per_gpu_price']
                
                # Add safeguards for extreme prices
                if avg_price is None or avg_price <= 0 or avg_price > 100:  # $100/GPU/hr is extreme
                    self.logger.warning(f"Skipping extreme price for {provider} {gpu_type}: ${avg_price}")
                    continue
                
                if provider.lower() in self.t1_providers:
                    t1_prices.append(avg_price)
                    t1_providers_found.append(provider)
                else:
                    other_prices.append(avg_price)
                    other_providers_found.append(provider)
            
            # Calculate averages
            result = {
                'gpu_type': gpu_type,
                'pricing_model': pricing_model,
                't1_csp': {
                    'average': statistics.mean(t1_prices) if t1_prices else None,
                    'provider_count': len(t1_prices),
                    'providers': t1_providers_found,
                    'min': min(t1_prices) if t1_prices else None,
                    'max': max(t1_prices) if t1_prices else None
                },
                'others': {
                    'average': statistics.mean(other_prices) if other_prices else None,
                    'provider_count': len(other_prices),
                    'providers': other_providers_found,
                    'min': min(other_prices) if other_prices else None,
                    'max': max(other_prices) if other_prices else None
                }
            }
            
            return result
            
        except Exception as e:
            self.logger.error(f"Error calculating provider averages: {e}")
            return {}
        finally:
            conn.close()
    
    def get_market_stats(self, provider_data: List[Dict]) -> Dict[str, Any]:
        """Calculate market statistics with GPU-type breakdown"""
        if not provider_data:
            return {'total_providers': 0, 'total_instances': 0, 'total_records': 0,
                    'records_today': 0, 'active_today': 0, 'gpu_type_stats': {},
                    'total_gpu_types': 0}
        
        # Get GPU-type specific market data
        conn = self.get_db_connection()
        gpu_stats = {}
        disabled_list = self.get_disabled_providers_sql()

        try:
            cursor = conn.cursor()
            cursor.execute(f"""
                SELECT gpu_type,
                       COUNT(DISTINCT provider) as providers_offering,
                       COUNT(DISTINCT provider || '|' || instance_type) as instance_types,
                       COUNT(*) as total_records,
                       pricing_model,
                       AVG(price_per_gpu_usd) as avg_per_gpu_price,
                       MIN(price_per_gpu_usd) as min_per_gpu_price,
                       MAX(price_per_gpu_usd) as max_per_gpu_price
                FROM normalized_pricing
                WHERE snapshot_date >= date('now', '-7 days')
                    AND price_per_gpu_usd > 0
                    AND gpu_type IS NOT NULL
                    AND gpu_type != 'None'
                    AND pricing_model = 'on_demand'  -- Focus on on-demand by default
                    AND provider NOT IN ({disabled_list})
                GROUP BY gpu_type, pricing_model
                HAVING COUNT(*) >= 5  -- Only include GPU types with meaningful data
                ORDER BY total_records DESC
            """)
            
            gpu_rows = cursor.fetchall()
            for gpu in gpu_rows:
                # Skip if prices are unreasonable
                if gpu['avg_per_gpu_price'] and gpu['avg_per_gpu_price'] > 100:
                    self.logger.warning(f"Skipping GPU type with extreme price: {gpu['gpu_type']} avg=${gpu['avg_per_gpu_price']}")
                    continue
                    
                gpu_stats[gpu['gpu_type']] = {
                    'providers_offering': gpu['providers_offering'],
                    'instance_types': gpu['instance_types'],
                    'records': gpu['total_records'],
                    'avg_per_gpu_price': gpu['avg_per_gpu_price'],
                    'min_per_gpu_price': gpu['min_per_gpu_price'],
                    'max_per_gpu_price': gpu['max_per_gpu_price']
                }
        
        except Exception as e:
            self.logger.error(f"Error getting GPU market stats: {e}")
        finally:
            if conn:
                conn.close()
        
        return {
            'total_providers': len(provider_data),
            'total_instances': sum(p['unique_instances'] for p in provider_data),
            'total_records': sum(p['total_records'] for p in provider_data),
            'records_today': sum(p['records_today'] for p in provider_data),
            'active_today': sum(1 for p in provider_data if p['records_today'] > 0),
            'gpu_type_stats': gpu_stats,
            'total_gpu_types': len(gpu_stats)
        }
    
    def detect_outliers_and_anomalies(self, provider_data: List[Dict], market_stats: Dict) -> Dict[str, Any]:
        """Detect statistical outliers and market anomalies"""
        outliers = {
            'price_outliers': [],
            'volume_anomalies': [],
            'new_provider_activity': [],
            'gpu_type_anomalies': []
        }

        conn = self.get_db_connection()
        if not conn:
            return outliers

        try:
            cursor = conn.cursor()
            disabled_list = self.get_disabled_providers_sql()

            # 1. Price outliers by GPU type (instances >2 std dev from mean)
            cursor.execute(f"""
                WITH gpu_price_stats AS (
                    SELECT gpu_type,
                           AVG(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as mean_price,
                           COUNT(*) as sample_size
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-7 days')
                        AND price > 0
                        AND gpu_type IS NOT NULL
                        AND provider NOT IN ({disabled_list})
                    GROUP BY gpu_type
                    HAVING COUNT(*) >= 10  -- Reduce sample size requirement
                ),
                outlier_instances AS (
                    SELECT p.provider, p.instance_type, p.gpu_type, p.region,
                           CASE
                               WHEN p.price_type = 'per_gpu' THEN p.price
                               WHEN p.gpu_count > 0 THEN p.price / p.gpu_count
                               ELSE p.price
                           END as per_gpu_price,
                           s.mean_price,
                           ABS(CASE
                               WHEN p.price_type = 'per_gpu' THEN p.price
                               WHEN p.gpu_count > 0 THEN p.price / p.gpu_count
                               ELSE p.price
                           END - s.mean_price) / s.mean_price as deviation_pct
                    FROM normalized_pricing p
                    JOIN gpu_price_stats s ON p.gpu_type = s.gpu_type
                    WHERE p.snapshot_date >= date('now', '-2 days')
                        AND p.price > 0
                        AND p.provider NOT IN ({disabled_list})
                        AND ABS(CASE
                               WHEN p.price_type = 'per_gpu' THEN p.price
                               WHEN p.gpu_count > 0 THEN p.price / p.gpu_count
                               ELSE p.price
                           END - s.mean_price) / s.mean_price > 0.5  -- >50% deviation
                )
                SELECT * FROM outlier_instances
                ORDER BY deviation_pct DESC
                LIMIT 5
            """)
            
            price_outliers = cursor.fetchall()
            for outlier in price_outliers:
                outliers['price_outliers'].append({
                    'provider': outlier['provider'],
                    'instance_type': outlier['instance_type'],
                    'gpu_type': outlier['gpu_type'],
                    'region': outlier['region'],
                    'per_gpu_price': outlier['per_gpu_price'],
                    'market_mean': outlier['mean_price'],
                    'deviation_pct': outlier['deviation_pct'],
                    'is_expensive': outlier['per_gpu_price'] > outlier['mean_price']
                })
            
            # 2. Volume anomalies (providers with unusual activity changes)
            cursor.execute(f"""
                WITH recent_activity AS (
                    SELECT provider, COUNT(*) as recent_records
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-2 days')
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider
                ),
                historical_activity AS (
                    SELECT provider, COUNT(*) / 5.0 as avg_daily_records
                    FROM normalized_pricing
                    WHERE snapshot_date BETWEEN date('now', '-7 days') AND date('now', '-3 days')
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider
                )
                SELECT r.provider, r.recent_records,
                       COALESCE(h.avg_daily_records, 0) as historical_avg,
                       CASE
                           WHEN COALESCE(h.avg_daily_records, 0) = 0 THEN 999  -- New provider
                           ELSE r.recent_records / h.avg_daily_records
                       END as activity_ratio
                FROM recent_activity r
                LEFT JOIN historical_activity h ON r.provider = h.provider
                WHERE (r.recent_records / COALESCE(h.avg_daily_records, 1)) > 3  -- 3x increase
                   OR (COALESCE(h.avg_daily_records, 0) = 0 AND r.recent_records > 50)  -- New high-volume provider
                ORDER BY activity_ratio DESC
            """)
            
            volume_anomalies = cursor.fetchall()
            for anomaly in volume_anomalies:
                outliers['volume_anomalies'].append({
                    'provider': anomaly['provider'],
                    'recent_records': anomaly['recent_records'],
                    'historical_avg': anomaly['historical_avg'],
                    'activity_ratio': anomaly['activity_ratio'],
                    'is_new_provider': anomaly['historical_avg'] == 0
                })
            
            # 3. GPU type market shifts
            cursor.execute(f"""
                WITH recent_gpu_mix AS (
                    SELECT gpu_type, COUNT(*) as recent_count,
                           COUNT(*) * 100.0 / SUM(COUNT(*)) OVER() as recent_pct
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-2 days')
                        AND gpu_type IS NOT NULL
                        AND provider NOT IN ({disabled_list})
                    GROUP BY gpu_type
                ),
                historical_gpu_mix AS (
                    SELECT gpu_type, COUNT(*) as historical_count,
                           COUNT(*) * 100.0 / SUM(COUNT(*)) OVER() as historical_pct
                    FROM normalized_pricing
                    WHERE snapshot_date BETWEEN date('now', '-7 days') AND date('now', '-3 days')
                        AND gpu_type IS NOT NULL
                        AND provider NOT IN ({disabled_list})
                    GROUP BY gpu_type
                ),
                combined_results AS (
                    SELECT COALESCE(r.gpu_type, h.gpu_type) as gpu_type,
                           COALESCE(r.recent_pct, 0) as recent_pct,
                           COALESCE(h.historical_pct, 0) as historical_pct,
                           COALESCE(r.recent_pct, 0) - COALESCE(h.historical_pct, 0) as pct_change
                    FROM recent_gpu_mix r
                    LEFT JOIN historical_gpu_mix h ON r.gpu_type = h.gpu_type
                    UNION ALL
                    SELECT h.gpu_type as gpu_type,
                           0 as recent_pct,
                           h.historical_pct as historical_pct,
                           0 - h.historical_pct as pct_change
                    FROM historical_gpu_mix h
                    LEFT JOIN recent_gpu_mix r ON h.gpu_type = r.gpu_type
                    WHERE r.gpu_type IS NULL
                )
                SELECT * FROM combined_results
                WHERE ABS(pct_change) > 2  -- >2% market share shift
                ORDER BY ABS(pct_change) DESC
                LIMIT 8
            """)
            
            gpu_shifts = cursor.fetchall()
            for shift in gpu_shifts:
                outliers['gpu_type_anomalies'].append({
                    'gpu_type': shift['gpu_type'],
                    'recent_pct': shift['recent_pct'],
                    'historical_pct': shift['historical_pct'],
                    'pct_change': shift['pct_change'],
                    'trend': 'increasing' if shift['pct_change'] > 0 else 'decreasing'
                })
                
        except Exception as e:
            self.logger.error(f"Error detecting outliers: {e}")
        finally:
            conn.close()
            
        return outliers
    
    def get_pricing_model_comparison(self, gpu_type: str) -> Dict[str, Any]:
        """Compare on-demand vs spot vs reserved/contract pricing for a GPU type"""
        conn = self.get_db_connection()
        if not conn:
            return {}

        try:
            cursor = conn.cursor()

            # Get today's data for all pricing models
            today = datetime.now().strftime('%Y-%m-%d')
            disabled_list = self.get_disabled_providers_sql()

            query = f"""
            SELECT
                provider,
                pricing_model,
                AVG(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as avg_per_gpu_price,
                MIN(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as min_per_gpu_price,
                MAX(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as max_per_gpu_price,
                COUNT(*) as count
            FROM normalized_pricing
            WHERE DATE(snapshot_date) = ?
                AND gpu_type LIKE ?
                AND price > 0
                AND gpu_type IS NOT NULL
                AND provider NOT IN ({disabled_list})
                AND pricing_model IN ('on_demand', 'spot', 'reserved', 'reserved_1yr', 'reserved_3yr',
                                      'contract', 'capacity_blocks', 'cud_1yr', 'cud_3yr',
                                      'reserved_1yr_no_upfront', 'reserved_1yr_partial',
                                      'reserved_3yr_no_upfront', 'reserved_3yr_partial',
                                      'reserved_partial_upfront_1yr', 'reserved_partial_upfront_3yr',
                                      'reserved_no_upfront_1yr', 'reserved_no_upfront_3yr',
                                      '2_year', '6_month', 'commitment', 'serverless')
            GROUP BY provider, pricing_model
            HAVING COUNT(*) >= 1
            ORDER BY provider, pricing_model
            """
            
            cursor.execute(query, (today, f'%{gpu_type}%'))
            rows = cursor.fetchall()
            
            # Organize by provider
            provider_comparisons = {}
            for row in rows:
                provider = row['provider']
                if provider not in provider_comparisons:
                    provider_comparisons[provider] = {}
                
                provider_comparisons[provider][row['pricing_model']] = {
                    'avg_price': row['avg_per_gpu_price'],
                    'min_price': row['min_per_gpu_price'],
                    'max_price': row['max_per_gpu_price'],
                    'count': row['count']
                }
            
            # Filter only providers with multiple pricing models
            multi_model_providers = {
                provider: models 
                for provider, models in provider_comparisons.items() 
                if len(models) > 1
            }
            
            return {
                'gpu_type': gpu_type,
                'providers': multi_model_providers
            }
            
        except Exception as e:
            self.logger.error(f"Error getting pricing model comparison: {e}")
            return {}
        finally:
            conn.close()
    
    def get_gpu_comparison_summary(self) -> List[Dict[str, Any]]:
        """Get cross-GPU comparison data for summary charts"""
        conn = self.get_db_connection()
        if not conn:
            return []

        try:
            cursor = conn.cursor()

            # Get today's data
            today = datetime.now().strftime('%Y-%m-%d')
            disabled_list = self.get_disabled_providers_sql()

            # Get comparison data for major GPU types
            query = f"""
            WITH gpu_summary AS (
                SELECT
                    gpu_type,
                    COUNT(DISTINCT provider) as provider_count,
                    AVG(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as avg_per_gpu_price,
                    MIN(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as min_per_gpu_price,
                    MAX(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as max_per_gpu_price,
                    COUNT(*) as total_instances
                FROM normalized_pricing
                WHERE DATE(snapshot_date) = ?
                    AND pricing_model = 'on_demand'
                    AND price > 0
                    AND gpu_type IS NOT NULL
                    AND provider NOT IN ({disabled_list})
                    AND gpu_type IN ('H100', 'H200', 'A100', 'V100', 'MI300X', 'MI325X', 'L40S', 'B300', 'B200', 'A10', 'A10G', 'T4', 'RTX_PRO_6000_Server')
                GROUP BY gpu_type
                HAVING COUNT(*) >= 5
            )
            SELECT * FROM gpu_summary
            ORDER BY avg_per_gpu_price DESC
            """

            cursor.execute(query, (today,))
            rows = cursor.fetchall()
            
            comparisons = []
            for row in rows:
                comparisons.append({
                    'gpu_type': row['gpu_type'],
                    'provider_count': row['provider_count'],
                    'avg_price': row['avg_per_gpu_price'],
                    'min_price': row['min_per_gpu_price'],
                    'max_price': row['max_per_gpu_price'],
                    'total_instances': row['total_instances'],
                    'price_spread': row['max_per_gpu_price'] - row['min_per_gpu_price']
                })
            
            return comparisons
            
        except Exception as e:
            self.logger.error(f"Error getting GPU comparison summary: {e}")
            return []
        finally:
            conn.close()
    
    def get_week_over_week_changes(self) -> Dict[str, Any]:
        """Get comprehensive week-over-week changes for meaningful trend analysis"""
        changes = {
            'new_instances_this_week': [],
            'price_trends_by_gpu': [],
            'provider_activity_changes': [],
            'market_share_shifts': []
        }

        conn = self.get_db_connection()
        if not conn:
            return changes

        try:
            cursor = conn.cursor()
            disabled_list = self.get_disabled_providers_sql()

            # 1. New instances this week vs last week
            cursor.execute(f"""
                WITH this_week AS (
                    SELECT DISTINCT provider, instance_type, gpu_type, region,
                           AVG(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as avg_per_gpu_price
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-7 days')
                        AND price > 0 AND gpu_type IS NOT NULL
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider, instance_type, region
                ),
                last_week AS (
                    SELECT DISTINCT provider, instance_type, region
                    FROM normalized_pricing
                    WHERE snapshot_date BETWEEN date('now', '-14 days') AND date('now', '-8 days')
                        AND provider NOT IN ({disabled_list})
                )
                SELECT tw.provider, tw.instance_type, tw.gpu_type, tw.region, tw.avg_per_gpu_price
                FROM this_week tw
                LEFT JOIN last_week lw ON tw.provider = lw.provider
                                       AND tw.instance_type = lw.instance_type
                                       AND tw.region = lw.region
                WHERE lw.provider IS NULL
                ORDER BY tw.gpu_type, tw.avg_per_gpu_price
                LIMIT 20
            """)
            
            new_instances = cursor.fetchall()
            for instance in new_instances:
                changes['new_instances_this_week'].append({
                    'provider': instance['provider'],
                    'instance_type': instance['instance_type'],
                    'gpu_type': instance['gpu_type'],
                    'region': instance['region'],
                    'avg_per_gpu_price': instance['avg_per_gpu_price']
                })
            
            # 2. GPU pricing trends week-over-week
            cursor.execute(f"""
                WITH this_week_prices AS (
                    SELECT gpu_type,
                           COUNT(*) as this_week_records,
                           AVG(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as this_week_price
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-7 days')
                        AND price > 0 AND gpu_type IS NOT NULL
                        AND provider NOT IN ({disabled_list})
                    GROUP BY gpu_type
                    HAVING COUNT(*) >= 20
                ),
                last_week_prices AS (
                    SELECT gpu_type,
                           COUNT(*) as last_week_records,
                           AVG(CASE
                           WHEN price_type = 'per_gpu' THEN price
                           WHEN gpu_count > 0 THEN price / gpu_count
                           ELSE price
                       END) as last_week_price
                    FROM normalized_pricing
                    WHERE snapshot_date BETWEEN date('now', '-14 days') AND date('now', '-8 days')
                        AND price > 0 AND gpu_type IS NOT NULL
                        AND provider NOT IN ({disabled_list})
                    GROUP BY gpu_type
                    HAVING COUNT(*) >= 20
                )
                SELECT tw.gpu_type, tw.this_week_price, lw.last_week_price,
                       ((tw.this_week_price - lw.last_week_price) / lw.last_week_price) * 100 as price_change_pct,
                       tw.this_week_records, lw.last_week_records
                FROM this_week_prices tw
                JOIN last_week_prices lw ON tw.gpu_type = lw.gpu_type
                WHERE ABS(((tw.this_week_price - lw.last_week_price) / lw.last_week_price) * 100) > 5
                ORDER BY ABS(price_change_pct) DESC
                LIMIT 10
            """)
            
            price_trends = cursor.fetchall()
            for trend in price_trends:
                changes['price_trends_by_gpu'].append({
                    'gpu_type': trend['gpu_type'],
                    'this_week_price': trend['this_week_price'],
                    'last_week_price': trend['last_week_price'],
                    'price_change_pct': trend['price_change_pct'],
                    'this_week_records': trend['this_week_records'],
                    'last_week_records': trend['last_week_records']
                })
            
            # 3. Provider activity changes
            cursor.execute(f"""
                WITH this_week_activity AS (
                    SELECT provider, COUNT(*) as this_week_records
                    FROM normalized_pricing
                    WHERE snapshot_date >= date('now', '-7 days')
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider
                ),
                last_week_activity AS (
                    SELECT provider, COUNT(*) as last_week_records
                    FROM normalized_pricing
                    WHERE snapshot_date BETWEEN date('now', '-14 days') AND date('now', '-8 days')
                        AND provider NOT IN ({disabled_list})
                    GROUP BY provider
                ),
                combined_activity AS (
                    SELECT COALESCE(tw.provider, lw.provider) as provider,
                           COALESCE(tw.this_week_records, 0) as this_week_records,
                           COALESCE(lw.last_week_records, 0) as last_week_records,
                           CASE
                               WHEN COALESCE(lw.last_week_records, 0) = 0 THEN 999
                               ELSE CAST(COALESCE(tw.this_week_records, 0) AS FLOAT) / lw.last_week_records
                           END as activity_ratio
                    FROM this_week_activity tw
                    LEFT JOIN last_week_activity lw ON tw.provider = lw.provider
                    UNION ALL
                    SELECT lw.provider as provider,
                           0 as this_week_records,
                           lw.last_week_records as last_week_records,
                           0.0 as activity_ratio
                    FROM last_week_activity lw
                    LEFT JOIN this_week_activity tw ON lw.provider = tw.provider
                    WHERE tw.provider IS NULL
                )
                SELECT * FROM combined_activity
                WHERE (this_week_records > last_week_records * 1.5)
                   OR (last_week_records > this_week_records * 1.5)
                   OR (last_week_records = 0 AND this_week_records > 100)
                ORDER BY activity_ratio DESC
                LIMIT 8
            """)
            
            activity_changes = cursor.fetchall()
            for change in activity_changes:
                changes['provider_activity_changes'].append({
                    'provider': change['provider'],
                    'this_week_records': change['this_week_records'],
                    'last_week_records': change['last_week_records'],
                    'activity_ratio': change['activity_ratio'],
                    'trend': 'increasing' if change['this_week_records'] > change['last_week_records'] else 'decreasing'
                })
                
        except Exception as e:
            self.logger.error(f"Error getting week-over-week changes: {e}")
        finally:
            conn.close()
            
        return changes
    
    def _format_consulting_output(self, text: str) -> str:
        """Format consulting-style text for HTML display"""
        import re
        
        # Convert markdown bold to HTML
        text = re.sub(r'\*\*(.*?)\*\*', r'<strong style="color: #495057;">\1</strong>', text)
        
        # Convert bullet points to proper HTML
        text = re.sub(r'^• ', '• ', text, flags=re.MULTILINE)
        
        # Convert line breaks
        text = text.replace('\n', '<br>')
        
        # Add extra spacing after section headers
        text = re.sub(r'(<strong[^>]*>[A-Z\s]+</strong>)', r'\1<br>', text)
        
        return text
    
    def get_enhanced_llm_insights(self, provider_data: List[Dict], new_instances: List[Dict], market_stats: Dict, outliers: Dict, week_changes: Dict) -> str:
        """Generate comprehensive LLM insights with change detection and outlier analysis"""
        if not self.openai_enabled:
            return "AI analysis unavailable - OpenAI not configured"
            
        try:
            # Prepare comprehensive data for LLM
            gpu_market_summary = []
            for gpu_type, stats in market_stats['gpu_type_stats'].items():
                gpu_market_summary.append({
                    'gpu_type': gpu_type,
                    'providers': stats['providers_offering'],
                    'instances': stats['instance_types'],
                    'avg_per_gpu_price': stats['avg_per_gpu_price']
                })
            
            prompt = f"""
            As a senior GPU cloud market analyst, provide comprehensive analysis covering:
            
            ## MARKET OVERVIEW (Per-GPU Pricing)
            - {market_stats['total_providers']} cloud providers monitored
            - {market_stats['total_instances']} unique GPU instance types
            - {market_stats['total_gpu_types']} distinct GPU types tracked
            - {market_stats['total_records']:,} pricing records this week
            
            ## PRICING CONTEXT
            - All prices shown are PER GPU PER HOUR for ON-DEMAND instances unless specified
            - T1 CSP providers (AWS, Azure, GCP, OCI) may not offer all GPU types
            - Some GPU types like A100 may only be available through specific providers
            - Price comparisons should be made within the same GPU type, not across different types
            
            ## CHANGES & ADDITIONS THIS WEEK
            NEW INSTANCES (Last 2 Days): {len(new_instances)} detected
            {json.dumps([{'provider': i['provider'], 'instance': i['instance_type'], 'gpu': i['gpu_type'], 'per_gpu_price': f"${i['min_per_gpu_price']:.3f}-${i['max_per_gpu_price']:.3f}"} for i in new_instances[:8]], indent=2)}
            
            WEEK-OVER-WEEK NEW INSTANCES: {len(week_changes['new_instances_this_week'])} this week vs last week
            {json.dumps([{'provider': i['provider'], 'instance': i['instance_type'], 'gpu': i['gpu_type'], 'per_gpu_price': f"${i['avg_per_gpu_price']:.3f}"} for i in week_changes['new_instances_this_week'][:8]], indent=2)}
            
            ## STATISTICAL OUTLIERS & ANOMALIES
            PRICE OUTLIERS: {len(outliers['price_outliers'])} instances with >50% price deviation from GPU-type mean
            {json.dumps([{'provider': o['provider'], 'gpu_type': o['gpu_type'], 'price': f"${o['per_gpu_price']:.3f}", 'vs_market': f"${o['market_mean']:.3f}", 'deviation': f"{o['deviation_pct']:.1%}"} for o in outliers['price_outliers'][:5]], indent=2)}
            
            VOLUME ANOMALIES: {len(outliers['volume_anomalies'])} providers with unusual activity changes
            {json.dumps([{'provider': a['provider'], 'recent_records': a['recent_records'], 'activity_ratio': f"{a['activity_ratio']:.1f}x"} for a in outliers['volume_anomalies']], indent=2)}
            
            GPU MARKET SHIFTS: {len(outliers['gpu_type_anomalies'])} GPU types with >2% market share change
            {json.dumps([{'gpu': g['gpu_type'], 'trend': g['trend'], 'change': f"{g['pct_change']:+.1f}%"} for g in outliers['gpu_type_anomalies']], indent=2)}
            
            ## TOP GPU TYPES BY MARKET ACTIVITY
            {json.dumps(gpu_market_summary[:6], indent=2)}
            
            ## ANALYSIS REQUEST
            You are a senior data analyst providing GPU market intelligence. Focus on factual observations from the data.
            
            CRITICAL REQUIREMENTS:
            - Use EXACTLY the section headers shown below
            - Each section must have 2-3 bullet points maximum
            - Use professional analytical language (concise, data-driven, factual)
            - Include specific dollar amounts per GPU per hour and percentages where relevant
            - NEVER calculate monthly or annual costs - only report hourly per-GPU prices
            - When comparing prices, specify the GPU type and ensure you're comparing like-for-like
            - Be aware that not all providers offer all GPU types (e.g., AWS may not have A100 on-demand)
            - No introductory or concluding statements
            
            Respond with this EXACT structure:
            
            **EXECUTIVE SUMMARY**
            • [One sentence market overview with key metric]
            • [One sentence on most significant development this week]
            
            **MARKET DEVELOPMENTS**
            • [New instances detected with specific GPU types and per-GPU-hour pricing]
            • [Provider activity changes with quantified impact]
            • [Week-over-week pricing movements by specific GPU type]
            
            **STATISTICAL ANOMALIES**
            • [Price outliers with specific providers/GPUs and per-GPU-hour prices]
            • [Volume/activity anomalies with provider names and ratios]
            • [Market share shifts with percentage changes]
            
            **KEY OBSERVATIONS**
            • [Per-GPU-hour pricing differentials between specific providers for same GPU type]
            • [Notable differences in availability of specific GPU types across providers]
            • [Market trends in new GPU instances detected and regional availability]
            """
            
            # Define structured output schema for consistent consulting format
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": "gpu_market_analysis",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "executive_summary": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 2,
                                "maxItems": 2,
                                "description": "Two concise summary points with key metrics"
                            },
                            "market_developments": {
                                "type": "array", 
                                "items": {"type": "string"},
                                "minItems": 2,
                                "maxItems": 3,
                                "description": "2-3 points on new instances, provider changes, pricing movements"
                            },
                            "statistical_anomalies": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 2,
                                "maxItems": 3,
                                "description": "2-3 points on outliers, volume anomalies, market shifts"
                            },
                            "key_observations": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 3,
                                "maxItems": 3,
                                "description": "3 key observations about pricing, availability, and market trends"
                            }
                        },
                        "required": ["executive_summary", "market_developments", "statistical_anomalies", "key_observations"],
                        "additionalProperties": False
                    }
                }
            }
            
            self.logger.info("Calling OpenAI GPT-4.1-nano with structured output for market analysis")
            response = self.openai_client.chat.completions.create(
                model="gpt-4.1-nano-2025-04-14",  # Using GPT-4.1-nano for cost efficiency ($0.10/1M input, $0.40/1M output)
                messages=[
                    {"role": "system", "content": "You are a senior data analyst providing GPU cloud market intelligence. Focus on objective data observations and trends. Use professional analytical language: concise, data-driven, factual. CRITICAL: All prices are PER GPU PER HOUR for on-demand instances. NEVER multiply hourly prices by 24, 720, or 8760 to get daily/monthly/yearly costs. Always include specific dollar amounts per GPU per hour, percentages, and provider names. Each bullet point should be one complete sentence with quantified insights. Be aware that some providers may not offer certain GPU types (e.g., AWS might not have A100 on-demand). When a provider doesn't offer a GPU type, this is normal market segmentation, not an anomaly. Focus on specific provider comparisons within the same GPU type. Do NOT make procurement recommendations - only report on data patterns and trends."},
                    {"role": "user", "content": prompt}
                ],
                response_format=response_format,
                max_tokens=1200,
                temperature=0.4  # Lower temperature for more consistent professional output
            )
            
            # Parse structured JSON response and format for display
            try:
                structured_response = json.loads(response.choices[0].message.content)
                
                # Format into professional consulting layout
                formatted_insights = ""
                
                # Executive Summary
                formatted_insights += "**EXECUTIVE SUMMARY**\n"
                for point in structured_response["executive_summary"]:
                    formatted_insights += f"• {point}\n"
                formatted_insights += "\n"
                
                # Market Developments  
                formatted_insights += "**MARKET DEVELOPMENTS**\n"
                for point in structured_response["market_developments"]:
                    formatted_insights += f"• {point}\n"
                formatted_insights += "\n"
                
                # Statistical Anomalies
                formatted_insights += "**STATISTICAL ANOMALIES**\n"
                for point in structured_response["statistical_anomalies"]:
                    formatted_insights += f"• {point}\n"
                formatted_insights += "\n"
                
                # Key Observations
                formatted_insights += "**KEY OBSERVATIONS**\n"
                for point in structured_response["key_observations"]:
                    formatted_insights += f"• {point}\n"
                
                self.logger.info("Successfully generated and formatted structured LLM insights")
                return formatted_insights
                
            except (json.JSONDecodeError, KeyError) as e:
                self.logger.error(f"Error parsing structured response: {e}")
                # Fallback to raw content
                insights = response.choices[0].message.content
                return insights
            
        except Exception as e:
            self.logger.error(f"Error generating enhanced LLM insights: {e}")
            return f"AI analysis temporarily unavailable: {str(e)}"
    
    def generate_outlook_compatible_email(self) -> str:
        """Generate Outlook-compatible HTML email using table layout"""
        
        # Get all data
        self.logger.info("Generating Outlook-compatible email content")
        new_instances = self.get_new_instances_detailed()
        provider_data = self.get_provider_summary_data()
        primeintellect_data = self.get_primeintellect_data()  # Marketplace aggregator (excluded from main analysis)
        market_stats = self.get_market_stats(provider_data)
        outliers = self.detect_outliers_and_anomalies(provider_data, market_stats)
        week_changes = self.get_week_over_week_changes()
        llm_insights = self.get_enhanced_llm_insights(provider_data, new_instances, market_stats, outliers, week_changes)
        
        now = datetime.now()
        
        # Start with Outlook-compatible HTML structure with mobile optimization
        html_content = f"""<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html xmlns="http://www.w3.org/1999/xhtml">
<head>
    <meta http-equiv="Content-Type" content="text/html; charset=utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0"/>
    <meta name="format-detection" content="telephone=no"/>
    <title>GPU Cloud Intelligence Report</title>
    <style type="text/css">
        @media only screen and (max-width: 600px) {{
            .container {{ width: 100% !important; max-width: 100% !important; }}
            .stat-table {{ width: 100% !important; }}
            .stat-cell {{ display: block !important; width: 100% !important; text-align: center !important; padding: 8px !important; }}
            .stat-number {{ font-size: 12px !important; }}
            .provider-table {{ font-size: 8px !important; }}
            .provider-table th, .provider-table td {{ padding: 3px !important; }}
        }}
    </style>
    <!--[if mso]>
    <noscript>
        <xml>
            <o:OfficeDocumentSettings>
                <o:AllowPNG/>
                <o:PixelsPerInch>96</o:PixelsPerInch>
            </o:OfficeDocumentSettings>
        </xml>
    </noscript>
    <![endif]-->
</head>
<body style="margin: 0; padding: 0; font-family: Arial, sans-serif; font-size: 14px; line-height: 1.4; color: #333333;">
    
    <table width="100%" cellpadding="0" cellspacing="0" border="0">
        <tr>
            <td align="center">
                
                <!-- Main Container -->
                <table width="650" cellpadding="0" cellspacing="0" border="0" style="margin: 0 auto;" class="container">
                    
                    <!-- Header -->
                    <tr>
                        <td style="background-color: #2c3e50; color: #ffffff; padding: 20px; text-align: center;">
                            <h1 style="margin: 0; font-size: 18px; font-weight: 600; letter-spacing: 0.5px;">GPU CLOUD INTELLIGENCE REPORT</h1>
                            <p style="margin: 6px 0 0 0; font-size: 12px; opacity: 0.9; text-transform: uppercase; letter-spacing: 0.3px;">
                                {market_stats['total_providers']} Cloud Providers • {now.strftime('%B %d, %Y')}
                            </p>
                        </td>
                    </tr>
                    
                    <!-- Market Overview Stats -->
                    <tr>
                        <td style="padding: 18px; background-color: #f8f9fa;">
                            <h2 style="margin: 0 0 12px 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #3498db; padding-left: 8px;">
                                Market Overview
                            </h2>
                            <table width="100%" cellpadding="8" cellspacing="0" border="0" class="stat-table">
                                <tr>
                                    <td width="25%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 12px;" class="stat-cell">
                                        <strong style="font-size: 14px; color: #2c3e50;" class="stat-number">{market_stats['total_providers']}</strong><br>
                                        <span style="font-size: 10px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 0.3px;">Active Providers</span>
                                    </td>
                                    <td width="25%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 12px;" class="stat-cell">
                                        <strong style="font-size: 14px; color: #2c3e50;" class="stat-number">{market_stats['total_instances']:,}</strong><br>
                                        <span style="font-size: 10px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 0.3px;">Instance Types</span>
                                    </td>
                                    <td width="25%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 12px;" class="stat-cell">
                                        <strong style="font-size: 14px; color: #2c3e50;" class="stat-number">{market_stats['total_records']:,}</strong><br>
                                        <span style="font-size: 10px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 0.3px;">Weekly Records</span>
                                    </td>
                                    <td width="25%" style="background-color: #ffffff; border: 1px solid #e8e8e8; text-align: center; padding: 12px;" class="stat-cell">
                                        <strong style="font-size: 14px; color: #2c3e50;" class="stat-number">{market_stats['total_gpu_types']}</strong><br>
                                        <span style="font-size: 10px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 0.3px;">GPU Types</span>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>
        """
        
        # Add Provider Performance Tables (Tier 1 and Other GPU Clouds) - MOVED UP
        # Categorize providers
        tier1_providers = []
        other_providers = []
        
        tier1_names = {'aws', 'azure', 'gcp', 'oci', 'oracle'}
        priority_other = {'coreweave', 'lambda', 'crusoe'}
        
        for provider in provider_data:
            provider_name_lower = provider['name'].lower()
            if provider_name_lower in tier1_names or 'aws' in provider_name_lower or 'azure' in provider_name_lower or 'gcp' in provider_name_lower or 'oracle' in provider_name_lower:
                tier1_providers.append(provider)
            else:
                other_providers.append(provider)
        
        # Sort Tier 1 by name
        tier1_providers.sort(key=lambda x: x['name'].lower())
        
        # Sort Other providers: verda, coreweave, lambda, crusoe first, then alphabetical
        def other_sort_key(provider):
            name_lower = provider['name'].lower()
            if name_lower == 'verda':
                return '0_verda'
            elif name_lower == 'coreweave':
                return '1_coreweave'
            elif name_lower == 'lambda' or 'lambda' in name_lower:
                return '2_lambda'
            elif name_lower == 'crusoe' or 'crusoe' in name_lower:
                return '3_crusoe'
            else:
                return f'4_{name_lower}'
        
        other_providers.sort(key=other_sort_key)
        
        def render_provider_table(providers, title, bg_color="#f8f9fa", header_color="#f8f9fa", border_color="#dee2e6"):
            if not providers:
                return ""
                
            table_html = f"""
                    <!-- {title.upper()} PROVIDERS -->
                    <tr>
                        <td colspan="14" style="padding: 16px; background-color: {bg_color};">
                            <h3 style="margin: 0 0 10px 0; font-size: 12px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 2px solid #3498db; padding-left: 6px;">
                                {title} ({len(providers)} providers)
                            </h3>

                            <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid {border_color}; font-size: 11px;">
                                <tr style="background-color: {header_color};">
                                    <th style="padding: 6px; text-align: left; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Provider</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Instances</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">GPU Types</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Regions</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Records Today</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">GPU Type</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c5aa0; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">On-Demand</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #ff6600; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Spot</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #28a745; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">1yr Contract</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #198754; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">2yr Contract</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #1e7e34; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">3yr Contract</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #9b59b6; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Capacity Block</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #666; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Region</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #666; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Instance Type</th>
                                </tr>
            """
            
            for provider in providers:
                # Today's activity badge
                today_display = f"""<span style="background: #28a745; color: white; padding: 2px 4px; border-radius: 3px; font-size: 10px;">{provider['records_today']}</span>""" if provider['records_today'] > 0 else "0"
                
                # Build GPU rows for this provider
                gpu_rows_to_show = []
                
                if provider['top_gpus']:
                    # Priority GPUs to show first if available - consistent ranking
                    # Order: GB300/B300 → GB200/B200 → H200 → MI325X → H100 → MI300X → GH200 → A100 → L40 → others
                    priority_gpus = [
                        'GB300',          # Grace Blackwell Ultra
                        'B300',           # Blackwell Ultra
                        'GB200',          # Grace Blackwell
                        'B200',           # Blackwell
                        'H200',           # Hopper refresh
                        'H200_SXM',       # Hopper refresh SXM
                        'MI325X',         # AMD latest (after H200)
                        'H100_SXM',       # H100 high-end
                        'H100_PCIe',      # H100 standard
                        'H100',           # H100 generic
                        'MI300X',         # AMD flagship (after H100)
                        'GH200',          # Grace Hopper
                        'A100_SXM',       # A100 high-end
                        'A100_PCIe',      # A100 standard
                        'A100',           # A100 generic
                        'L40S',           # Ada Lovelace datacenter
                        'L40',            # Ada Lovelace
                        'RTX_PRO_6000_Server',  # Professional
                        'RTX_4090',       # Consumer flagship
                        'A10',            # Entry datacenter
                        'V100'            # Legacy but still relevant
                    ]
                    
                    # Create a dict for quick lookup
                    gpu_dict = {gpu['gpu_type']: gpu for gpu in provider['top_gpus']}
                    
                    # Build aligned rows
                    gpu_count = 0

                    # First add priority GPUs
                    for priority_gpu in priority_gpus:
                        if priority_gpu in gpu_dict and gpu_count < 15:
                            gpu = gpu_dict[priority_gpu]
                            gpu_rows_to_show.append(gpu)
                            gpu_count += 1

                    # Add remaining GPUs
                    remaining_gpus = [gpu for gpu in provider['top_gpus'] if gpu['gpu_type'] not in priority_gpus]
                    for gpu in remaining_gpus:
                        if gpu_count < 15:
                            gpu_rows_to_show.append(gpu)
                            gpu_count += 1
                
                # Calculate rowspan
                rowspan = max(len(gpu_rows_to_show), 1)
                
                # Output provider row
                if rowspan == 1 and not gpu_rows_to_show:
                    # Simple row with no GPU data
                    table_html += f"""
                                <tr style="background-color: #ffffff;">
                                    <td style="padding: 8px; border: 1px solid {border_color};"><strong>{get_provider_display_name(provider['name'])}</strong></td>
                                    <td style="padding: 8px; text-align: center; border: 1px solid {border_color};">{provider['unique_instances']}</td>
                                    <td style="padding: 8px; text-align: center; border: 1px solid {border_color};">{provider['unique_gpu_types']}</td>
                                    <td style="padding: 8px; text-align: center; border: 1px solid {border_color};">{provider['unique_regions']}</td>
                                    <td style="padding: 8px; text-align: center; border: 1px solid {border_color};">{today_display}</td>
                                    <td colspan="9" style="padding: 8px; text-align: center; border: 1px solid {border_color}; font-style: italic; color: #999;">No GPU pricing available</td>
                                </tr>
                    """
                else:
                    # Output provider info with first GPU row
                    for i, gpu in enumerate(gpu_rows_to_show):
                        if i == 0:
                            # First row includes provider info
                            table_html += f"""
                                <tr style="background-color: {'#f9f9f9' if i % 2 == 0 else '#ffffff'};">
                                    <td rowspan="{rowspan}" style="padding: 8px; border: 1px solid {border_color}; vertical-align: top;"><strong>{get_provider_display_name(provider['name'])}</strong></td>
                                    <td rowspan="{rowspan}" style="padding: 8px; text-align: center; border: 1px solid {border_color}; vertical-align: top;">{provider['unique_instances']}</td>
                                    <td rowspan="{rowspan}" style="padding: 8px; text-align: center; border: 1px solid {border_color}; vertical-align: top;">{provider['unique_gpu_types']}</td>
                                    <td rowspan="{rowspan}" style="padding: 8px; text-align: center; border: 1px solid {border_color}; vertical-align: top;">{provider['unique_regions']}</td>
                                    <td rowspan="{rowspan}" style="padding: 8px; text-align: center; border: 1px solid {border_color}; vertical-align: top;">{today_display}</td>
                            """
                        else:
                            # Subsequent rows just have GPU data
                            table_html += f"""
                                <tr style="background-color: {'#f9f9f9' if i % 2 == 0 else '#ffffff'};">
                            """
                        
                        # Add GPU data columns
                        # GPU type
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; font-size: 10px;"><b>{gpu["gpu_type"]}</b></td>'

                        # Check if this provider has bundle pricing config
                        provider_lower = provider['name'].lower()
                        bundle_config = self.BUNDLE_PRICING_PROVIDERS.get(provider_lower)
                        bundle_size = bundle_config['bundle_size'] if bundle_config else 8

                        # On-demand price - show both bundle and single-GPU for affected providers
                        if gpu.get('on_demand_price') and gpu['on_demand_price'] > 0:
                            od_bundle = f"${gpu['on_demand_price']:.3f}"
                            # Check if this provider has on_demand bundle pricing and single-GPU differs
                            if bundle_config and 'on_demand' in bundle_config['pricing_models'] and gpu.get('on_demand_single_price') and gpu['on_demand_single_price'] > 0:
                                single_od = gpu['on_demand_single_price']
                                if abs(single_od - gpu['on_demand_price']) / gpu['on_demand_price'] > 0.1:
                                    od_price = f"<span title='Bundle ({bundle_size}x): {od_bundle}/GPU, Single (1x): ${single_od:.3f}/GPU'>{od_bundle}<span style='font-size:8px;color:#666;'> ({bundle_size}x)</span><br><span style='color:#666;font-size:9px;'>${single_od:.3f} <span style='font-size:8px;'>(1x)</span></span></span>"
                                else:
                                    od_price = od_bundle
                            else:
                                od_price = od_bundle
                        else:
                            od_price = "—"
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; text-align: right; font-size: 10px; color: #2c5aa0;">{od_price}</td>'

                        # Spot price - show both bundle and single-GPU for affected providers
                        if gpu.get('spot_price') and gpu['spot_price'] > 0:
                            spot_bundle = f"${gpu['spot_price']:.3f}"
                            # Check if this provider has spot bundle pricing and single-GPU differs
                            if bundle_config and 'spot' in bundle_config['pricing_models'] and gpu.get('spot_single_price') and gpu['spot_single_price'] > 0:
                                single_spot = gpu['spot_single_price']
                                if abs(single_spot - gpu['spot_price']) / gpu['spot_price'] > 0.1:
                                    spot_price = f"<span title='Bundle ({bundle_size}x): {spot_bundle}/GPU, Single (1x): ${single_spot:.3f}/GPU'>{spot_bundle}<span style='font-size:8px;color:#666;'> ({bundle_size}x)</span><br><span style='color:#666;font-size:9px;'>${single_spot:.3f} <span style='font-size:8px;'>(1x)</span></span></span>"
                                else:
                                    spot_price = spot_bundle
                            else:
                                spot_price = spot_bundle
                        else:
                            spot_price = "—"
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; text-align: right; font-size: 10px; color: #ff6600;">{spot_price}</td>'

                        # 1-year contract price - show both bundle and single-GPU for affected providers
                        if gpu.get('contract_1yr_price') and gpu['contract_1yr_price'] > 0:
                            bundle_1yr = f"${gpu['contract_1yr_price']:.2f}"
                            # Check if this provider has contract bundle pricing and single-GPU differs
                            has_contract_bundle = bundle_config and any(m in bundle_config['pricing_models'] for m in ['cud_1yr', 'reserved_1yr'])
                            if has_contract_bundle and gpu.get('contract_1yr_single_price') and gpu['contract_1yr_single_price'] > 0:
                                single_1yr = gpu['contract_1yr_single_price']
                                # Only show both if they differ by more than 10%
                                if abs(single_1yr - gpu['contract_1yr_price']) / gpu['contract_1yr_price'] > 0.1:
                                    contract_1yr_price = f"<span title='Bundle ({bundle_size}x): {bundle_1yr}/GPU, Single (1x): ${single_1yr:.2f}/GPU'>{bundle_1yr}<span style='font-size:8px;color:#666;'> ({bundle_size}x)</span><br><span style='color:#666;font-size:9px;'>${single_1yr:.2f} <span style='font-size:8px;'>(1x)</span></span></span>"
                                else:
                                    contract_1yr_price = bundle_1yr
                            else:
                                contract_1yr_price = bundle_1yr
                        else:
                            contract_1yr_price = "—"
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; text-align: right; font-size: 10px; color: #28a745;">{contract_1yr_price}</td>'

                        # 2-year contract price - show both bundle and single-GPU for affected providers
                        if gpu.get('contract_2yr_price') and gpu['contract_2yr_price'] > 0:
                            bundle_2yr = f"${gpu['contract_2yr_price']:.2f}"
                            # Check if this provider has contract bundle pricing and single-GPU differs
                            has_contract_bundle = bundle_config and any(m in bundle_config['pricing_models'] for m in ['reserved_2yr'])
                            if has_contract_bundle and gpu.get('contract_2yr_single_price') and gpu['contract_2yr_single_price'] > 0:
                                single_2yr = gpu['contract_2yr_single_price']
                                # Only show both if they differ by more than 10%
                                if abs(single_2yr - gpu['contract_2yr_price']) / gpu['contract_2yr_price'] > 0.1:
                                    contract_2yr_price = f"<span title='Bundle ({bundle_size}x): {bundle_2yr}/GPU, Single (1x): ${single_2yr:.2f}/GPU'>{bundle_2yr}<span style='font-size:8px;color:#666;'> ({bundle_size}x)</span><br><span style='color:#666;font-size:9px;'>${single_2yr:.2f} <span style='font-size:8px;'>(1x)</span></span></span>"
                                else:
                                    contract_2yr_price = bundle_2yr
                            else:
                                contract_2yr_price = bundle_2yr
                        else:
                            contract_2yr_price = "—"
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; text-align: right; font-size: 10px; color: #198754;">{contract_2yr_price}</td>'

                        # 3-year contract price - show both bundle and single-GPU for affected providers
                        if gpu.get('contract_3yr_price') and gpu['contract_3yr_price'] > 0:
                            bundle_3yr = f"${gpu['contract_3yr_price']:.2f}"
                            # Check if this provider has contract bundle pricing and single-GPU differs
                            has_contract_bundle = bundle_config and any(m in bundle_config['pricing_models'] for m in ['cud_3yr', 'reserved_3yr'])
                            if has_contract_bundle and gpu.get('contract_3yr_single_price') and gpu['contract_3yr_single_price'] > 0:
                                single_3yr = gpu['contract_3yr_single_price']
                                # Only show both if they differ by more than 10%
                                if abs(single_3yr - gpu['contract_3yr_price']) / gpu['contract_3yr_price'] > 0.1:
                                    contract_3yr_price = f"<span title='Bundle ({bundle_size}x): {bundle_3yr}/GPU, Single (1x): ${single_3yr:.2f}/GPU'>{bundle_3yr}<span style='font-size:8px;color:#666;'> ({bundle_size}x)</span><br><span style='color:#666;font-size:9px;'>${single_3yr:.2f} <span style='font-size:8px;'>(1x)</span></span></span>"
                                else:
                                    contract_3yr_price = bundle_3yr
                            else:
                                contract_3yr_price = bundle_3yr
                        else:
                            contract_3yr_price = "—"
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; text-align: right; font-size: 10px; color: #1e7e34;">{contract_3yr_price}</td>'

                        # Capacity Block price (AWS only)
                        capacity_block_price = f"${gpu['capacity_block_price']:.3f}" if gpu.get('capacity_block_price') and gpu['capacity_block_price'] > 0 else "—"
                        table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; text-align: right; font-size: 10px; color: #9b59b6;">{capacity_block_price}</td>'

                        # Region - show for T1 CSPs and PrimeIntellect
                        if provider['name'].lower() in ['aws', 'azure', 'gcp', 'oci', 'primeintellect']:
                            region = gpu.get('on_demand_region') or gpu.get('spot_region') or gpu.get('contract_region') or gpu.get('capacity_block_region') or ''
                            table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; font-size: 9px; color: #666; white-space: nowrap;">{region}</td>'
                        else:
                            table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; font-size: 9px; color: #666; white-space: nowrap;">—</td>'

                        # Instance Type - show for T1 CSPs and PrimeIntellect (marketplace aggregator where instance names show underlying clouds)
                        if provider['name'].lower() in ['aws', 'azure', 'gcp', 'oci', 'primeintellect']:
                            instance = gpu.get('on_demand_instance') or gpu.get('spot_instance') or gpu.get('contract_instance') or gpu.get('capacity_block_instance') or ''
                            table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; font-size: 9px; color: #666; white-space: nowrap;">{instance}</td>'
                        else:
                            table_html += f'<td style="padding: 4px 8px; border: 1px solid {border_color}; font-size: 9px; color: #666; white-space: nowrap;">—</td>'

                        table_html += "</tr>\n"
            
            table_html += """
                            </table>
                        </td>
                    </tr>
            """
            return table_html
        
        # Add section header
        html_content += f"""
                    <!-- PROVIDER PERFORMANCE HEADER -->
                    <tr>
                        <td style="padding: 18px 18px 8px 18px; background-color: #ffffff;">
                            <h2 style="margin: 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #3498db; padding-left: 8px;">
                                Provider Performance Summary
                            </h2>
                            <p style="margin: 8px 0 0 0; font-size: 11px; color: #7f8c8d;">
                                Analysis of {len(provider_data)} monitored providers (7-day period)
                            </p>
                        </td>
                    </tr>
        """
        
        # Render Tier 1 providers
        if tier1_providers:
            html_content += render_provider_table(
                tier1_providers, 
                "T1 CSPs", 
                bg_color="#f0f7ff", 
                header_color="#e3f2fd", 
                border_color="#bbdefb"
            )
        
        # Render Other GPU Cloud providers
        if other_providers:
            html_content += render_provider_table(
                other_providers,
                "GPU Cloud",
                bg_color="#fff8f0",
                header_color="#fef3e2",
                border_color="#ffe0b3"
            )

        # Render PrimeIntellect Marketplace (excluded from main analysis as it's an aggregator)
        # Instance names reflect the underlying cloud providers they're reselling from
        if primeintellect_data:
            html_content += render_provider_table(
                primeintellect_data,
                "GPU Marketplace (PrimeIntellect)",
                bg_color="#f5f5f5",
                header_color="#eeeeee",
                border_color="#cccccc"
            )

        # Add explanatory text for the pricing columns
        html_content += """
                    <tr>
                        <td style="padding: 0 18px 12px 18px;">
                            <div style="background-color: #e8f4fd; border: 1px solid #bbdefb; padding: 10px; font-size: 10px; color: #495057;">
                                <strong>Pricing Column Notes:</strong>
                                <ul style="margin: 5px 0; padding-left: 20px;">
                                    <li><strong>On-Demand</strong>: Pay-as-you-go hourly rates with no commitment</li>
                                    <li><strong>Spot</strong>: Variable pricing based on available capacity (can be interrupted)</li>
                                    <li><strong>1yr Contract</strong>: Best price with 1-year commitment (includes reserved instances, CUDs, etc.)</li>
                                    <li><strong>2yr Contract</strong>: Best price with 2-year commitment (available from select providers like Verda, Lambda Labs, Vultr)</li>
                                    <li><strong>3yr Contract</strong>: Best price with 3-year commitment (typically 40-60% savings vs on-demand)</li>
                                    <li><strong>Capacity Block</strong>: AWS short-term reserved capacity (1 day to 8 weeks, fixed pricing for guaranteed availability)</li>
                                    <li><strong>Region Display</strong>: For multi-region providers (AWS, Azure, GCP, OCI), we show the primary region using this priority: US East → US West → Europe → Asia → Others</li>
                                    <li>Contract pricing shows the best available rate across all payment options (no upfront, partial, all upfront)</li>
                                    <li>All prices shown are per GPU per hour in USD</li>
                                    <li><strong>GPU Marketplace</strong>: PrimeIntellect is an aggregator/reseller - instance names reflect underlying cloud providers</li>
                                </ul>
                            </div>
                        </td>
                    </tr>
        """
        
        # Add GPU Price Analysis Section with Detailed Provider Breakdown
        key_gpus = ['B200', 'H200', 'MI325X', 'MI300X', 'H100', 'A100', 'V100', 'L40S', 'RTX_PRO_6000_Server']
        gpu_detailed_pricing = []
        
        # Get detailed pricing for each GPU type
        for gpu in key_gpus:
            providers = self.get_detailed_gpu_pricing(gpu, pricing_model='on_demand')
            if providers:
                gpu_detailed_pricing.append({
                    'gpu_type': gpu,
                    'providers': providers
                })
        
        if gpu_detailed_pricing:
            html_content += f"""
                    <!-- GPU PRICE ANALYSIS -->
                    <tr>
                        <td style="padding: 18px; background-color: #f8f9fa;">
                            <h2 style="margin: 0 0 10px 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #3498db; padding-left: 8px;">
                                GPU On-Demand Pricing by Provider
                            </h2>
                            <p style="margin: 0 0 12px 0; font-size: 11px; color: #7f8c8d;">
                                Complete provider breakdown for each GPU type - ON-DEMAND pricing only<br>
                                <em>All prices shown are per GPU per hour. T1 CSPs shown first, then other GPU cloud providers.</em>
                            </p>
            """
            
            # Create a detailed pricing table for each GPU type
            for gpu_data in gpu_detailed_pricing:
                gpu_type = gpu_data['gpu_type']
                providers = gpu_data['providers']
                
                # Calculate average across all providers
                all_prices = [p['avg_per_gpu_price'] for p in providers]
                avg_price = statistics.mean(all_prices) if all_prices else 0
                
                # Separate T1 and others
                t1_providers = [p for p in providers if p['is_t1']]
                other_providers = [p for p in providers if not p['is_t1']]
                
                html_content += f"""
                            <div style="margin-bottom: 20px;">
                                <h3 style="margin: 0 0 8px 0; font-size: 12px; color: #2c3e50; font-weight: 600;">
                                    {gpu_type} - {len(providers)} Providers (Avg: ${avg_price:.3f}/GPU/hr)
                                </h3>
                                
                                <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid #dee2e6; font-size: 10px;">
                                    <tr style="background-color: #f0f7ff;">
                                        <th style="padding: 6px; text-align: left; border: 1px solid #dee2e6; font-size: 9px; font-weight: 600; text-transform: uppercase;">Provider</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; font-weight: 600; text-transform: uppercase;">Avg Price</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; font-weight: 600; text-transform: uppercase;">Min-Max</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; font-weight: 600; text-transform: uppercase;">Instances</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; font-weight: 600; text-transform: uppercase;">Type</th>
                                    </tr>
                """
                
                # Show all providers with custom ordering
                for provider in providers:
                    provider_lower = provider['provider'].lower()
                    
                    # Determine provider category and styling
                    if provider['is_t1']:
                        provider_type = "T1 CSP"
                        type_color = "#1976d2"
                    else:
                        provider_type = "GPU Cloud"
                        type_color = "#f57c00"
                    
                    # Highlight if price is significantly below or above average
                    price_style = ""
                    if provider['avg_per_gpu_price'] < avg_price * 0.8:
                        price_style = "color: #388e3c; font-weight: bold;"  # Green for low price
                    elif provider['avg_per_gpu_price'] > avg_price * 1.2:
                        price_style = "color: #d32f2f; font-weight: bold;"  # Red for high price
                    
                    html_content += f"""
                                    <tr style="background-color: #ffffff;">
                                        <td style="padding: 6px; border: 1px solid #dee2e6;"><strong>{get_provider_display_name(provider['provider'])}</strong></td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #dee2e6; {price_style}">${provider['avg_per_gpu_price']:.3f}</td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #dee2e6; font-size: 9px; color: #666;">
                                            ${provider['min_per_gpu_price']:.3f} - ${provider['max_per_gpu_price']:.3f}
                                        </td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #dee2e6;">{provider['count']}</td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #dee2e6;">
                                            <span style="background-color: {type_color}; color: white; padding: 2px 6px; border-radius: 3px; font-size: 9px;">
                                                {provider_type}
                                            </span>
                                        </td>
                                    </tr>
                    """
                
                html_content += """
                                </table>
                            </div>
                """
            
            html_content += """
                            <div style="background-color: #f0f7ff; border: 1px solid #bbdefb; padding: 10px; margin-top: 10px; font-size: 11px; color: #495057;">
                                <strong>Pricing Notes:</strong>
                                <ul style="margin: 5px 0; padding-left: 20px;">
                                    <li>All prices are per GPU per hour for on-demand instances</li>
                                    <li>Green prices indicate 20%+ below average, red indicates 20%+ above average</li>
                                    <li>T1 CSP = AWS, Azure, GCP, OCI | GPU Cloud = All other GPU cloud providers</li>
                                    <li>Instance count shows unique instance types offering this GPU</li>
                                    <li>Min-Max range shows price variation within each provider</li>
                                </ul>
                            </div>
                        </td>
                    </tr>
            """
        
        # Add Pricing Model Comparison Section
        pricing_model_comparisons = []
        for gpu in key_gpus:
            comparison = self.get_pricing_model_comparison(gpu)
            if comparison and comparison['providers']:
                pricing_model_comparisons.append(comparison)
        
        if pricing_model_comparisons:
            html_content += f"""
                    <!-- PRICING MODEL COMPARISON -->
                    <tr>
                        <td style="padding: 18px; background-color: #fff8f0;">
                            <h2 style="margin: 0 0 10px 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #ff9800; padding-left: 8px;">
                                Pricing Model Comparison
                            </h2>
                            <p style="margin: 0 0 12px 0; font-size: 11px; color: #7f8c8d;">
                                On-demand vs Spot vs Reserved/Contract pricing comparison for providers offering multiple models<br>
                                <em>Shows potential savings through alternative pricing models</em>
                            </p>
            """
            
            for comparison in pricing_model_comparisons[:5]:  # Show top 5 GPU types with multi-model pricing
                gpu_type = comparison['gpu_type']
                providers = comparison['providers']
                
                html_content += f"""
                            <div style="margin-bottom: 20px;">
                                <h3 style="margin: 0 0 8px 0; font-size: 12px; color: #2c3e50; font-weight: 600;">
                                    {gpu_type} - Pricing Model Comparison
                                </h3>
                                
                                <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid #ffe0b3; font-size: 10px;">
                                    <tr style="background-color: #fef3e2;">
                                        <th style="padding: 6px; text-align: left; border: 1px solid #ffe0b3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Provider</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #ffe0b3; font-size: 9px; font-weight: 600; text-transform: uppercase;">On-Demand</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #ffe0b3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Spot</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #ffe0b3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Reserved/Contract</th>
                                        <th style="padding: 6px; text-align: center; border: 1px solid #ffe0b3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Max Savings</th>
                                    </tr>
                """
                
                for provider, models in sorted(providers.items()):
                    on_demand = models.get('on_demand', {})
                    spot = models.get('spot', {})
                    
                    # Aggregate all contract/reserved pricing models
                    reserved = None
                    contract_models = ['reserved', 'reserved_1yr', 'reserved_3yr', 'contract', 
                                     'capacity_blocks', 'cud_1yr', 'cud_3yr',
                                     'reserved_1yr_no_upfront', 'reserved_1yr_partial',
                                     'reserved_3yr_no_upfront', 'reserved_3yr_partial',
                                     'reserved_partial_upfront_1yr', 'reserved_partial_upfront_3yr',
                                     'reserved_no_upfront_1yr', 'reserved_no_upfront_3yr',
                                     '2_year', '6_month', 'commitment', 'serverless']
                    
                    # Find the best (lowest) contract price among all contract models
                    best_contract_price = float('inf')
                    for model in contract_models:
                        if model in models and models[model].get('avg_price', float('inf')) < best_contract_price:
                            reserved = models[model]
                            best_contract_price = reserved.get('avg_price', float('inf'))
                    
                    # Calculate max savings
                    on_demand_price = on_demand.get('avg_price', 0)
                    min_price = float('inf')
                    
                    if spot and spot.get('avg_price'):
                        min_price = min(min_price, spot['avg_price'])
                    if reserved and reserved.get('avg_price'):
                        min_price = min(min_price, reserved['avg_price'])
                    
                    max_savings = 0
                    if on_demand_price > 0 and min_price < float('inf'):
                        max_savings = ((on_demand_price - min_price) / on_demand_price) * 100
                    
                    html_content += f"""
                                    <tr style="background-color: #ffffff;">
                                        <td style="padding: 6px; border: 1px solid #ffe0b3;"><strong>{provider.upper()}</strong></td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #ffe0b3;">
                                            ${on_demand.get('avg_price', 0):.3f}
                                        </td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #ffe0b3;">
                                            {f"${spot['avg_price']:.3f}" if spot else "-"}
                                        </td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #ffe0b3;">
                                            {f"${reserved['avg_price']:.3f}" if reserved else "-"}
                                        </td>
                                        <td style="padding: 6px; text-align: center; border: 1px solid #ffe0b3;">
                                            <span style="color: #388e3c; font-weight: bold;">
                                                {f"{max_savings:.0f}%" if max_savings > 0 else "-"}
                                            </span>
                                        </td>
                                    </tr>
                    """
                
                html_content += """
                                </table>
                            </div>
                """

            # Add footnote about bundle pricing
            html_content += """
                            <div style="margin-top: 10px; padding: 8px; background-color: #fff8e1; border: 1px solid #ffe0b3; font-size: 10px; color: #666;">
                                <strong>Note:</strong> Reserved/Contract prices may reflect bundle (multi-GPU) rates which are lower per-GPU than single-GPU instances.
                                See Provider Performance table for detailed bundle vs single pricing breakdown.
                            </div>
            """

            html_content += """
                        </td>
                    </tr>
            """

        # Add GPU Comparison Summary Section
        gpu_comparisons = self.get_gpu_comparison_summary()
        if gpu_comparisons:
            html_content += f"""
                    <!-- GPU COMPARISON SUMMARY -->
                    <tr>
                        <td style="padding: 18px; background-color: #f0fff0;">
                            <h2 style="margin: 0 0 10px 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #4caf50; padding-left: 8px;">
                                Cross-GPU Price Comparison
                            </h2>
                            <p style="margin: 0 0 12px 0; font-size: 11px; color: #7f8c8d;">
                                Comparative analysis across different GPU types for strategic planning<br>
                                <em>All prices are on-demand, per GPU per hour</em>
                            </p>
                            
                            <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid #c3e6c3; font-size: 10px;">
                                <tr style="background-color: #e8f5e8;">
                                    <th style="padding: 6px; text-align: left; border: 1px solid #c3e6c3; font-size: 9px; font-weight: 600; text-transform: uppercase;">GPU Type</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Providers</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Avg Price</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Price Range</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Price Spread</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-size: 9px; font-weight: 600; text-transform: uppercase;">Total Instances</th>
                                </tr>
            """
            
            for gpu in gpu_comparisons:
                spread_pct = (gpu['price_spread'] / gpu['avg_price'] * 100) if gpu['avg_price'] > 0 else 0
                
                # No color coding for price tiers
                price_color = ""
                
                html_content += f"""
                                <tr style="background-color: #ffffff;">
                                    <td style="padding: 6px; border: 1px solid #c3e6c3;"><strong>{gpu['gpu_type']}</strong></td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid #c3e6c3;">{gpu['provider_count']}</td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-weight: bold;">
                                        ${gpu['avg_price']:.3f}
                                    </td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid #c3e6c3; font-size: 9px;">
                                        ${gpu['min_price']:.3f} - ${gpu['max_price']:.3f}
                                    </td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid #c3e6c3;">
                                        {spread_pct:.0f}%
                                    </td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid #c3e6c3;">{gpu['total_instances']}</td>
                                </tr>
                """
            
            html_content += """
                            </table>
                            
                            <div style="background-color: #e8f5e8; border: 1px solid #c3e6c3; padding: 10px; margin-top: 10px; font-size: 11px; color: #495057;">
                                <strong>Market Analysis Notes:</strong>
                                <ul style="margin: 5px 0; padding-left: 20px;">
                                    <li>All prices shown are per GPU per hour for on-demand instances</li>
                                    <li>Price Spread % = (Max - Min) / Avg × 100 - indicates market volatility</li>
                                    <li>Higher spread percentages suggest greater price variance across providers</li>
                                </ul>
                            </div>
                        </td>
                    </tr>
            """
        
        # Add GPU Market Breakdown Section
        if market_stats['gpu_type_stats']:
            # Separate GPUs from ASICs and sort according to priority
            gpu_types = {}
            asic_types = {}
            
            priority_gpus = ['b200', 'h200', 'h100', 'mi325x', 'mi300x']
            asic_keywords = ['trillium', 'trainium', 'inferentia', 'tpu', 'ironwood']
            
            for gpu_type, stats in market_stats['gpu_type_stats'].items():
                gpu_type_lower = gpu_type.lower()
                
                # Check if it's an ASIC
                is_asic = any(asic in gpu_type_lower for asic in asic_keywords)
                
                if is_asic:
                    asic_types[gpu_type] = stats
                else:
                    gpu_types[gpu_type] = stats
            
            def gpu_sort_key(item):
                gpu_type, stats = item
                gpu_type_lower = gpu_type.lower()
                
                # Priority ordering
                for i, priority_gpu in enumerate(priority_gpus):
                    if priority_gpu in gpu_type_lower:
                        return f'0{i}_{gpu_type_lower}'
                
                # Everything else alphabetical
                return f'1_{gpu_type_lower}'
            
            def asic_sort_key(item):
                gpu_type, stats = item
                gpu_type_lower = gpu_type.lower()
                
                # Sort order: AWS ASICs first (Trainium, Inferentia), then Google TPUs, then others
                if 'trainium' in gpu_type_lower:
                    return f'0_trainium_{gpu_type_lower}'
                elif 'inferentia' in gpu_type_lower:
                    return f'1_inferentia_{gpu_type_lower}'
                elif 'tpu' in gpu_type_lower:
                    # Sort TPUs by version (v3, v4, v5e, v5p, v6e)
                    if 'v3' in gpu_type_lower:
                        return f'2_tpu_0_v3'
                    elif 'v4' in gpu_type_lower:
                        return f'2_tpu_1_v4'
                    elif 'v5e' in gpu_type_lower:
                        return f'2_tpu_2_v5e'
                    elif 'v5p' in gpu_type_lower:
                        return f'2_tpu_3_v5p'
                    elif 'v6e' in gpu_type_lower:
                        return f'2_tpu_4_v6e'
                    else:
                        return f'2_tpu_9_{gpu_type_lower}'
                elif 'ironwood' in gpu_type_lower:
                    return f'3_ironwood_{gpu_type_lower}'
                elif 'trillium' in gpu_type_lower:
                    return f'4_trillium_{gpu_type_lower}'
                else:
                    return f'9_{gpu_type_lower}'
            
            # Sort GPUs and ASICs
            sorted_gpu_types = sorted(gpu_types.items(), key=gpu_sort_key)
            sorted_asic_types = sorted(asic_types.items(), key=asic_sort_key)
            
            def render_compute_table(compute_types, title, icon, bg_color, header_color, border_color):
                if not compute_types:
                    return ""
                    
                table_html = f"""
                    <!-- {title.upper()} BREAKDOWN -->
                    <tr>
                        <td style="padding: 18px; background-color: {bg_color};">
                            <h3 style="margin: 0 0 10px 0; font-size: 12px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 2px solid #3498db; padding-left: 6px;">
                                {title} ({len(compute_types)} types)
                            </h3>
                            <p style="margin: 0 0 12px 0; font-size: 11px; color: #7f8c8d;">
                                Per-unit pricing for like-for-like comparison across providers
                            </p>
                            
                            <table width="100%" cellpadding="4" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid {border_color}; font-size: 11px;">
                                <tr style="background-color: {header_color};">
                                    <th style="padding: 6px; text-align: left; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Type</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Providers</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Instances</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Records</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Avg/Unit-Hr</th>
                                    <th style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 9px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">Price Range</th>
                                </tr>
                """
                
                for compute_type, stats in compute_types[:12]:  # Show top 12 per category
                    table_html += f"""
                                <tr style="background-color: #ffffff;">
                                    <td style="padding: 6px; border: 1px solid {border_color}; font-size: 11px;"><strong>{compute_type}</strong></td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 11px;">{stats['providers_offering']}</td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 11px;">{stats['instance_types']}</td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 11px;">{stats['records']:,}</td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 11px;">
                                        <strong>${stats['avg_per_gpu_price']:.3f}</strong>
                                    </td>
                                    <td style="padding: 6px; text-align: center; border: 1px solid {border_color}; font-size: 10px;">
                                        ${stats['min_per_gpu_price']:.3f} - ${stats['max_per_gpu_price']:.3f}
                                    </td>
                                </tr>
                    """
                
                table_html += """
                            </table>
                        </td>
                    </tr>
                """
                return table_html
            
            # Add section header
            html_content += f"""
                    <!-- COMPUTE MARKET BREAKDOWN HEADER -->
                    <tr>
                        <td style="padding: 18px; background-color: #f8f9fa;">
                            <h2 style="margin: 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #3498db; padding-left: 8px;">
                                Compute Market Breakdown
                            </h2>
                            <p style="margin: 8px 0 0 0; font-size: 11px; color: #7f8c8d;">
                                Per-unit pricing analysis by compute type for strategic procurement decisions
                            </p>
                        </td>
                    </tr>
            """
            
            # Render GPU table
            if sorted_gpu_types:
                html_content += render_compute_table(
                    sorted_gpu_types,
                    "GPU Market (Per-GPU Pricing)",
                    "",
                    bg_color="#f0fff0",
                    header_color="#e8f5e8", 
                    border_color="#c3e6c3"
                )
            
            # Render ASIC table
            if sorted_asic_types:
                html_content += render_compute_table(
                    sorted_asic_types,
                    "ASIC Market (Per-Unit Pricing)",
                    "",
                    bg_color="#fff0f8",
                    header_color="#fce8f3",
                    border_color="#f8c2e0"
                )
        
        # Add New Instances Section (moved down after AI commentary)
        if new_instances:
            html_content += f"""
                    <!-- NEW INSTANCES ALERT -->
                    <tr>
                        <td style="padding: 18px; background-color: #eafaf1;">
                            <h2 style="margin: 0 0 10px 0; font-size: 14px; color: #27ae60; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #27ae60; padding-left: 8px;">
                                New GPU Instances Detected ({len(new_instances)} instances)
                            </h2>
                            <p style="margin: 0 0 12px 0; color: #27ae60; font-size: 12px;">
                                {len(new_instances)} new GPU instances discovered across {len(set(i['provider'] for i in new_instances))} providers
                            </p>
                            
                            <table width="100%" cellpadding="6" cellspacing="0" border="1" style="border-collapse: collapse; border: 1px solid #d5e8d4;">
                                <tr style="background-color: #f1f8e9;">
                                    <th style="padding: 8px; text-align: left; font-size: 10px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; border: 1px solid #d5e8d4;">Provider</th>
                                    <th style="padding: 8px; text-align: left; font-size: 10px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; border: 1px solid #d5e8d4;">Instance</th>
                                    <th style="padding: 8px; text-align: left; font-size: 10px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; border: 1px solid #d5e8d4;">GPU</th>
                                    <th style="padding: 8px; text-align: left; font-size: 10px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; border: 1px solid #d5e8d4;">Region</th>
                                    <th style="padding: 8px; text-align: left; font-size: 10px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; border: 1px solid #d5e8d4;">Per GPU</th>
                                    <th style="padding: 8px; text-align: left; font-size: 10px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px; border: 1px solid #d5e8d4;">Total</th>
                                </tr>
            """
            
            for instance in new_instances[:15]:  # Show top 15 new instances
                gpu_count_display = f"{instance['avg_gpu_count']:.0f}" if instance['avg_gpu_count'] > 1 else "1"
                html_content += f"""
                                <tr style="background-color: #ffffff;">
                                    <td style="padding: 6px; border: 1px solid #d5e8d4; font-size: 11px;"><strong>{instance['provider'].upper()}</strong></td>
                                    <td style="padding: 6px; border: 1px solid #d5e8d4; font-size: 11px;">{instance['instance_type']}</td>
                                    <td style="padding: 6px; border: 1px solid #d5e8d4; font-size: 11px;"><strong>{instance['gpu_type']}</strong></td>
                                    <td style="padding: 6px; border: 1px solid #d5e8d4; font-size: 11px;">{instance['region']}</td>
                                    <td style="padding: 6px; border: 1px solid #d5e8d4; font-size: 11px;">
                                        <strong>${instance['min_per_gpu_price']:.3f}</strong>
                                    </td>
                                    <td style="padding: 6px; border: 1px solid #d5e8d4; font-size: 10px; color: #7f8c8d;">
                                        ${instance['min_total_price']:.3f}/hr
                                    </td>
                                </tr>
                """
            
            html_content += """
                            </table>
                        </td>
                    </tr>
            """
        
        # Add AI Insights Section (moved down to end)
        html_content += f"""
                    <!-- AI INSIGHTS -->
                    <tr>
                        <td style="padding: 18px; background-color: #ffffff;">
                            <h2 style="margin: 0 0 10px 0; font-size: 14px; color: #2c3e50; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; border-left: 3px solid #3498db; padding-left: 8px;">
                                Data Commentary and Observations
                            </h2>
                            <div style="background-color: #f8f9fa; border: 1px solid #e8e8e8; padding: 16px; border-radius: 2px;">
                                <p style="margin: 0 0 12px 0; font-weight: 500; color: #7f8c8d; font-size: 10px; text-transform: uppercase; letter-spacing: 0.3px;">AI Analysis • GPT-4o-mini</p>
                                <div style="font-size: 12px; line-height: 1.5; color: #2c3e50; font-family: 'Segoe UI', Arial, sans-serif;">
                                    {self._format_consulting_output(llm_insights)}
                                </div>
                            </div>
                        </td>
                    </tr>
        """

        # Add Collector Status Summary Table
        html_content += self.generate_collector_status_html()

        # Footer
        html_content += f"""
                    <!-- FOOTER -->
                    <tr>
                        <td style="padding: 16px; background-color: #2c3e50; color: #ffffff; text-align: center; font-size: 10px;">
                            <p style="margin: 0 0 4px 0; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3px;">GPU Pricing Intelligence Platform</p>
                            <p style="margin: 0 0 4px 0; opacity: 0.9;">Data updated daily at 6:00 AM UTC | GPU Pricing Intelligence</p>
                            <p style="margin: 0; opacity: 0.8;">Enhanced with OpenAI GPT-4o-mini analysis | {market_stats['total_records']:,} pricing records analyzed</p>
                        </td>
                    </tr>
                    
                </table>
                
            </td>
        </tr>
    </table>
    
</body>
</html>"""
        
        self.logger.info(f"Generated Outlook-compatible email: {len(html_content)} characters")
        return html_content
    
    def send_outlook_compatible_email(self) -> bool:
        """Send Outlook-compatible daily summary email"""
        if not self.email_enabled:
            self.logger.error("Email not configured")
            return False
        
        try:
            self.logger.info("Starting Outlook-compatible email generation")
            
            # Generate email content
            html_content = self.generate_outlook_compatible_email()
            
            if not html_content or len(html_content) < 1000:
                self.logger.error("Email content too short or empty")
                return False
                
            # Create message
            msg = MIMEMultipart('alternative')
            msg['Subject'] = f"GPU Cloud Intelligence Report - {datetime.now().strftime('%B %d, %Y')} [New Instances Detected]"
            msg['From'] = self.email_config['smtp_username']
            msg['To'] = self.email_recipient
            
            # Add HTML content
            html_part = MIMEText(html_content, 'html', 'utf-8')
            msg.attach(html_part)
            
            # Send email
            self.logger.info("Sending Outlook-compatible email...")
            with smtplib.SMTP(self.email_config['smtp_server'], self.email_config['smtp_port']) as server:
                server.starttls()
                server.login(self.email_config['smtp_username'], self.email_config['smtp_password'])
                server.send_message(msg)
            
            self.logger.info(f"Outlook-compatible email sent successfully to {self.email_recipient}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to send email: {e}")
            return False

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    generator = OutlookCompatibleSummaryGenerator()
    success = generator.send_outlook_compatible_email()
    
    if success:
        print("✅ Outlook-compatible email sent successfully!")
    else:
        print("❌ Failed to send email")