#!/usr/bin/env python3
"""
Lambda Labs GPU pricing collector
Combines API access with web scraping for comprehensive pricing data
"""

import asyncio
import os
import sys
import logging
import requests
import json
from datetime import datetime
from typing import List, Dict, Any, Optional

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from .web_scraper_base import AdvancedWebScraper, ScrapingConfig, PricingRecord, pricing_record_to_dict
from .enhanced_web_scraper import FixedWebScraper

class LambdaLabsCollector:
    """Lambda Labs pricing collector with API and web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "lambda_labs"
        self.base_url = "https://lambdalabs.com"
        self.api_base = "https://cloud.lambdalabs.com/api/v1"
        self.pricing_url = "https://lambda.ai/pricing"
        self.scraper = AdvancedWebScraper()
        self.enhanced_scraper = FixedWebScraper()
        
        # Lambda Labs API key (if available)
        self.api_key = self._get_api_key()
        
        # Known Lambda Labs instance types and configurations
        self.known_instances = {
            # B200 Configurations
            "gpu_1x_b200": {"gpu_type": "B200", "gpu_count": 1, "gpu_memory": "192GB", "vcpu_count": 26, "ram_gb": 200},
            "8x_nvidia_b200": {"gpu_type": "B200", "gpu_count": 8, "gpu_memory": "192GB", "vcpu_count": 208, "ram_gb": 1600},
            "gpu_8x_b200": {"gpu_type": "B200", "gpu_count": 8, "gpu_memory": "192GB", "vcpu_count": 208, "ram_gb": 1600},
            
            # H100 Configurations
            "gpu_1x_h100_pcie": {"gpu_type": "H100", "gpu_count": 1, "gpu_memory": "80GB", "vcpu_count": 26, "ram_gb": 200},
            "gpu_1x_h100_sxm": {"gpu_type": "H100", "gpu_count": 1, "gpu_memory": "80GB", "vcpu_count": 26, "ram_gb": 200},
            "gpu_2x_h100": {"gpu_type": "H100", "gpu_count": 2, "gpu_memory": "80GB", "vcpu_count": 52, "ram_gb": 400},
            "gpu_4x_h100": {"gpu_type": "H100", "gpu_count": 4, "gpu_memory": "80GB", "vcpu_count": 104, "ram_gb": 800},
            "gpu_8x_h100": {"gpu_type": "H100", "gpu_count": 8, "gpu_memory": "80GB", "vcpu_count": 208, "ram_gb": 1600},
            
            # A100 Configurations
            "gpu_1x_a100": {"gpu_type": "A100", "gpu_count": 1, "gpu_memory": "40GB", "vcpu_count": 30, "ram_gb": 200},
            "gpu_2x_a100": {"gpu_type": "A100", "gpu_count": 2, "gpu_memory": "40GB", "vcpu_count": 60, "ram_gb": 400},
            "gpu_4x_a100": {"gpu_type": "A100", "gpu_count": 4, "gpu_memory": "40GB", "vcpu_count": 120, "ram_gb": 800},
            "gpu_8x_a100": {"gpu_type": "A100", "gpu_count": 8, "gpu_memory": "40GB", "vcpu_count": 240, "ram_gb": 1600},
            "gpu_8x_a100_80gb": {"gpu_type": "A100", "gpu_count": 8, "gpu_memory": "80GB", "vcpu_count": 240, "ram_gb": 1600},
            
            # Other GPUs
            "gpu_1x_gh200": {"gpu_type": "GH200", "gpu_count": 1, "gpu_memory": "96GB", "vcpu_count": 72, "ram_gb": 480},
            "gpu_1x_a10": {"gpu_type": "A10", "gpu_count": 1, "gpu_memory": "24GB", "vcpu_count": 30, "ram_gb": 200},
            "gpu_1x_a6000": {"gpu_type": "A6000", "gpu_count": 1, "gpu_memory": "48GB", "vcpu_count": 30, "ram_gb": 200},
            "gpu_1x_rtx6000": {"gpu_type": "RTX6000", "gpu_count": 1, "gpu_memory": "24GB", "vcpu_count": 14, "ram_gb": 46}
        }
    
    def _get_api_key(self) -> Optional[str]:
        """Get Lambda Labs API key if available"""
        # Check environment variable
        api_key = os.getenv('LAMBDA_LABS_API_KEY')
        if api_key:
            return api_key
        
        # Check auth.md file
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'LAMBDA_LABS_API_KEY' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        
        return None
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method combining API and web scraping"""
        self.logger.info("Starting Lambda Labs pricing collection")
        
        all_records = []
        
        # Try API first if available
        if self.api_key:
            try:
                api_records = self._collect_via_api()
                all_records.extend(api_records)
                self.logger.info(f"Collected {len(api_records)} records via Lambda Labs API")
            except Exception as e:
                self.logger.warning(f"Lambda Labs API collection failed: {e}")
        
        # Always try web scraping for comprehensive coverage
        try:
            scraping_records = asyncio.run(self._collect_via_scraping())
            
            # Deduplicate against API results
            api_instances = {r.get('instance_type') for r in all_records}
            unique_scraping_records = [
                r for r in scraping_records 
                if r.get('instance_type') not in api_instances
            ]
            
            all_records.extend(unique_scraping_records)
            self.logger.info(f"Collected {len(unique_scraping_records)} additional records via web scraping")
            
        except Exception as e:
            self.logger.error(f"Lambda Labs web scraping failed: {e}")
        
        # Validate collection results
        if len(all_records) == 0:
            self.logger.warning("Lambda Labs collection returned 0 records - expected 10+ records. Both API and scraping may have failed.")
        elif len(all_records) < 5:
            self.logger.warning(f"Lambda Labs collection returned only {len(all_records)} records - expected 10+. Collection may be degraded.")
        else:
            self.logger.info(f"Lambda Labs collection complete: {len(all_records)} total records")

        return all_records
    
    def _collect_via_api(self) -> List[Dict[str, Any]]:
        """Collect pricing via Lambda Labs Cloud API"""
        records = []
        
        try:
            # Get available instance types
            headers = {"Authorization": f"Bearer {self.api_key}"}
            
            # List available instance types
            response = requests.get(
                f"{self.api_base}/instance-types",
                headers=headers,
                timeout=30
            )
            
            if response.status_code == 200:
                instance_types = response.json().get('data', [])
                
                for instance_type in instance_types:
                    # Get pricing for this instance type
                    pricing_data = self._get_instance_pricing(instance_type, headers)
                    if pricing_data:
                        records.extend(pricing_data)
            
            else:
                self.logger.warning(f"Lambda Labs API returned status {response.status_code}")
        
        except Exception as e:
            self.logger.error(f"API collection error: {e}")
            raise
        
        return records
    
    def _get_instance_pricing(self, instance_type: Dict, headers: Dict) -> List[Dict[str, Any]]:
        """Get pricing for specific instance type"""
        records = []
        
        try:
            instance_name = instance_type.get('name', '')
            specs = self.known_instances.get(instance_name, {})
            
            # Create pricing record
            pricing_record = {
                "provider": "lambda_labs",
                "instance_type": instance_name,
                "alias": f"Lambda {instance_name}",
                "region": "global",  # Lambda Labs doesn't specify regions in the same way
                "availability_zone": None,
                "pricing_model": "on_demand",
                "price": instance_type.get('price_cents_per_hour', 0) / 100.0,
                "price_type": "total_instance",  # Lambda Labs provides total instance pricing
                "unit": "1 Hour",
                "gpu_type": specs.get("gpu_type"),
                "gpu_count": specs.get("gpu_count"),
                "gpu_memory": specs.get("gpu_memory"),
                "vcpu_count": specs.get("vcpu_count"),
                "ram_gb": specs.get("ram_gb"),
                "storage_gb": instance_type.get('storage_gb'),
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            records.append(pricing_record)
            
        except Exception as e:
            self.logger.warning(f"Error processing instance type {instance_type}: {e}")
        
        return records
    
    def _parse_direct_text(self, text: str) -> List[Dict[str, Any]]:
        """Direct text parser for Lambda Labs pricing page format

        Handles format like:
        NVIDIA B200 SXM6    180 GB    208    2900 GiB    22 TiB SSD    $4.99
        NVIDIA H100 SXM     80 GB     208    1800 GiB    22 TiB SSD    $2.99
        """
        import re
        records = []

        # GPU configurations to extract (number of GPUs for each config)
        gpu_configs = [8, 4, 2, 1]

        # Pattern to match GPU pricing lines
        # Matches: NVIDIA <gpu_name> <vram> <vcpus> <ram> <storage> $<price>
        gpu_pattern = r'NVIDIA\s+(B200|H100|H200|A100|A6000|A10|GH200|Tesla\s+V100)[\s\w]*?(\d+)\s*GB.*?\$(\d+\.?\d*)'

        lines = text.split('\n')
        found_gpus = {}  # Track unique GPU types

        for line in lines:
            match = re.search(gpu_pattern, line, re.IGNORECASE)
            if match:
                gpu_type = match.group(1).replace('Tesla ', '').strip()
                vram = match.group(2)
                price = float(match.group(3))

                # Normalize GPU type
                if 'V100' in gpu_type:
                    gpu_type = 'V100'
                elif 'B200' in gpu_type:
                    gpu_type = 'B200'

                # Create unique key
                key = f"{gpu_type}_{vram}"
                if key not in found_gpus:
                    found_gpus[key] = {
                        'gpu_type': gpu_type,
                        'vram': f"{vram}GB",
                        'price': price
                    }

        # Generate records for each GPU config (8x, 4x, 2x, 1x)
        for gpu_key, gpu_info in found_gpus.items():
            for count in gpu_configs:
                gpu_type = gpu_info['gpu_type']
                per_gpu_price = gpu_info['price']
                total_price = per_gpu_price * count

                instance_type = f"gpu_{count}x_{gpu_type.lower()}"

                record = {
                    "provider": "lambda_labs",
                    "instance_type": instance_type,
                    "alias": f"Lambda {count}x {gpu_type}",
                    "region": "global",
                    "availability_zone": None,
                    "pricing_model": "on_demand",
                    "price": total_price,
                    "price_type": "total_instance",
                    "unit": "1 Hour",
                    "gpu_type": gpu_type,
                    "gpu_count": count,
                    "gpu_memory": gpu_info['vram'],
                    "vcpu_count": count * 26,  # Approximate vCPUs per GPU
                    "ram_gb": count * 200,  # Approximate RAM per GPU
                    "storage_gb": None,
                    "network_performance": "High",
                    "effective_date": None,
                    "snapshot_date": datetime.now().strftime('%Y-%m-%d'),
                    "currency": "USD",
                    "price_usd": total_price
                }
                records.append(record)

        return records

    async def _collect_via_scraping(self) -> List[Dict[str, Any]]:
        """Collect pricing via web scraping"""

        # Configure scraping for Lambda Labs
        config = ScrapingConfig(
            provider_name="lambda_labs",
            base_url=self.base_url,
            pricing_url=self.pricing_url,
            extraction_strategy="llm",  # Use enhanced LLM for new instance detection
            llm_schema=self._get_enhanced_lambda_schema(),
            rate_limit_delay=5,
            timeout=30,
            retry_attempts=3,
            javascript_required=True,
            wait_for_selector="table, .pricing-table, .instance-table",
            scroll_behavior="auto"
            # Note: Lambda Labs shows per-GPU pricing (handled in price_type field)
        )

        # Try enhanced scraper first for better new instance detection
        try:
            enhanced_records = await self.enhanced_scraper.scrape_provider_with_detection(config)
            if enhanced_records:
                self.logger.info(f"Enhanced scraper collected {len(enhanced_records)} records")
                return enhanced_records
        except Exception as e:
            self.logger.warning(f"Enhanced scraper failed, falling back to standard: {e}")

        # Execute standard scraping
        pricing_records = await self.scraper.scrape_provider(config)

        # Convert to database format
        records = []
        for record in pricing_records:
            # Enhance with known instance specifications
            if record.instance_type in self.known_instances:
                specs = self.known_instances[record.instance_type]
                record.gpu_type = record.gpu_type or specs.get("gpu_type")
                record.gpu_count = record.gpu_count or specs.get("gpu_count")
                record.gpu_memory = record.gpu_memory or specs.get("gpu_memory")
                record.vcpu_count = record.vcpu_count or specs.get("vcpu_count")
                record.ram_gb = record.ram_gb or specs.get("ram_gb")

            # Convert to dict
            record_dict = pricing_record_to_dict(record)

            # Lambda Labs shows per-GPU pricing, so multiply by gpu_count for total
            if record_dict.get('gpu_count') and record_dict.get('gpu_count') > 1:
                # The scraped price is per GPU, multiply to get total instance price
                record_dict['price'] = record_dict.get('price', 0) * record_dict['gpu_count']
                self.logger.debug(f"Lambda Labs {record_dict['instance_type']}: Converted per-GPU price to total: ${record_dict['price']:.2f}")

            records.append(record_dict)

        # If standard scraping got few results, try direct text parsing
        if len(records) < 10:
            self.logger.info(f"Standard scraping only got {len(records)} records, trying direct text parsing")
            try:
                # Fetch page directly
                response = requests.get(self.pricing_url, timeout=30)
                if response.status_code == 200:
                    direct_records = self._parse_direct_text(response.text)
                    if len(direct_records) > len(records):
                        self.logger.info(f"Direct text parsing found {len(direct_records)} records (better than {len(records)})")
                        return direct_records
            except Exception as e:
                self.logger.warning(f"Direct text parsing failed: {e}")

        return records
    
    def _get_lambda_schema(self) -> Dict:
        """Custom schema for Lambda Labs pricing extraction"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "instance_type": {
                                "type": "string",
                                "description": "Instance name/identifier (e.g., gpu_1x_a100, gpu_8x_h100)"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model (A10, A100, H100, RTX6000)"
                            },
                            "gpu_count": {
                                "type": "integer",
                                "description": "Number of GPUs in the instance"
                            },
                            "gpu_memory": {
                                "type": "string",
                                "description": "GPU memory per card (e.g., 24GB, 40GB, 80GB)"
                            },
                            "vcpu_count": {
                                "type": "integer",
                                "description": "Number of vCPUs"
                            },
                            "ram_gb": {
                                "type": "integer",
                                "description": "System RAM in GB"
                            },
                            "hourly_price": {
                                "type": "number",
                                "description": "Price per hour in USD"
                            },
                            "availability": {
                                "type": "string",
                                "description": "Available, Unavailable, or Limited"
                            },
                            "region": {
                                "type": "string",
                                "description": "Geographic region or 'global'"
                            }
                        },
                        "required": ["instance_type", "hourly_price"]
                    }
                }
            },
            "required": ["instances"]
        }
    
    def _get_enhanced_lambda_schema(self) -> Dict:
        """Enhanced schema for Lambda Labs with new instance detection"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "items": {
                        "type": "object", 
                        "properties": {
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model name exactly as shown (B200, H100, A100, GH200, A10, A6000, RTX 6000, etc.)"
                            },
                            "gpu_count": {
                                "type": "integer",
                                "description": "Number of GPUs in the configuration (1, 2, 4, 8)"
                            },
                            "gpu_memory": {
                                "type": "string", 
                                "description": "GPU memory per card (24 GB, 40 GB, 48 GB, 80 GB, 96 GB, 192 GB)"
                            },
                            "instance_type": {
                                "type": "string",
                                "description": "Generate instance name: gpu_{gpu_count}x_{gpu_type_lower} (e.g., gpu_8x_h100, gpu_1x_b200)"
                            },
                            "hourly_price": {
                                "type": "number",
                                "description": "Price per GPU-hour in USD (e.g., 2.69, 3.79)"
                            },
                            "pricing_model": {
                                "type": "string",
                                "description": "on_demand or reserved, based on the pricing section"
                            },
                            "commitment_period": {
                                "type": "string",
                                "description": "For reserved instances: 1 week+, 1 week-3 months, 1-year, 3-year"
                            },
                            "configuration_type": {
                                "type": "string",
                                "description": "SXM or PCIe for H100, or null for others"
                            },
                            "is_cluster": {
                                "type": "boolean",
                                "description": "True if part of 1-Click Clusters section"
                            },
                            "is_new_instance": {
                                "type": "boolean",
                                "description": "True if this appears to be a new GPU type (B200, H200, etc.)"
                            }
                        },
                        "required": ["gpu_type", "hourly_price"]
                    }
                },
                "pricing_sections": {
                    "type": "object",
                    "properties": {
                        "one_click_clusters": {
                            "type": "array",
                            "description": "GPUs from the 1-Click Clusters section"
                        },
                        "on_demand_cloud": {
                            "type": "array",
                            "description": "GPUs from the On-Demand Cloud section"
                        }
                    }
                }
            },
            "required": ["instances"]
        }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "lambda_labs",
            "display_name": "Lambda Labs",
            "website": "https://lambdalabs.com",
            "api_available": self.api_key is not None,
            "scraping_available": True,
            "gpu_types": ["A10", "A100", "H100", "RTX6000"],
            "pricing_models": ["on_demand"],
            "regions": ["global"],
            "specialties": ["Machine Learning", "AI Training", "Research"],
            "last_updated": datetime.now().isoformat()
        }