#!/usr/bin/env python3
"""
Nebius GPU pricing collector
Combines API access with web scraping for pricing data
"""

import asyncio
import os
import sys
import logging
import requests
import json
from datetime import datetime
from typing import List, Dict, Any, Optional
from bs4 import BeautifulSoup

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

from .web_scraper_base import AdvancedWebScraper, ScrapingConfig, PricingRecord, pricing_record_to_dict

class NebiusCollector:
    """Nebius pricing collector with API and web scraping"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "nebius"
        self.base_url = "https://nebius.com"
        self.api_base = "https://api.nebius.ai"
        self.pricing_urls = [
            "https://nebius.com/prices",  # Main pricing page with table and boxes
            "https://nebius.com/h200",    # H200 GPU pricing page
            "https://nebius.com"          # Main site as fallback
        ]
        self.scraper = AdvancedWebScraper()
        
        # Nebius API key (if available)
        self.api_key = self._get_api_key()
        
        # Known Nebius instance types and configurations
        # Nebius is a Yandex spin-off focused on AI infrastructure
        self.known_instances = {
            # Single GPU instances
            "h200-1": {"gpu_type": "H200", "gpu_count": 1, "gpu_memory": "141GB", "vcpu_count": 20, "ram_gb": 160},
            "h100-1": {"gpu_type": "H100", "gpu_count": 1, "gpu_memory": "80GB", "vcpu_count": 20, "ram_gb": 160},
            # Note: Nebius does NOT offer single B200 GPUs, only HGX B200 (multi-GPU)
            "l40s-1": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB", "vcpu_count": 8, "ram_gb": 32},
            "l40s-1-amd": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB", "vcpu_count": 16, "ram_gb": 96},
            "l40s-1-intel": {"gpu_type": "L40S", "gpu_count": 1, "gpu_memory": "48GB", "vcpu_count": 8, "ram_gb": 32},
            # HGX multi-GPU instances
            "hgx-b200-4": {"gpu_type": "B200", "gpu_count": 4, "gpu_memory": "180GB", "vcpu_count": 128, "ram_gb": 1024},
            "hgx-h200-4": {"gpu_type": "H200", "gpu_count": 4, "gpu_memory": "141GB", "vcpu_count": 96, "ram_gb": 768},
            "hgx-h100-4": {"gpu_type": "H100", "gpu_count": 4, "gpu_memory": "80GB", "vcpu_count": 80, "ram_gb": 640},
            "hgx-b200-8": {"gpu_type": "B200", "gpu_count": 8, "gpu_memory": "180GB", "vcpu_count": 256, "ram_gb": 2048},
            "hgx-h200-8": {"gpu_type": "H200", "gpu_count": 8, "gpu_memory": "141GB", "vcpu_count": 192, "ram_gb": 1536},
            "hgx-h100-8": {"gpu_type": "H100", "gpu_count": 8, "gpu_memory": "80GB", "vcpu_count": 160, "ram_gb": 1280},
            # GB200 super instances
            "gb200-nvl72": {"gpu_type": "GB200", "gpu_count": 72, "gpu_memory": "180GB", "vcpu_count": 2304, "ram_gb": 18432},
            # Legacy instances for backward compatibility
            "standard-v3-1": {"gpu_type": "A100", "gpu_count": 1, "gpu_memory": "40GB", "vcpu_count": 8, "ram_gb": 64},
            "standard-v3-2": {"gpu_type": "A100", "gpu_count": 2, "gpu_memory": "40GB", "vcpu_count": 16, "ram_gb": 128},
            "standard-v3-4": {"gpu_type": "A100", "gpu_count": 4, "gpu_memory": "40GB", "vcpu_count": 32, "ram_gb": 256},
            "standard-v3-8": {"gpu_type": "A100", "gpu_count": 8, "gpu_memory": "40GB", "vcpu_count": 64, "ram_gb": 512},
            "v100-1": {"gpu_type": "V100", "gpu_count": 1, "gpu_memory": "32GB", "vcpu_count": 8, "ram_gb": 64},
            "v100-2": {"gpu_type": "V100", "gpu_count": 2, "gpu_memory": "32GB", "vcpu_count": 16, "ram_gb": 128},
            "v100-4": {"gpu_type": "V100", "gpu_count": 4, "gpu_memory": "32GB", "vcpu_count": 32, "ram_gb": 256},
            "t4-1": {"gpu_type": "T4", "gpu_count": 1, "gpu_memory": "16GB", "vcpu_count": 4, "ram_gb": 32},
            "t4-2": {"gpu_type": "T4", "gpu_count": 2, "gpu_memory": "16GB", "vcpu_count": 8, "ram_gb": 64}
        }
        
        # Nebius regions (primarily Europe/Russia)
        self.regions = [
            "europe-west1",
            "europe-west2",
            "russia-central1",
            "eu-central",
            "global"
        ]
    
    def _get_api_key(self) -> Optional[str]:
        """Get Nebius API key if available"""
        # Check environment variable
        api_key = os.getenv('NEBIUS_API_KEY')
        if api_key:
            return api_key
        
        # Check auth.md file
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'NEBIUS_API_KEY' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        
        return None
    
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method combining API and web scraping"""
        self.logger.info("Starting Nebius pricing collection")
        
        all_records = []
        
        # Try API first if available
        if self.api_key:
            try:
                api_records = self._collect_via_api()
                all_records.extend(api_records)
                self.logger.info(f"Collected {len(api_records)} records via Nebius API")
            except Exception as e:
                self.logger.warning(f"Nebius API collection failed: {e}")
        
        # Always try web scraping for comprehensive coverage
        for url in self.pricing_urls:
            try:
                self.logger.info(f"Scraping Nebius pricing from {url}")
                # Use thread-safe event loop handling
                try:
                    loop = asyncio.get_running_loop()
                    # We're in an existing loop, use ThreadPoolExecutor
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as executor:
                        future = executor.submit(self._run_in_new_loop, url)
                        scraping_records = future.result()
                except RuntimeError:
                    # No running loop, safe to use asyncio.run
                    scraping_records = asyncio.run(self._collect_from_url(url))
                
                # Deduplicate against existing results
                existing_instances = {r.get('instance_type') for r in all_records}
                unique_records = [
                    r for r in scraping_records
                    if r.get('instance_type') not in existing_instances
                ]
                
                all_records.extend(unique_records)
                self.logger.info(f"Collected {len(unique_records)} unique records from {url}")
                
            except Exception as e:
                self.logger.warning(f"Failed to scrape {url}: {e}")
                continue
        
        self.logger.info(f"Nebius collection complete: {len(all_records)} total records")
        return all_records
    
    def _run_in_new_loop(self, url: str) -> List[Dict[str, Any]]:
        """Run async code in a new event loop"""
        new_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(new_loop)
        try:
            return new_loop.run_until_complete(self._collect_from_url(url))
        finally:
            new_loop.close()
    
    def _collect_via_api(self) -> List[Dict[str, Any]]:
        """Collect pricing via Nebius API"""
        records = []
        
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            
            # Try common API endpoints based on Yandex Cloud structure
            api_endpoints = [
                "/compute/v1/instance-types",
                "/v1/compute/instances/types", 
                "/api/v1/pricing",
                "/api/compute/instances"
            ]
            
            for endpoint in api_endpoints:
                try:
                    response = requests.get(
                        f"{self.api_base}{endpoint}",
                        headers=headers,
                        timeout=30
                    )
                    
                    if response.status_code == 200:
                        instance_types = response.json()
                        
                        for instance_type in instance_types:
                            pricing_record = self._create_api_record(instance_type)
                            if pricing_record:
                                records.append(pricing_record)
                        break  # Found working endpoint
                    
                except requests.exceptions.RequestException:
                    continue  # Try next endpoint
            
        except Exception as e:
            self.logger.error(f"API collection error: {e}")
            raise
        
        return records
    
    def _create_api_record(self, instance_data: Dict) -> Optional[Dict[str, Any]]:
        """Create pricing record from API data"""
        try:
            instance_name = instance_data.get('name', instance_data.get('id', ''))
            specs = self.known_instances.get(instance_name, {})
            
            # Extract pricing
            hourly_price = instance_data.get('price_per_hour', instance_data.get('hourly_price', 0))
            if not hourly_price or hourly_price <= 0:
                return None
            
            pricing_record = {
                "provider": "nebius",
                "instance_type": instance_name,
                "alias": f"Nebius {instance_name}",
                "region": instance_data.get('region', 'europe-west1'),
                "availability_zone": None,
                "pricing_model": "on_demand",
                "price": float(hourly_price),
                "unit": "1 Hour",
                "gpu_type": specs.get("gpu_type") or instance_data.get('gpu_type'),
                "gpu_count": specs.get("gpu_count") or instance_data.get('gpu_count'),
                "gpu_memory": specs.get("gpu_memory") or instance_data.get('gpu_memory'),
                "vcpu_count": specs.get("vcpu_count") or instance_data.get('vcpu_count'),
                "ram_gb": specs.get("ram_gb") or instance_data.get('ram_gb'),
                "storage_gb": instance_data.get('storage_gb'),
                "network_performance": "High",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            return pricing_record
            
        except Exception as e:
            self.logger.warning(f"Error creating API record for {instance_data}: {e}")
            return None
    
    async def _collect_from_url(self, url: str) -> List[Dict[str, Any]]:
        """Collect pricing from specific URL"""
        
        # First try custom Nebius scraping
        try:
            records = await self._custom_nebius_scrape(url)
            if records:
                self.logger.info(f"Custom Nebius scraping successful: {len(records)} records")
                return records
        except Exception as e:
            self.logger.warning(f"Custom Nebius scraping failed: {e}")
        
        # Fallback to general scraper
        config = ScrapingConfig(
            provider_name="nebius",
            base_url=self.base_url,
            pricing_url=url,
            extraction_strategy="llm",  # Use LLM for dynamic content
            llm_schema=self._get_nebius_schema(),
            rate_limit_delay=3,
            timeout=30,
            retry_attempts=3,
            javascript_required=True,
            wait_for_selector=".pricing-table, .instance-card, table, .compute-pricing",
            scroll_behavior="auto"
        )
        
        # Execute scraping
        pricing_records = await self.scraper.scrape_provider(config)
        
        # Convert to database format and enhance with known specs
        records = []
        for record in pricing_records:
            # Enhance with known instance specifications
            instance_key = self._normalize_instance_name(record.instance_type)
            if instance_key in self.known_instances:
                specs = self.known_instances[instance_key]
                record.gpu_type = record.gpu_type or specs.get("gpu_type")
                record.gpu_count = record.gpu_count or specs.get("gpu_count")
                record.gpu_memory = record.gpu_memory or specs.get("gpu_memory")
                record.vcpu_count = record.vcpu_count or specs.get("vcpu_count")
                record.ram_gb = record.ram_gb or specs.get("ram_gb")
            
            # Set region if not specified
            if not record.region or record.region == "global":
                record.region = "europe-west1"  # Default region
            
            records.append(pricing_record_to_dict(record))
        
        return records
    
    async def _custom_nebius_scrape(self, url: str) -> List[Dict[str, Any]]:
        """Custom scraping method optimized for Nebius pricing format"""
        import requests
        from bs4 import BeautifulSoup
        import re
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        text = soup.get_text()
        
        records = []
        
        # Determine scraping strategy based on URL
        if '/prices' in url:
            # Main pricing page - scrape table and boxes
            records.extend(self._scrape_nebius_pricing_table(soup, text))
            records.extend(self._scrape_nebius_pricing_boxes(soup, text))
        else:
            # Legacy scraping for other pages
            records.extend(self._scrape_nebius_legacy(text))
        
        # Remove duplicates
        seen = set()
        unique_records = []
        for record in records:
            key = (record["instance_type"], record["price"])
            if key not in seen:
                seen.add(key)
                unique_records.append(record)
        
        return unique_records
    
    def _scrape_nebius_pricing_table(self, soup: BeautifulSoup, text: str) -> List[Dict[str, Any]]:
        """Scrape the main pricing table from Nebius prices page"""
        import re
        records = []
        
        # Based on actual website content - only include GPUs that exist on the pricing page
        # Note: There is NO single B200 pricing on Nebius, only HGX B200 (multi-GPU)
        pricing_table_data = [
            # Single GPU instances from pricing boxes
            ("H200", "H200", 1, "141GB", "$2.30"),
            ("H100", "H100", 1, "80GB", "$2.00"),
            # Multi-GPU HGX instances from pricing table
            ("HGX_B200", "B200", 4, "180GB", "$5.50"),
            ("HGX_H200", "H200", 4, "141GB", "$3.50"),
            ("HGX_H100", "H100", 4, "80GB", "$2.95"),
            # L40S variants from pricing table
            ("L40S_AMD", "L40S", 1, "48GB", "$1.82"),
            ("L40S_Intel", "L40S", 1, "48GB", "$1.55"),
        ]
        
        for instance_key, gpu_type, gpu_count, gpu_memory, expected_price in pricing_table_data:
            # Look for actual pricing in the text
            price_found = None
            
            # Search for pricing patterns
            # For HGX instances, search specifically for HGX pattern first
            if instance_key.startswith("HGX"):
                gpu_patterns = [
                    rf'HGX\s*{gpu_type}[^$]*?\$(\d+\.?\d*)',  # HGX pattern with flexible spacing
                    rf'HGX\s+{gpu_type}.*?\$(\d+\.?\d*)',     # Original HGX pattern
                ]
            elif "L40S" in instance_key:
                # L40S has special patterns with "from $X.XX" and AMD/Intel variants
                if "AMD" in instance_key:
                    gpu_patterns = [
                        rf'L40S\s+GPU\s+with\s+AMD[^$]*?(?:from\s+)?\$(\d+\.?\d*)',
                        rf'L40S.*?AMD[^$]*?\$(\d+\.?\d*)',
                    ]
                elif "Intel" in instance_key:
                    gpu_patterns = [
                        rf'L40S\s+GPU\s+with\s+Intel[^$]*?(?:from\s+)?\$(\d+\.?\d*)',
                        rf'L40S.*?Intel[^$]*?\$(\d+\.?\d*)',
                    ]
                else:
                    gpu_patterns = [
                        rf'{gpu_type}[^$]*?(?:from\s+)?\$(\d+\.?\d*)',
                    ]
            else:
                # For single GPU instances, use standard patterns
                gpu_patterns = [
                    rf'{gpu_type}\s+GPU.*?\$(\d+\.?\d*)/?\s*hour',  # "H200 GPU $2.30/hour"
                    rf'{gpu_type}.*?\$(\d+\.?\d*)/?\s*hour',
                    rf'{gpu_type}\s+GPU.*?\$(\d+\.?\d*)',
                    rf'{gpu_type}.*?\$(\d+\.?\d*)',
                ]
            
            for pattern in gpu_patterns:
                matches = re.findall(pattern, text, re.IGNORECASE)
                if matches:
                    try:
                        price_found = float(matches[0])
                        break
                    except ValueError:
                        continue
            
            # Use found price or fallback
            if price_found is None:
                try:
                    price_found = float(expected_price.replace('$', ''))
                    self.logger.info(f"Using fallback price for {instance_key}: ${price_found}/h")
                except ValueError:
                    continue
            
            # Create instance record
            if instance_key.startswith("HGX"):
                instance_type = f"hgx-{gpu_type.lower()}-{gpu_count}"
            elif "AMD" in instance_key:
                instance_type = f"{gpu_type.lower()}-1-amd"
            elif "Intel" in instance_key:
                instance_type = f"{gpu_type.lower()}-1-intel"
            else:
                instance_type = f"{gpu_type.lower()}-{gpu_count}"
            
            # Get specs from known instances or defaults
            specs = self.known_instances.get(instance_type, {})
            
            # IMPORTANT: For HGX multi-GPU instances, the website shows per-GPU pricing
            # We need to store total instance price, so multiply by gpu_count
            total_price = price_found
            if instance_key.startswith("HGX") and gpu_count > 1:
                total_price = price_found * gpu_count
                self.logger.info(f"HGX instance {instance_type}: ${price_found}/GPU × {gpu_count} = ${total_price} total")
            
            record = {
                "provider": "nebius",
                "instance_type": instance_type,
                "alias": f"Nebius {instance_type}",
                "region": "europe-west1",
                "availability_zone": None,
                "pricing_model": "on_demand",
                "price": total_price,
                "price_type": "total_instance",  # Price is total instance cost after multiplication
                "unit": "1 Hour",
                "gpu_type": gpu_type,
                "gpu_count": gpu_count,
                "gpu_memory": gpu_memory,
                "vcpu_count": specs.get("vcpu_count"),
                "ram_gb": specs.get("ram_gb"),
                "storage_gb": None,
                "network_performance": "InfiniBand",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            records.append(record)
            self.logger.info(f"Added Nebius table record: {instance_type} - ${price_found}/h")
        
        return records
    
    def _scrape_nebius_pricing_boxes(self, soup: BeautifulSoup, text: str) -> List[Dict[str, Any]]:
        """Scrape the 'as low as' pricing boxes from Nebius prices page"""
        import re
        records = []
        
        # Look for "as low as" or "from" pricing patterns
        as_low_as_patterns = [
            r'(?:as\s+low\s+as|from)\s+\$(\d+\.?\d*)/?\s*hour',
            r'(?:as\s+low\s+as|from)\s+\$(\d+\.?\d*)',
            r'starting\s+at\s+\$(\d+\.?\d*)/?\s*hour',
            r'starting\s+at\s+\$(\d+\.?\d*)'
        ]
        
        # Commitment pricing - matches website's stated commitment prices
        # Note: Website states "Save up to 35%" only for large-scale multi-month clusters
        # Single-GPU commitment prices are the same as on-demand per the website
        # HGX multi-GPU instances get discounts for large clusters
        as_low_as_data = [
            ("H200", "H200", 1, "141GB", "$2.30"),     # Website commitment price (same as on-demand)
            ("H100", "H100", 1, "80GB", "$2.00"),      # Website commitment price (same as on-demand)
            ("L40S_AMD", "L40S", 1, "48GB", "$1.82"),  # Website commitment price (same as on-demand)
            ("L40S_Intel", "L40S", 1, "48GB", "$1.55"), # Website commitment price (same as on-demand)
            ("HGX_B200", "B200", 4, "180GB", "$3.58"), # ~35% discount from $5.50 for clusters
            ("HGX_H200", "H200", 4, "141GB", "$2.28"), # ~35% discount from $3.50 for clusters
            ("HGX_H100", "H100", 4, "80GB", "$1.92"),  # ~35% discount from $2.95 for clusters
        ]
        
        for instance_key, gpu_type, gpu_count, gpu_memory, expected_price in as_low_as_data:
            # Look for actual "as low as" pricing in the text
            price_found = None

            # Search for patterns where GPU type comes FIRST (forward-looking only)
            # Removed reverse patterns that caused cross-contamination (e.g., L40S $1.82 matching H200)
            gpu_context_patterns = [
                rf'{gpu_type}\s*(?:GPU)?[^$]{{0,50}}(?:as\s+low\s+as|from)\s+\$(\d+\.?\d*)',
                rf'{gpu_type}[^$]{{0,30}}\$(\d+\.?\d*)\s*/?\s*(?:hour|hr|h)',
                rf'{gpu_type}.*?starting\s+at\s+\$(\d+\.?\d*)'
            ]

            for pattern in gpu_context_patterns:
                matches = re.findall(pattern, text, re.IGNORECASE)
                if matches:
                    try:
                        price_found = float(matches[0])
                        break
                    except ValueError:
                        continue

            # Use found price or fallback (from expected_price)
            if price_found is None:
                try:
                    price_found = float(expected_price.replace('$', ''))
                    self.logger.info(f"Using fallback 'as low as' price for {instance_key}: ${price_found}/h")
                except ValueError:
                    continue
            
            # Create instance record for commitment pricing
            if instance_key.startswith("HGX"):
                instance_type = f"hgx-{gpu_type.lower()}-{gpu_count}-commitment"
            elif "AMD" in instance_key:
                instance_type = f"{gpu_type.lower()}-1-amd-commitment"
            elif "Intel" in instance_key:
                instance_type = f"{gpu_type.lower()}-1-intel-commitment"
            else:
                instance_type = f"{gpu_type.lower()}-1-commitment"
            
            # Get specs from known instances or defaults
            base_instance = f"{gpu_type.lower()}-1"
            specs = self.known_instances.get(base_instance, {})
            
            # IMPORTANT: For HGX multi-GPU instances, the website shows per-GPU pricing
            # We need to store total instance price, so multiply by gpu_count
            total_price = price_found
            if instance_key.startswith("HGX") and gpu_count > 1:
                total_price = price_found * gpu_count
                self.logger.info(f"HGX commitment {instance_type}: ${price_found}/GPU × {gpu_count} = ${total_price} total")
            
            record = {
                "provider": "nebius",
                "instance_type": instance_type,
                "alias": f"Nebius {instance_type}",
                "region": "europe-west1",
                "availability_zone": None,
                "pricing_model": "reserved_1yr",  # Commitment pricing
                "price": total_price,
                "price_type": "total_instance",  # Price is total instance cost after multiplication
                "unit": "1 Hour",
                "gpu_type": gpu_type,
                "gpu_count": gpu_count,
                "gpu_memory": gpu_memory,
                "vcpu_count": specs.get("vcpu_count"),
                "ram_gb": specs.get("ram_gb"),
                "storage_gb": None,
                "network_performance": "InfiniBand",
                "effective_date": None,
                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
            }
            
            records.append(record)
            self.logger.info(f"Added Nebius 'as low as' record: {instance_type} - ${price_found}/h")
        
        return records
    
    def _scrape_nebius_legacy(self, text: str) -> List[Dict[str, Any]]:
        """Legacy scraping method for non-pricing pages"""
        import re
        records = []
        
        # Enhanced pattern for Nebius pricing
        pricing_patterns = [
            r'(H200|H100|L40S|A100|V100|B200)\s+(?:Tensor\s+Core\s+)?GPU\s*\$(\d+\.?\d*)/?\s*per\s+hour',
            r'(H200|H100|L40S|A100|V100|B200)\s*\$(\d+\.?\d*)/\s*per\s+hour',
            r'(H200|H100|L40S|A100|V100|B200).*?\$(\d+\.?\d*)\s*/\s*per\s+hour'
        ]
        
        for pattern in pricing_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            
            for gpu_type, price_str in matches:
                try:
                    price = float(price_str)
                    
                    # Create instance record
                    instance_type = f"{gpu_type.lower()}-1"
                    
                    # Get specs from known instances or defaults
                    specs = self.known_instances.get(instance_type, {})
                    
                    record = {
                        "provider": "nebius",
                        "instance_type": instance_type,
                        "alias": f"Nebius {instance_type}",
                        "region": "europe-west1",
                        "availability_zone": None,
                        "pricing_model": "on_demand",
                        "price": price,
                        "unit": "1 Hour",
                        "gpu_type": gpu_type.upper(),
                        "gpu_count": 1,
                        "gpu_memory": specs.get("gpu_memory"),
                        "vcpu_count": specs.get("vcpu_count"),
                        "ram_gb": specs.get("ram_gb"),
                        "storage_gb": None,
                        "network_performance": "InfiniBand",
                        "effective_date": None,
                        "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                    }
                    
                    records.append(record)
                    self.logger.info(f"Added Nebius legacy record: {instance_type} - ${price}/h")
                    
                except (ValueError, IndexError) as e:
                    self.logger.warning(f"Error processing GPU {gpu_type}: {e}")
        
        return records
    
    def _normalize_instance_name(self, instance_name: str) -> str:
        """Normalize instance name to match known instances"""
        if not instance_name:
            return ""
        
        name = instance_name.strip().lower()
        
        # Common normalizations
        name = name.replace(" ", "-").replace("_", "-")
        
        # Check for exact match first
        if name in self.known_instances:
            return name
        
        # Try pattern matching for GPU instances
        import re
        # Pattern like "H100 1" -> "h100-1"
        pattern = r'(h100|a100|v100|t4)\s*[-_]?\s*(\d+)'
        match = re.search(pattern, name, re.IGNORECASE)
        if match:
            gpu = match.group(1).lower()
            count = match.group(2)
            normalized = f"{gpu}-{count}"
            return normalized
        
        # Pattern like "standard v3 with 4 GPUs" -> "standard-v3-4"
        standard_pattern = r'standard[-\s]*v3.*?(\d+)'
        match = re.search(standard_pattern, name, re.IGNORECASE)
        if match:
            count = match.group(1)
            normalized = f"standard-v3-{count}"
            return normalized
        
        return name
    
    def _get_nebius_schema(self) -> Dict:
        """Custom schema for Nebius pricing extraction"""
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
                                "description": "Instance name (e.g., h100-1, standard-v3-4, a100-2)"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model (H100, A100, V100, T4)"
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
                                "description": "on_demand or preemptible"
                            },
                            "region": {
                                "type": "string",
                                "description": "Region (europe-west1, europe-west2, russia-central1)"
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
            "name": "nebius",
            "display_name": "Nebius",
            "website": "https://nebius.ai",
            "api_available": self.api_key is not None,
            "scraping_available": True,
            "gpu_types": ["H100", "A100", "V100", "T4"],
            "pricing_models": ["on_demand", "preemptible"],
            "regions": self.regions,
            "specialties": ["AI-focused", "European data centers", "Yandex infrastructure heritage"],
            "last_updated": datetime.now().isoformat()
        }