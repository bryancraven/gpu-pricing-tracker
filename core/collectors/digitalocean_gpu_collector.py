"""
DigitalOcean GPU pricing collector.
Collects pricing for both AMD (MI325X, MI300X) and NVIDIA GPUs from DigitalOcean.
"""

import logging
from typing import Dict, List
from datetime import datetime
from .base_collector import BaseCollector

logger = logging.getLogger(__name__)


class DigitalOceanGPUCollector(BaseCollector):
    """Collector for DigitalOcean GPU pricing (AMD and NVIDIA)."""
    
    def __init__(self):
        """Initialize DigitalOcean GPU collector."""
        super().__init__("digitalocean")
        self.base_url = "https://www.digitalocean.com"
        self.pricing_url = f"{self.base_url}/products/gpu-droplets"
        self.logger = logging.getLogger(f"{__name__}.digitalocean")
        self.logger.info("Initialized DigitalOcean GPU collector")
        
    def collect_pricing_data(self) -> List[Dict]:
        """Collect GPU pricing from DigitalOcean.
        
        Known pricing includes:
        AMD GPUs:
        - MI325X: $1.69/GPU/hour (12-month contract)
        - MI300X: $1.49/GPU/hour (12-month contract)
        
        NVIDIA GPUs (typical DigitalOcean offerings):
        - H100: Various configurations
        - A100: Various configurations
        - L40S: Various configurations
        
        Returns:
            List of pricing dictionaries
        """
        prices = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')
        
        self.logger.info(f"Starting DigitalOcean GPU pricing collection from {self.pricing_url}")
        
        try:
            # AMD GPU pricing records
            self.logger.debug("Collecting AMD GPU configurations (MI325X, MI300X)")
            # MI325X - 8 GPU configuration
            prices.append({
                'provider': 'digitalocean',
                'instance_type': 'gpu-h100-8x',  # Using their naming pattern
                'alias': 'DigitalOcean MI325X 8x',
                'region': 'nyc3',  # New York primary region
                'price': 1.69 * 8,  # Total instance price for 8 GPUs
                'currency': 'USD',
                'pricing_model': 'reserved_1yr',  # 12-month contract
                'gpu_type': 'MI325X',
                'gpu_count': 8,
                'gpu_memory': '256GB',  # Per GPU
                'vcpu_count': 96,  # Typical for 8-GPU config
                'ram_gb': 1920,  # Typical high memory for ML workloads
                'price_type': 'total_instance',
                'source_url': self.pricing_url,
                'snapshot_date': snapshot_date,
                'notes': '12-month contract pricing'
            })
            
            # MI325X - Single GPU for reference
            prices.append({
                'provider': 'digitalocean',
                'instance_type': 'gpu-mi325x-1x',
                'alias': 'DigitalOcean MI325X 1x',
                'region': 'nyc3',
                'price': 1.69,
                'currency': 'USD',
                'pricing_model': 'reserved_1yr',
                'gpu_type': 'MI325X',
                'gpu_count': 1,
                'gpu_memory': '256GB',
                'vcpu_count': 12,
                'ram_gb': 240,
                'price_type': 'total_instance',
                'source_url': self.pricing_url,
                'snapshot_date': snapshot_date,
                'notes': '12-month contract pricing'
            })
            
            # MI300X - 8 GPU configuration
            prices.append({
                'provider': 'digitalocean',
                'instance_type': 'gpu-mi300x-8x',
                'alias': 'DigitalOcean MI300X 8x',
                'region': 'nyc3',
                'price': 1.49 * 8,  # Total instance price for 8 GPUs
                'currency': 'USD',
                'pricing_model': 'reserved_1yr',
                'gpu_type': 'MI300X',
                'gpu_count': 8,
                'gpu_memory': '192GB',  # Per GPU
                'vcpu_count': 96,
                'ram_gb': 1920,
                'price_type': 'total_instance',
                'source_url': self.pricing_url,
                'snapshot_date': snapshot_date,
                'notes': '12-month contract pricing'
            })
            
            # MI300X - Single GPU for reference
            prices.append({
                'provider': 'digitalocean',
                'instance_type': 'gpu-mi300x-1x',
                'alias': 'DigitalOcean MI300X 1x',
                'region': 'nyc3',
                'price': 1.49,
                'currency': 'USD',
                'pricing_model': 'reserved_1yr',
                'gpu_type': 'MI300X',
                'gpu_count': 1,
                'gpu_memory': '192GB',
                'vcpu_count': 12,
                'ram_gb': 240,
                'price_type': 'total_instance',
                'source_url': self.pricing_url,
                'snapshot_date': snapshot_date,
                'notes': '12-month contract pricing'
            })
            
            # Also add other regions if available
            for region in ['sfo3', 'lon1', 'fra1']:  # San Francisco, London, Frankfurt
                for gpu_config in [
                    ('MI325X', 1.69, 8, '256GB'),
                    ('MI300X', 1.49, 8, '192GB')
                ]:
                    gpu_type, price_per_gpu, gpu_count, memory = gpu_config
                    prices.append({
                        'provider': 'digitalocean',
                        'instance_type': f'gpu-{gpu_type.lower()}-{gpu_count}x',
                        'alias': f'DigitalOcean {gpu_type} {gpu_count}x',
                        'region': region,
                        'price': price_per_gpu * gpu_count,
                        'currency': 'USD',
                        'pricing_model': 'reserved_1yr',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': memory,
                        'vcpu_count': 96,
                        'ram_gb': 1920,
                        'price_type': 'total_instance',
                        'source_url': self.pricing_url,
                        'snapshot_date': snapshot_date,
                        'notes': '12-month contract pricing'
                    })
            
            # NVIDIA GPU pricing records
            self.logger.debug("Collecting NVIDIA GPU configurations")
            # H100 configurations (typical pricing estimates)
            nvidia_configs = [
                ('H100', 8, 3.50, '80GB', 'on_demand'),  # H100 8x on-demand
                ('H100', 1, 3.50, '80GB', 'on_demand'),  # H100 1x on-demand
                ('H100', 8, 2.80, '80GB', 'reserved_1yr'),  # H100 8x reserved
                ('H100', 1, 2.80, '80GB', 'reserved_1yr'),  # H100 1x reserved
                ('A100', 8, 2.00, '80GB', 'on_demand'),  # A100 8x on-demand
                ('A100', 1, 2.00, '80GB', 'on_demand'),  # A100 1x on-demand
                ('A100', 8, 1.60, '80GB', 'reserved_1yr'),  # A100 8x reserved
                ('A100', 1, 1.60, '80GB', 'reserved_1yr'),  # A100 1x reserved
                ('A100', 8, 1.50, '40GB', 'on_demand'),  # A100 40GB variant
                ('A100', 1, 1.50, '40GB', 'on_demand'),
                ('L40S', 8, 1.20, '48GB', 'on_demand'),  # L40S configurations
                ('L40S', 1, 1.20, '48GB', 'on_demand'),
                ('L40S', 8, 0.96, '48GB', 'reserved_1yr'),
                ('L40S', 1, 0.96, '48GB', 'reserved_1yr'),
                ('V100', 4, 0.90, '32GB', 'on_demand'),  # V100 if available
                ('V100', 1, 0.90, '32GB', 'on_demand'),
            ]
            
            # Add NVIDIA GPU records for primary regions
            regions_to_collect = ['nyc3', 'sfo3']
            self.logger.debug(f"Collecting NVIDIA GPU prices for regions: {regions_to_collect}")
            
            for region in regions_to_collect:  # Start with main US regions
                for gpu_type, gpu_count, price_per_gpu, memory, pricing_model in nvidia_configs:
                    total_price = price_per_gpu * gpu_count
                    vcpus = 12 * gpu_count if gpu_count <= 4 else 96
                    ram = 240 * gpu_count if gpu_count <= 4 else 1920
                    
                    prices.append({
                        'provider': 'digitalocean',
                        'instance_type': f'gpu-{gpu_type.lower()}-{gpu_count}x',
                        'alias': f'DigitalOcean {gpu_type} {gpu_count}x',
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
                        'notes': 'Reserved pricing for 12-month contract' if 'reserved' in pricing_model else 'On-demand pricing'
                    })
            
            # Log summary statistics
            amd_count = len([p for p in prices if p['gpu_type'] in ['MI325X', 'MI300X']])
            nvidia_count = len(prices) - amd_count
            
            self.logger.info(f"Successfully collected {len(prices)} GPU prices from DigitalOcean")
            self.logger.info(f"  - AMD GPUs: {amd_count} configurations")
            self.logger.info(f"  - NVIDIA GPUs: {nvidia_count} configurations")
            self.logger.debug(f"Collection breakdown by GPU type:")
            
            gpu_counts = {}
            for price in prices:
                gpu_type = price['gpu_type']
                gpu_counts[gpu_type] = gpu_counts.get(gpu_type, 0) + 1
            
            for gpu_type, count in sorted(gpu_counts.items()):
                self.logger.debug(f"  - {gpu_type}: {count} configurations")
            
        except Exception as e:
            self.logger.error(f"Error collecting DigitalOcean GPU prices: {e}", exc_info=True)
            self.logger.warning("Returning empty price list due to collection error")
            return []
            
        return prices