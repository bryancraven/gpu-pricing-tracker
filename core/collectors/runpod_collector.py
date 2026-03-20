#!/usr/bin/env python3
"""
RunPod GPU pricing collector
Combines GraphQL API access with web scraping for pricing data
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

class RunPodCollector:
    """RunPod pricing collector with GraphQL API and web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "runpod"
        self.base_url = "https://www.runpod.io"
        self.api_base = "https://api.runpod.io/graphql"
        self.pricing_url = "https://www.runpod.io/product/cloud-gpus"
        self.console_url = "https://www.runpod.io/console"
        self.scraper = AdvancedWebScraper()
        
        # RunPod API key (if available)
        self.api_key = self._get_api_key()
        
        # Known RunPod GPU types and typical configurations
        self.gpu_types = {
            "MI300X": {"memory": "192GB", "architecture": "CDNA 3"},  # AMD MI300X
            "RTX A6000": {"memory": "48GB", "architecture": "Ampere"},
            "RTX A5000": {"memory": "24GB", "architecture": "Ampere"},
            "RTX A4000": {"memory": "16GB", "architecture": "Ampere"},
            "RTX 4090": {"memory": "24GB", "architecture": "Ada Lovelace"},
            "RTX 3090": {"memory": "24GB", "architecture": "Ampere"},
            "RTX 3080": {"memory": "10GB", "architecture": "Ampere"},
            "A100": {"memory": "40GB", "architecture": "Ampere"},
            "A100-SXM": {"memory": "80GB", "architecture": "Ampere"},
            "A100 PCIe": {"memory": "80GB", "architecture": "Ampere"},
            "A100 SXM": {"memory": "80GB", "architecture": "Ampere"},
            "H100": {"memory": "80GB", "architecture": "Hopper"},
            "H100 NVL": {"memory": "94GB", "architecture": "Hopper"},
            "H100 PCIe": {"memory": "80GB", "architecture": "Hopper"},
            "H100 SXM": {"memory": "80GB", "architecture": "Hopper"},
            "H200": {"memory": "141GB", "architecture": "Hopper"},
            "B200": {"memory": "180GB", "architecture": "Blackwell"},
            "L40S": {"memory": "48GB", "architecture": "Ada Lovelace"},
            "L40": {"memory": "48GB", "architecture": "Ada Lovelace"},
            "L4": {"memory": "24GB", "architecture": "Ada Lovelace"},
            "V100": {"memory": "16GB", "architecture": "Volta"},
            "T4": {"memory": "16GB", "architecture": "Turing"}
        }
        
        # Common RunPod instance patterns
        self.instance_patterns = {
            "1x": {"gpu_count": 1, "vcpu_base": 8, "ram_base": 32},
            "2x": {"gpu_count": 2, "vcpu_base": 16, "ram_base": 64},
            "4x": {"gpu_count": 4, "vcpu_base": 32, "ram_base": 128},
            "8x": {"gpu_count": 8, "vcpu_base": 64, "ram_base": 256}
        }
    
    def _get_api_key(self) -> Optional[str]:
        """Get RunPod API key if available"""
        # Check environment variable
        api_key = os.getenv('RUNPOD_API_KEY')
        if api_key:
            return api_key
        
        # Check auth.md file
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'RUNPOD_API_KEY' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        
        return None
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method combining GraphQL API and web scraping"""
        self.logger.info("Starting RunPod pricing collection")
        
        all_records = []
        
        # Try GraphQL API first if available
        if self.api_key:
            try:
                api_records = self._collect_via_graphql()
                all_records.extend(api_records)
                self.logger.info(f"Collected {len(api_records)} records via RunPod GraphQL API")
            except Exception as e:
                self.logger.warning(f"RunPod GraphQL API collection failed: {e}")
        
        # Always try web scraping for additional coverage
        try:
            # Use thread-safe event loop handling
            try:
                loop = asyncio.get_running_loop()
                # We're in an existing loop, use ThreadPoolExecutor
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as executor:
                    future = executor.submit(self._run_in_new_loop)
                    scraping_records = future.result()
            except RuntimeError:
                # No running loop, safe to use asyncio.run
                scraping_records = asyncio.run(self._collect_via_scraping())
            
            # Deduplicate against API results
            api_instances = {self._normalize_instance_type(r.get('instance_type', '')) for r in all_records}
            unique_scraping_records = [
                r for r in scraping_records 
                if self._normalize_instance_type(r.get('instance_type', '')) not in api_instances
            ]
            
            all_records.extend(unique_scraping_records)
            self.logger.info(f"Collected {len(unique_scraping_records)} additional records via web scraping")
            
        except Exception as e:
            self.logger.error(f"RunPod web scraping failed: {e}")
        
        # Validate collection results
        if len(all_records) == 0:
            self.logger.warning("RunPod collection returned 0 records - expected 20+ records. Both API and scraping may have failed.")
        elif len(all_records) < 10:
            self.logger.warning(f"RunPod collection returned only {len(all_records)} records - expected 20+. Collection may be degraded.")
        else:
            self.logger.info(f"RunPod collection complete: {len(all_records)} total records")

        return all_records
    
    def _run_in_new_loop(self) -> List[Dict[str, Any]]:
        """Run async code in a new event loop"""
        new_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(new_loop)
        try:
            return new_loop.run_until_complete(self._collect_via_scraping())
        finally:
            new_loop.close()
    
    def _collect_via_graphql(self) -> List[Dict[str, Any]]:
        """Collect pricing via RunPod GraphQL API"""
        records = []
        
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            
            # GraphQL query to get GPU types and pricing
            query = """
            query {
                gpuTypes {
                    id
                    displayName
                    memoryInGb
                    secureCloud
                    communityCloud
                    lowestPrice {
                        minimumBidPrice
                        uninterruptablePrice
                    }
                }
            }
            """
            
            response = requests.post(
                self.api_base,
                headers=headers,
                json={"query": query},
                timeout=30
            )
            
            if response.status_code == 200:
                data = response.json()
                gpu_types = data.get('data', {}).get('gpuTypes', [])
                
                for gpu_type in gpu_types:
                    # Create records for both secure and community cloud if available
                    if gpu_type.get('secureCloud') and gpu_type.get('lowestPrice'):
                        secure_record = self._create_api_record(gpu_type, "secure")
                        if secure_record:
                            records.append(secure_record)
                    
                    if gpu_type.get('communityCloud') and gpu_type.get('lowestPrice'):
                        community_record = self._create_api_record(gpu_type, "community")
                        if community_record:
                            records.append(community_record)
            
            else:
                self.logger.warning(f"RunPod GraphQL API returned status {response.status_code}")
        
        except Exception as e:
            self.logger.error(f"GraphQL API collection error: {e}")
            raise
        
        return records
    
    def _create_api_record(self, gpu_type: Dict, cloud_type: str) -> Optional[Dict[str, Any]]:
        """Create pricing record from GraphQL API data"""
        try:
            display_name = gpu_type.get('displayName', '')
            lowest_price = gpu_type.get('lowestPrice', {})
            
            # Extract GPU info
            gpu_info = self._parse_gpu_info(display_name)
            
            # Base record
            base_record = {
                "provider": "runpod",
                "instance_type": f"{display_name.lower().replace(' ', '_')}_{cloud_type}",
                "alias": f"RunPod {display_name} ({cloud_type})",
                "region": cloud_type,  # Use cloud type as region
                "availability_zone": None,
                "unit": "1 Hour",
                "price_type": "total_instance",  # RunPod provides total instance pricing
                "gpu_type": gpu_info["gpu_type"],
                "gpu_count": gpu_info["gpu_count"],
                "gpu_memory": f"{gpu_type.get('memoryInGb', 0)}GB",
                "vcpu_count": gpu_info["vcpu_count"],
                "ram_gb": gpu_info["ram_gb"],
                "storage_gb": None,
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            records = []
            
            # Add spot pricing record
            if lowest_price.get('minimumBidPrice'):
                spot_record = base_record.copy()
                spot_record.update({
                    "pricing_model": "spot",
                    "price": lowest_price['minimumBidPrice']
                })
                records.append(spot_record)
            
            # Add on-demand pricing record
            if lowest_price.get('uninterruptablePrice'):
                ondemand_record = base_record.copy()
                ondemand_record.update({
                    "pricing_model": "on_demand",
                    "price": lowest_price['uninterruptablePrice']
                })
                records.append(ondemand_record)
            
            return records
            
        except Exception as e:
            self.logger.warning(f"Error creating API record for {gpu_type}: {e}")
            return None
    
    def _parse_gpu_info(self, display_name: str) -> Dict[str, Any]:
        """Parse GPU information from display name"""
        import re
        
        # Default values
        gpu_info = {
            "gpu_type": "Unknown",
            "gpu_count": 1,
            "vcpu_count": 8,
            "ram_gb": 32
        }
        
        # Extract GPU count (e.g., "2x RTX A6000" -> 2)
        count_match = re.search(r'(\d+)x\s*', display_name, re.IGNORECASE)
        if count_match:
            gpu_info["gpu_count"] = int(count_match.group(1))
        
        # Extract GPU type
        for gpu_type in self.gpu_types.keys():
            if gpu_type.lower() in display_name.lower():
                gpu_info["gpu_type"] = gpu_type
                break
        
        # Estimate vCPU and RAM based on GPU count
        count_key = f"{gpu_info['gpu_count']}x"
        if count_key in self.instance_patterns:
            pattern = self.instance_patterns[count_key]
            gpu_info["vcpu_count"] = pattern["vcpu_base"]
            gpu_info["ram_gb"] = pattern["ram_base"]
        
        return gpu_info
    
    async def _collect_via_scraping(self) -> List[Dict[str, Any]]:
        """Collect pricing via web scraping - extracts both Community and Secure Cloud prices"""
        
        # First try direct HTML parsing for both price types
        try:
            direct_records = self._collect_via_direct_parsing()
            if direct_records:
                self.logger.info(f"Direct parsing extracted {len(direct_records)} records")
                return direct_records
        except Exception as e:
            self.logger.warning(f"Direct parsing failed: {e}, falling back to LLM extraction")
        
        # Fallback to LLM-based extraction
        config = ScrapingConfig(
            provider_name="runpod",
            base_url=self.base_url,
            pricing_url=self.pricing_url,
            extraction_strategy="llm",  # Use LLM for complex pricing layout
            llm_schema=self._get_runpod_schema(),
            rate_limit_delay=4,
            timeout=30,
            retry_attempts=3,
            javascript_required=True,
            wait_for_selector=".pricing-table, .gpu-card, table, [data-community-cloud-price]",
            scroll_behavior="auto"
        )
        
        # Execute scraping - returns list of PricingRecord objects
        pricing_records = await self.scraper.scrape_provider(config)
        
        # Since the web scraper processes instances, we won't get raw dual-pricing data
        # Instead, we'll get individual pricing records
        # For now, process as standard records but this may miss Secure Cloud prices
        # if the LLM doesn't extract them properly
        
        records = []
        if pricing_records and isinstance(pricing_records, list):
            for record in pricing_records:
                # Parse and enhance GPU information
                gpu_info = self._parse_gpu_info(record.instance_type)
                record.gpu_type = record.gpu_type or gpu_info["gpu_type"]
                record.gpu_count = record.gpu_count or gpu_info["gpu_count"]
                record.vcpu_count = record.vcpu_count or gpu_info["vcpu_count"]
                record.ram_gb = record.ram_gb or gpu_info["ram_gb"]
                
                # Use cloud_type as region if available
                if hasattr(record, 'cloud_type') and record.cloud_type:
                    record.region = record.cloud_type
                elif not record.region or record.region == "global":
                    # Try to determine from instance name
                    if "secure" in record.instance_type.lower():
                        record.region = "secure"
                    else:
                        record.region = "community"
                
                records.append(pricing_record_to_dict(record))
        
        return records
    
    def _process_dual_pricing_data(self, instances: List[Dict]) -> List[Dict[str, Any]]:
        """Process extracted data that contains both Community and Secure Cloud prices"""
        records = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')
        
        for instance in instances:
            # Base record info
            base_record = {
                "provider": "runpod",
                "gpu_type": instance.get("gpu_type", "Unknown"),
                "gpu_count": instance.get("gpu_count", 1),
                "gpu_memory": instance.get("gpu_memory", "Unknown"),
                "vcpu_count": instance.get("vcpu_count", 8),
                "ram_gb": instance.get("ram_gb", 32),
                "storage_gb": None,
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": snapshot_date,
                "unit": "1 Hour",
                "availability_zone": None
            }
            
            # Create Community Cloud record
            if "community_cloud_price" in instance and instance["community_cloud_price"] is not None:
                community_record = base_record.copy()
                community_record.update({
                    "instance_type": f"{instance['gpu_type'].lower().replace(' ', '_')}_community",
                    "alias": f"RunPod {instance['gpu_type']} (Community Cloud)",
                    "region": "community",
                    "pricing_model": "on_demand",
                    "price": float(instance["community_cloud_price"])
                })
                records.append(community_record)
            
            # Create Secure Cloud record
            if "secure_cloud_price" in instance and instance["secure_cloud_price"] is not None:
                secure_record = base_record.copy()
                secure_record.update({
                    "instance_type": f"{instance['gpu_type'].lower().replace(' ', '_')}_secure",
                    "alias": f"RunPod {instance['gpu_type']} (Secure Cloud)",
                    "region": "secure",
                    "pricing_model": "on_demand",
                    "price": float(instance["secure_cloud_price"])
                })
                records.append(secure_record)
        
        return records
    
    def _collect_via_direct_parsing(self) -> List[Dict[str, Any]]:
        """Direct HTML parsing to extract both Community and Secure Cloud prices"""
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            
            response = requests.get(self.pricing_url, headers=headers, timeout=30)
            response.raise_for_status()
            
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(response.text, 'html.parser')
            
            records = []
            snapshot_date = datetime.now().strftime('%Y-%m-%d')
            
            # Find all elements with both price attributes
            price_elements = soup.find_all(attrs={"data-community-cloud-price": True})
            
            for elem in price_elements:
                # Get both prices first
                community_price = elem.get("data-community-cloud-price", "")
                secure_price = elem.get("data-secure-cloud-price", "")
                
                # Search for the GPU card container that contains this price element
                # We need to find the container that has GPU info but is specific to THIS card
                current = elem
                gpu_info = None
                
                # Go up the DOM tree to find the GPU card container
                for _ in range(10):
                    current = current.parent
                    if not current:
                        break
                    
                    # Check if this container has GPU information
                    # We look for elements that contain GPU model AND specs (VRAM, RAM, vCPUs)
                    container_text = current.get_text(separator=' ', strip=True)
                    
                    # Check if this looks like a GPU card (has model + specs)
                    has_gpu_model = any(gpu in container_text for gpu in [
                        'MI300X',  # AMD GPU
                        'H200', 'B200', 'H100 NVL', 'H100 PCIe', 'H100 SXM', 'H100',
                        'A100 PCIe', 'A100 SXM', 'A100-SXM', 'A100',
                        'RTX A6000', 'RTX A5000', 'RTX A4000', 'RTX 4090', 'RTX 3090', 'RTX 3080',
                        'L40S', 'L40', 'L4', 'V100', 'T4'
                    ])
                    
                    has_specs = ('GB VRAM' in container_text or 'VRAM' in container_text) and \
                               ('GB RAM' in container_text or 'RAM' in container_text) and \
                               ('vCPU' in container_text or 'vCPUs' in container_text)
                    
                    # If we found a container with GPU info, check if it contains our price element
                    if has_gpu_model and has_specs:
                        # Make sure this container contains our price element
                        if elem in current.find_all(attrs={"data-community-cloud-price": True}):
                            # Extract just the GPU info for this card
                            # Try to isolate this specific GPU's text
                            gpu_text_parts = []
                            
                            # Look for the GPU name and specs in immediate children
                            for child in current.find_all(recursive=True):
                                child_text = child.get_text(strip=True)
                                
                                # Skip if this is a price element or button
                                if child.get("data-community-cloud-price") or \
                                   child.get("data-secure-cloud-price") or \
                                   '$' in child_text or \
                                   'Community' in child_text or \
                                   'Secure' in child_text:
                                    continue
                                
                                # Collect GPU-related text
                                if any(x in child_text for x in ['MI300X', 'H200', 'B200', 'H100', 'A100', 'RTX', 'L40', 'L4', 'V100', 'T4', 
                                                                 'VRAM', 'RAM', 'vCPU', 'GB']):
                                    if child_text not in gpu_text_parts:
                                        gpu_text_parts.append(child_text)
                            
                            # Reconstruct GPU info
                            gpu_info = ' '.join(gpu_text_parts[:10])  # Limit to first 10 parts
                            break
                
                if gpu_info:
                    # Extract GPU model - check for specific variants first
                    gpu_model = None
                    
                    # Check for specific variants (order matters - check longer names first)
                    specific_models = [
                        "MI300X",  # AMD GPU
                        "H200", "B200", "H100 NVL", "H100 PCIe", "H100 SXM",
                        "A100 PCIe", "A100 SXM", "A100-SXM",
                        "RTX A6000", "RTX A5000", "RTX A4000", "RTX 4090", "RTX 3090", "RTX 3080",
                        "L40S", "L40", "L4",
                        "V100", "T4"
                    ]
                    
                    for model in specific_models:
                        if model in gpu_info:
                            gpu_model = model
                            break
                    
                    if gpu_model:
                            
                        # Extract specs from text
                        import re
                        vram_match = re.search(r'(\d+)\s*GB\s*VRAM', gpu_info)
                        vram = vram_match.group(1) + "GB" if vram_match else self.gpu_types.get(gpu_model, {}).get("memory", "Unknown")
                        
                        vcpu_match = re.search(r'(\d+)\s*vCPUs?', gpu_info, re.IGNORECASE)
                        vcpus = int(vcpu_match.group(1)) if vcpu_match else 8
                        
                        ram_match = re.search(r'(\d+)\s*GB\s*RAM', gpu_info, re.IGNORECASE)
                        ram_gb = int(ram_match.group(1)) if ram_match else 32
                        
                        # Base record info
                        base_record = {
                            "provider": "runpod",
                            "gpu_type": gpu_model,
                            "gpu_count": 1,
                            "gpu_memory": vram,
                            "vcpu_count": vcpus,
                            "ram_gb": ram_gb,
                            "storage_gb": None,
                            "network_performance": "High",
                            "effective_date": None,
                            "snapshot_date": snapshot_date,
                            "unit": "1 Hour",
                            "availability_zone": None
                        }
                            
                        # Create Community Cloud record
                        if community_price and community_price not in ["", "$"]:
                            try:
                                # Remove $ sign if present
                                price_str = community_price.replace('$', '').strip()
                                if price_str:
                                    price_value = float(price_str)
                                    if price_value > 0:
                                        community_record = base_record.copy()
                                        community_record.update({
                                            "instance_type": f"{gpu_model.lower().replace(' ', '_')}_community",
                                            "alias": f"RunPod {gpu_model} (Community Cloud)",
                                            "region": "community",
                                            "pricing_model": "on_demand",
                                            "price": price_value
                                        })
                                        records.append(community_record)
                            except (ValueError, AttributeError):
                                pass
                        
                        # Create Secure Cloud record
                        if secure_price and secure_price not in ["", "$"]:
                            try:
                                # Remove $ sign if present
                                price_str = secure_price.replace('$', '').strip()
                                if price_str:
                                    price_value = float(price_str)
                                    if price_value > 0:
                                        secure_record = base_record.copy()
                                        secure_record.update({
                                            "instance_type": f"{gpu_model.lower().replace(' ', '_')}_secure",
                                            "alias": f"RunPod {gpu_model} (Secure Cloud)",
                                            "region": "secure",
                                            "pricing_model": "on_demand",
                                            "price": price_value
                                        })
                                        records.append(secure_record)
                            except (ValueError, AttributeError):
                                pass
            
            # Remove duplicates
            seen_instances = set()
            unique_records = []
            for record in records:
                instance_key = f"{record['instance_type']}_{record['region']}"
                if instance_key not in seen_instances:
                    seen_instances.add(instance_key)
                    unique_records.append(record)
            
            return unique_records
            
        except Exception as e:
            self.logger.error(f"Direct parsing error: {e}")
            raise
    
    def _normalize_instance_type(self, instance_type: str) -> str:
        """Normalize instance type for deduplication"""
        return instance_type.lower().replace(' ', '_').replace('-', '_')
    
    def _get_runpod_schema(self) -> Dict:
        """Custom schema for RunPod pricing extraction - generates separate instances for each cloud type"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "description": "Create SEPARATE entries for Community Cloud and Secure Cloud pricing",
                    "items": {
                        "type": "object",
                        "properties": {
                            "instance_type": {
                                "type": "string",
                                "description": "Instance name with cloud type (e.g., 'H100 Community', 'H100 Secure')"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model (H100, A100, RTX 4090, etc.)"
                            },
                            "gpu_count": {
                                "type": "integer",
                                "description": "Number of GPUs"
                            },
                            "gpu_memory": {
                                "type": "string",
                                "description": "GPU memory (e.g., 80GB)"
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
                            "cloud_type": {
                                "type": "string",
                                "enum": ["community", "secure"],
                                "description": "Either 'community' or 'secure'"
                            },
                            "region": {
                                "type": "string",
                                "description": "Use cloud_type value as region (community or secure)"
                            }
                        },
                        "required": ["instance_type", "gpu_type", "hourly_price", "cloud_type"]
                    }
                }
            },
            "required": ["instances"],
            "instruction": "Extract pricing from RunPod. IMPORTANT: Create TWO separate entries for each GPU - one for Community Cloud and one for Secure Cloud. The page shows both prices via data-community-cloud-price and data-secure-cloud-price attributes. Make sure to extract BOTH prices as separate instances."
        }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information and capabilities"""
        return {
            "name": "runpod",
            "display_name": "RunPod",
            "website": "https://www.runpod.io",
            "api_available": self.api_key is not None,
            "scraping_available": True,
            "gpu_types": list(self.gpu_types.keys()),
            "pricing_models": ["spot", "on_demand"],
            "regions": ["secure", "community"],
            "specialties": ["GPU containers", "Serverless", "Machine Learning"],
            "last_updated": datetime.now().isoformat()
        }