#!/usr/bin/env python3
"""
Voltage Park GPU pricing collector
Scrapes pricing data from https://www.voltagepark.com/pricing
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
from bs4 import BeautifulSoup

class VoltageParkCollector:
    """Voltage Park pricing collector with web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "voltagepark"
        self.base_url = "https://www.voltagepark.com"
        self.pricing_url = "https://www.voltagepark.com/pricing"
        self.scraper = AdvancedWebScraper()
        
        # Known Voltage Park configurations based on their offerings
        self.known_configs = {
            "ethernet": {
                "name": "ON-DEMAND, ETHERNET",
                "network": "Ethernet",
                "min_gpus": 1,
                "max_gpus": 1016,
                "gpu_type": "H100",
                "description": "HGX H100 GPUs for your bursts and experimentation"
            },
            "infiniband": {
                "name": "ON-DEMAND, 3200 GBPS INFINIBAND",
                "network": "3200 Gbps InfiniBand",
                "min_gpus": 8,
                "max_gpus": 1016,
                "gpu_type": "H100",
                "description": "HGX H100 GPUs for your bursts and experimentation"
            },
            "reserve": {
                "name": "LONG-TERM RESERVE",
                "network": "3200 Gbps InfiniBand",
                "min_gpus": 32,
                "max_gpus": 8000,
                "gpu_type": "H100",
                "description": "6+ month contracts with friendly payment terms"
            }
        }
        
        # Standard GPU configurations
        self.gpu_configs = {
            "H100": {
                "gpu_memory": "80GB",
                "vcpu_per_gpu": 24,  # Typical for HGX H100
                "ram_per_gpu": 256   # GB per GPU
            }
        }
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method using web scraping"""
        self.logger.info("Starting Voltage Park pricing collection")
        
        # Use modern async-safe collection
        try:
            # Check if we're already in a running event loop
            running_loop = asyncio.get_running_loop()
            # If we get here, we're in a running loop - use thread executor
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(self._sync_collect_all)
                return future.result()
        except RuntimeError:
            # No event loop running, safe to create new one
            return asyncio.run(self._async_collect_all())
    
    def _sync_collect_all(self) -> List[Dict[str, Any]]:
        """Synchronous wrapper for async collection"""
        # Create a new event loop for this thread
        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(self._async_collect_all())
        finally:
            loop.close()
    
    async def _async_collect_all(self) -> List[Dict[str, Any]]:
        """Async collection of pricing data"""
        all_records = []
        
        try:
            # Scrape the pricing page
            self.logger.info(f"Scraping Voltage Park pricing from {self.pricing_url}")
            records = await self._collect_from_pricing_page()
            all_records.extend(records)
            self.logger.info(f"Collected {len(records)} records from Voltage Park")
            
        except Exception as e:
            self.logger.error(f"Failed to collect Voltage Park pricing: {e}")
        
        self.logger.info(f"Voltage Park collection complete: {len(all_records)} total records")
        return all_records
    
    async def _collect_from_pricing_page(self) -> List[Dict[str, Any]]:
        """Collect pricing from the main pricing page"""
        
        # Always try direct parsing first for Voltage Park
        pricing_data = await self._parse_pricing_page_directly()
        
        if not pricing_data:
            # Fallback to LLM extraction
            config = ScrapingConfig(
                provider_name="voltagepark",
                base_url=self.base_url,
                pricing_url=self.pricing_url,
                extraction_strategy="llm",
                llm_schema=self._get_voltage_park_schema(),
                rate_limit_delay=2,
                timeout=30,
                retry_attempts=3,
                javascript_required=True,
                wait_for_selector=".pricing11_plan, .pricing11_content",
                scroll_behavior="auto"
            )
            
            pricing_records = await self.scraper.scrape_provider(config)
            
            # Convert LLM results to our format
            if pricing_records:
                pricing_data = []
                for pr in pricing_records if isinstance(pricing_records, list) else []:
                    record_dict = pricing_record_to_dict(pr) if hasattr(pr, '__dict__') else pr
                    pricing_data.append(record_dict)
        
        # Process pricing data into records
        records = []
        
        # Process each pricing tier
        for tier_data in pricing_data:
            price_per_gpu = tier_data.get('price', 0)
            
            # Skip contact for pricing tiers
            if price_per_gpu == 0:
                continue
            
            # Determine configuration
            if 'ethernet' in str(tier_data.get('network', '')).lower():
                config = self.known_configs['ethernet']
            elif 'infiniband' in str(tier_data.get('network', '')).lower() or '3200' in str(tier_data.get('network', '')):
                config = self.known_configs['infiniband']
            else:
                continue
            
            # Create records for various GPU counts based on tier limits
            gpu_counts = [1, 8, 16, 32, 64, 128, 256, 512, 1016]
            
            for gpu_count in gpu_counts:
                if gpu_count >= config['min_gpus'] and gpu_count <= config['max_gpus']:
                    instance_record = self._create_instance_record(
                        gpu_count=gpu_count,
                        gpu_type='H100',
                        price_per_gpu=price_per_gpu,
                        network=config['network'],
                        pricing_model='on_demand'
                    )
                    if instance_record:
                        records.append(instance_record)
        
        return records
    
    async def _parse_pricing_page_directly(self) -> List[Dict[str, Any]]:
        """Parse pricing page directly using BeautifulSoup"""
        records = []
        
        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.get(self.pricing_url, timeout=aiohttp.ClientTimeout(total=30)) as response:
                    if response.status == 200:
                        html = await response.text()
                        soup = BeautifulSoup(html, 'html.parser')
                        
                        # Look specifically for pricing11_plan divs
                        pricing_plans = soup.find_all('div', class_='pricing11_plan')
                        
                        if not pricing_plans:
                            # Fallback to broader search
                            pricing_plans = soup.find_all(['div', 'section'], class_=lambda x: x and 'pricing' in str(x).lower() if x else False)
                        
                        self.logger.info(f"Found {len(pricing_plans)} pricing plan sections")
                        
                        for plan in pricing_plans:
                            plan_text = plan.get_text(separator=' ', strip=True)
                            
                            # Extract tier name
                            tier_name = None
                            network = None
                            
                            # Look for specific patterns
                            import re
                            
                            if 'On-Demand, Ethernet' in plan_text:
                                tier_name = 'ON-DEMAND, ETHERNET'
                                network = 'Ethernet'
                            elif 'On-demand, 3200 Gbps Infiniband' in plan_text:
                                tier_name = 'ON-DEMAND, 3200 GBPS INFINIBAND'
                                network = '3200 Gbps InfiniBand'
                            elif 'Long-Term Reserve' in plan_text:
                                tier_name = 'LONG-TERM RESERVE'
                                network = '3200 Gbps InfiniBand'
                            
                            # Extract price - handle both "/hr" and "/hour" formats
                            price_match = re.search(r'\$?([\d.]+)\s*/\s*(?:hr|hour)', plan_text, re.IGNORECASE)
                            
                            if tier_name and price_match:
                                price = float(price_match.group(1))
                                
                                self.logger.info(f"Found tier: {tier_name} at ${price}/hr")
                                
                                records.append({
                                    'tier_name': tier_name,
                                    'price': price,
                        'price_type': 'total_instance',
                                    'unit': 'hour',
                                    'network': network,
                                    'pricing_model': 'on_demand',
                                    'gpu_type': 'H100'
                                })
                            elif tier_name == 'LONG-TERM RESERVE' and 'Contact for pricing' in plan_text:
                                self.logger.info(f"Found tier: {tier_name} - Contact for pricing")
                                # We don't create records for contact pricing
                        
                        # If still no records, try a more aggressive search
                        if not records:
                            # Look for the specific pricing structure in the HTML
                            text_content = soup.get_text(separator='\n', strip=True)
                            self.logger.warning("No pricing found via structured parsing - falling back to hardcoded patterns (may indicate scraper degradation)")
                            
                            # Ethernet pricing
                            if '$1.99/hr' in text_content:
                                records.append({
                                    'tier_name': 'ON-DEMAND, ETHERNET',
                                    'price': 1.99,
                        'price_type': 'total_instance',
                                    'unit': 'hour',
                                    'network': 'Ethernet',
                                    'pricing_model': 'on_demand',
                                    'gpu_type': 'H100'
                                })
                            
                            # InfiniBand pricing
                            if '$2.49/hr' in text_content:
                                records.append({
                                    'tier_name': 'ON-DEMAND, 3200 GBPS INFINIBAND',
                                    'price': 2.49,
                        'price_type': 'total_instance',
                                    'unit': 'hour',
                                    'network': '3200 Gbps InfiniBand',
                                    'pricing_model': 'on_demand',
                                    'gpu_type': 'H100'
                                })
                        
                        if records and records[0].get('tier_name', '').startswith('ON-DEMAND'):
                            self.logger.info(f"Direct parsing found {len(records)} pricing entries from website")
                        elif records:
                            self.logger.warning(f"Using hardcoded fallback pricing patterns - found {len(records)} entries")
                        
        except Exception as e:
            self.logger.warning(f"Direct parsing failed: {e}")
        
        return records
    
    def _create_instance_record(self, gpu_count: int, gpu_type: str, price_per_gpu: float,
                               network: str, pricing_model: str) -> Dict[str, Any]:
        """Create a pricing record for a specific instance configuration"""
        
        gpu_config = self.gpu_configs.get(gpu_type, self.gpu_configs['H100'])
        
        return {
            "provider": "voltagepark",
            "instance_type": f"{gpu_count}x{gpu_type}",
            "alias": f"Voltage Park {gpu_count}x {gpu_type}",
            "region": "us-east-1",  # Voltage Park is primarily US East
            "availability_zone": None,
            "pricing_model": pricing_model,
            "price": price_per_gpu * gpu_count,  # Total price for the instance
            "unit": "hour",
            "gpu_type": gpu_type,
            "gpu_count": gpu_count,
            "gpu_memory": gpu_config['gpu_memory'],
            "vcpu_count": gpu_config['vcpu_per_gpu'] * gpu_count,
            "ram_gb": gpu_config['ram_per_gpu'] * gpu_count,
            "storage_gb": None,
            "network_performance": network,
            "effective_date": None,
            "snapshot_date": datetime.now().strftime('%Y-%m-%d'),
            "currency": "USD",
            "price_usd": price_per_gpu * gpu_count
        }
    
    def _get_voltage_park_schema(self) -> Dict:
        """Custom schema for Voltage Park pricing extraction"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "description": "Extract all GPU pricing tiers from Voltage Park. Look for ON-DEMAND ETHERNET ($1.99/hr), ON-DEMAND 3200 GBPS INFINIBAND ($2.49/hr), and LONG-TERM RESERVE options.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "tier_name": {
                                "type": "string",
                                "description": "Tier name (e.g., 'ON-DEMAND, ETHERNET', 'ON-DEMAND, 3200 GBPS INFINIBAND', 'LONG-TERM RESERVE')"
                            },
                            "price": {
                                "type": "number",
                                "description": "Price per hour in USD (e.g., 1.99, 2.49). Use 0 for 'Contact for pricing'"
                            },
                            "unit": {
                                "type": "string",
                                "description": "Pricing unit (typically 'hr' or 'hour')"
                            },
                            "network": {
                                "type": "string",
                                "description": "Network type (e.g., 'Ethernet', '3200 Gbps InfiniBand')"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model (H100)"
                            },
                            "min_gpus": {
                                "type": "integer",
                                "description": "Minimum number of GPUs (1 for Ethernet, 8 for InfiniBand, 32 for Reserve)"
                            },
                            "max_gpus": {
                                "type": "integer",
                                "description": "Maximum number of GPUs (1016 for on-demand, 8000+ for reserve)"
                            },
                            "pricing_model": {
                                "type": "string",
                                "description": "Pricing model ('on_demand' or 'reserved')"
                            },
                            "contract_terms": {
                                "type": "string",
                                "description": "Contract terms if any (e.g., '6+ month contracts')"
                            },
                            "features": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "List of features (e.g., 'Self-serve', 'No minimum terms', 'Friendly payment terms')"
                            }
                        },
                        "required": ["tier_name", "price"]
                    }
                }
            },
            "required": ["instances"],
            "instructions": "Extract all three pricing tiers from Voltage Park. The ON-DEMAND ETHERNET tier is $1.99/hr (1-1016 GPUs), ON-DEMAND 3200 GBPS INFINIBAND is $2.49/hr (8-1016 GPUs), and LONG-TERM RESERVE is 'Contact for pricing' (32-8000+ GPUs). All use HGX H100 GPUs."
        }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "voltagepark",
            "display_name": "Voltage Park",
            "website": "https://www.voltagepark.com",
            "api_available": False,
            "scraping_available": True,
            "gpu_types": ["H100"],
            "pricing_models": ["on_demand", "reserved"],
            "regions": ["us-east-1"],
            "specialties": ["Large-scale H100 clusters", "InfiniBand networking", "Self-serve platform"],
            "last_updated": datetime.now().isoformat()
        }

# Main execution for testing
if __name__ == "__main__":
    collector = VoltageParkCollector()
    results = collector.collect_pricing_data()
    print(f"Collected {len(results)} records")
    for record in results[:5]:  # Show first 5 records
        print(f"  - {record['instance_type']}: ${record['price']:.2f}/{record['unit']} ({record['network_performance']})")