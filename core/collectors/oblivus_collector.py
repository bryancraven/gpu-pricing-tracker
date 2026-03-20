#!/usr/bin/env python3
"""
Oblivus Cloud GPU pricing collector
Web scraping implementation for https://oblivus.com/pricing/
"""

import os
import sys
import logging
import asyncio
from datetime import datetime
from typing import List, Dict, Any, Optional
import re
import requests
from bs4 import BeautifulSoup

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

class OblivusCollector:
    """Oblivus Cloud pricing collector using web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.name = "oblivus"
        self.display_name = "Oblivus Cloud"
        self.pricing_url = "https://oblivus.com/pricing/"
        
    @property
    def _gpu_specs(self) -> Dict[str, Dict[str, Any]]:
        """GPU specifications for Oblivus instances"""
        return {
            "H200 141GB SXM5": {
                "gpu_type": "H200",
                "gpu_memory": "141GB",
                "architecture": "Hopper",
                "interconnect": "SXM5"
            },
            "H100 80GB SXM5": {
                "gpu_type": "H100", 
                "gpu_memory": "80GB",
                "architecture": "Hopper",
                "interconnect": "SXM5"
            },
            "H100 80GB NVLINK": {
                "gpu_type": "H100",
                "gpu_memory": "80GB", 
                "architecture": "Hopper",
                "interconnect": "NVLink"
            },
            "H100 80GB PCIE": {
                "gpu_type": "H100",
                "gpu_memory": "80GB",
                "architecture": "Hopper",
                "interconnect": "PCIe"
            },
            "A100 80GB NVLINK": {
                "gpu_type": "A100",
                "gpu_memory": "80GB",
                "architecture": "Ampere",
                "interconnect": "NVLink"
            },
            "A100 80GB PCIE": {
                "gpu_type": "A100",
                "gpu_memory": "80GB",
                "architecture": "Ampere",
                "interconnect": "PCIe"
            },
            "L40": {
                "gpu_type": "L40",
                "gpu_memory": "48GB",
                "architecture": "Ada Lovelace",
                "interconnect": "PCIe"
            },
            "RTX 4090": {
                "gpu_type": "RTX 4090",
                "gpu_memory": "24GB",
                "architecture": "Ada Lovelace",
                "interconnect": "PCIe"
            },
            "RTX A6000": {
                "gpu_type": "RTX A6000",
                "gpu_memory": "48GB",
                "architecture": "Ampere",
                "interconnect": "PCIe"
            }
        }
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method for compatibility with price monitor"""
        try:
            # Try to get the current event loop
            try:
                loop = asyncio.get_running_loop()
                # We're already in an async context, can't use asyncio.run
                self.logger.warning("Already in async context, creating new event loop in thread")
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as executor:
                    future = executor.submit(self._run_in_new_loop)
                    return future.result()
            except RuntimeError:
                # No running loop, safe to use asyncio.run
                return asyncio.run(self._get_pricing_data())
        except Exception as e:
            self.logger.error(f"Failed to collect Oblivus pricing data: {e}")
            return []
    
    def _run_in_new_loop(self) -> List[Dict[str, Any]]:
        """Run async code in a new event loop"""
        new_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(new_loop)
        try:
            return new_loop.run_until_complete(self._get_pricing_data())
        finally:
            new_loop.close()
    
    async def _get_pricing_data(self) -> List[Dict[str, Any]]:
        """Scrape pricing data from Oblivus website"""
        try:
            self.logger.info("Fetching Oblivus pricing page")
            
            # Try simple requests first
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            response = requests.get(self.pricing_url, headers=headers, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            records = []
            
            # Look for pricing cards using CSS selectors
            pricing_cards = soup.select('div.card.card-info-pricing')
            self.logger.info(f"Found {len(pricing_cards)} pricing cards on Oblivus page")
            
            for card in pricing_cards:
                # Extract GPU name
                gpu_name_elem = card.select_one('h5.card-title-pricing')
                if not gpu_name_elem:
                    continue
                
                gpu_name_text = gpu_name_elem.get_text(strip=True)
                
                # Match against known GPU models
                gpu_found = None
                for gpu_model in self._gpu_specs.keys():
                    if gpu_model.upper() in gpu_name_text.upper():
                        gpu_found = gpu_model
                        break
                
                if not gpu_found:
                    self.logger.debug(f"Unknown GPU model: {gpu_name_text}")
                    continue
                
                # Extract reservation price
                reservation_price = None
                reservation_elem = card.select_one('p.heading-g')
                if reservation_elem:
                    reservation_text = reservation_elem.get_text(strip=True)
                    price_match = re.search(r'\$?([\d.]+)/hr', reservation_text)
                    if price_match:
                        reservation_price = float(price_match.group(1))
                
                # Extract on-demand price (can be in either <a> or <button> elements)
                on_demand_price = None
                on_demand_elem = card.select_one('.card-btn-pricing-2')  # Matches any element with this class
                if on_demand_elem:
                    on_demand_text = on_demand_elem.get_text(strip=True)
                    price_match = re.search(r'\$?([\d.]+)/hr', on_demand_text)
                    if price_match:
                        on_demand_price = float(price_match.group(1))
                
                # Extract specs
                vcpus = None
                ram = None
                storage = None
                specs_elem = card.select_one('p.card-text')
                if specs_elem:
                    specs_text = specs_elem.get_text(strip=True)
                    
                    vcpu_match = re.search(r'(\d+)\s*vCPU', specs_text, re.IGNORECASE)
                    if vcpu_match:
                        vcpus = int(vcpu_match.group(1))
                    
                    ram_match = re.search(r'(\d+)GB?\s*RAM', specs_text, re.IGNORECASE)
                    if ram_match:
                        ram = int(ram_match.group(1))
                    
                    # Handle both GB and TB for storage
                    storage_match = re.search(r'(\d+)(GB|TB)\s*NVMe', specs_text, re.IGNORECASE)
                    if storage_match:
                        storage = int(storage_match.group(1))
                        if storage_match.group(2).upper() == 'TB':
                            storage = storage * 1000  # Convert TB to GB
                
                # Get GPU specs
                gpu_spec = self._gpu_specs[gpu_found]
                
                # Base record
                base_record = {
                    "provider": self.name,
                    "instance_type": gpu_found.lower().replace(' ', '_'),
                    "alias": f"Oblivus {gpu_found}",
                    "region": "us-central",
                    "availability_zone": None,
                    "gpu_type": gpu_spec["gpu_type"],
                    "gpu_count": 1,
                    "gpu_memory": gpu_spec["gpu_memory"],
                    "vcpu_count": vcpus,
                    "ram_gb": ram,
                    "storage_gb": storage,
                    "network_performance": "High",
                    "unit": "1 Hour",
                    "effective_date": None,
                    "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                }
                
                # Add on-demand pricing
                if on_demand_price is not None:
                    on_demand_record = base_record.copy()
                    on_demand_record.update({
                        "pricing_model": "on_demand",
                        "price": on_demand_price
                    })
                    records.append(on_demand_record)
                
                # Add reservation pricing
                if reservation_price is not None:
                    reservation_record = base_record.copy()
                    reservation_record.update({
                        "pricing_model": "reserved",
                        "price": reservation_price
                    })
                    records.append(reservation_record)
            
            # Deduplicate records if any found
            if records:
                unique_records = {}
                for record in records:
                    key = f"{record['instance_type']}_{record['pricing_model']}"
                    if key not in unique_records:
                        unique_records[key] = record
                records = list(unique_records.values())
            
            self.logger.info(f"Collected {len(records)} Oblivus pricing records")
            return records
                
        except Exception as e:
            self.logger.error(f"Error scraping Oblivus pricing: {e}")
            return []
    
    


# For testing
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    collector = OblivusCollector()
    
    async def test():
        data = await collector._get_pricing_data()
        print(f"Collected {len(data)} records")
        
        # Show sample records
        for record in data[:5]:
            print(f"{record['instance_type']}: ${record['price']}/hr ({record['pricing_model']})")
    
    asyncio.run(test())