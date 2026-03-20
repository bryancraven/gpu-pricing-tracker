#!/usr/bin/env python3
"""
GCP GPU/TPU pricing collector
Adapted from accelerator_pricing.py colab script for local Raspberry Pi execution
FIXED: Zero-price filtering and enhanced error handling
"""

import os
import requests
import logging
from datetime import datetime
from typing import List, Dict, Any

class GCPPricingCollector:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.api_key = self._get_api_key()
        self.service_id = "6F81-5844-456A"  # Compute Engine service ID
        self.base_url = "https://cloudbilling.googleapis.com/v1/services"
        
        # GPU/TPU specifications mapping (updated with A3/A4/A4X machine types and GDDR GPUs)
        self.gpu_specs = {
            # Individual GPU SKUs and GPU slices
            "h200-141gb-gpu": {"gpu_type": "H200", "gpu_count": 1, "gpu_memory": "141GB"},
            "h100-80gb-gpu": {"gpu_type": "H100", "gpu_count": 1, "gpu_memory": "80GB"},
            "a4-b200-gpu-slice": {"gpu_type": "B200", "gpu_count": 1, "gpu_memory": "180GB"},  # Single B200 GPU slice
            
            # A3 machine types (8 GPUs each)
            "a3-ultragpu-8g": {"gpu_type": "H200", "gpu_count": 8, "gpu_memory": "141GB", "vcpus": 208, "ram_gb": 1872},
            "a3-megagpu-8g": {"gpu_type": "H100", "gpu_count": 8, "gpu_memory": "80GB", "vcpus": 208, "ram_gb": 1872},
            "a3-highgpu-8g": {"gpu_type": "H100", "gpu_count": 8, "gpu_memory": "80GB", "vcpus": 208, "ram_gb": 1872},
            
            # A4 machine types (8 B200 GPUs)
            "a4-highgpu-8g": {"gpu_type": "B200", "gpu_count": 8, "gpu_memory": "180GB", "vcpus": 240, "ram_gb": 2880},
            "a4-ultragpu-8g": {"gpu_type": "B200", "gpu_count": 8, "gpu_memory": "180GB", "vcpus": 480, "ram_gb": 5760},
            
            # A4X machine types (GB200 Superchips - 4 B200 GPUs connected to Grace CPUs)
            "a4x-highgpu-4g": {"gpu_type": "GB200", "gpu_count": 4, "gpu_memory": "180GB", "vcpus": 140, "ram_gb": 884},

            # A4X Max machine types (GB300 Ultra Superchips - 4 B300 GPUs, bare metal)
            "a4x-maxgpu-4g-metal": {"gpu_type": "B300", "gpu_count": 4, "gpu_memory": "279GB", "vcpus": 144, "ram_gb": 960},
            
            # G2 Machine Series (L4 GPUs)
            "g2-standard-4": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB", "vcpus": 4, "ram_gb": 16},
            "g2-standard-8": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB", "vcpus": 8, "ram_gb": 32},
            "g2-standard-12": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB", "vcpus": 12, "ram_gb": 48},
            "g2-standard-16": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB", "vcpus": 16, "ram_gb": 64},
            "g2-standard-24": {"gpu_type": "L4", "gpu_count": 2, "gpu_memory": "24GB", "vcpus": 24, "ram_gb": 96},
            "g2-standard-32": {"gpu_type": "L4", "gpu_count": 1, "gpu_memory": "24GB", "vcpus": 32, "ram_gb": 128},
            "g2-standard-48": {"gpu_type": "L4", "gpu_count": 4, "gpu_memory": "24GB", "vcpus": 48, "ram_gb": 192},
            "g2-standard-96": {"gpu_type": "L4", "gpu_count": 8, "gpu_memory": "24GB", "vcpus": 96, "ram_gb": 384},
            
            # G4 Machine Series (RTX PRO 6000 Blackwell Server Edition GPUs - 96GB GDDR7 per GPU)
            "g4-standard-48": {"gpu_type": "RTX_PRO_6000", "gpu_count": 1, "gpu_memory": "96GB", "vcpus": 48, "ram_gb": 180},
            "g4-standard-96": {"gpu_type": "RTX_PRO_6000", "gpu_count": 2, "gpu_memory": "96GB", "vcpus": 96, "ram_gb": 360},
            "g4-standard-192": {"gpu_type": "RTX_PRO_6000", "gpu_count": 4, "gpu_memory": "96GB", "vcpus": 192, "ram_gb": 720},
            "g4-standard-384": {"gpu_type": "RTX_PRO_6000", "gpu_count": 8, "gpu_memory": "96GB", "vcpus": 384, "ram_gb": 1440},
            
            # N1 Machine Series with GPUs (T4, P4, P100)
            "n1-standard-4-t4": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB", "vcpus": 4, "ram_gb": 15},
            "n1-standard-8-t4": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB", "vcpus": 8, "ram_gb": 30},
            "n1-standard-16-t4": {"gpu_type": "T4", "gpu_count": 2, "gpu_memory": "16GB", "vcpus": 16, "ram_gb": 60},
            "n1-standard-32-t4": {"gpu_type": "T4", "gpu_count": 4, "gpu_memory": "16GB", "vcpus": 32, "ram_gb": 120},
            
            "n1-standard-4-p4": {"gpu_type": "P4", "gpu_count": 1, "gpu_memory": "8GB", "vcpus": 4, "ram_gb": 15},
            "n1-standard-8-p4": {"gpu_type": "P4", "gpu_count": 1, "gpu_memory": "8GB", "vcpus": 8, "ram_gb": 30},
            "n1-standard-16-p4": {"gpu_type": "P4", "gpu_count": 2, "gpu_memory": "8GB", "vcpus": 16, "ram_gb": 60},
            "n1-standard-32-p4": {"gpu_type": "P4", "gpu_count": 4, "gpu_memory": "8GB", "vcpus": 32, "ram_gb": 120},
            
            "n1-standard-8-p100": {"gpu_type": "P100", "gpu_count": 1, "gpu_memory": "16GB", "vcpus": 8, "ram_gb": 30},
            "n1-standard-16-p100": {"gpu_type": "P100", "gpu_count": 1, "gpu_memory": "16GB", "vcpus": 16, "ram_gb": 60},
            "n1-standard-32-p100": {"gpu_type": "P100", "gpu_count": 2, "gpu_memory": "16GB", "vcpus": 32, "ram_gb": 120},
            "n1-standard-64-p100": {"gpu_type": "P100", "gpu_count": 4, "gpu_memory": "16GB", "vcpus": 64, "ram_gb": 240},
            
            # TPU configurations
            "tpu-v6e": {"gpu_type": "TPU_v6e", "gpu_count": 1, "gpu_memory": "32GB"},
            "tpu-v5p": {"gpu_type": "TPU_v5p", "gpu_count": 1, "gpu_memory": "95GB"},
            "tpu-v5e": {"gpu_type": "TPU_v5e", "gpu_count": 1, "gpu_memory": "16GB"},
            "tpu-v4": {"gpu_type": "TPU_v4", "gpu_count": 1, "gpu_memory": "32GB"},
            "tpu-v3": {"gpu_type": "TPU_v3", "gpu_count": 1, "gpu_memory": "128GB"},
            "tpu-v2": {"gpu_type": "TPU_v2", "gpu_count": 1, "gpu_memory": "64GB"},
        }
        
        # Target regions from CSV
        self.target_regions = [
            'us-central1',      # us-central1 from CSV
            'us-east5'          # us-east5 from CSV  
        ]
    
    def _get_api_key(self) -> str:
        """Get GCP API key from auth.md"""
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'GCP_BILLING_API_KEY' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        return None
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect GCP GPU/TPU pricing data with zero-price filtering and deduplication"""
        if not self.api_key:
            self.logger.error("No GCP API key found - skipping GCP collection")
            return []
        
        self.logger.info("Starting GCP pricing collection")
        
        pricing_data = []
        next_page_token = None
        processed_skus = 0
        valid_records = 0
        zero_price_skus = 0
        duplicate_skus = 0
        
        # Track unique SKUs to prevent duplicates
        seen_skus = set()
        
        try:
            while True:
                params = {'key': self.api_key}
                if next_page_token:
                    params['pageToken'] = next_page_token
                
                response = requests.get(
                    f"{self.base_url}/{self.service_id}/skus",
                    params=params,
                    timeout=30
                )
                
                if response.status_code != 200:
                    self.logger.error(f"GCP API error: {response.status_code} - {response.text}")
                    break
                
                data = response.json()
                
                for sku in data.get('skus', []):
                    processed_skus += 1
                    pricing_record = self._process_sku(sku)
                    
                    if pricing_record:
                        # Create unique key for deduplication
                        sku_key = (
                            pricing_record['instance_type'],
                            pricing_record['region'],
                            pricing_record['pricing_model'],
                            pricing_record['price'],
                            pricing_record['effective_date']  # Add effective date to prevent duplicates
                        )
                        
                        # Skip if we've already seen this exact SKU
                        if sku_key in seen_skus:
                            duplicate_skus += 1
                            self.logger.debug(f"Skipping duplicate SKU: {sku['description'][:60]}...")
                            continue
                        
                        # Filter out zero prices
                        if pricing_record['price'] > 0:
                            seen_skus.add(sku_key)
                            pricing_data.append(pricing_record)
                            valid_records += 1
                        else:
                            zero_price_skus += 1
                            self.logger.debug(f"Filtered zero-price SKU: {sku['description'][:60]}...")
                
                next_page_token = data.get('nextPageToken')
                if not next_page_token:
                    break
            
            # Validate collection results
            if valid_records == 0:
                self.logger.warning("GCP collection returned 0 valid records - expected 100+ records. API key or service may be failing.")
            elif valid_records < 50:
                self.logger.warning(f"GCP collection returned only {valid_records} valid records - expected 100+. Collection may be degraded.")
            else:
                self.logger.info(f"GCP collection complete: {valid_records} valid records, {duplicate_skus} duplicates skipped, {zero_price_skus} zero-price SKUs filtered")

            return pricing_data
            
        except Exception as e:
            self.logger.error(f"GCP pricing collection failed: {e}")
            return []
    
    def _process_sku(self, sku: Dict) -> Dict[str, Any]:
        """Process individual SKU for GPU/TPU pricing with enhanced validation"""
        description = sku['description'].lower()
        
        # Only process GPU and TPU SKUs (including G2/G4/N1 instances which may not have 'gpu' in description)
        if not any(keyword in description for keyword in ['gpu', 'tpu', 'g2-standard', 'g4-standard', 'n1-standard', 'n1-highmem', 'n1-highcpu']):
            return None
        
        # Determine alias and GPU specifications
        alias = self._determine_alias(description)
        if not alias:
            return None
        
        # Extract pricing information with validation
        try:
            pricing_info = sku.get('pricingInfo', [])
            if not pricing_info:
                return None
                
            pricing_expression = pricing_info[0].get('pricingExpression', {})
            tiered_rates = pricing_expression.get('tieredRates', [])
            
            if not tiered_rates:
                return None
                
            rate = tiered_rates[0].get('unitPrice', {})
            
            # Enhanced price calculation with null handling
            units = rate.get('units')
            nanos = rate.get('nanos')
            
            if units is None and nanos is None:
                self.logger.debug(f"Both units and nanos are null for SKU: {sku['description'][:50]}...")
                return None
            
            units = int(units or 0)
            nanos = int(nanos or 0)
            price = units + nanos / 1e9
            
            # Additional validation - ensure reasonable price range
            if price < 0 or price > 1000:
                self.logger.warning(f"Unreasonable price ${price:.6f} for SKU: {sku['description'][:50]}...")
                return None
            
            # Determine pricing model (handle CUD)
            usage_type = sku['category'].get('usageType', '').lower()
            if usage_type == 'preemptible':
                pricing_model = "spot"
            elif usage_type == 'commit1yr':
                pricing_model = "cud_1yr"
            elif usage_type == 'commit3yr':
                pricing_model = "cud_3yr"
            else:
                pricing_model = "on_demand"
            
            # Get GPU specifications
            gpu_specs = self.gpu_specs.get(alias, {})
            
            # Get region
            regions = sku.get('serviceRegions', [])
            region = regions[0] if regions else "global"
            
            pricing_record = {
                "provider": "gcp",
                "instance_type": alias,
                "alias": alias,
                "region": region,
                "availability_zone": None,
                "pricing_model": pricing_model,
                "price": price,
                "price_type": "total_instance",  # GCP provides total instance pricing
                "unit": pricing_expression.get('usageUnitDescription', 'hour'),
                "gpu_type": gpu_specs.get("gpu_type"),
                "gpu_count": gpu_specs.get("gpu_count"),
                "gpu_memory": gpu_specs.get("gpu_memory"),
                "vcpu_count": gpu_specs.get("vcpus"),  # From specs if available
                "ram_gb": gpu_specs.get("ram_gb"),
                "storage_gb": None,
                "network_performance": None,
                "effective_date": pricing_info[0].get('effectiveTime'),
                "snapshot_date": datetime.now().strftime('%Y-%m-%d'),
                "currency": rate.get('currencyCode', 'USD'),
                "price_usd": price  # Already in USD
            }
            
            return pricing_record
            
        except Exception as e:
            self.logger.warning(f"Failed to process GCP SKU: {e}")
            return None
    
    def _determine_alias(self, description: str) -> str:
        """Determine alias from SKU description with improved matching"""
        # Convert to lowercase for consistent matching
        desc_lower = description.lower()
        
        # A4X machine types (GB200 Superchips) - check first
        if 'a4x' in desc_lower or ('gb200' in desc_lower and 'a4' in desc_lower):
            return "a4x-highgpu-4g"  # GB200 Superchip configuration
        
        # A4 machine types (B200-based) - check for GPU slices vs full instances
        elif 'a4' in desc_lower and ('b200' in desc_lower or 'nvidia b200' in desc_lower):
            # Check if this is a single GPU slice
            if '1 gpu slice' in desc_lower or 'gpu slice' in desc_lower:
                return "a4-b200-gpu-slice"  # Single B200 GPU slice
            elif 'ultra' in desc_lower:
                return "a4-ultragpu-8g"
            else:
                return "a4-highgpu-8g"  # Default A4 type (full 8-GPU instance)
        
        # A3 machine types based on GPU type in description
        elif 'nvidia h100 80gb mega' in desc_lower or ('h100' in desc_lower and 'mega' in desc_lower):
            return "a3-megagpu-8g"  # H100 Mega = A3 Mega
        elif 'nvidia h200' in desc_lower and 'ultra' in desc_lower:
            return "a3-ultragpu-8g"  # H200 Ultra = A3 Ultra
        elif 'nvidia h100' in desc_lower and 'high' in desc_lower:
            return "a3-highgpu-8g"  # H100 High = A3 High
        
        # Individual GPUs (not part of A3/A4 machines)
        elif 'h200' in desc_lower and 'gpu' in desc_lower and 'ultra' not in desc_lower:
            return "h200-141gb-gpu"
        elif 'h100' in desc_lower and 'gpu' in desc_lower and 'mega' not in desc_lower and 'high' not in desc_lower:
            return "h100-80gb-gpu"
        
        # G2 Machine Series (L4 GPUs) - more flexible matching
        elif 'g2-standard' in desc_lower:
            if 'g2-standard-96' in desc_lower:
                return "g2-standard-96"
            elif 'g2-standard-48' in desc_lower:
                return "g2-standard-48"
            elif 'g2-standard-32' in desc_lower:
                return "g2-standard-32"
            elif 'g2-standard-24' in desc_lower:
                return "g2-standard-24"
            elif 'g2-standard-16' in desc_lower:
                return "g2-standard-16"
            elif 'g2-standard-12' in desc_lower:
                return "g2-standard-12"
            elif 'g2-standard-8' in desc_lower:
                return "g2-standard-8"
            elif 'g2-standard-4' in desc_lower:
                return "g2-standard-4"
        
        # G4 Machine Series (RTX PRO 6000 BSE GPUs) - more flexible matching
        elif 'g4-standard' in desc_lower:
            if 'g4-standard-384' in desc_lower:
                return "g4-standard-384"
            elif 'g4-standard-192' in desc_lower:
                return "g4-standard-192"
            elif 'g4-standard-96' in desc_lower:
                return "g4-standard-96"
            elif 'g4-standard-48' in desc_lower:
                return "g4-standard-48"
        
        # N1 Machine Series with T4 GPUs - check for T4 or Tesla T4
        elif ('n1-standard' in desc_lower or 'n1-highmem' in desc_lower or 'n1-highcpu' in desc_lower) and ('t4' in desc_lower or 'tesla t4' in desc_lower):
            if 'n1-standard-32' in desc_lower or 'n1-highmem-32' in desc_lower or 'n1-highcpu-32' in desc_lower:
                return "n1-standard-32-t4"
            elif 'n1-standard-16' in desc_lower or 'n1-highmem-16' in desc_lower or 'n1-highcpu-16' in desc_lower:
                return "n1-standard-16-t4"
            elif 'n1-standard-8' in desc_lower or 'n1-highmem-8' in desc_lower or 'n1-highcpu-8' in desc_lower:
                return "n1-standard-8-t4"
            elif 'n1-standard-4' in desc_lower or 'n1-highmem-4' in desc_lower or 'n1-highcpu-4' in desc_lower:
                return "n1-standard-4-t4"
        
        # N1 Machine Series with P4 GPUs - check for P4 or Tesla P4
        elif ('n1-standard' in desc_lower or 'n1-highmem' in desc_lower or 'n1-highcpu' in desc_lower) and ('p4' in desc_lower or 'tesla p4' in desc_lower):
            if 'n1-standard-32' in desc_lower or 'n1-highmem-32' in desc_lower or 'n1-highcpu-32' in desc_lower:
                return "n1-standard-32-p4"
            elif 'n1-standard-16' in desc_lower or 'n1-highmem-16' in desc_lower or 'n1-highcpu-16' in desc_lower:
                return "n1-standard-16-p4"
            elif 'n1-standard-8' in desc_lower or 'n1-highmem-8' in desc_lower or 'n1-highcpu-8' in desc_lower:
                return "n1-standard-8-p4"
            elif 'n1-standard-4' in desc_lower or 'n1-highmem-4' in desc_lower or 'n1-highcpu-4' in desc_lower:
                return "n1-standard-4-p4"
        
        # N1 Machine Series with P100 GPUs - check for P100 or Tesla P100
        elif ('n1-standard' in desc_lower or 'n1-highmem' in desc_lower or 'n1-highcpu' in desc_lower) and ('p100' in desc_lower or 'tesla p100' in desc_lower):
            if 'n1-standard-64' in desc_lower or 'n1-highmem-64' in desc_lower or 'n1-highcpu-64' in desc_lower:
                return "n1-standard-64-p100"
            elif 'n1-standard-32' in desc_lower or 'n1-highmem-32' in desc_lower or 'n1-highcpu-32' in desc_lower:
                return "n1-standard-32-p100"
            elif 'n1-standard-16' in desc_lower or 'n1-highmem-16' in desc_lower or 'n1-highcpu-16' in desc_lower:
                return "n1-standard-16-p100"
            elif 'n1-standard-8' in desc_lower or 'n1-highmem-8' in desc_lower or 'n1-highcpu-8' in desc_lower:
                return "n1-standard-8-p100"
        
        # TPU matching
        elif 'tpu v6e' in desc_lower or 'tpuv6e' in desc_lower or 'trillium' in desc_lower:
            return "tpu-v6e"
        elif 'tpu v5p' in desc_lower or 'tpuv5p' in desc_lower:
            return "tpu-v5p"
        elif 'tpu v5e' in desc_lower or 'tpuv5e' in desc_lower:
            return "tpu-v5e"
        elif 'tpu v4' in desc_lower and 'v4i' not in desc_lower:
            return "tpu-v4"
        elif 'tpu v3' in desc_lower:
            return "tpu-v3"
        elif 'tpu v2' in desc_lower:
            return "tpu-v2"
        
        return None