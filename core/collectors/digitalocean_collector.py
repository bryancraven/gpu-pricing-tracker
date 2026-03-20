#!/usr/bin/env python3
"""
Digital Ocean GPU Pricing Collector
Collects GPU pricing data from Digital Ocean GPU Droplets by parsing Next.js data
"""

import requests
import logging
import json
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class DigitalOceanCollector:
    """
    Digital Ocean pricing collector for GPU Droplets
    Extracts pricing from Next.js data structure on the pricing page
    """
    
    def __init__(self):
        self.provider = "digitalocean"
        self.base_url = "https://www.digitalocean.com"
        self.pricing_url = f"{self.base_url}/pricing/gpu-droplets"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Digital Ocean GPU pricing data from Next.js JSON
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Get GPU pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Find Next.js data script
            next_data_script = soup.find('script', id='__NEXT_DATA__')
            if not next_data_script:
                logger.error("Could not find __NEXT_DATA__ script on page")
                return []
            
            # Parse JSON data
            try:
                data = json.loads(next_data_script.string)
                plans = data['props']['pageProps']['data']['plans']
                extras = data['props']['pageProps']['data'].get('extras', {})
            except (json.JSONDecodeError, KeyError) as e:
                logger.error(f"Error parsing Next.js data: {str(e)}")
                return []
            
            # Extract pricing from plans
            for plan in plans:
                pricing_records = self._extract_plan_pricing(plan)
                pricing_data.extend(pricing_records)
            
            # Extract commitment pricing from extras
            if 'commitment' in extras:
                commitment_records = self._extract_commitment_pricing(extras['commitment'])
                pricing_data.extend(commitment_records)
            
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []

    def _extract_plan_pricing(self, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract pricing records from a plan object"""
        pricing_records = []
        
        try:
            # Extract basic info
            slug = plan.get('slug', '')
            description = plan.get('description', '')
            architecture = plan.get('architecture', '')
            
            # Extract GPU info
            gpu_info = plan.get('gpu', {})
            gpu_memory = gpu_info.get('memory', 0)
            gpu_variant = gpu_info.get('variant', 1)  # Number of GPUs
            
            # Determine GPU type and count from description and slug
            gpu_type, gpu_count = self._parse_gpu_info(description, slug, gpu_variant)
            
            if not gpu_type:
                logger.warning(f"Could not determine GPU type for plan: {slug}")
                return []
            
            # Extract compute resources
            memory_gb = plan.get('memory', 0)
            cpu_count = plan.get('cpus', 0)
            
            # Extract disk info
            disk_info = plan.get('disk', {})
            boot_disk_gb = disk_info.get('boot', 0)
            scratch_disk_gb = disk_info.get('scratch', 0)
            total_disk_gb = boot_disk_gb + scratch_disk_gb
            
            # Extract network info
            network_info = plan.get('network', {})
            network_throughput = network_info.get('throughput', '')
            
            # Extract on-demand pricing
            price_info = plan.get('price', {})
            hourly_price = price_info.get('hourly')
            
            if hourly_price is not None:
                record = {
                    'provider': self.provider,
                    'instance_type': slug if slug else f"gpu-{gpu_type.lower()}-{gpu_count}x",
                    'region': 'global',  # DigitalOcean pricing is global
                    'availability_zone': None,
                    'pricing_model': 'on_demand',
                    'contract_length': None,
                    'price': hourly_price,
                        'price_type': 'total_instance',
                    'currency': 'USD',
                    'unit': 'hour',
                    'gpu_type': gpu_type,
                    'gpu_count': gpu_count,
                    'gpu_memory': f"{gpu_memory}GB",
                    'vcpu_count': cpu_count,
                    'ram_gb': memory_gb,
                    'storage_gb': total_disk_gb,
                    'network_performance': f"{network_throughput}Gbps" if network_throughput else None,
                    'architecture': architecture,
                    'snapshot_date': datetime.now().isoformat()
                }
                
                if self.validate_pricing_record(record):
                    pricing_records.append(record)
            
            # Extract promotional pricing if available
            promo_info = plan.get('promotion', {})
            if promo_info:
                promo_price_info = promo_info.get('price', {})
                promo_hourly = promo_price_info.get('hourly')
                
                if promo_hourly is not None and promo_hourly != hourly_price:
                    promo_record = record.copy()
                    promo_record['pricing_model'] = 'promotional'
                    promo_record['price'] = promo_hourly
                    
                    if self.validate_pricing_record(promo_record):
                        pricing_records.append(promo_record)
            
        except Exception as e:
            logger.error(f"Error extracting plan pricing: {str(e)}")
        
        return pricing_records

    def _extract_commitment_pricing(self, commitment_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract commitment/reserved pricing from extras"""
        pricing_records = []

        try:
            # H100x8 commitment pricing (12-month reserved)
            # Note: JSON uses Unicode × (U+00D7) not lowercase x
            if 'price' in commitment_data:
                hourly_price = commitment_data['price'].get('hourly')
                description = commitment_data.get('description', '')

                # Handle both Unicode × and lowercase x for H100 detection
                h100_match = ('H100' in description.upper() and
                              ('×8' in description or 'X8' in description.upper()))

                if hourly_price and h100_match:
                    record = {
                        'provider': self.provider,
                        'instance_type': 'gpu-h100x8-640gb',
                        'region': 'global',
                        'availability_zone': None,
                        'pricing_model': 'reserved_1yr',
                        'contract_length': '1yr',
                        'price': hourly_price * 8,  # Convert per-GPU to total instance
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': 'H100_SXM',
                        'gpu_count': 8,
                        'gpu_memory': '80GB',
                        'snapshot_date': datetime.now().isoformat()
                    }

                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
            
            # Hatch pricing (special startup program H100x8 pricing at $1.90/GPU)
            if 'hatchPrice' in commitment_data:
                hatch_hourly = commitment_data['hatchPrice'].get('hourly')

                if hatch_hourly:
                    hatch_record = {
                        'provider': self.provider,
                        'instance_type': 'gpu-h100x8-640gb-hatch',
                        'region': 'global',
                        'availability_zone': None,
                        'pricing_model': 'reserved_1yr',
                        'contract_length': '1yr',
                        'price': hatch_hourly * 8,  # Convert per-GPU to total instance
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': 'H100_SXM',
                        'gpu_count': 8,
                        'gpu_memory': '80GB',
                        'snapshot_date': datetime.now().isoformat()
                    }

                    if self.validate_pricing_record(hatch_record):
                        pricing_records.append(hatch_record)
            
            # AMD MI300X commitment pricing (12-month reserved)
            # Note: JSON uses Unicode × (U+00D7) not lowercase x
            if 'amd' in commitment_data:
                amd_data = commitment_data['amd']
                amd_hourly = amd_data.get('hourly') if isinstance(amd_data, dict) else amd_data
                amd_description = amd_data.get('description', '') if isinstance(amd_data, dict) else ''

                # Handle both Unicode × and lowercase x for MI300X detection
                mi300x_match = ('MI300X' in amd_description.upper() and
                                ('×8' in amd_description or 'X8' in amd_description.upper().replace('MI300X', '')))

                if amd_hourly and mi300x_match:
                    amd_record = {
                        'provider': self.provider,
                        'instance_type': 'gpu-mi300x8-1536gb',
                        'region': 'global',
                        'availability_zone': None,
                        'pricing_model': 'reserved_1yr',
                        'contract_length': '1yr',
                        'price': amd_hourly * 8,  # Convert per-GPU to total instance
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': 'MI300X',
                        'gpu_count': 8,
                        'gpu_memory': '192GB',
                        'snapshot_date': datetime.now().isoformat()
                    }

                    if self.validate_pricing_record(amd_record):
                        pricing_records.append(amd_record)

            # AMD MI325X commitment pricing (12-month reserved)
            if 'amdMI325X' in commitment_data:
                mi325x_data = commitment_data['amdMI325X']
                mi325x_hourly = mi325x_data.get('hourly') if isinstance(mi325x_data, dict) else mi325x_data

                if mi325x_hourly:
                    mi325x_record = {
                        'provider': self.provider,
                        'instance_type': 'gpu-mi325x8-2048gb',
                        'region': 'global',
                        'availability_zone': None,
                        'pricing_model': 'reserved_1yr',
                        'contract_length': '1yr',
                        'price': mi325x_hourly * 8,  # Convert per-GPU to total instance
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': 'MI325X',
                        'gpu_count': 8,
                        'gpu_memory': '256GB',
                        'snapshot_date': datetime.now().isoformat()
                    }

                    if self.validate_pricing_record(mi325x_record):
                        pricing_records.append(mi325x_record)
                        
        except Exception as e:
            logger.error(f"Error extracting commitment pricing: {str(e)}")
        
        return pricing_records

    def _parse_gpu_info(self, description: str, slug: str, gpu_variant: int = 1) -> tuple:
        """Parse GPU type and count from description and slug"""
        description_upper = description.upper()
        slug_upper = slug.upper() if slug else ''

        # H200 detection - handle all known patterns
        if 'H200' in description_upper or 'H200' in slug_upper:
            gpu_count = gpu_variant if gpu_variant > 1 else 1
            # Check for explicit counts in slug
            if 'H200X8' in description_upper or 'H200X8' in slug_upper or '-H200X8-' in slug_upper:
                gpu_count = 8
            elif 'H200X1' in slug_upper or '-H200X1-' in slug_upper:
                gpu_count = 1
            # Also handle pattern like gpu-h200x1-141gb or gpu-h200x8-1920gb
            elif 'GPU-H200X8' in slug_upper:
                gpu_count = 8
            elif 'GPU-H200X1' in slug_upper:
                gpu_count = 1
            return 'H200', gpu_count
        
        # H100 detection
        if 'H100' in description_upper:
            gpu_count = gpu_variant if gpu_variant > 1 else 1
            if 'H100X8' in description_upper or 'H100X8' in slug_upper:
                gpu_count = 8
            elif 'H100X1' in slug_upper:
                gpu_count = 1
            return 'H100_SXM', gpu_count
        
        # RTX 4000 Ada detection
        if 'RTX 4000' in description_upper or 'RTX4000' in slug_upper:
            return 'RTX_4000_Ada', 1
        
        # RTX 6000 Ada detection
        if 'RTX 6000' in description_upper or 'RTX6000' in slug_upper:
            return 'RTX_6000_Ada', 1
        
        # L40S detection
        if 'L40S' in description_upper:
            return 'L40S', 1
        
        # MI300X detection
        if 'MI300X' in description_upper:
            gpu_count = gpu_variant if gpu_variant > 1 else 1
            if 'MI300XX8' in description_upper or 'MI300X8' in slug_upper:
                gpu_count = 8
            elif 'MI300X1' in slug_upper:
                gpu_count = 1
            return 'MI300X', gpu_count
        
        # MI325X detection
        if 'MI325X' in description_upper:
            gpu_count = gpu_variant if gpu_variant > 1 else 1
            if 'MI325XX8' in description_upper or 'MI325X8' in slug_upper:
                gpu_count = 8
            elif 'MI325X1' in slug_upper:
                gpu_count = 1
            return 'MI325X', gpu_count
        
        return None, 0

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
        
        for field in required_fields:
            if field not in record or record[field] is None:
                return False
        
        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            return False
        
        # Validate price is in reasonable range for GPU instances
        if record['price'] > 100:  # Too high for per-hour pricing
            return False
        
        return True

def collect_digitalocean_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Digital Ocean pricing collection"""
    collector = DigitalOceanCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_digitalocean_pricing()
    print(f"Collected {len(pricing_data)} Digital Ocean pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['pricing_model']})")