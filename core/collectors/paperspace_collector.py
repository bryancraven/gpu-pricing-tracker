#!/usr/bin/env python3
"""
Paperspace GPU pricing collector
Combines Core API access with web scraping for pricing data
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

class PaperspaceCollector:
    """Paperspace pricing collector with Core API and web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "paperspace"
        self.base_url = "https://www.paperspace.com"
        self.api_base = "https://api.paperspace.io"
        self.pricing_url = "https://www.paperspace.com/pricing"
        self.console_url = "https://console.paperspace.com"
        self.scraper = AdvancedWebScraper()
        
        # Paperspace API key (if available)
        self.api_key = self._get_api_key()
        
        # Known Paperspace machine types and their configurations
        self.machine_types = {
            # GPU instances
            "A100-80GB": {"gpu_type": "A100", "gpu_count": 1, "gpu_memory": "80GB", "vcpu_count": 12, "ram_gb": 90},
            "A6000": {"gpu_type": "RTX A6000", "gpu_count": 1, "gpu_memory": "48GB", "vcpu_count": 8, "ram_gb": 45},
            "A5000": {"gpu_type": "RTX A5000", "gpu_count": 1, "gpu_memory": "24GB", "vcpu_count": 8, "ram_gb": 30},
            "A4000": {"gpu_type": "RTX A4000", "gpu_count": 1, "gpu_memory": "16GB", "vcpu_count": 4, "ram_gb": 30},
            "RTX5000": {"gpu_type": "RTX 5000", "gpu_count": 1, "gpu_memory": "16GB", "vcpu_count": 8, "ram_gb": 30},
            "RTX4000": {"gpu_type": "RTX 4000", "gpu_count": 1, "gpu_memory": "8GB", "vcpu_count": 4, "ram_gb": 30},
            "P5000": {"gpu_type": "P5000", "gpu_count": 1, "gpu_memory": "16GB", "vcpu_count": 8, "ram_gb": 30},
            "V100": {"gpu_type": "V100", "gpu_count": 1, "gpu_memory": "16GB", "vcpu_count": 8, "ram_gb": 30},
            "V100-32GB": {"gpu_type": "V100", "gpu_count": 1, "gpu_memory": "32GB", "vcpu_count": 8, "ram_gb": 30},
            "P4000": {"gpu_type": "P4000", "gpu_count": 1, "gpu_memory": "8GB", "vcpu_count": 4, "ram_gb": 30},
            "M4000": {"gpu_type": "M4000", "gpu_count": 1, "gpu_memory": "8GB", "vcpu_count": 4, "ram_gb": 30},
            "K80": {"gpu_type": "K80", "gpu_count": 1, "gpu_memory": "12GB", "vcpu_count": 4, "ram_gb": 30},
            
            # Multi-GPU instances
            "A100-80GBx2": {"gpu_type": "A100", "gpu_count": 2, "gpu_memory": "80GB", "vcpu_count": 24, "ram_gb": 180},
            "A100-80GBx4": {"gpu_type": "A100", "gpu_count": 4, "gpu_memory": "80GB", "vcpu_count": 48, "ram_gb": 360},
            "V100x2": {"gpu_type": "V100", "gpu_count": 2, "gpu_memory": "16GB", "vcpu_count": 16, "ram_gb": 60},
            "V100x4": {"gpu_type": "V100", "gpu_count": 4, "gpu_memory": "16GB", "vcpu_count": 32, "ram_gb": 120}
        }
        
        # Paperspace regions
        self.regions = [
            "East Coast (NY2)",
            "West Coast (CA1)", 
            "Europe (AMS1)"
        ]
    
    def _get_api_key(self) -> Optional[str]:
        """Get Paperspace API key if available"""
        # Check environment variable
        api_key = os.getenv('PAPERSPACE_API_KEY')
        if api_key:
            return api_key
        
        # Check auth.md file
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'PAPERSPACE_API_KEY' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        
        return None
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method combining API and web scraping"""
        self.logger.info("Starting Paperspace pricing collection")
        
        all_records = []
        
        # Try Core API first if available
        if self.api_key:
            try:
                api_records = self._collect_via_api()
                all_records.extend(api_records)
                self.logger.info(f"Collected {len(api_records)} records via Paperspace Core API")
            except Exception as e:
                self.logger.warning(f"Paperspace Core API collection failed: {e}")
        
        # Always try web scraping for additional coverage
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
            self.logger.error(f"Paperspace web scraping failed: {e}")
        
        self.logger.info(f"Paperspace collection complete: {len(all_records)} total records")
        return all_records
    
    def _collect_via_api(self) -> List[Dict[str, Any]]:
        """Collect pricing via Paperspace Core API"""
        records = []
        
        try:
            headers = {
                "x-api-key": self.api_key,
                "Content-Type": "application/json"
            }
            
            # Get available machine types
            response = requests.get(
                f"{self.api_base}/machineTypes/getAvailability",
                headers=headers,
                timeout=30
            )
            
            if response.status_code == 200:
                availability_data = response.json()
                
                # Process each machine type
                for machine_data in availability_data:
                    machine_type = machine_data.get('machineType')
                    if machine_type and machine_type in self.machine_types:
                        # Get pricing for this machine type
                        pricing_record = self._create_api_record(machine_data)
                        if pricing_record:
                            records.append(pricing_record)
            
            else:
                self.logger.warning(f"Paperspace API returned status {response.status_code}")
        
        except Exception as e:
            self.logger.error(f"API collection error: {e}")
            raise
        
        return records
    
    def _create_api_record(self, machine_data: Dict) -> Optional[Dict[str, Any]]:
        """Create pricing record from API data"""
        try:
            machine_type = machine_data.get('machineType')
            specs = self.machine_types.get(machine_type, {})
            
            # Extract pricing (Paperspace API varies in structure)
            hourly_price = None
            if 'pricing' in machine_data:
                pricing = machine_data['pricing']
                if isinstance(pricing, dict):
                    hourly_price = pricing.get('hourly', pricing.get('perHour'))
                elif isinstance(pricing, (int, float)):
                    hourly_price = pricing
            
            # If no pricing from API, skip this record
            if not hourly_price:
                return None
            
            pricing_record = {
                "provider": "paperspace",
                "instance_type": machine_type,
                "alias": f"Paperspace {machine_type}",
                "region": machine_data.get('region', 'East Coast (NY2)'),
                "availability_zone": None,
                "pricing_model": "on_demand",
                "price": float(hourly_price),
                "unit": "1 Hour",
                "gpu_type": specs.get("gpu_type"),
                "gpu_count": specs.get("gpu_count"),
                "gpu_memory": specs.get("gpu_memory"),
                "vcpu_count": specs.get("vcpu_count"),
                "ram_gb": specs.get("ram_gb"),
                "storage_gb": None,  # Paperspace has separate storage pricing
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            return pricing_record
            
        except Exception as e:
            self.logger.warning(f"Error creating API record for {machine_data}: {e}")
            return None
    
    async def _collect_via_scraping(self) -> List[Dict[str, Any]]:
        """Collect pricing via web scraping"""
        
        config = ScrapingConfig(
            provider_name="paperspace",
            base_url=self.base_url,
            pricing_url=self.pricing_url,
            extraction_strategy="llm",  # Use LLM for complex pricing layout
            llm_schema=self._get_paperspace_schema(),
            rate_limit_delay=4,
            timeout=30,
            retry_attempts=3,
            javascript_required=True,
            wait_for_selector=".pricing-table, .machine-type, table",
            scroll_behavior="auto"
        )
        
        # Execute scraping
        pricing_records = await self.scraper.scrape_provider(config)
        
        # Convert to database format and enhance
        records = []
        for record in pricing_records:
            # Enhance with known machine specifications
            machine_key = self._normalize_machine_type(record.instance_type)
            if machine_key in self.machine_types:
                specs = self.machine_types[machine_key]
                record.gpu_type = record.gpu_type or specs.get("gpu_type")
                record.gpu_count = record.gpu_count or specs.get("gpu_count")
                record.gpu_memory = record.gpu_memory or specs.get("gpu_memory")
                record.vcpu_count = record.vcpu_count or specs.get("vcpu_count")
                record.ram_gb = record.ram_gb or specs.get("ram_gb")
            
            # Set default region if not specified
            if not record.region or record.region == "global":
                record.region = "East Coast (NY2)"
            
            records.append(pricing_record_to_dict(record))
        
        return records
    
    def _normalize_machine_type(self, machine_type: str) -> str:
        """Normalize machine type to match known types"""
        if not machine_type:
            return ""
        
        # Remove common prefixes and normalize
        normalized = machine_type.replace("Paperspace ", "").replace("NVIDIA ", "").strip()
        
        # Check for exact match first
        if normalized in self.machine_types:
            return normalized
        
        # Try common variations
        for known_type in self.machine_types.keys():
            if known_type.lower() in normalized.lower():
                return known_type
        
        return normalized
    
    def _get_paperspace_schema(self) -> Dict:
        """Custom schema for Paperspace pricing extraction"""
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
                                "description": "Machine type (A100-80GB, A6000, V100, etc.)"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model (A100, RTX A6000, V100, P5000, etc.)"
                            },
                            "gpu_count": {
                                "type": "integer",
                                "description": "Number of GPUs"
                            },
                            "gpu_memory": {
                                "type": "string",
                                "description": "GPU memory per card"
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
                            "pricing_model": {
                                "type": "string",
                                "description": "on_demand, reserved_3yr (36-month commitment), spot, or preemptible"
                            },
                            "contract_length": {
                                "type": "string",
                                "description": "For reserved pricing: 3yr (36 months)"
                            },
                            "region": {
                                "type": "string",
                                "description": "East Coast, West Coast, or Europe"
                            },
                            "availability": {
                                "type": "string",
                                "description": "Available, Unavailable, or Limited"
                            }
                        },
                        "required": ["instance_type", "hourly_price"]
                    }
                }
            },
            "required": ["instances"]
        }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "paperspace",
            "display_name": "Paperspace",
            "website": "https://www.paperspace.com",
            "api_available": self.api_key is not None,
            "scraping_available": True,
            "gpu_types": ["A100", "RTX A6000", "RTX A5000", "RTX A4000", "V100", "P5000", "RTX 5000"],
            "pricing_models": ["on_demand", "reserved_3yr", "preemptible"],
            "regions": self.regions,
            "specialties": ["Gradient ML Platform", "Notebooks", "Workflows", "Deployments"],
            "last_updated": datetime.now().isoformat()
        }