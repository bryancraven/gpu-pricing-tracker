#!/usr/bin/env python3
"""
Hyperbolic GPU Pricing Collector
Open-access AI cloud with competitive H100 and A100 pricing
"""

import requests
import logging
import re
import json
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class HyperbolicCollector:
    """
    Hyperbolic pricing collector for GPU instances
    Open-access AI cloud with competitive pricing on H100 and A100 GPUs
    """
    
    def __init__(self):
        self.provider = "hyperbolic"
        self.base_url = "https://www.hyperbolic.ai"
        self.pricing_urls = [
            "https://www.hyperbolic.ai/marketplace"
        ]
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })
        
        # Known GPU configurations - will be dynamically extracted from marketplace
        self.gpu_configs = {
            'H100 SXM': {
                'gpu_memory': '80GB',
                'gpu_count': 1,
                'architecture': 'Hopper'
            },
            'H200': {
                'gpu_memory': '141GB',
                'gpu_count': 1,
                'architecture': 'Hopper'
            },
            'B200': {
                'gpu_memory': '192GB',
                'gpu_count': 1,
                'architecture': 'Blackwell'
            },
            'RTX 4090': {
                'gpu_memory': '24GB',
                'gpu_count': 1,
                'architecture': 'Ada Lovelace'
            },
            'RTX 3070': {
                'gpu_memory': '8GB',
                'gpu_count': 1,
                'architecture': 'Ampere'
            },
            'A100 SXM': {
                'gpu_memory': '80GB',
                'gpu_count': 1,
                'architecture': 'Ampere'
            }
        }
        
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect pricing data from Hyperbolic
        Returns list of pricing records
        """
        all_records = []
        
        logger.info(f"Starting {self.provider} pricing collection")
        
        try:
            # Try to scrape live pricing from app interface
            web_records = self._scrape_web_pricing()
            all_records.extend(web_records)
            
            # If web scraping fails or returns few records, log it
            if len(all_records) < 5:
                logger.info(f"Web scraping returned {len(all_records)} records")
            
            # Log details of collected records
            if all_records:
                logger.info(f"Collected {len(all_records)} pricing records from {self.provider}")
                for record in all_records[:5]:  # Log first 5 records
                    logger.info(f"  - {record['gpu_type']}: ${record['price']}/hr")
            else:
                logger.warning(f"No pricing records collected from {self.provider}")
            
            return all_records
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {e}")
            # Return empty list if collection fails
            return []
    
    def _scrape_web_pricing(self) -> List[Dict[str, Any]]:
        """Scrape pricing from Hyperbolic web interface"""
        all_records = []

        for url in self.pricing_urls:
            try:
                logger.info(f"Scraping {self.provider} pricing from {url}")

                response = self.session.get(url, timeout=30)
                response.raise_for_status()
                logger.info(f"Successfully fetched {url} - Status: {response.status_code}")

                soup = BeautifulSoup(response.content, 'html.parser')

                # Look for pricing tables, cards, or structured data
                # First try to find specific pricing containers
                pricing_elements = soup.find_all(['table', 'div', 'section', 'article'],
                    class_=re.compile(r'(pricing|price|cost|rate|gpu|marketplace|card)', re.I))

                # Also look for any element containing pricing patterns
                all_text_elements = soup.find_all(string=re.compile(r'\$\d+\.\d+'))
                for text_element in all_text_elements:
                    parent = text_element.parent
                    if parent and parent not in pricing_elements:
                        pricing_elements.append(parent)

                for element in pricing_elements:
                    element_records = self._extract_pricing_from_element(element)
                    all_records.extend(element_records)

                # If no records found, try extracting from the full page
                if not all_records:
                    logger.info("No records from specific elements, trying full page extraction")
                    full_page_records = self._extract_pricing_from_element(soup.body if soup.body else soup)
                    all_records.extend(full_page_records)

                # Look for JSON data in script tags
                script_tags = soup.find_all('script', type='application/json')
                for script in script_tags:
                    try:
                        data = json.loads(script.string or '{}')
                        script_records = self._extract_pricing_from_json(data)
                        all_records.extend(script_records)
                    except (json.JSONDecodeError, AttributeError):
                        continue

                time.sleep(2)  # Rate limiting

            except Exception as e:
                logger.warning(f"Failed to scrape {url}: {e}")
                continue

        # Deduplicate across all scraping passes - keep highest price for each GPU type
        # (mismatches tend to grab lower prices from adjacent GPUs)
        deduped_records = {}
        for record in all_records:
            gpu_type = record['gpu_type']
            price = record['price']

            if gpu_type not in deduped_records or price > deduped_records[gpu_type]['price']:
                deduped_records[gpu_type] = record

        records = list(deduped_records.values())
        logger.info(f"Deduplicated {len(all_records)} records to {len(records)} unique GPU types")

        return records
    
    def _extract_pricing_from_element(self, element) -> List[Dict[str, Any]]:
        """Extract pricing data from HTML element"""
        records = []
        
        try:
            text = element.get_text()
            
            # Look for GPU mentions with pricing - patterns for marketplace format
            # Format: "GPU Name $X.XX/hr" or "GPU Name starting from $X.XX"
            gpu_patterns = [
                # Specific patterns for each GPU type
                (r'H200.*?\$(\d+\.?\d*)', 'H200'),
                (r'B200.*?\$(\d+\.?\d*)', 'B200'),
                (r'H100\s*(?:SXM)?.*?\$(\d+\.?\d*)', 'H100 SXM'),
                (r'RTX\s*4090.*?\$(\d+\.?\d*)', 'RTX 4090'),
                (r'RTX\s*3070.*?\$(\d+\.?\d*)', 'RTX 3070'),
                (r'A100.*?\$(\d+\.?\d*)', 'A100 SXM'),
                # Alternative patterns
                (r'\$(\d+\.?\d*).*?H200', 'H200'),
                (r'\$(\d+\.?\d*).*?B200', 'B200'),
                (r'\$(\d+\.?\d*).*?H100', 'H100 SXM'),
                (r'\$(\d+\.?\d*).*?RTX\s*4090', 'RTX 4090'),
                (r'\$(\d+\.?\d*).*?RTX\s*3070', 'RTX 3070'),
                (r'\$(\d+\.?\d*).*?A100', 'A100 SXM')
            ]
            
            # Track which GPU types we've already found to avoid duplicates
            found_gpus = set()
            
            for pattern, gpu_type in gpu_patterns:
                if gpu_type in found_gpus:
                    continue
                    
                matches = re.finditer(pattern, text, re.IGNORECASE | re.DOTALL)
                for match in matches:
                    price_str = match.group(1)
                    try:
                        price = float(price_str)
                        if 0.1 <= price <= 10.0:  # Reasonable hourly rate range
                            record = self._create_pricing_record(gpu_type, price, 'on_demand')
                            records.append(record)
                            found_gpus.add(gpu_type)
                            logger.info(f"Found {gpu_type} at ${price}/hr")
                            break  # Only take first valid price for each GPU type
                    except ValueError:
                        continue
                        
        except Exception as e:
            logger.debug(f"Error extracting from element: {e}")
            
        return records
    
    def _extract_pricing_from_json(self, data: Dict) -> List[Dict[str, Any]]:
        """Extract pricing from JSON data"""
        records = []
        
        try:
            # Recursively search for pricing data in JSON
            def search_json(obj, path=""):
                if isinstance(obj, dict):
                    for key, value in obj.items():
                        if any(keyword in key.lower() for keyword in ['price', 'cost', 'rate', 'gpu']):
                            if isinstance(value, (int, float)) and 0.1 <= value <= 10.0:
                                # Try to infer GPU type from context
                                context = str(obj)
                                
                                gpu_mappings = [
                                    ('h200', 'H200'),
                                    ('b200', 'B200'),
                                    ('h100', 'H100 SXM'),
                                    ('rtx 4090', 'RTX 4090'),
                                    ('rtx 3070', 'RTX 3070'),
                                    ('a100', 'A100 SXM')
                                ]
                                
                                context_lower = context.lower()
                                for gpu_pattern, gpu_type in gpu_mappings:
                                    if gpu_pattern in context_lower:
                                        record = self._create_pricing_record(gpu_type, value, 'on_demand')
                                        records.append(record)
                                        logger.info(f"Found {gpu_type} at ${value}/hr in JSON")
                                        break
                        
                        if isinstance(value, (dict, list)):
                            search_json(value, f"{path}.{key}" if path else key)
                            
                elif isinstance(obj, list):
                    for i, item in enumerate(obj):
                        if isinstance(item, (dict, list)):
                            search_json(item, f"{path}[{i}]")
            
            search_json(data)
            
        except Exception as e:
            logger.debug(f"Error extracting from JSON: {e}")
            
        return records
    
    # Removed _get_fallback_pricing method - no longer using hardcoded fallback data
    
    def _create_pricing_record(self, gpu_type: str, price: float, pricing_model: str) -> Dict[str, Any]:
        """Create a standardized pricing record"""
        config = self.gpu_configs.get(gpu_type, {})
        
        # Create clean instance type name
        instance_type = gpu_type.replace(' ', '_').lower() + f"_{pricing_model}"
        
        # Determine appropriate specs based on GPU type
        vcpu_count = 16
        ram_gb = 128
        
        if 'RTX' in gpu_type:
            vcpu_count = 8
            ram_gb = 32
        elif 'H200' in gpu_type or 'B200' in gpu_type:
            vcpu_count = 32
            ram_gb = 256
        
        return {
            'provider': self.provider,
            'instance_type': instance_type,
            'alias': f"Hyperbolic {gpu_type}",
            'region': 'global',
            'availability_zone': 'global',
            'pricing_model': pricing_model,
            'price': price,
                        'price_type': 'total_instance',
            'unit': 'hour',
            'currency': 'USD',
            'gpu_type': gpu_type,
            'gpu_count': config.get('gpu_count', 1),
            'gpu_memory': config.get('gpu_memory', '24GB'),
            'vcpu_count': vcpu_count,
            'ram_gb': ram_gb,
            'storage_gb': 1000,
            'network_performance': 'High',
            'effective_date': datetime.now().isoformat(),
            'snapshot_date': datetime.now().isoformat()
        }

if __name__ == "__main__":
    # Test the collector
    collector = HyperbolicCollector()
    records = collector.collect_pricing_data()
    
    print(f"Collected {len(records)} records:")
    for record in records[:5]:  # Show first 5
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['gpu_type']})")