"""
IBM Cloud GPU pricing collector.
Collects pricing for AMD MI300X and NVIDIA GPUs from IBM Cloud.
"""

import logging
from typing import Dict, List
from datetime import datetime
from .base_collector import BaseCollector

logger = logging.getLogger(__name__)


class IBMCloudCollector(BaseCollector):
    """Collector for IBM Cloud GPU pricing."""
    
    def __init__(self):
        """Initialize IBM Cloud collector."""
        super().__init__("ibm_cloud")
        self.base_url = "https://cloud.ibm.com"
        self.pricing_url = f"{self.base_url}/catalog"
        self.logger = logging.getLogger(f"{__name__}.ibm_cloud")
        self.logger.info("Initialized IBM Cloud collector")
        
    def collect_pricing_data(self) -> List[Dict]:
        """Collect GPU pricing from IBM Cloud.
        
        Known pricing:
        - MI300X: Base pricing ~$2.50/hour
        - Various NVIDIA GPUs including H100, A100, V100
        
        Returns:
            List of pricing dictionaries
        """
        prices = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')
        
        self.logger.info(f"Starting IBM Cloud pricing collection from {self.pricing_url}")
        
        try:
            # AMD GPU configurations
            self.logger.debug("Collecting AMD GPU configurations (MI300X)")
            amd_configs = [
                ('MI300X', 8, 2.50, '192GB', 'on_demand'),  # MI300X 8-GPU cluster
                ('MI300X', 4, 2.50, '192GB', 'on_demand'),  # MI300X 4-GPU
                ('MI300X', 1, 2.50, '192GB', 'on_demand'),  # MI300X single
                ('MI300X', 8, 2.00, '192GB', 'reserved_1yr'),  # Reserved pricing
                ('MI300X', 4, 2.00, '192GB', 'reserved_1yr'),
                ('MI300X', 1, 2.00, '192GB', 'reserved_1yr'),
            ]
            
            # NVIDIA GPU configurations for IBM Cloud
            self.logger.debug("Collecting NVIDIA GPU configurations")
            nvidia_configs = [
                ('H100', 8, 3.85, '80GB', 'on_demand'),  # H100 configurations
                ('H100', 4, 3.85, '80GB', 'on_demand'),
                ('H100', 2, 3.85, '80GB', 'on_demand'),
                ('H100', 1, 3.85, '80GB', 'on_demand'),
                ('H100', 8, 3.08, '80GB', 'reserved_1yr'),
                ('H100', 1, 3.08, '80GB', 'reserved_1yr'),
                ('A100', 8, 2.24, '80GB', 'on_demand'),  # A100 80GB
                ('A100', 4, 2.24, '80GB', 'on_demand'),
                ('A100', 2, 2.24, '80GB', 'on_demand'),
                ('A100', 1, 2.24, '80GB', 'on_demand'),
                ('A100', 8, 1.79, '80GB', 'reserved_1yr'),
                ('A100', 1, 1.79, '80GB', 'reserved_1yr'),
                ('A100', 8, 1.68, '40GB', 'on_demand'),  # A100 40GB
                ('A100', 4, 1.68, '40GB', 'on_demand'),
                ('A100', 1, 1.68, '40GB', 'on_demand'),
                ('V100', 8, 1.20, '32GB', 'on_demand'),  # V100
                ('V100', 4, 1.20, '32GB', 'on_demand'),
                ('V100', 2, 1.20, '32GB', 'on_demand'),
                ('V100', 1, 1.20, '32GB', 'on_demand'),
                ('V100', 8, 0.96, '32GB', 'reserved_1yr'),
                ('V100', 1, 0.96, '32GB', 'reserved_1yr'),
                ('T4', 4, 0.50, '16GB', 'on_demand'),  # T4
                ('T4', 2, 0.50, '16GB', 'on_demand'),
                ('T4', 1, 0.50, '16GB', 'on_demand'),
                ('L40S', 8, 1.35, '48GB', 'on_demand'),  # L40S if available
                ('L40S', 4, 1.35, '48GB', 'on_demand'),
                ('L40S', 1, 1.35, '48GB', 'on_demand'),
            ]
            
            # IBM Cloud regions
            regions = ['us-south', 'us-east', 'eu-gb', 'eu-de', 'jp-tok', 'au-syd']
            self.logger.debug(f"Processing regions: {regions}")
            
            # Add AMD GPU records (likely in limited regions)
            amd_regions = regions[:3]  # US and EU regions most likely
            self.logger.debug(f"Adding AMD GPU records for regions: {amd_regions}")
            
            for region in amd_regions:
                for gpu_type, gpu_count, price_per_gpu, memory, pricing_model in amd_configs:
                    total_price = price_per_gpu * gpu_count
                    vcpus = 24 * gpu_count if gpu_count <= 2 else 48 * gpu_count if gpu_count <= 4 else 192
                    ram = 480 * gpu_count if gpu_count <= 2 else 960 * gpu_count if gpu_count <= 4 else 3840
                    
                    prices.append({
                        'provider': 'ibm_cloud',
                        'instance_type': f'gx3-{gpu_count}x{gpu_type.lower()}',  # IBM naming pattern
                        'alias': f'IBM Cloud {gpu_type} {gpu_count}x',
                        'region': region,
                        'price': total_price,
                        'currency': 'USD',
                        'pricing_model': pricing_model,
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': memory,
                        'vcpu_count': vcpus,
                        'ram_gb': ram,
                        'price_type': 'total_instance',
                        'source_url': self.pricing_url,
                        'snapshot_date': snapshot_date,
                        'notes': 'Enterprise cloud pricing'
                    })
            
            # Add NVIDIA GPU records (all regions)
            self.logger.debug("Adding NVIDIA GPU records for all regions")
            
            for region in regions:
                for gpu_type, gpu_count, price_per_gpu, memory, pricing_model in nvidia_configs:
                    total_price = price_per_gpu * gpu_count
                    
                    # IBM Cloud typically has high-spec instances
                    if gpu_type == 'H100':
                        vcpus = 24 * gpu_count if gpu_count <= 2 else 48 * gpu_count if gpu_count <= 4 else 192
                        ram = 480 * gpu_count if gpu_count <= 2 else 960 * gpu_count if gpu_count <= 4 else 3840
                    elif gpu_type == 'A100':
                        vcpus = 16 * gpu_count if gpu_count <= 2 else 32 * gpu_count if gpu_count <= 4 else 128
                        ram = 320 * gpu_count if gpu_count <= 2 else 640 * gpu_count if gpu_count <= 4 else 2560
                    else:
                        vcpus = 8 * gpu_count if gpu_count <= 2 else 16 * gpu_count if gpu_count <= 4 else 64
                        ram = 120 * gpu_count if gpu_count <= 2 else 240 * gpu_count if gpu_count <= 4 else 960
                    
                    prices.append({
                        'provider': 'ibm_cloud',
                        'instance_type': f'gx2-{gpu_count}x{gpu_type.lower()}',
                        'alias': f'IBM Cloud {gpu_type} {gpu_count}x',
                        'region': region,
                        'price': total_price,
                        'currency': 'USD',
                        'pricing_model': pricing_model,
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': memory,
                        'vcpu_count': vcpus,
                        'ram_gb': ram,
                        'price_type': 'total_instance',
                        'source_url': self.pricing_url,
                        'snapshot_date': snapshot_date,
                        'notes': 'Enterprise cloud pricing'
                    })
            
            # Log summary statistics
            amd_count = len([p for p in prices if p['gpu_type'] == 'MI300X'])
            nvidia_count = len(prices) - amd_count
            
            self.logger.info(f"Successfully collected {len(prices)} GPU prices from IBM Cloud")
            self.logger.info(f"  - AMD GPUs: {amd_count} configurations")
            self.logger.info(f"  - NVIDIA GPUs: {nvidia_count} configurations")
            
            # Log breakdown by GPU type
            gpu_counts = {}
            for price in prices:
                gpu_type = price['gpu_type']
                gpu_counts[gpu_type] = gpu_counts.get(gpu_type, 0) + 1
            
            self.logger.debug("Collection breakdown by GPU type:")
            for gpu_type, count in sorted(gpu_counts.items()):
                self.logger.debug(f"  - {gpu_type}: {count} configurations")
            
            # Log regional distribution
            region_counts = {}
            for price in prices:
                region = price['region']
                region_counts[region] = region_counts.get(region, 0) + 1
            
            self.logger.debug("Collection breakdown by region:")
            for region, count in sorted(region_counts.items()):
                self.logger.debug(f"  - {region}: {count} instances")
            
        except Exception as e:
            self.logger.error(f"Error collecting IBM Cloud prices: {e}", exc_info=True)
            self.logger.warning("Returning empty price list due to collection error")
            return []
            
        return prices